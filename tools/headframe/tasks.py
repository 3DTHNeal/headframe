"""Background tasks: work started from the dashboard or the command line that runs in a process of its own, one of each
kind at a time, and says how it's going through the `tasks` table so the page can show it.

A kind is registered with `kind()`: its id, what people call it, the function that does the work, and whether it has
Claude write. Kinds that have Claude write take turns, so two never write at once. `start` claims the run in the
database, so a double click can't start two, and spawns `<slug> task <id>` in the background; the worker calls `run`,
which calls the kind's function with a `say` for progress and records how it ended.

A worker that dies, as when the computer restarts, never records its end. So a run with no end is read as dead once
the process it recorded is gone, or another has its id, or, when it recorded none, once it has said nothing for
`stale_minutes`.
"""
import functools
import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from . import identity, launch, store
from .workspace import CODE_ROOT, Workspace

store.table("tasks", """CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, started_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    finished_at TEXT, ok INTEGER, detail TEXT, args TEXT, pid INTEGER, pid_started TEXT)""")

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
Say = Callable[[str], None]


@dataclass(frozen=True)
class Kind:
    id: str
    label: str
    work: Callable[[sqlite3.Connection, Say, str | None], str]  # (conn, say, args) -> what to show once it's done
    writer: bool = False  # Has Claude write, so takes turns with the other writers.
    stale_minutes: int = 60
    ready: Callable[[], str | None] = lambda: None  # Why it can't start now, or None.


KINDS: dict[str, Kind] = {}


def kind(found: Kind) -> Kind:
    """Register a kind of task."""
    if found.id in KINDS:
        raise ValueError(f"Two kinds of task are called {found.id}")
    KINDS[found.id] = found
    return found


def _alive(pid: int) -> bool:
    """Whether a process with this id is running on this computer."""
    if sys.platform == "win32":
        return launch.process_started(pid) is not None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # Someone else's, so it can't be signalled, but it's there.
    return True


def _minutes_since(iso: str) -> float:
    return (datetime.now(UTC) - datetime.fromisoformat(iso)).total_seconds() / 60


def died(row: sqlite3.Row) -> bool:
    """Whether a run with no end has stopped without saying so."""
    if row["finished_at"]:
        return False
    if row["pid"] and row["pid_started"]:
        return launch.process_started(int(row["pid"])) != row["pid_started"]
    stale = KINDS[row["kind"]].stale_minutes if row["kind"] in KINDS else 60
    if row["pid"] and not _alive(int(row["pid"])):
        return True
    return _minutes_since(row["updated_at"]) > stale


def _running(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return [row for row in conn.execute("SELECT * FROM tasks WHERE finished_at IS NULL ORDER BY id") if not died(row)]


def _label(kind_id: str) -> str:
    return KINDS[kind_id].label if kind_id in KINDS else kind_id


def going(conn: sqlite3.Connection) -> str | None:
    """What's running, as "The <label>", or None. A put-back or an update refuses while one is."""
    running = _running(conn)
    return f"The {_label(running[0]['kind'])}" if running else None


def refusal(conn: sqlite3.Connection, kind_id: str) -> str | None:
    """Why a run of this kind can't start now, or None."""
    if kind_id not in KINDS:
        return f"There's no kind of task called {kind_id}."
    chosen = KINDS[kind_id]
    for row in _running(conn):
        if row["kind"] == kind_id:
            return f"The {chosen.label} is already going."
        if chosen.writer and row["kind"] in KINDS and KINDS[row["kind"]].writer:
            return f"The {_label(row['kind'])} has Claude writing, so the {chosen.label} waits until it's done."
    return chosen.ready()


def begin(conn: sqlite3.Connection, kind_id: str, args: str | None = None) -> int:
    """Claim a run in one transaction, so two can't both pass the check."""
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    problem = refusal(conn, kind_id)
    if problem:
        conn.rollback()
        raise ValueError(problem)
    stamp = store.now()
    task_id = conn.execute("INSERT INTO tasks (kind, started_at, updated_at, detail, args) VALUES (?, ?, ?, 'Starting', ?)",
                           (kind_id, stamp, stamp, args)).lastrowid
    conn.commit()
    assert task_id is not None
    return task_id


def progress(conn: sqlite3.Connection, task_id: int, detail: str) -> None:
    conn.execute("UPDATE tasks SET detail = ?, updated_at = ? WHERE id = ?", (detail[:300], store.now(), task_id))
    conn.commit()


def finish(conn: sqlite3.Connection, task_id: int, ok: bool, detail: str) -> None:
    stamp = store.now()
    conn.execute("UPDATE tasks SET finished_at = ?, updated_at = ?, ok = ?, detail = ? WHERE id = ?",
                 (stamp, stamp, int(ok), detail[:1500], task_id))
    conn.commit()


def worker_command(task_id: int) -> list[str]:
    return [sys.executable, str(CODE_ROOT / "tools" / f"{identity.SLUG}.py"), "task", str(task_id)]


@functools.cache
def _scope() -> tuple[str, ...]:
    """What starts a worker in a systemd scope of its own, or nothing. A dashboard a systemd unit runs is in that unit's
    control group, and so is any process it starts plainly, so restarting the unit would end a run halfway. In a scope
    it's apart from the unit, as a run started from a terminal is. Only on Linux under systemd, and only once
    systemd-run has shown it can make one here. Asked once a process."""
    if not sys.platform.startswith("linux") or not launch.supervised():
        return ()
    tool = shutil.which("systemd-run")
    if not tool:
        return ()
    scope = (tool, "--user", "--scope", "--quiet", "--collect", "--")
    try:
        tried = subprocess.run([*scope, sys.executable, "-c", ""], stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ()
    return scope if tried.returncode == 0 else ()


# Workers this process started, kept so each is reaped once it ends rather than left a zombie.
_spawned: list[subprocess.Popen[bytes]] = []


def reap() -> None:
    """Forget the workers that have ended."""
    _spawned[:] = [child for child in _spawned if child.poll() is None]


def spawn(found: Workspace, task_id: int) -> None:
    """Start the worker in the background, on this workspace, detached so it outlives the dashboard's request and a
    restart of the dashboard."""
    reap()
    env = {**os.environ, identity.HOME_VARIABLE: str(found.root)}
    null = subprocess.DEVNULL
    command = [*_scope(), *worker_command(task_id)]
    if sys.platform == "win32":
        child = subprocess.Popen(command, stdin=null, stdout=null, stderr=null, cwd=CODE_ROOT, env=env,
                                 creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | NO_WINDOW)
    else:
        child = subprocess.Popen(command, stdin=null, stdout=null, stderr=null, cwd=CODE_ROOT, env=env, start_new_session=True)
    _spawned.append(child)


def start(conn: sqlite3.Connection, found: Workspace, kind_id: str, args: str | None = None,
          spawner: Callable[[Workspace, int], None] = spawn) -> int:
    """Check a run can start, claim it and start its worker. Returns its id."""
    task_id = begin(conn, kind_id, args)
    try:
        spawner(found, task_id)
    except OSError as err:
        finish(conn, task_id, False, f"Couldn't start: {err}")
        raise ValueError(f"Couldn't start the {_label(kind_id)}: {err}") from err
    return task_id


def run(conn: sqlite3.Connection, task_id: int) -> bool:
    """The worker: do the run's work and record how it ended. Whether it went well."""
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None or row["finished_at"]:
        return False
    pid = os.getpid()
    conn.execute("UPDATE tasks SET pid = ?, pid_started = ?, updated_at = ? WHERE id = ?",
                 (pid, launch.process_started(pid), store.now(), task_id))
    conn.commit()
    chosen = KINDS.get(row["kind"])
    if chosen is None:
        finish(conn, task_id, False, f"There's no kind of task called {row['kind']}.")
        return False
    try:
        said = chosen.work(conn, lambda detail: progress(conn, task_id, detail), row["args"])
    except Exception as err:
        finish(conn, task_id, False, f"{type(err).__name__}: {err}" if not isinstance(err, ValueError) else str(err))
        return False
    finish(conn, task_id, True, said or "Done.")
    return True


def latest(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """The newest run of each kind, with whether it's running, and a run that died said as one that failed."""
    found: dict[str, dict[str, Any]] = {}
    for row in conn.execute("SELECT * FROM tasks WHERE id IN (SELECT MAX(id) FROM tasks GROUP BY kind)"):
        entry = {key: row[key] for key in ("id", "kind", "started_at", "updated_at", "finished_at", "detail")}
        dead = died(row)
        entry["running"] = not row["finished_at"] and not dead
        entry["ok"] = bool(row["ok"]) if row["finished_at"] else (False if dead else None)
        if dead:
            entry["detail"] = f"It stopped without finishing. The last it said was: {row['detail']}"
        found[row["kind"]] = entry
    return found


def view(conn: sqlite3.Connection) -> dict[str, Any]:
    newest = latest(conn)
    return {"kinds": [{"id": each.id, "label": each.label, "writer": each.writer, "latest": newest.get(each.id),
                       "refusal": refusal(conn, each.id)} for each in KINDS.values()]}

