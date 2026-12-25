"""Copies of the one file in a workspace that can't be regenerated, and putting one back.

The database in data/ is everything the tool tracks. Settings can be written again and documents built again, but the
database can't, so this copies it into data/backups, keeps the newest few of each kind, and puts a chosen copy back.

SQLite's own backup copies a database as it stands at one moment, even while something is writing to it, which copying
the file wouldn't: a copy taken halfway through a write can't be opened. A copy is written under a temporary name and
renamed once it's whole and passes SQLite's quick check, so a failure never leaves a broken copy among the good ones,
and a damaged database copied each day never pushes out the good copies of it.
"""
import os
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import identity
from .workspace import Workspace

FOLDER = Path("data") / "backups"
# Copies kept of each kind: yours, the daily ones, and those made before a change that can't otherwise be undone, such
# as a Put back. Each kind is counted apart, so the automatic ones never push out a copy you made.
KEEP = {"": 10, "daily": 7, "auto": 10}
# A copy older than this many days counts as no recent backup.
FRESH_DAYS = 14
# A daily copy is made when the newest copy is older than this.
DAILY_HOURS = 20
STEM = re.escape(Path(identity.DATABASE).stem)
NAME = re.compile(rf"{STEM}-(\d{{8}}-\d{{6}}-\d{{6}})(?:-(daily|auto))?\.db")
STAMP = "%Y%m%d-%H%M%S-%f"
# A copy stopped partway, as by the computer shutting down, leaves <name>.partial. One older than this is cleared.
PARTIAL_HOURS = 1
# Seconds a copy or a put-back waits on a write that holds the database before it says to try again.
WAIT = 30


def _folder(found: Workspace) -> Path:
    return found.root / FOLDER


def copies(found: Workspace) -> list[dict[str, Any]]:
    """The copies in data/backups, newest first, each as {"name", "at", "bytes", "kind"}."""
    folder = _folder(found)
    if not folder.is_dir():
        return []
    listed = []
    for path in folder.iterdir():
        match = NAME.fullmatch(path.name)
        if match and path.is_file():
            at = datetime.strptime(match[1], STAMP).astimezone()
            listed.append({"name": path.name, "at": at.isoformat(), "bytes": path.stat().st_size, "kind": match[2] or ""})
    return sorted(listed, key=lambda copy: copy["at"], reverse=True)


def latest(found: Workspace) -> datetime | None:
    """When the newest copy was made, or None if there isn't one."""
    made = copies(found)
    return datetime.fromisoformat(made[0]["at"]) if made else None


def is_fresh(found: Workspace, now: datetime | None = None) -> bool:
    made = latest(found)
    return made is not None and (now or datetime.now(UTC)) - made < timedelta(days=FRESH_DAYS)


def _problem(conn: sqlite3.Connection) -> str:
    """What SQLite's quick check finds wrong with a database, or "" if it's whole."""
    try:
        said = conn.execute("PRAGMA quick_check").fetchone()[0]
    except sqlite3.DatabaseError as err:
        return str(err)
    return "" if said == "ok" else str(said)


def _clear_unfinished(folder: Path) -> None:
    cutoff = datetime.now().timestamp() - PARTIAL_HOURS * 3600
    for path in folder.glob("*.db.partial"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            pass  # Gone already, or in use: the next copy tries again.


def _refuse_example(found: Workspace, doing: str) -> None:
    if found.is_example:
        raise ValueError(f"This is the example, so there's nothing of yours to {doing}.")


def make(found: Workspace, kind: str = "", spare: str = "") -> dict[str, Any]:
    """Copy the database into data/backups, and delete the copies of the same kind beyond the newest KEEP[kind].
    `spare` names a copy that's never deleted, such as the one being put back. Returns the new copy."""
    _refuse_example(found, "back up")
    if kind not in KEEP:
        raise ValueError(f"A copy is one of these kinds: {', '.join(repr(k) for k in KEEP)}.")
    database = found.database_path
    if not database.is_file():
        raise ValueError(f"There's no data/{identity.DATABASE} yet, so there's nothing to back up.")
    folder = _folder(found)
    folder.mkdir(parents=True, exist_ok=True)
    _clear_unfinished(folder)
    now = datetime.now()
    suffix = f"-{kind}" if kind else ""
    while (target := folder / f"{Path(identity.DATABASE).stem}-{now.strftime(STAMP)}{suffix}.db").exists():
        now += timedelta(microseconds=1)
    partial = target.with_name(target.name + ".partial")
    try:
        with closing(sqlite3.connect(database, timeout=WAIT)) as source, closing(sqlite3.connect(partial)) as copy:
            source.backup(copy)
            # Its own journal mode, so reading the copy later leaves no -wal or -shm file beside it.
            copy.execute("PRAGMA journal_mode=DELETE")
            problem = _problem(copy)
        if problem:
            raise ValueError(f"data/{identity.DATABASE} is damaged, so no copy was made and none were deleted. SQLite's "
                             f"check says: {problem}. Put back a copy from before it was damaged.")
        os.replace(partial, target)
    except sqlite3.Error as err:
        raise ValueError(f"data/{identity.DATABASE} couldn't be copied: {err}. Nothing was changed.") from err
    finally:
        partial.unlink(missing_ok=True)
    made = copies(found)
    alike = [copy for copy in made if copy["kind"] == kind and copy["name"] != spare]
    for old in alike[KEEP[kind]:]:
        (folder / old["name"]).unlink(missing_ok=True)
    return next(copy for copy in made if copy["name"] == target.name)


def daily(found: Workspace, now: datetime | None = None) -> bool:
    """Make the daily copy if the newest copy of any kind is DAILY_HOURS old, so one exists even if nobody clicks.
    Whether it made one."""
    if found.is_example or not found.database_path.is_file():
        return False
    made = latest(found)
    if made is not None and (now or datetime.now(UTC)) - made < timedelta(hours=DAILY_HOURS):
        return False
    make(found, "daily")
    return True


def _whole(path: Path) -> bool:
    """Whether a file opens as SQLite and passes its quick check. A busy one raises instead, since being in use says
    nothing about whether it's whole."""
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=WAIT)) as conn:
            return _problem(conn) == ""
    except sqlite3.OperationalError as err:
        if "locked" in str(err) or "busy" in str(err):
            raise
        return False
    except sqlite3.Error:
        return False


def restore(found: Workspace, name: str, busy: Callable[[], str | None] = lambda: None) -> dict[str, Any]:
    """Put a copy from data/backups back as the database: {"restored": name, "saved_first": the copy made first, or
    None, "set_aside": where a database that wouldn't open went, or ""}.

    Only a copy in data/backups, by its own name. `busy` says what's running that would write over it, such as a
    background task (tasks.going), and refuses the put-back while it does. The database as it stands is copied first, so
    putting one back can itself be undone. SQLite's backup writes the copy into the database under its lock, so anything
    with it open sees it at once. A database that isn't whole is what a backup is for, so it's moved aside instead."""
    _refuse_example(found, "put back")
    if not NAME.fullmatch(name or ""):
        raise ValueError(f"Name one of the copies in {FOLDER.as_posix()}.")
    copy = _folder(found) / name
    if not copy.is_file():
        raise ValueError(f"There's no {name} in {FOLDER.as_posix()}.")
    running = busy()
    if running:
        raise ValueError(f"{running} is going, so nothing was put back. Try again once it has finished.")
    database = found.database_path
    try:
        if not _whole(copy):
            raise ValueError(f"{name} can't be put back: it isn't a whole database. Nothing was changed.")
        aside = ""
        saved: dict[str, Any] | None = None
        if database.is_file() and not _whole(database):
            moved = database.with_name(f"{Path(identity.DATABASE).stem}-broken-{datetime.now().strftime(STAMP)}.db")
            for extra in ("", "-wal", "-shm"):
                here = database.with_name(database.name + extra)
                if here.exists():
                    os.replace(here, moved.with_name(moved.name + extra))
            aside = moved.name
        elif database.is_file():
            saved = make(found, "auto", spare=name)
        with closing(sqlite3.connect(f"{copy.resolve().as_uri()}?mode=ro", uri=True)) as source, \
                closing(sqlite3.connect(database, timeout=WAIT)) as target:
            source.backup(target)
        return {"restored": name, "saved_first": saved, "set_aside": aside}
    except sqlite3.Error as err:
        if "locked" in str(err) or "busy" in str(err):
            raise ValueError(f"data/{identity.DATABASE} is busy with a write, so nothing was put back. Try again in a "
                             "minute.") from err
        raise ValueError(f"{name} couldn't be put back: {err}. Nothing was changed.") from err


def about(found: Workspace) -> dict[str, Any]:
    """What the backup section of a page shows: where the workspace is, its copies, and whether one is recent."""
    return {"workspace": str(found.root), "example": found.is_example, "database": found.database_path.is_file(),
            "copies": copies(found), "fresh": is_fresh(found), "fresh_days": FRESH_DAYS}
