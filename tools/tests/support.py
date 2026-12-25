"""What every test module shares: a throwaway copy of the example workspace, and a check that nothing is left open.

Import this before anything from headframe. It points HEADFRAME_HOME at the copy, so no test can read or change
anyone's real workspace, whatever this machine normally uses.
"""
import atexit
import contextlib
import faulthandler
import gc
import io
import os
import shutil
import sys
import tempfile
import unittest
import warnings
from pathlib import Path

# A file, socket or database left open fails the run. Python reports one only as a warning, often from the garbage
# collector after the test that leaked it has passed, so they're gathered here and judged once every test has run.
_leaks: list[str] = []
_show_warning = warnings.showwarning


def _note_leak(message, category, filename, lineno, file=None, line=None):
    if issubclass(category, ResourceWarning):
        _leaks.append(str(message))
    _show_warning(message, category, filename, lineno, file, line)


def _fail_on_leaks():
    # A database connection sits in a reference cycle, so it's reported only when the collector runs. By now the test
    # runner has put back Python's default filters, which hide ResourceWarning, so they're turned on again for this.
    with warnings.catch_warnings():
        warnings.simplefilter("always", ResourceWarning)
        gc.collect()
    if _leaks:
        sys.stdout.flush()
        print(f"\nFAILED: resources left open: {len(_leaks)}. The warnings above say which; "
              "run with -X tracemalloc=20 to see where each was opened.", file=sys.stderr, flush=True)
        os._exit(1)


warnings.showwarning = _note_leak
atexit.register(_fail_on_leaks)  # Registered before the workspace's cleanup below, so it runs after it.

# A test that waits forever for a thread, a server or a worker would otherwise run until CI cancels the whole job, with
# nothing in the log to say where. So each test gets a time limit, far over what any test takes and far under the job's
# 20 minutes. Past it, faulthandler prints "Timeout" and every thread's stack, the hung test's frame among them, and ends
# the run as failed. It's re-armed as each test starts and ends, so a class's setUpClass or tearDownClass is held to it
# too. Its watchdog is a thread of faulthandler's own, so it fires even while every Python thread is stuck.
# HEADFRAME_TEST_LIMIT sets the seconds, and 0 turns it off, as for a session paused in a debugger.
TEST_LIMIT_SECONDS = float(os.environ.get("HEADFRAME_TEST_LIMIT") or 300)


def _arm_watchdog() -> None:
    if TEST_LIMIT_SECONDS > 0:
        faulthandler.dump_traceback_later(TEST_LIMIT_SECONDS, exit=True)  # Calling it again replaces the last one.


_run_test = unittest.TestCase.run


def _run_with_limit(self, result=None):
    _arm_watchdog()
    try:
        return _run_test(self, result)
    finally:
        _arm_watchdog()


# Every test module imports this, but under its own name when run alone, so it's guarded against wrapping twice.
if not getattr(unittest.TestCase.run, "time_limited", False):
    _run_with_limit.time_limited = True  # type: ignore[attr-defined]
    unittest.TestCase.run = _run_with_limit  # type: ignore[method-assign]
    atexit.register(faulthandler.cancel_dump_traceback_later)

CODE_ROOT = Path(__file__).resolve().parents[2]
_workspace = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
atexit.register(_workspace.cleanup)
# Resolved, as Headframe spells a workspace: a temporary folder can be reached through a link (macOS) or a short name
# (RUNNER~1, on Windows), and a test that compares paths would tell the two spellings apart.
WORKSPACE = Path(_workspace.name).resolve() / "workspace"
shutil.copytree(CODE_ROOT / "example", WORKSPACE, ignore=shutil.ignore_patterns("data"))
os.environ["HEADFRAME_HOME"] = str(WORKSPACE)  # Before anything loads: no test may find a real workspace.

sys.path.insert(0, str(CODE_ROOT / "tools"))

from headframe import cli, dashkey  # noqa: E402

# The dashboard's key lives in the user's config folder, so the tests keep one of their own.
dashkey.PATH = Path(_workspace.name) / "dashboard-key"


def run_cli(*argv: str) -> tuple[str, str, int]:
    """Run a command in this process, and return what it printed, what it said on stderr, and its exit status."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = cli.main(list(argv))
        except SystemExit as stop:
            code = stop.code if isinstance(stop.code, int) else (0 if stop.code is None else 1)
    return out.getvalue(), err.getvalue(), code
