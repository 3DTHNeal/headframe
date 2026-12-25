#!/usr/bin/env python3
"""Copy a folder here from one commit of another repository, and hold the copy to it.

A package kept upstream (the assay in Drillcore, Drillcore's own package, anything a project carries but doesn't own) is
changed there and nowhere else. Here this script is the only way the copy should change: it fetches the upstream's main
into a temporary folder, replaces the copy whole with the folder at the commit asked for, and writes `mirror.txt` beside
its files, naming the upstream, the folder in it, the commit, and a digest of every file. `tools/tests/test_mirrors.py`
recomputes each copy's digest, so an edit made here fails, and --check also holds a copy to the commit it names.

    python tools/mirror.py tools/assay --from https://github.com/owner/repo --path tools/assay
                                       mirror the latest commit of that repository's main
    python tools/mirror.py tools/assay --commit C
                                       mirror another commit, from the upstream mirror.txt already names
    python tools/mirror.py --check     write nothing: hold every copy to its digest, and to its commit upstream

No clone of the upstream is needed, and nothing uncommitted, unmerged or from another repository can come along. A copy
edited here isn't written over without --force. It copies only plain files, and refuses a folder with a link in it.
"""
import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
STAMP = "mirror.txt"
HEADER = """# {folder} is a mirror of {path} in {source}, at the commit below.
# Never edit it here: a test fails on any edit. Change it upstream, then copy it again with tools/mirror.py.
"""
# A stamp this script writes has these keys. A mirror.txt without them, such as design/specimen's, is another kind.
KEYS = ("source", "path", "commit", "sha256")


def digest(files: dict[str, bytes]) -> str:
    """One hash over every file's place and text, in order of place. Line endings are read as \\n, so a Windows
    checkout gives the digest a Linux one does."""
    whole = hashlib.sha256()
    for name in sorted(files):
        whole.update(name.encode() + b"\0" + files[name].replace(b"\r\n", b"\n") + b"\0")
    return whole.hexdigest()


def held(folder: Path) -> dict[str, bytes]:
    """Every file in a copy here, by its place in it, but for the stamp and caches."""
    found = {}
    for path in folder.rglob("*"):
        place = path.relative_to(folder)
        if path.is_file() and "__pycache__" not in place.parts and place.as_posix() != STAMP:
            found[place.as_posix()] = path.read_bytes()
    return found


def recorded(folder: Path) -> dict[str, str]:
    """What a copy's stamp says, by key, or {} when it has no stamp this script wrote."""
    try:
        lines = (folder / STAMP).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return {}
    pairs = dict(line.split(" ", 1) for line in lines if line and not line.startswith("#") and " " in line)
    return pairs if all(key in pairs for key in KEYS) else {}


def mirrors(root: Path = ROOT) -> list[Path]:
    """Every folder in the repository with a stamp this script wrote."""
    found = []
    for stamp in root.rglob(STAMP):
        place = stamp.relative_to(root).parts
        if not any(part.startswith(".") or part in ("node_modules", "out") for part in place[:-1]) and recorded(stamp.parent):
            found.append(stamp.parent)
    return sorted(found)


def problems(folder: Path, root: Path = ROOT) -> list[str]:
    """Why a copy isn't the one that was mirrored."""
    name = folder.relative_to(root).as_posix()
    stamp = recorded(folder)
    if not stamp:
        return [f"{name} has no {STAMP} that says what it was mirrored from"]
    if digest(held(folder)) != stamp["sha256"]:
        return [f"{name} was changed since it was mirrored from {stamp['source']}: change it there, then mirror it again"]
    return []


def _git(where: Path, *arguments: str) -> bytes:
    # A repository this process was started for, as in a hook, is no concern of it.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    done = subprocess.run(["git", "-C", str(where), *arguments], capture_output=True, env=env, check=False)
    if done.returncode:
        raise ValueError(done.stderr.decode("utf-8", "replace").strip() or f"git {arguments[0]} failed")
    return done.stdout


def fetch(source: str, into: Path) -> list[str]:
    """Clone a repository's main into an empty folder. Returns its commits, the latest first."""
    # A clone takes the upstream's own hash, SHA-1 or SHA-256. A fetch into a new repository fails when the two differ.
    _git(into, "clone", "-q", "--bare", "--no-local", "--single-branch", "--no-tags", "--branch", "main", "--", source, ".")
    return _git(into, "rev-list", "refs/heads/main").decode().split()


def choose(commits: list[str], given: str | None) -> str:
    """The commit asked for, by its hash or at least its first 7 characters, or the latest."""
    if given is None:
        return commits[0]
    found = [commit for commit in commits if commit.startswith(given.lower())]
    if len(given) < 7 or len(found) != 1:
        raise ValueError(f"{given} isn't a commit on the upstream's main")
    return found[0]


def upstream_files(clone: Path, commit: str, path: str) -> dict[str, bytes]:
    """A folder's files as the commit holds them, by their place in it."""
    path = PurePosixPath(path).as_posix().strip("/")
    files = {}
    listed = _git(clone, "ls-tree", "-r", "-z", commit, "--", f"{path}/").decode("utf-8")
    for entry in filter(None, listed.split("\0")):
        about, found = entry.split("\t", 1)
        mode, _, blob = about.split()
        if not mode.startswith("100"):
            raise ValueError(f"{found} isn't a plain file in {commit[:7]}, so nothing is copied")
        place = PurePosixPath(found).relative_to(path).as_posix()
        if place != STAMP:
            files[place] = _git(clone, "cat-file", "blob", blob)
    if not files:
        raise ValueError(f"{commit[:7]} has no {path}")
    return files


def write(folder: Path, files: dict[str, bytes], stamp: str) -> None:
    """Make the copy these files and no others, and stamp it last."""
    if folder.exists():
        shutil.rmtree(folder)
    for place, content in files.items():
        target = folder / place
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    (folder / STAMP).write_text(stamp, encoding="utf-8", newline="\n")


def stamp_text(folder: str, source: str, path: str, commit: str, files: dict[str, bytes]) -> str:
    return HEADER.format(folder=folder, path=path, source=source) + "".join(
        f"{key} {value}\n" for key, value in (("source", source), ("path", path), ("commit", commit), ("sha256", digest(files))))


def check(root: Path = ROOT, fetching: bool = True) -> int:
    """Hold every copy to its digest, and with `fetching`, to the files at its commit upstream."""
    found: list[str] = []
    for folder in mirrors(root):
        found += problems(folder, root)
        stamp = recorded(folder)
        if fetching and not found:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
                commits = fetch(stamp["source"], Path(scratch))
                commit = choose(commits, stamp["commit"])
                if digest(upstream_files(Path(scratch), commit, stamp["path"])) != stamp["sha256"]:
                    found.append(f"{folder.relative_to(root).as_posix()} isn't {stamp['path']} at {commit[:7]}")
                elif commit != commits[0]:
                    print(f"{folder.relative_to(root).as_posix()}: the upstream's main has moved on to {commits[0][:7]}.")
    if found:
        print("\n".join(found), file=sys.stderr)
        return 1
    print(f"Every mirror ({len(mirrors(root))}) is as it was copied.")
    return 0


def main(arguments: list[str] | None = None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("folder", nargs="?", help="the copy here, such as tools/assay")
    parser.add_argument("--from", dest="source", help="the upstream repository (default: the one mirror.txt names)")
    parser.add_argument("--path", help="the folder in the upstream (default: the one mirror.txt names)")
    parser.add_argument("--commit", help="a commit of the upstream's main (default: the latest)")
    parser.add_argument("--check", action="store_true", help="write nothing: hold every copy to what it was mirrored from")
    parser.add_argument("--offline", action="store_true", help="with --check, only recompute the digests")
    parser.add_argument("--force", action="store_true", help="write over a copy edited here")
    given = parser.parse_args(arguments)
    root = root.resolve()  # As the folder is below, or one reached through a link or a short name seems to lie outside it.
    try:
        if given.check:
            return check(root, fetching=not given.offline)
        if not given.folder:
            parser.error("name the folder to mirror into, or pass --check")
        folder = (root / given.folder).resolve()
        if not folder.is_relative_to(root) or folder == root:
            raise ValueError(f"{given.folder} isn't a folder inside this repository")
        stamp = recorded(folder)
        source, path = given.source or stamp.get("source"), given.path or stamp.get("path")
        if not source or not path:
            parser.error("a first mirror needs --from and --path")
        if folder.exists() and not given.force and stamp and (found := problems(folder, root)):
            print("\n".join(found), file=sys.stderr)
            print("Nothing was mirrored. Carry the change upstream first, or pass --force to lose it.", file=sys.stderr)
            return 1
        if folder.exists() and not stamp and any(folder.iterdir()) and not given.force:
            raise ValueError(f"{given.folder} holds files no mirror wrote. Pass --force to replace them.")
        if not re.fullmatch(r"(https://|git@|file://|/).+", source):
            raise ValueError(f"{source} isn't a repository's address")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
            commit = choose(fetch(source, Path(scratch)), given.commit)
            files = upstream_files(Path(scratch), commit, path)
        name = folder.relative_to(root).as_posix()
        write(folder, files, stamp_text(name, source, path, commit, files))
    except (OSError, ValueError) as why:
        print(why, file=sys.stderr)
        return 2
    print(f"Mirrored {name} from {path} at {commit[:7]}. Run the tests: what it checks may have changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
