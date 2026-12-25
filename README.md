# Headframe

The frame raised over a shaft before any mining starts. This is the template new local-first tools start from: the parts the projects built on it share, under a name that can be changed in one command. Three projects by the same author use it: [Pyrite](https://github.com/3DTHNeal/pyrite), the job-search system it was first drawn from, [Drillcore](https://github.com/3DTHNeal/drillcore), which keeps the sources behind a set of notes, checks the notes against them and checks a draft against the notes, and technosig, whose code is private and makes [technosig surveys](https://github.com/3DTHNeal/technosig-surveys), a public site of code surveys. Drillcore was made from it. The other two take parts of it. What one of them builds that the others could use comes back here, and goes out to them from here.

The [guide](docs/README.md) says how to set it up and use it, and how its code fits together.

## What's in it now

The scaffolding, then the dashboard and what every project's dashboard needs before it does anything of its own.

| Part | Where | What it does |
|---|---|---|
| Identity | `tools/headframe/identity.py` | The one place the name, the workspace variable, the port and the database name are said |
| Workspace | `tools/headframe/workspace.py` | Finds the data folder, kept apart from the code: `HEADFRAME_HOME`, then `.headframe-home`, then `example/`. Refuses a workspace inside the clone. |
| Command line | `tools/headframe/cli.py` | `where`, `init`, `doctor`, `serve`, `open`, `stop`, `key` and `backup`; each new command is a function and one parser entry |
| Dashboard | `tools/headframe/web.py`, `server.py`, `static/` | A standard-library server on 127.0.0.1 with a shell whose tabs register themselves. Every request is held to the host, a key kept in a cookie, the site it came from and a JSON body limit, and every failure gets an answer. |
| Tabs | `tools/headframe/tabs/`, `static/tabs/` | Home, Tasks, Settings, Workspace and Guide. A tab is a Python module and a script, and nothing else lists it. |
| Setup, backup, update | `backup.py`, `launch.py`, `update.py`, `doctor.py` | Making a workspace from the dashboard, copies of the database (daily, and before any put-back) with **Put back**, starting, finding and stopping the dashboard, updating the code from GitHub's main and restarting on it, and the checks `doctor` lists |
| Settings | `settings.py`, `tomledit.py`, `history.py` | Every key `workspace.toml` may hold and its kind, a misspelling named with the nearest real key, sections the dashboard edits one value at a time with every comment kept, and each save's earlier text kept for **Put back** |
| Tasks and Claude runs | `tasks.py`, `claude_code.py`, `retry.py`, `store.py` | Background tasks in worker processes of their own, the Claude Code runner with no tools unless named and outside text fenced, every run counted, and the draft-check-retry loop that takes a checker as an argument |
| Guide | `guide.py`, `docs/` | The pages every project's guide starts from: an index, setup, the dashboard, commands, and how the code works inside |
| Layered imports | `tools/tests/test_layers.py` | Imports only run downward, from the front ends to the tabs to the core. A project names its own layers at the top of the test. |
| Mirrors | `tools/mirror.py`, `tools/tests/test_mirrors.py` | A package kept upstream is copied whole from one commit, stamped with its source, commit and digest, and a test fails on any edit made to the copy |
| Privacy check | `tools/check_public.py` | Reads every commit for private paths, databases, phone numbers, personal email addresses and credentials, plus an optional private denylist |
| Pre-push hook | `.githooks/pre-push` | Runs ruff, mypy and the privacy check before a push leaves the machine |
| Changelog notes | `changelog.d/`, `tools/changelog.py` | One note per branch, folded into `CHANGELOG.md` at release, so pull requests never conflict over it |
| CI | `.github/workflows/ci.yml` | Lint and types, tests for Python 3.11 and 3.14 on Linux for a pull request, one of them with its temporary folder behind a link, and on Linux, Windows and macOS in a twice-weekly scheduled run (when main has changed) or one started by hand, a run with nothing installed, the privacy check and gitleaks, and one `all-passed` job to require. On a private repository without a paid plan, GitHub can't require it, so a red check warns but doesn't stop a merge. When GitHub has no macOS runner to give, the run names macOS as untested rather than failing. Tests skip code that already passed, and the Ubuntu packages they need are kept between runs by `.github/apt-kept.sh`, so a mirror outage doesn't fail them. |
| Pull requests | `.github/pull_request_template.md`, `.github/dependabot.yml` | The checklist each pull request starts with, and monthly grouped updates to the pinned tools and actions |
| Domain language | `.claude/skills/domain/SKILL.md`, `.claude/settings.json` | Names the patterns the projects share and the rules drawn from their recurring failures. A session-start hook loads it into every Claude Code session, so it applies without being asked for. |
| Design tokens | `design/specimen/` | A mirror of Specimen, the shared design system: its tokens and component CSS, pinned by hash in `mirror.txt` so an edit here fails `tools/tests/test_specimen_mirror.py`. The dashboard's stylesheet is built from them, so no page repeats a colour. |
| Tests | `tools/tests/` | `support.py` runs every test against a throwaway copy of `example/` and a dashboard key of its own, fails the run on anything left open, and stops a test that hangs with every thread's stack |

## How the projects share

- **Mirror, don't edit.** A package one project owns and another carries, such as Drillcore's assay in Pyrite, is changed where it's owned and copied whole by a mirror script, which stamps the copy with a digest. A test fails on any edit to the copy, so a fix made in the wrong place fails instead of drifting. A copy moves only when someone runs the script again, so it can be behind upstream. Drillcore's `tools/mirror_assay.py` writes the copies in a Pyrite clone and stamps the version, and `tools/mirror.py` here does it for any repository and folder and stamps the commit. No other project has taken `tools/mirror.py` yet. Specimen's tokens in `design/specimen/` are held by hash.
- **The template's own files** (`tools/check_public.py`, `tools/changelog.py`, `tools/mirror.py`, the domain skill and their tests) change here first and are copied by hand to the projects that take them. A test holds Pyrite's copy of the domain skill to its hash. Nothing holds the rest, so they drift. On 2026-12-24 `tools/changelog.py` and `design/specimen/` were the same in Pyrite and Drillcore as here. `tools/check_public.py` had each project's own folders, Drillcore's and Pyrite's copies didn't read inside a `.gz` file as this one does, and Pyrite's skips files that passed before, which this one can't.
- **Layered imports.** A package has a core that reads and writes, features above it, and front ends on top, and imports run downward. A test holds Headframe and Pyrite to it, as front ends, tabs or sections, and core. Drillcore hasn't taken the layers or the test.
- **The domain language** in `.claude/skills/domain/` names these patterns and the rules drawn from the projects' failures. It loads into every Claude Code session.
- **Specimen** is the shared design system. Each project picks its own metal from it and takes everything else as it is.

### Headframe and Drillcore

**What Headframe gives Drillcore:** its start. Drillcore was made from this template, and still carries its private workspace, privacy check, pre-push hook, changelog notes, domain language and design tokens. It hasn't taken the dashboard, `tools/mirror.py` or the layers test.

**What Drillcore gives back:** a fact checker a project made from here can copy in, in plain code with no model. Headframe doesn't run it, and a new project doesn't come with it: you mirror its `assay` package and write a few lines to pass one of its checks to the draft-check-retry loop. A draft with a figure the notes don't give is then refused and handed back with the finding. It holds a draft to the notes; it doesn't say the notes are right. No project has set it up this way yet: the steps were tried in a new one on 2026-12-24, with a stand-in for Claude. [Drillcore as the checker](docs/inside-claude-runs.md#drillcore-as-the-checker) has the steps, what they leave to you and what gets past it.

## Make a new project

```
python tools/new_project.py Drillcore ../drillcore --port 8801
```

That copies everything git tracks here into a new folder with the name changed in file names and text, and leaves this script behind. `tools/tests/test_identity.py` travels with the copy and fails on anything that still disagrees with the new `identity.py`.

It prints the steps to take in the new folder: start git with the pre-push hook on, make a venv, run the tests and make the first commit.

## Bring the checks to a project that already exists

A project that didn't start from here takes the parts that hold a repository to its standard, and leaves the workspace and the command line behind:

| Take | Then change |
|---|---|
| `.github/workflows/ci.yml`, `tools/ci_passed.py`, `tools/tests/test_ci.py` (with `CODE_ROOT` from `tools/tests/support.py`), `.github/apt-kept.sh`, `.github/dependabot.yml`, `.github/pull_request_template.md` | The folders the jobs name (`tools`, `tools/tests`), the oldest Python in the matrix, and the `bare-run` job, which should run the project's own command with nothing installed. If the matrix changes, so does `CELLS` in `all-passed`, and `tools/ci_passed.py` goes in mypy's `files` |
| `.githooks/pre-push` | The folder ruff checks, the oldest Python, and the `headframe.` config keys |
| `tools/check_public.py`, `tools/changelog.py`, and their tests | `FORBIDDEN_PATH` and `BINARY_ALLOWED` for the project's own private and binary folders |
| `.claude/skills/domain/`, `.claude/settings.json`, `failures.d/README.md`, `tools/tests/test_domain.py` | The pointer line at the end of `CLAUDE.md`. If the project already has a `.claude/settings.json`, add the `SessionStart` hook to it instead of replacing it. |
| `design/specimen/` and `tools/tests/test_specimen_mirror.py` | Nothing: the project reads the tokens from there and sets its own metal from them. |
| `tools/mirror.py` and `tools/tests/test_mirrors.py` | Nothing. Mirror each upstream package with it once, and its test holds every copy that has its stamp. |
| `tools/tests/test_layers.py` | `PACKAGE`, `ROOT` and `LAYERS` at the top, to name the project's own layers |
| `tools/requirements-dev.txt` | Nothing: the same pinned ruff, mypy and coverage |
| The `[tool.ruff]`, `[tool.mypy]` and `[tool.coverage]` tables in `pyproject.toml` | The paths, `target-version` and `python_version`, and `known-first-party`. A project may hold itself to more, such as mypy's `strict`, but not to less. |
| `changelog.d/README.md`, a `CHANGELOG.md`, the `.gitattributes` and the end of `.gitignore` | The name |
| `CLAUDE.md`'s rules on the venv, the checks, changelog notes and the privacy check | The commands, to match |

CI's `all-passed` job is then the one check for main's ruleset to require. When a scheduled run fails, its `report` job opens an issue, and closes it once one passes on every system.

## What comes next

What the projects have and this doesn't yet: scheduling a task with the computer's own scheduler (Task Scheduler, launchd, systemd timers), as Pyrite's `schedule.py` does, and a health watch that notices when a scheduled run didn't happen.

## Work on it

The commands use the Windows path `.venv/Scripts/python.exe`. Elsewhere, it's `.venv/bin/python`.

```
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r tools/requirements.txt -r tools/requirements-dev.txt
git config core.hooksPath .githooks
```

After any change under `tools/`:

```
.venv/Scripts/python.exe -m unittest discover -s tools/tests
.venv/Scripts/python.exe -m ruff check tools
.venv/Scripts/python.exe -m mypy
```

`CLAUDE.md` has the rules the code is held to, and how to check out somebody else's branch without running its hooks. [SECURITY.md](SECURITY.md) says how to report a flaw.

## License

[MIT](LICENSE). `tools/new_project.py` keeps the license's notice in each project it makes, in `THIRD_PARTY_NOTICES.md`.
