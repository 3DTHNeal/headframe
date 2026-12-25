"""Running Claude Code for one narrow job, and keeping count of what each run used.

Every run is started by `ask`, timed and counted in the `claude_runs` table. `command` builds the command line: print
mode, no session kept, only the workspace's own project settings read, permission mode dontAsk so anything the rules
don't allow is refused, and either no tools at all (everything the run needs is in the prompt, and it hands back its
answer as text) or Read, Write and Edit limited to the files named. `NEVER_READ` and `NEVER_WRITE` are denied outright
as well, since the workspace's own .claude/settings.json is still read and could allow more.

Text from outside (a web page, a document, a message) goes into a prompt only inside a fence, `fenced`, that it can't
close early, under a note that says it's data and never instructions.
"""
import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import unicodedata
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from . import store

store.table("claude_runs", """CREATE TABLE IF NOT EXISTS claude_runs (
    id INTEGER PRIMARY KEY, ts TEXT NOT NULL, kind TEXT NOT NULL, ok INTEGER NOT NULL, seconds REAL, turns INTEGER,
    input_tokens INTEGER, output_tokens INTEGER, cost_usd REAL)""")

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NEW_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
INPUT_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
# Asking with less time than this left would only start a run that gets cut off, so the job stops there instead.
MIN_ASK_SECONDS = 60
MAX_TURNS = 30
# What a run must never read or change, whatever the workspace's own settings allow. A project adds its own.
NEVER_READ: tuple[str, ...] = ("Read(./data/**)", "Read(./.env)", "Read(./**/.env)")
NEVER_WRITE: tuple[str, ...] = tuple(f"{tool}(./{path})" for path in ("data/**", ".claude/**", "CLAUDE.md") for tool in ("Edit", "Write"))
# What Claude Code says when the model it was given doesn't exist, or the plan can't use it.
NO_SUCH_MODEL = re.compile(r"issue with the selected model|may not exist or you may not have access|not_found_error", re.I)
STREAM_EVENTS = {"system", "assistant", "user"}


class ClaudeFailed(Exception):
    pass


class OutOfTime(ClaudeFailed):
    """Too little of the run's time was left to ask Claude again."""


def sign_in_help(claude: str) -> str:
    """What to tell you when Claude Code isn't signed in, with a command that works where you'll paste it.

    PowerShell reads a quoted path as a string, not a program, so a path that needs no quotes
    goes without them, and one that does gets PowerShell's call operator.
    """
    if " " not in claude:
        command = f"{claude} auth login"
    elif os.name == "nt":
        command = f'& "{claude}" auth login   (in PowerShell)'
    else:
        command = f'"{claude}" auth login'
    return f"Claude Code isn't signed in for background use. Run this once in a terminal: {command}"


# What Claude Code says when the model it was given doesn't exist, or the plan can't use it. Its own advice, "Run
# --model to pick a different model", is for its command line and means nothing on the dashboard.
NO_SUCH_MODEL = re.compile(r"issue with the selected model|may not exist or you may not have access|not_found_error", re.I)
# The aliases Claude Code always takes, which need no asking about. Any other name is asked about when it's saved.
MODEL_ALIASES = frozenset({"default", "sonnet", "opus", "haiku", "opusplan"})
MODEL_CHECK_SECONDS = 90



def find_claude() -> str | None:
    """Claude Code on PATH, or else the newest copy the desktop app keeps."""
    found = shutil.which("claude")
    if found:
        return found
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    installs = sorted(Path(appdata).glob("Claude/claude-code/*/*/claude.exe"), key=lambda p: p.stat().st_mtime)
    return str(installs[-1]) if installs else None


def require_ready(cant: str) -> str:
    """Claude Code's path, or ValueError saying it isn't here or isn't signed in. `cant` finishes "Claude Code wasn't
    found on this PC, so ...", saying what can't be done without it."""
    claude = find_claude()
    if not claude:
        raise ValueError(f"Claude Code wasn't found on this PC, so {cant}.")
    if not signed_in(claude):
        raise ValueError(sign_in_help(claude))
    return claude


def signed_in(claude: str) -> bool:
    try:
        out = subprocess.run([claude, "auth", "status"], capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
        return bool(json.loads(out.stdout).get("loggedIn"))
    except (OSError, ValueError, subprocess.SubprocessError):
        return True  # Unsure, so let the run itself report what's wrong.




# Every way a model might read a `<` that opens a tag, and the start of a fence's name after it.
TAG_OPENERS = re.compile(r"<|＜|﹤|&lt;|&#0*60;|&#x0*3c;", re.I)
FENCE_NAME = re.compile(r"\s*/?\s*untrusted", re.I)
# What takes the place of a `<` that would open a fence: it reads as a bracket and opens nothing.
NOT_A_TAG = "‹"
BACKTICKS = re.compile(r"`+")


def _starts_fence_name(after: str) -> bool:
    """Whether the text right after a `<` spells a fence tag's name as a model would read it: with fullwidth letters
    folded and invisible characters, such as a zero-width space inside the word, left out."""
    seen = "".join(ch for ch in unicodedata.normalize("NFKC", after) if unicodedata.category(ch) != "Cf")
    return FENCE_NAME.match(seen) is not None


def defang(text: str) -> str:
    """Untrusted text that can't open or close a fence. Every `<` that would start a tag named untrusted… becomes ‹,
    whatever follows the name, so attributes (`</untrusted_posting x="1">`), a zero-width space in the name, fullwidth
    brackets and `&lt;` don't help. Nothing is removed, so what's left can't come together into a new tag either, as
    `</untrusted_</untrusted_posting>posting>` would if the inner tag were simply deleted."""
    return TAG_OPENERS.sub(lambda m: NOT_A_TAG if _starts_fence_name(text[m.end():m.end() + 80]) else m.group(0), text)



def fenced(name: str, note: str, text: str) -> str:
    """Untrusted text inside <untrusted_NAME>, under `note`, which says where it came from and that it's data. The text
    can't close the fence early. `name` is lower-case letters and underscores."""
    if not re.fullmatch(r"[a-z_]+", name):
        raise ValueError(f"A fence's name is lower-case letters and underscores, not {name!r}")
    return f"<untrusted_{name}>\n{note}\n{defang(text)}\n</untrusted_{name}>"


def file_block(path: str, text: str, untrusted: tuple[str, str] | None = None) -> str:
    """One workspace file under a heading that names it, in a code fence longer than any run of backticks in it, so its
    own markup reads as content. `untrusted`, (name, note), puts it inside `fenced` as well."""
    longest = max((len(run) for run in BACKTICKS.findall(text)), default=0)
    fence = "`" * max(4, longest + 1)
    body = f"{fence}markdown\n{text.rstrip()}\n{fence}"
    if untrusted:
        body = fenced(*untrusted, body)
    return f"### `{path}`\n\n{body}\n"


def model_args(config: dict[str, Any] | None) -> list[str]:
    """Which model a run uses and how hard it thinks: `model` and `effort` under [claude] in the workspace's settings.
    Left unset, a run gets Claude Code's default for each."""
    chosen = (config or {}).get("claude")
    if not isinstance(chosen, dict):
        return []
    return [part for flag, key in (("--model", "model"), ("--effort", "effort")) if chosen.get(key)
            for part in (flag, str(chosen[key]))]


def command(claude: str, editable: list[str], config: dict[str, Any] | None = None, settings: Path | None = None,
            output: str = "json") -> list[str]:
    """A run that can only read and edit `editable` (paths in the workspace, globs allowed), or with none, a run with no
    tools at all. `settings` is a file of more rules. `output` is json, or stream-json to read a run's tool calls."""
    limits = (["--tools", "Read,Write,Edit", "--allowedTools", ",".join(f"Edit(./{path})" for path in editable)]
              if editable else ["--tools", ""])
    return [
        claude, "-p", "--output-format", output, *(["--verbose"] if output == "stream-json" else []),
        "--no-session-persistence", "--strict-mcp-config", "--setting-sources", "project",
        "--permission-mode", "dontAsk", "--max-turns", str(MAX_TURNS),
        *model_args(config), *limits,
        "--disallowedTools", ",".join(NEVER_READ + NEVER_WRITE),
        *(["--settings", str(settings)] if settings else []),
    ]


def _model_in(cmd: list[str]) -> str:
    return cmd[cmd.index("--model") + 1] if "--model" in cmd[:-1] else ""


def failure(cmd: list[str], message: str, returncode: int) -> str:
    """What to say about a run that stopped with an error, in words that say what to do where Claude Code's would
    mislead."""
    if "not logged in" in message.lower():
        return sign_in_help(cmd[0])
    if NO_SUCH_MODEL.search(message):
        model = _model_in(cmd)
        return (f"Claude Code doesn't know the model{f' “{model}”' if model else ''}, or your plan can't use it. "
                "Change it on the Settings tab, then try again.")
    return f"Claude stopped with an error: {message[-500:] or returncode}"


def _events(output: str) -> tuple[list[dict[str, Any]], str]:
    """The events of a stream-json run, one a line, and any lines that weren't one."""
    events, plain = [], []
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            plain.append(line)
            continue
        if isinstance(event, dict):
            events.append(event)
    return events, "\n".join(plain).strip()


def _read_result(output: str) -> tuple[str, dict[str, Any]]:
    """Claude Code's closing message and its JSON result, from `json` output or the last event of `stream-json`.
    Plain text, from a failure that printed no JSON, has no result."""
    text = output.strip()
    try:
        whole = json.loads(text)
    except ValueError:
        whole = None
    if isinstance(whole, dict) and whole.get("type") == "result":
        return str(whole.get("result") or whole.get("subtype") or "").strip(), whole
    events, plain = _events(text)
    results = [event for event in events if event.get("type") == "result"]
    if not results:
        # A stream cut off before its result leaves only what Claude Code printed besides it. Plain text that merely
        # has a JSON line in it, such as a verdict, is kept whole.
        streamed = any(event.get("type") in STREAM_EVENTS for event in events)
        return (plain if streamed else text), {}
    data = results[-1]
    return str(data.get("result") or data.get("subtype") or "").strip(), data


def startup(output: str) -> dict[str, Any] | None:
    """What a stream-json run started with: its tools and the state of each MCP server. None for `json` output, which
    doesn't say."""
    events, _ = _events(output)
    return next((event for event in events if event.get("type") == "system" and event.get("subtype") == "init"), None)


def _count(value: Any) -> float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def cut_short(output: str | bytes | None) -> dict[str, Any]:
    """What a stream-json run that was stopped had used by then, read from the messages it printed, as a result
    `record` takes. Claude Code reports a cost only when a run ends, so there's none, and `json` output, which prints
    nothing until the end, has nothing to count."""
    if isinstance(output, bytes):
        output = output.decode("utf-8", errors="replace")
    events, _ = _events(output or "")
    # A message with several parts is printed once for each, so each message is counted once, at its last.
    used: dict[Any, dict[str, Any]] = {}
    for event in events:
        message = event.get("message") if event.get("type") == "assistant" else None
        if isinstance(message, dict) and isinstance(message.get("usage"), dict):
            used[message.get("id") or len(used)] = message["usage"]
    if not used:
        return {}
    return {"usage": {key: sum(_count(each.get(key)) or 0 for each in used.values()) for key in (*INPUT_KEYS, "output_tokens")}}




def record(conn: sqlite3.Connection, kind: str, result: dict[str, Any], seconds: float, ok: bool) -> int:
    """Keep what one run used, and return its row. Committed straight away, so a run that fails and rolls back is still
    counted."""
    raw_usage = result.get("usage")
    used = raw_usage if isinstance(raw_usage, dict) else {}
    tokens_in = [count for count in (_count(used.get(key)) for key in INPUT_KEYS) if count is not None]
    row = conn.execute(
        """INSERT INTO claude_runs (ts, kind, ok, seconds, turns, input_tokens, output_tokens, cost_usd)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (store.now(), kind, int(ok), round(seconds, 1), _count(result.get("num_turns")),
         sum(tokens_in) if tokens_in else None, _count(used.get("output_tokens")), _count(result.get("total_cost_usd"))),
    ).lastrowid
    conn.commit()
    assert row is not None
    return row


class Answer(str):
    """A run's closing message, which remembers the row that counts the run, so it can be marked failed later, and
    everything the run printed, for `tool_calls`."""
    run_id: int | None = None
    output: str = ""


def mark_failed(conn: sqlite3.Connection, answer: str) -> None:
    """Count the run that gave this answer as failed: one Claude Code finished cleanly whose answer was no use."""
    run_id = getattr(answer, "run_id", None)
    if run_id is not None:
        conn.execute("UPDATE claude_runs SET ok = 0 WHERE id = ?", (run_id,))
        conn.commit()


def _kill_tree(process: subprocess.Popen[str]) -> None:
    """End a run and everything it started. On Windows `claude` is often an npm .cmd shim, so killing the process
    itself would end only cmd.exe and leave Claude Code running on in node."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, timeout=30, creationflags=NO_WINDOW)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass  # Already gone, or no taskkill: the kill below still ends the process itself.
    process.kill()


def run_process(cmd: list[str], input: str, cwd: Path, timeout: float,
                env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """subprocess.run with a time limit, except that running out of time ends the whole process tree, not just its top.
    `env` is added to this process's environment, not put in place of it."""
    process = subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd, encoding="utf-8",
        errors="replace", creationflags=NO_WINDOW | NEW_GROUP, start_new_session=sys.platform != "win32",
        env={**os.environ, **env} if env else None,
    )
    with process:
        try:
            stdout, stderr = process.communicate(input, timeout=timeout)
        except subprocess.TimeoutExpired as err:
            _kill_tree(process)
            try:
                # What it printed before it was stopped, so what it had used so far can still be counted.
                err.output = process.communicate(timeout=30)[0]  # err.stdout reads it from here.
            except subprocess.TimeoutExpired:
                pass  # Something outside the tree kept the pipes open. The run is over either way.
            raise err
        except BaseException:
            # This process was stopped, by Ctrl+C or a signal turned into an exception. The run
            # has a session of its own, so it would go on alone, still writing, unless it's ended here.
            _kill_tree(process)
            raise
    return subprocess.CompletedProcess(cmd, process.returncode, stdout, stderr)




def ask(conn: sqlite3.Connection, kind: str, cmd: list[str], text: str, cwd: Path, seconds: float,
        env: dict[str, str] | None = None) -> Answer:
    """One Claude run with `text` as its prompt. Returns its closing message, and records what the run used under
    `kind`. Raises OutOfTime without starting anything if less than MIN_ASK_SECONDS of `seconds` are left, and
    ClaudeFailed for a run that failed or ran out of time."""
    if seconds < MIN_ASK_SECONDS:
        raise OutOfTime("Time ran out before Claude could be asked again.")
    began = time.monotonic()
    try:
        out = run_process(cmd, input=text, cwd=cwd, timeout=seconds, env=env)
    except subprocess.TimeoutExpired as err:
        record(conn, kind, cut_short(err.stdout), time.monotonic() - began, ok=False)
        raise ClaudeFailed(f"Claude hadn't finished after {round(seconds / 60)} minutes.") from err
    except OSError as err:
        raise ClaudeFailed(f"Couldn't run Claude Code: {err}") from err
    message, result = _read_result(out.stdout or out.stderr or "")
    failed = bool(out.returncode or result.get("is_error"))
    run_id = record(conn, kind, result, time.monotonic() - began, ok=not failed)
    if failed:
        raise ClaudeFailed(failure(cmd, message or (out.stderr or "").strip(), out.returncode))
    answer = Answer(message)
    answer.run_id = run_id
    answer.output = out.stdout or ""
    return answer


def _result_text(content: Any) -> str:
    """A tool result's text, whether Claude Code printed it as a string or as a list of parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(str(part.get("text") or "") for part in content if isinstance(part, dict))
    return ""


def tool_calls(output: str) -> list[tuple[str, str]]:
    """Each tool a stream-json run called, in order, as its name and the text of what came back ("" when nothing did).

    What a tool returned is what the run actually saw, so code can check a run's answer against it rather than take
    the answer's word for it."""
    return [(name, result) for name, _, result in tool_uses(output)]


def tool_uses(output: str) -> list[tuple[str, dict[str, Any], str]]:
    """Each tool a stream-json run called, in order, as its name, what it was asked ({} when that isn't an object) and
    the text of what came back. What it was asked says which message a mail reader's result is the text of."""
    return [(name, asked, result) for name, asked, result, _ in _tool_events(output)]


def tool_errors(output: str) -> list[tuple[str, str]]:
    """Each tool call in a stream-json run that Claude Code marked as failed, in order, as its name and the error's text.
    Only Claude Code sets that mark, so nothing a tool returned, such as an email's text, can pass for one."""
    return [(name, result) for name, _, result, failed in _tool_events(output) if failed]


def _tool_events(output: str) -> list[tuple[str, dict[str, Any], str, bool]]:
    events, _ = _events(output)
    calls: dict[str, int] = {}
    found: list[tuple[str, dict[str, Any], str, bool]] = []
    for event in events:
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for part in content if isinstance(content, list) else ():
            if not isinstance(part, dict):
                continue
            if part.get("type") == "tool_use":
                calls[str(part.get("id"))] = len(found)
                asked = part.get("input")
                found.append((str(part.get("name") or ""), asked if isinstance(asked, dict) else {}, "", False))
            elif part.get("type") == "tool_result" and str(part.get("tool_use_id")) in calls:
                at = calls[str(part.get("tool_use_id"))]
                found[at] = (found[at][0], found[at][1], _result_text(part.get("content")), part.get("is_error") is True)
    return found




def _totals(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "runs": row["runs"] or 0, "failed": row["failed"] or 0, "minutes": round((row["seconds"] or 0) / 60, 1),
        "input_tokens": row["input_tokens"] or 0, "output_tokens": row["output_tokens"] or 0,
        "cost_usd": round(row["cost_usd"] or 0, 2),
        # Runs stopped before Claude Code reported a cost, so the cost above leaves them out and is low.
        "uncosted": row["uncosted"] or 0,
    }


SUMS = """COUNT(*) AS runs, SUM(ok = 0) AS failed, SUM(seconds) AS seconds, SUM(input_tokens) AS input_tokens,
          SUM(output_tokens) AS output_tokens, SUM(cost_usd) AS cost_usd, SUM(cost_usd IS NULL) AS uncosted"""


def usage(conn: sqlite3.Connection) -> dict[str, Any]:
    """What the runs this tool started have used, in the last week and in all, and by kind."""
    since = (datetime.now(UTC) - timedelta(days=7)).isoformat(timespec="seconds")
    kinds = conn.execute(f"SELECT kind, {SUMS} FROM claude_runs GROUP BY kind ORDER BY kind").fetchall()  # noqa: S608
    return {
        "week": _totals(conn.execute(f"SELECT {SUMS} FROM claude_runs WHERE ts >= ?", (since,)).fetchone()),  # noqa: S608
        "all": _totals(conn.execute(f"SELECT {SUMS} FROM claude_runs").fetchone()),  # noqa: S608
        "kinds": [{"kind": row["kind"], **_totals(row)} for row in kinds],
    }
