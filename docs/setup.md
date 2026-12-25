# Setting up

Headframe runs from a clone of its repository, on Python 3.11 or newer, with nothing to install beyond the standard library.

```
git clone <the repository's address>
cd headframe
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r tools/requirements.txt -r tools/requirements-dev.txt
git config core.hooksPath .githooks
```

## Your workspace

Everything of yours lives in a workspace, a folder outside the code: `workspace.toml` with your settings, and `data/` with the database, its backups and the history of each settings change. The code never holds any of it, so nothing private can be committed.

Until you make one, every command reads `example/`, the fictional workspace that ships with the code, and nothing changes what it ships with. The dashboard keeps its own database in `example/data/`, which git ignores. Make yours either way:

- On the dashboard's **Workspace** tab, fill in the folder and press **Make it**. The dashboard writes `.headframe-home` in the clone to name it, and starts again on it.
- On the command line, `python tools/headframe.py init <folder> --use`.

`HEADFRAME_HOME` names a workspace for one run, and wins over `.headframe-home`. `python tools/headframe.py where` prints the one in use and what named it. A workspace named but missing, or inside the clone, is refused rather than quietly replaced, since that would look exactly like lost data.

## Checking it

```
python tools/headframe.py doctor
```

lists each check (updates, the workspace, backups, Claude Code, the settings file) with what to do about any that isn't right, and exits 1 if one failed. The **Workspace** tab shows the same list.
