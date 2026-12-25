#!/usr/bin/env python3
"""Make a new project from this template.

    python tools/new_project.py Drillcore ../drillcore
    python tools/new_project.py "Core Shed" ../core-shed --slug coreshed --port 8801

Copies every file git tracks here (and any not yet committed that git doesn't ignore) into the new folder, with the
template's name replaced by the new one in file names and in text: Headframe, headframe and HEADFRAME each become the
new name in the same case. The new project gets a README and a changelog of its own, and leaves behind what only the
template needs: this script and its test.

It writes into a new or empty folder only, and never runs git there. The steps after it are printed at the end.
"""
import argparse
import keyword
import re
import shutil
import subprocess
import sys
from pathlib import Path

if sys.version_info < (3, 11):  # noqa: UP036
    sys.exit("This script needs Python 3.11 or newer, and this is {}.{}.".format(*sys.version_info[:2]))

TEMPLATE = Path(__file__).resolve().parents[1]
OLD_NAME, OLD_SLUG = "Headframe", "headframe"
# What a project made from the template doesn't carry.
TEMPLATE_ONLY = {"tools/new_project.py", "tools/tests/test_new_project.py", "README.md", "CHANGELOG.md", "LICENSE", "SECURITY.md"}
LICENSE = TEMPLATE / "LICENSE"
# Folders where each branch leaves an entry of its own, of which only the page that explains them is copied.
ENTRIES = ("changelog.d/", "failures.d/")
# Where the template's own configuration names this script, and what replaces each mention.
UNLISTED = (
    (', "new_project"', ""),
    (', "tools/new_project.py"', ""),
)
SLUG = re.compile(r"[a-z][a-z0-9_]*")
# A name goes into Python strings, headings and pages as it is, so it holds nothing any of them would read as its own.
NAME = re.compile(r"[ !#-\[\]-~]+")

CHANGELOG = (
    "# Changelog\n\n"
    "What changed in each release that you'd notice when running {name}. The format follows "
    "[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow "
    "[Semantic Versioning](https://semver.org/spec/v2.0.0.html).\n\n"
    "## [Unreleased]\n\n"
    "### Added\n\n"
    "- The project, made from the Headframe template.\n"
)

# The license asks that its notice stay with what's copied. It isn't the new project's own license.
NOTICES = """# Third-party notices

Parts of {name} were copied from the [Headframe](https://github.com/3DTHNeal/headframe) template, under this license:

```
{license}
```
"""

README = """# {name}

Made from the Headframe template. Replace this page with what {name} is for.

## Run it

`python tools/{slug}.py --help` needs nothing installed beyond Python 3.11 or newer.

- `python tools/{slug}.py where` prints the workspace in use. With nothing naming one, that's `example/`.
- `python tools/{slug}.py init ../my-{slug}-workspace --use` makes a workspace of your own and points this clone at it.

## Work on it

```
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r tools/requirements.txt -r tools/requirements-dev.txt
git config core.hooksPath .githooks
```

Then, after any change under `tools/`:

```
.venv/Scripts/python.exe -m unittest discover -s tools/tests
.venv/Scripts/python.exe -m ruff check tools
.venv/Scripts/python.exe -m mypy
```

`CLAUDE.md` has the rules the code is held to.
"""


def template_files() -> list[str]:
    """Every file to copy, as a path from the template's root with forward slashes: what git tracks, and what it would
    track if added. Ignored files, such as a virtual environment or a pointer to a workspace, are never copied."""
    try:
        listed = subprocess.run(["git", "-C", str(TEMPLATE), "ls-files", "-co", "--exclude-standard", "-z"],
                                capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as problem:
        raise SystemExit(f"Couldn't list the template's files with git: {problem}") from None
    return sorted(name for name in listed.decode("utf-8").split("\0") if name and (TEMPLATE / name).is_file())


def renamed(text: str, name: str, slug: str) -> str:
    """Text with the template's name replaced in each of the three ways it's written. The hook's settings in git take a
    hyphen for an underscore, which git doesn't allow there."""
    for setting in ("denylist", "python"):
        text = text.replace(f"{OLD_SLUG}.{setting}", f"{slug.replace('_', '-')}.{setting}")
    return text.replace(OLD_SLUG.upper(), slug.upper()).replace(OLD_NAME, name).replace(OLD_SLUG, slug)


def with_port(text: str, port: int, where: str) -> str:
    """identity.py's text with its port changed, whatever its line endings: a Windows checkout ends each line "\\r\\n",
    which a pattern ending in `$` would stop short of."""
    text, changed = re.subn(r"(?m)^PORT = \d+", f"PORT = {port}", text)
    if changed != 1:
        raise SystemExit(f"Couldn't set the port: {where} has no line starting `PORT = `.")
    return text


def make(name: str, destination: Path, slug: str = "", port: int | None = None) -> list[str]:
    """Write the new project, and return the files it wrote."""
    slug = slug or re.sub(r"[^a-z0-9]+", "", name.lower())
    if OLD_SLUG in name.lower() or OLD_SLUG in slug:
        raise SystemExit("That has the template's own name in it. Choose another.")
    if not NAME.fullmatch(name) or not name.strip():
        raise SystemExit(f"{name!r} can't be a project's name. Use plain letters, digits, spaces and punctuation, without double "
                         "quotes or backslashes.")
    if not SLUG.fullmatch(slug) or keyword.iskeyword(slug) or slug in sys.stdlib_module_names:
        raise SystemExit(f'"{slug}" can\'t be a package name. Pass --slug with lowercase letters, digits and underscores, '
                         "starting with a letter, that Python doesn't already use.")
    listed = template_files()
    # The package and its script go in tools/, and the package's modules import each other by name.
    taken = {Path(each).parts[depth].split(".")[0] for each in listed for depth in (1, 2)
             if each.startswith("tools/" if depth == 1 else f"tools/{OLD_SLUG}/")}
    if slug in taken:
        raise SystemExit(f'The template already has a file or folder called "{slug}". Pass --slug with another package name.')
    if port is not None and not 1 <= port <= 65535:
        raise SystemExit(f"{port} isn't a port. Give a whole number from 1 to 65535.")
    destination = destination.expanduser().resolve()
    if destination == TEMPLATE or TEMPLATE in destination.parents:
        raise SystemExit(f"{destination} is inside the template. Choose a folder beside it.")
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise SystemExit(f"{destination} already has something in it. Choose a new or empty folder.")
    try:
        license_text = LICENSE.read_text(encoding="utf-8").strip()
    except OSError as problem:
        raise SystemExit(f"Couldn't read the template's LICENSE, whose notice the new project keeps: {problem}") from None

    written = []
    for relative in listed:
        if relative in TEMPLATE_ONLY or relative.startswith(ENTRIES) and not relative.endswith("/README.md"):
            continue
        blob = (TEMPLATE / relative).read_bytes()
        target = destination / renamed(relative, name, slug)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            text = blob.decode("utf-8")
        except UnicodeDecodeError:
            target.write_bytes(blob)  # A picture or a document: copied as it is.
        else:
            for mention, replacement in UNLISTED:
                text = text.replace(mention, replacement)
            text = renamed(text, name, slug)
            if port is not None and relative == f"tools/{OLD_SLUG}/identity.py":
                text = with_port(text, port, relative)
            target.write_bytes(text.encode("utf-8"))
        # Its executable bit too: without it, git skips the pre-push hook on Linux and macOS.
        shutil.copymode(TEMPLATE / relative, target)
        written.append(target.relative_to(destination).as_posix())
    for file_name, body in (("README.md", README), ("CHANGELOG.md", CHANGELOG), ("THIRD_PARTY_NOTICES.md", NOTICES)):
        (destination / file_name).write_text(body.format(name=name, slug=slug, license=license_text), encoding="utf-8", newline="\n")
        written.append(file_name)
    return sorted(written)


def main() -> int:
    parser = argparse.ArgumentParser(description="Make a new project from the Headframe template.")
    parser.add_argument("name", help='what the project is called, as people read it, such as Drillcore')
    parser.add_argument("destination", help="a new or empty folder, beside this one")
    parser.add_argument("--slug", default="", help="the package and command name; the name in lowercase if left out")
    parser.add_argument("--port", type=int, help="the port its dashboard listens on, if not the template's")
    args = parser.parse_args()
    files = make(args.name, Path(args.destination), args.slug, args.port)
    destination = Path(args.destination).expanduser().resolve()
    print(f"Wrote {len(files)} files to {destination}")
    print("Next, in that folder:")
    print("  git init -b main")
    print("  git config core.hooksPath .githooks")
    print("  git add --all")
    # Windows files carry no executable bit, so there it's set in git, for the clones on Linux and macOS.
    print("  git update-index --chmod=+x .githooks/pre-push")
    print("  python -m venv .venv, then install tools/requirements.txt and tools/requirements-dev.txt into it")
    print("  run the tests, ruff and mypy as its README says, then make the first commit")
    print("  add a license of its own, if others will use it. THIRD_PARTY_NOTICES.md holds the template's")
    return 0


if __name__ == "__main__":
    sys.exit(main())
