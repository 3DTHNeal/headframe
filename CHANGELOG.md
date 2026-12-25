# Changelog

What changed in each release that you'd notice when using Headframe. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `SECURITY.md`, on reporting a flaw, and a rule in `CLAUDE.md` for checking out somebody else's branch without running its hooks.
- The MIT license. A project made with `tools/new_project.py` keeps its notice in `THIRD_PARTY_NOTICES.md`.
- Three failure rules for failures that repeated with no rule: **every system's spelling**, **old data, every reader** and **read near, not back**.
- The guide's page on Claude runs says how to copy Drillcore's packages in and pass its number check to the draft-check-retry loop, what that misses, and what it leaves to you. Nothing is wired to it out of the box.
- `failures.d/`, where each branch logs the failures a rule could have prevented, and a section of the domain skill that says when and how. Reviewing them is where rule changes come from.
- The README says which parts a project that didn't start from Headframe takes to get the same checks, and what it changes in each.
- A pull request template, with the checks CI runs.
- A shared domain language in `.claude/skills/domain/SKILL.md`: named patterns the projects already follow and rules drawn from their recurring failures, and a summary of the Specimen design system. A session-start hook in `.claude/settings.json` loads it in every Claude Code session.
- `design/specimen/`, a mirror of the Specimen design system's tokens and component CSS, held to the hashes in its `mirror.txt`.
- **The dashboard** (`headframe serve`): a server on this computer only, with a shell whose tabs register themselves. A tab is a module in `tools/headframe/tabs/` and a script in `static/tabs/`. Every request is held to the host, a key kept in a cookie (`headframe key` prints the link for another browser), the site it came from and a JSON body limit, and every failure gets an answer. The stylesheet is built from Specimen's tokens in `design/specimen/`.
- **Workspace tab, `open`, `stop`, `doctor` and `backup`.** `headframe open` starts the dashboard in the background if it isn't running and opens it; `stop` ends it, and neither touches another program on the port. The Workspace tab makes your own workspace from the example and restarts on it, lists the checks `doctor` runs, backs up the database (a daily copy too, while the dashboard runs) and puts a copy back after keeping the one it replaces, and updates the code from GitHub's main and restarts on it, refusing a copy with edits or commits of its own.
- **Settings tab.** Each section's form edits `workspace.toml` one value at a time, keeping every comment and every other line as written. A save is refused if the file changed since the page read it, keeps the file's earlier text in `data/history`, and can be put back. `doctor` and the tab name any key that isn't a setting, with the nearest one that is, and any value of the wrong kind. `check_updates = false` under `[dashboard]` keeps GitHub from being asked.
- **Tasks tab and background tasks.** A kind of task is registered with `tasks.kind()` and runs in a worker process of its own, one of each kind at a time, with the kinds that have Claude write taking turns. The tab shows each kind's latest run as it goes, finds a worker that died without saying so, and counts what Claude runs used. Putting a backup back and updating the code wait while a task runs.
- **The Claude Code runner** (`claude_code.ask`), with no tools unless the files a run may edit are named, outside text fenced so it can't close its fence early, a time limit that ends the whole process tree, and every run counted. **`retry.draft_check_retry`** writes, checks with the checker it's given, and asks again with the findings, until a draft passes, nothing more can be fixed, or the tries or the time run out.
- **Guide tab and `docs/`.** The guide's pages (setting up, the dashboard, commands, how the code fits together, Claude runs) are served from the code folder the dashboard runs from, drawn from their Markdown as text, never as HTML. A project made from the template starts its own guide from them.
- **`tools/mirror.py`**, one mirror script for every project: it copies a folder from one commit of another repository's main, whether that repository names its commits by SHA-1 or SHA-256, stamps it with the source, the commit and a digest, and refuses to write over a copy edited here. `tools/tests/test_mirrors.py` fails on any edit to a copy, and `--check` holds each copy to its commit upstream.
- **`tools/tests/test_layers.py`**, the layered-imports rule as a test any project can take: name its layers at the top, and an import that runs upward fails.
- The scaffolding every project starts from: packaging, lint and type settings, CI, the pre-push hook, changelog notes, and the check that refuses to publish anything private.
- A workspace kept apart from the code, named by `HEADFRAME_HOME` or a `.headframe-home` file, with `headframe where` and `headframe init`.
- `tools/new_project.py`, which makes a new project from the template under a name of its own.

### Changed

- One of a pull request's two Linux test jobs reaches its temporary folder through a link, as macOS does, so most path mistakes that fail on Windows or macOS fail there first.
- A scheduled run in which GitHub had no macOS runner to give says macOS wasn't tested. It neither fails for that nor counts as a pass on every system.
- The domain skill's failure rules are sharpened from the first review of the failure logs: phrase family, pre-review sweep, injected clock, measuring a filter and generated figures say more of what they cover, and the green loop and say it once get failure rules of their own (**green loop, unbroken** and **say it once, decide it once**).
- `tools/check_public.py` reads the text inside a `.gz` file, so a project can ship packaged data where it allows binary files. One that won't unpack to text is refused, as an unreadable archive is.
- CI keeps the Ubuntu packages its tests need between runs, so a run doesn't fail when the runner can't reach Ubuntu's mirror.
- Each test has a time limit, 300 seconds unless `HEADFRAME_TEST_LIMIT` says otherwise. One that hangs prints every thread's stack and fails the run, instead of running until CI cancels the job.
- CI is cheap enough for a private project on GitHub's free Actions allowance. A pull request tests on Linux only; Linux, Windows and macOS are tested twice a week on main, when main has changed, and whenever CI is started by hand. A scheduled run that fails opens an issue, which the next passing one closes. A merge to main no longer runs CI again.

### Fixed

- `headframe key` prints the link for the port in the workspace's settings, and `headframe open` gives the key only to a program known to be the dashboard.
- `tools/new_project.py` refuses a name, package name or port that would make a project that doesn't run, and a package name with an underscore no longer leaves the pre-push hook with settings git refuses.
- A settings file that can't be read, or a port out of range, is said plainly by `open`, `stop` and `key`.
- A project made with `tools/new_project.py` keeps the pre-push hook's executable bit, so the privacy check runs before a push on Linux and macOS. It no longer carries the template's own failure log entries.
- The issue that reports a failing scheduled run is only ever one the workflow opened, not one somebody else gave the same title.
- CI's `all-passed` check no longer passes when a test job failed. GitHub's summary of a run's jobs could read success with both Windows jobs failed, which also closed the issue that reports a failing scheduled run.
- `tools/new_project.py --port` now sets the port on a Windows checkout too. With Windows line endings it left the template's port in place and said nothing; it now stops if it can't set it.

### Security

- `out/` is git-ignored and refused by the privacy check, so local output stays local.
