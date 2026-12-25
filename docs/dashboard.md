# The dashboard

```
python tools/headframe.py open
```

opens the dashboard in your browser, starting it in the background if it isn't running, and replacing one that holds the port but has stopped answering. `stop` ends it. `serve` runs it in the window instead, where Ctrl+C stops it. It listens on 127.0.0.1 at the port under `[dashboard]` in your settings, 8790 if unset.

## The key

Anything on this computer can open a connection to the dashboard, so its data answers only a browser that holds its key. `open` hands the key to the browser once, which keeps it in a cookie and takes it out of the address bar. `key` prints the link for another browser; `key --new` makes a new key, after which every browser needs the link again. The key is kept in your own config folder, never the workspace, so no Claude run can read it.

The dashboard answers only to 127.0.0.1, localhost and the names under `allowed_hosts`, and refuses a request another site sends.

## Tabs

| Tab | What it does |
|---|---|
| Home | The workspace in use and the version running. A project replaces it with its own first page. |
| Tasks | Each kind of background task, its latest run as it goes, a **Start** button, and what Claude runs have used this week and in all |
| Settings | A form for each section of `workspace.toml`, any key that isn't a setting or value of the wrong kind, and the file's history with **Put back** |
| Workspace | Making your own workspace, the doctor's checks, backups, and updating the code |
| Guide | These pages, read from the code folder the dashboard runs from |

## Backups

The database is the one file in a workspace that can't be made again. **Back up now** copies it into `data/backups`, and while the dashboard runs it makes a daily copy too. The newest 10 of yours, 7 daily and 10 automatic copies are kept. **Put back** copies the database as it stands first, as an automatic copy, so putting one back can be undone the same way. It waits while a task runs. `python tools/headframe.py backup` does the same from the command line, with `--list` and `--restore NAME`.

## Settings and their history

Each save changes only the values you changed, and keeps every comment and line of `workspace.toml` as you wrote it. A save is refused if the file changed since the page read it, as when you edited it by hand meanwhile. The file as it was before each save is kept in `data/history`, the newest 50, and **Put back** restores one, as a save of its own.

## Updating

The **Workspace** tab says when GitHub's main has commits this copy lacks, lists them, and **Update** fast-forwards to them and restarts the dashboard on the new code. It refuses a copy with edits of its own, or commits GitHub's main lacks, and says what to run instead; it never merges or throws work away. When something else moves the code, such as `git pull`, it offers **Restart on it**. `check_updates = false` under `[dashboard]` means GitHub is never asked.
