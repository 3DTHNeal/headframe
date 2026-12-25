"""Changing files in the workspace from the dashboard, with each earlier text kept so it can be put back.

Only the files in FILES can be written, by their path in the workspace. A save names the version of each file it was
based on, a digest of the text the form was read from, and is refused if any has changed since, so a save never undoes
an edit made in another window or by hand. Before a file is written, its text as it stands is kept in data/history,
with why it changed in log.jsonl, and the newest HISTORY_KEEP saves are kept. If one file of a save fails to write, the
ones already written are put back, so a save never leaves half its files changed.
"""
import hashlib
import json
import os
import re
import secrets
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import identity
from .workspace import Workspace

# The files the dashboard may change, by their path in the workspace. A project adds its own.
FILES: set[str] = {identity.CONFIG}
FOLDER = Path("data") / "history"
HISTORY_KEEP = 50
STAMP = re.compile(r"\d{8}T\d{6}\d{6}Z")
_lock = threading.Lock()  # One save at a time, so two can't each pass the version check and then both write.


def _path(found: Workspace, rel: str) -> Path:
    if rel not in FILES:
        raise ValueError(f"{rel} isn't a file the dashboard changes.")
    return found.root / rel


def read(found: Workspace, rel: str) -> str:
    """A file's text, or "" when it doesn't exist yet."""
    try:
        return _path(found, rel).read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def version(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _write_text(path: Path, text: str) -> None:
    """Write a file whole or not at all: to a temporary name beside it, then over it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        with open(temporary, "w", encoding="utf-8", newline="") as file:
            file.write(text)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _log(found: Workspace) -> Path:
    return found.root / FOLDER / "log.jsonl"


def write(found: Workspace, changes: dict[str, str], based_on: dict[str, str], reason: str) -> list[str]:
    """Write each file in `changes`, each only if its version is still the one in `based_on`. Returns the files that
    changed; one whose new text is its old one isn't written or kept."""
    if found.is_example:
        raise ValueError(f"This is the example that ships with {identity.NAME}, so it isn't changed from here. Make a "
                         "workspace of your own on the Workspace tab.")
    if not changes:
        raise ValueError("Nothing to save.")
    reason = str(reason or "").strip()[:200] or "Changed on the dashboard"
    with _lock:
        current = {rel: read(found, rel) for rel in changes}
        stale = [rel for rel in changes if based_on.get(rel) != version(current[rel])]
        if stale:
            raise ValueError(f"{', '.join(stale)} changed since this page read it, so nothing was saved. Reload to see it "
                             "as it is now.")
        changed = [rel for rel, text in changes.items() if text != current[rel]]
        if not changed:
            return []
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        kept = found.root / FOLDER / stamp
        for rel in changed:
            if _path(found, rel).exists():
                _write_text(kept / rel, current[rel])
        done: list[str] = []
        try:
            for rel in changed:
                _write_text(_path(found, rel), changes[rel])
                done.append(rel)
        except Exception:
            for rel in done:
                _write_text(_path(found, rel), current[rel])
            raise
        with open(_log(found), "a", encoding="utf-8", newline="\n") as log:
            for rel in changed:
                log.write(json.dumps({"stamp": stamp, "file": rel, "reason": reason, "existed": (kept / rel).is_file()}) + "\n")
        _prune(found)
    return changed


def _prune(found: Workspace) -> None:
    folders = sorted(path for path in (found.root / FOLDER).iterdir() if path.is_dir() and STAMP.fullmatch(path.name))
    for old in folders[:-HISTORY_KEEP]:
        for path in sorted(old.rglob("*"), reverse=True):
            path.rmdir() if path.is_dir() else path.unlink()
        old.rmdir()


def history(found: Workspace, limit: int = 100) -> list[dict[str, Any]]:
    """Earlier copies, newest first: when, which file, why it changed, and whether the copy is still kept."""
    try:
        lines = _log(found).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []
    entries = []
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and STAMP.fullmatch(str(entry.get("stamp"))) and entry.get("file") in FILES:
            entry["kept"] = (found.root / FOLDER / entry["stamp"] / entry["file"]).is_file()
            entry["at"] = datetime.strptime(entry["stamp"], "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC).isoformat()
            entries.append(entry)
    return entries[::-1][:limit]


def kept(found: Workspace, rel: str, stamp: str) -> str:
    """A file's text as it was before the save at `stamp`."""
    _path(found, rel)
    if not STAMP.fullmatch(stamp or ""):
        raise ValueError("Name a save from the history.")
    try:
        return (found.root / FOLDER / stamp / rel).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ValueError(f"No copy of {rel} from before that save is kept.") from None
