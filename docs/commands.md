# Commands

Run each as `python tools/headframe.py <command>`, or `headframe <command>` after `pip install -e .`.

| Command | What it does |
|---|---|
| `where` | Prints the workspace in use, and on stderr what named it |
| `init <folder> [--name N] [--use]` | Makes a new workspace in a new or empty folder outside the clone; `--use` points this clone at it |
| `doctor` | Lists each check with what to do about it; exits 1 if one failed |
| `serve [--port N]` | Runs the dashboard in this window |
| `open [--port N]` | Opens the dashboard, starting it in the background if needed |
| `stop [--port N]` | Stops the dashboard running in the background; never another program on the port |
| `key [--port N] [--new]` | Prints the dashboard's link with its key, for another browser. `--new` makes a new key first |
| `backup [--list] [--restore NAME]` | Copies the database into `data/backups`, lists the copies, or puts one back |

Commands that write refuse the example workspace, so run `where` first when unsure which workspace is in use.
