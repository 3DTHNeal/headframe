"""`open`: the dashboard in the browser, started if it's down and replaced if it has hung. `stop` ends it.

Anything can answer on a port, so only a page that's this tool's own counts as the dashboard, and only a process that's
this tool's own `serve` is ever stopped: closing any other program could lose someone's work. When an update or setup
restarts the dashboard, `restart` starts the new one in the background, and under systemd `replace` becomes it in the
same process, so the unit keeps it.
"""
import contextlib
import html
import os
import re
import signal
import subprocess
import sys
import time
import urllib.request
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

from . import dashkey, identity
from .workspace import CODE_ROOT

# The dashboard runs under pythonw on Windows, with no console of its own, so a console program it starts would open a
# window of its own unless told not to.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

DEFAULT_PORT = identity.PORT
TITLE = f"<title>{html.escape(identity.NAME)}</title>".encode()
# A first start may read a lot, so it gets a while.
WAIT_SECONDS = 30
STOP_SECONDS = 5
# A dashboard's command line: tools/<slug>.py serve, the installed command's serve, or python -m <slug> serve. Another
# program that happens to have the name in its path isn't one.
SERVE = re.compile(rf"(?:^|[\\/\s\"']){identity.SLUG}(?:\.py|\.exe)?[\"']?\s+serve\b|-m\s+{identity.SLUG}\s+serve\b", re.I)


def dashboard_port(cfg: dict[str, Any]) -> int:
    """The port under [dashboard] in the workspace's settings, so `serve`, `open` and `stop` agree on one."""
    dashboard = cfg.get("dashboard", {})
    port = dashboard.get("port", DEFAULT_PORT) if isinstance(dashboard, dict) else DEFAULT_PORT
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise SystemExit(f"port under [dashboard] in {identity.CONFIG} is {port!r}. Make it a whole number from 1 to 65535, "
                         f"or remove it to use {DEFAULT_PORT}.")
    return port


def url(port: int) -> str:
    return f"http://127.0.0.1:{port}/"


def answering(port: int, timeout: float = 3) -> bool:
    """Whether this tool's own page answers on the port. A proxy set for the web is never asked."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url(port), timeout=timeout) as resp:
            return TITLE in resp.read(65536)
    except (OSError, ValueError):
        return False


def _output(command: list[str]) -> str:
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW).stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def netstat_listener(text: str, port: int) -> int | None:
    """The process listening on the port, from Windows' `netstat -ano`. A listening socket is the one with no remote
    end. Its state is named in the system's language, so it isn't read."""
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 5 and parts[1] in (f"127.0.0.1:{port}", f"0.0.0.0:{port}") and parts[2] == "0.0.0.0:0" \
                and parts[4].isdigit():
            return int(parts[4])
    return None


def listener(port: int) -> int | None:
    """The process listening on the port on this machine, or None if there's none or it can't be told."""
    if sys.platform == "win32":
        return netstat_listener(_output(["netstat", "-ano", "-p", "TCP"]), port)
    found = re.match(r"\s*(\d+)", _output(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"]))
    found = found or re.search(r"pid=(\d+)", _output(["ss", "-ltnpH", f"sport = :{port}"]))
    return int(found[1]) if found else None


def command_line(pid: int) -> str:
    """How a process was started, or "" if that can't be read."""
    if sys.platform == "win32":
        return _output(["powershell", "-NoProfile", "-Command",
                        f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"]).strip()
    proc = Path(f"/proc/{int(pid)}/cmdline")
    try:
        return proc.read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
    except OSError:
        return _output(["ps", "-o", "command=", "-p", str(int(pid))]).strip()


def process_started(pid: int) -> str | None:
    """When the process with this id started, as text that reads the same each time and differs for a process that
    takes the id later. None when there's no such process, it has ended, or it can't be read, as one of another
    account's on Windows. Asks the system directly, with no program started, except on a Mac."""
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != 259:  # STILL_ACTIVE
                return None
            created, exited, kernel, user = (ctypes.c_ulonglong() for _ in range(4))
            if not kernel32.GetProcessTimes(handle, *(ctypes.byref(field) for field in (created, exited, kernel, user))):
                return None
            return str(created.value)
        finally:
            kernel32.CloseHandle(handle)
    if Path("/proc/self/stat").is_file():
        try:
            # After the name in brackets: the state, then 18 more, then the start in clock ticks since boot.
            fields = Path(f"/proc/{int(pid)}/stat").read_text().rsplit(")", 1)[1].split()
        except (OSError, IndexError):
            return None
        return None if fields[0] in ("Z", "X") else fields[19]  # Z: ended, waiting only to be reaped
    found = _output(["ps", "-o", "stat=", "-o", "lstart=", "-p", str(int(pid))]).split(None, 1)
    return found[1].strip() if len(found) == 2 and not found[0].startswith("Z") else None


def is_dashboard(pid: int) -> bool:
    return bool(SERVE.search(command_line(pid)))


def _stop(pid: int, port: int) -> None:
    try:
        # On Windows this ends the process outright.
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass
    deadline = time.monotonic() + STOP_SECONDS
    while listener(port) == pid and time.monotonic() < deadline:
        time.sleep(0.25)


def _serve_command(port: int, home: Path | None = None) -> tuple[list[str], dict[str, str]]:
    """The command line and environment of a new dashboard on this port, on `home` if that's a workspace just made."""
    args = [sys.executable, str(CODE_ROOT / "tools" / f"{identity.SLUG}.py"), "serve", "--port", str(port)]
    env = dict(os.environ)
    if home is not None:
        env[identity.HOME_VARIABLE] = str(home)
    return args, env


def start(port: int, home: Path | None = None) -> subprocess.Popen[bytes]:
    """Start `serve` in the background, with no window, so it keeps going after this ends. `home` is a workspace just
    made, which this process didn't start on."""
    args, env = _serve_command(port, home)
    null = subprocess.DEVNULL
    if sys.platform == "win32":
        # pythonw has no console of its own, and a detached process doesn't share this one, so closing it stops nothing.
        windowless = Path(args[0]).with_name("pythonw.exe")
        if windowless.exists():
            args[0] = str(windowless)
        return subprocess.Popen(args, stdin=null, stdout=null, stderr=null, cwd=CODE_ROOT, env=env,
                                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    return subprocess.Popen(args, stdin=null, stdout=null, stderr=null, cwd=CODE_ROOT, env=env, start_new_session=True)


def supervised() -> bool:
    """Whether systemd started this very process, as a dashboard unit does. systemd sets INVOCATION_ID for
    each unit it starts, and SYSTEMD_EXEC_PID to the process it started (since version 248), so a dashboard run by
    hand from a terminal that a unit started, as GNOME's is, doesn't count. Before 248, its parent is systemd itself.
    A dashboard a unit's script started, as a wrapper that doesn't exec it, counts too while its errors still go to that
    unit's journal: a separate dashboard would be ended with the unit once the script ends.
    Never on Windows, where a dashboard always starts a separate one."""
    if sys.platform == "win32" or not os.environ.get("INVOCATION_ID"):
        return False
    started = os.environ.get("SYSTEMD_EXEC_PID", "")
    if started.strip() == str(os.getpid()) or _logs_to_the_journal():
        return True
    if started:
        return False
    try:
        return Path(f"/proc/{os.getppid()}/comm").read_text(encoding="utf-8").strip() == "systemd"
    except OSError:
        return False


def _logs_to_the_journal() -> bool:
    """Whether this process's errors go to the journal stream systemd gave a unit, as JOURNAL_STREAM names it by device
    and inode. A terminal a unit started passes JOURNAL_STREAM on, but what's run in it writes to the terminal."""
    try:
        device, inode = (int(part) for part in os.environ.get("JOURNAL_STREAM", "").split(":"))
        found = os.fstat(2)
    except (ValueError, OSError):
        return False
    return (found.st_dev, found.st_ino) == (device, inode)


def replace(port: int, home: Path | None = None) -> NoReturn:
    """Become a new dashboard on this port, in this same process, so the systemd unit that started it still has it:
    `systemctl --user stop` stops it, and stopping the unit never leaves one running. A port still held makes
    the new one stop with an error, and the unit's Restart=on-failure starts it again."""
    args, env = _serve_command(port, home)
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, OSError, ValueError):
            stream.flush()
    os.chdir(CODE_ROOT)
    os.execve(sys.executable, args, env)  # noqa: S606  The same Python and arguments as start(), with no shell.


def restart(port: int, home: Path | None = None) -> bool:
    """Start a new dashboard on the port this one just let go of, on `home` if that's a workspace just made. Whether
    one answers in time.

    A port can stay taken for a moment after its server closes, and then the new one stops at once, so it's tried again."""
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        child = start(port, home)
        while child.poll() is None and time.monotonic() < deadline:
            if answering(port, timeout=2):
                return True
            time.sleep(0.5)
        time.sleep(1)
    return answering(port)


def open_dashboard(port: int, serve_here: Callable[[int], object], browse: Callable[[str], object] = webbrowser.open) -> None:
    """Open the dashboard on this port in the browser, starting it if nothing answers there. A dashboard that holds the
    port but has stopped answering is replaced. Any other program on the port is left alone. `serve_here` runs the
    dashboard in this window, to show why one started in the background stopped: the command line passes it, since the
    server is above this module."""
    address = url(port)
    answers, pid = answering(port), listener(port)
    # One that answers with the dashboard's title may still be another program, so only one known to be the dashboard is
    # given the key below. The system doesn't always say what holds a port, as with another account's program.
    known = pid is not None and is_dashboard(pid)
    if pid is not None and not known and not (answers and not command_line(pid)):
        raise SystemExit(f"Port {port} is in use by another program, so {identity.NAME} wasn't started and nothing was "
                         f"closed.\nClose that program, or give {identity.NAME} another port: set port under "
                         f"[dashboard] in {identity.CONFIG}.")
    if not answers:
        if pid is not None:
            print(f"The dashboard on port {port} stopped answering, so it's being replaced.", flush=True)
            _stop(pid, port)
        print(f"Starting the dashboard at {address}", flush=True)
        child = start(port)
        deadline = time.monotonic() + WAIT_SECONDS
        while not answering(port, timeout=2):
            if child.poll() is not None:
                # It stopped, so whatever it said went nowhere. Running it here shows it.
                print(f"{identity.NAME} didn't start. Running it here so you can see why:\n", flush=True)
                serve_here(port)
                return
            if time.monotonic() > deadline:
                raise SystemExit(f"The dashboard started but hasn't answered at {address} after {WAIT_SECONDS} seconds. "
                                 f"Try again in a minute, or run `{identity.SLUG} serve` to see what it says.")
            time.sleep(1)
        known = True  # The one just started holds the port, or it would have stopped.
    # The key goes to the browser once, and the page keeps it. It isn't printed: `key` shows it when it's wanted.
    browse(dashkey.link(address) if known else address)
    if not known:
        print(f"This computer won't say which program answers on port {port}, so it wasn't given the key. If the page asks for "
              f"one and you started this dashboard yourself, open the link `{identity.SLUG} key` prints.")
    print(f"{identity.NAME} is open at {address}. It keeps running after this window closes.")


def stop_dashboard(port: int) -> str:
    """Stop the dashboard on this port, and say what happened. Any other program on the port is left alone."""
    pid = listener(port)
    if pid is None:
        return f"The dashboard isn't running on port {port}, so there was nothing to stop."
    if not is_dashboard(pid):
        raise SystemExit(f"Port {port} is in use by another program, not {identity.NAME}'s dashboard, so nothing was stopped.")
    _stop(pid, port)
    if listener(port) == pid:
        raise SystemExit(f"The dashboard on port {port} didn't stop within {STOP_SECONDS} seconds. Try again, or restart "
                         "the computer.")
    return f"Stopped the dashboard on port {port}. Start it again with `{identity.SLUG} open`."
