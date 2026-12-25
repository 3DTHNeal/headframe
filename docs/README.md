# The guide

How to set Headframe up and use it, and how its parts work inside. The [project README](../README.md) says what Headframe is. A project made from the template keeps these pages and rewrites them for itself: the first part is about using it, the second about the code. Commands use the Windows path `.venv/Scripts/python.exe`. Elsewhere, it's `.venv/bin/python`.

## Using it

| Page | What's in it |
|---|---|
| [Setting up](setup.md) | The clone, the venv, making your workspace from the dashboard or with `init`, and `doctor` |
| [The dashboard](dashboard.md) | Starting and stopping it, its key, its tabs, backups and **Put back**, settings and their history, tasks, and updating |
| [Commands](commands.md) | Every command and what it prints |

## Inside the code

| Page | What's in it |
|---|---|
| [How it fits together](inside-architecture.md) | The three layers, the workspace and its database, and how to add a tab, a setting, a task or a check |
| [Claude runs](inside-claude-runs.md) | How a run is started, locked down, fenced, timed and counted, the draft-check-retry loop, and Drillcore as its checker |
