"""`doctor`: whether this computer and workspace are ready, each check with what to do when one isn't.

A check is a function that returns a Finding, added with @check. A project adds its own beside these by importing this
module and decorating, so the command line, the dashboard and any scheduled run all list the same checks.
"""
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any

from . import backup, claude_code, identity, settings, update, workspace

OK, WARN, BAD = "ok", "warn", "bad"


@dataclass(frozen=True)
class Finding:
    id: str
    label: str
    state: str  # OK, WARN or BAD
    detail: str
    fix: str = ""

    def as_data(self) -> dict[str, Any]:
        return asdict(self)


Check = Callable[[], Finding]
CHECKS: list[Check] = []


def check(found: Check) -> Check:
    """Add a check to every doctor run."""
    CHECKS.append(found)
    return found


@check
def git() -> Finding:
    if not shutil.which("git"):
        return Finding("git", "git", WARN, "git isn't installed.", "Install it from git-scm.com, so updates can be checked.")
    cant = update.why_cant()
    if cant:
        return Finding("git", "Updates", WARN, "This copy can't update itself.", cant)
    return Finding("git", "Updates", OK, "This copy is a git clone, so it can check for and take updates.")


@check
def where() -> Finding:
    try:
        found = workspace.find()
    except workspace.WorkspaceError as err:
        return Finding("workspace", "Workspace", BAD, "The workspace named can't be used.", str(err))
    if found.is_example:
        return Finding("workspace", "Workspace", WARN, f"The example is in use: {found.root}",
                       f"Make your own with `{identity.SLUG} init <folder> --use`.")
    return Finding("workspace", "Workspace", OK, f"{found.root}, named by {found.origin}.")


@check
def copies() -> Finding:
    try:
        found = workspace.find()
    except workspace.WorkspaceError:
        return Finding("backup", "Backups", WARN, "No workspace, so no backups to check.")
    if found.is_example or not found.database_path.is_file():
        return Finding("backup", "Backups", OK, "There's no database of yours to back up yet.")
    if not backup.is_fresh(found):
        return Finding("backup", "Backups", WARN, f"No copy in the last {backup.FRESH_DAYS} days.",
                       f"Run `{identity.SLUG} backup`, or keep the dashboard running so it makes a daily one.")
    return Finding("backup", "Backups", OK, f"The newest copy is from {backup.latest(found)}.")


@check
def claude() -> Finding:
    found = claude_code.find_claude()
    if not found:
        return Finding("claude", "Claude Code", WARN, "Claude Code wasn't found.",
                       "Install it from claude.com/claude-code to run the tasks that have Claude write.")
    return Finding("claude", "Claude Code", OK, f"Found at {found}.")


@check
def config() -> Finding:
    try:
        found = workspace.find()
        warnings, errors = settings.review(found.config())
    except workspace.WorkspaceError:
        return Finding("settings", "Settings", WARN, "No workspace, so no settings to check.")
    except ValueError as err:  # tomllib's TOMLDecodeError
        return Finding("settings", "Settings", BAD, f"{identity.CONFIG} can't be read.", str(err))
    if errors:
        return Finding("settings", "Settings", BAD, errors[0], " ".join(errors[1:]))
    if warnings:
        return Finding("settings", "Settings", WARN, warnings[0], " ".join(warnings[1:]))
    return Finding("settings", "Settings", OK, f"Every key in {identity.CONFIG} is a setting of the right kind.")


def run() -> list[Finding]:
    """Every check's finding, in the order they were added. A check that raises is a finding of its own."""
    found = []
    for each in CHECKS:
        try:
            found.append(each())
        except Exception as err:  # A broken check mustn't hide the others.
            found.append(Finding(each.__name__, each.__name__, BAD, f"The check itself failed: {err}"))
    return found


def exit_code(found: list[Finding]) -> int:
    return 1 if any(each.state == BAD for each in found) else 0
