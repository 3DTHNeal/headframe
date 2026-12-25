# How it fits together

## Three layers

The package in `tools/headframe/` has three layers, and imports only run downward. `tools/tests/test_layers.py` holds them there.

| Layer | Modules | What it is |
|---|---|---|
| App | `cli.py`, `server.py`, `__main__.py` | The front ends: the command line and the dashboard server. Nothing below imports them. |
| Tabs | `tabs/` | One module per dashboard tab, each with a script in `static/tabs/`. A tab imports the core, never another tab. |
| Core | everything else | The workspace, the database, settings, backups, updates, tasks, Claude runs, the guide and the server core in `web.py`. It never imports a tab or a front end. |

A project adds its own feature modules to the core or the tabs, and changes the layer lists at the top of `test_layers.py` if it adds a layer of its own.

## The workspace and the database

`workspace.find()` says which workspace is in use and refuses one that can't be. `store.connect(found)` opens its database, `data/headframe.db`, and makes any table a module declared with `store.table()`, so a new table needs no migration step. A column added later is declared with `store.column()`.

## Adding a tab

1. Write `tools/headframe/tabs/<id>.py` with `TAB = Tab("<id>", "Title", order=…)` and `register(routes)`, which adds its endpoints with `@routes.get("/api/…")` and `@routes.post("/api/…")`. An endpoint takes a `Request` and returns a dict. Raise `ValueError` with a message the person can act on, or `KeyError` for something that isn't there.
2. Write `tools/headframe/static/tabs/<id>.js`, which calls `Shell.tab("<id>", async (main, shell) => …)` and fills `main` with `shell.el`, which never reads text as HTML. `shell.api(path, body)` asks the server and throws an Error with the server's message.
3. A stylesheet of its own, `static/tabs/<id>.css`, is loaded if it's there. Colours come from Specimen's custom properties, never literal values.

Nothing else lists the tab: the server and the shell find every one.

## Adding a setting

Add its key and kind to `settings.SCHEMA`, add it to a `settings.Section` with `settings.section()` if the dashboard should edit it, and write it, commented out with its default, in `example/workspace.toml`. `tools/tests/test_settings.py` fails until all three agree.

## Adding a task or a check

A background task is `tasks.kind(tasks.Kind(id, label, work, writer=…))`, where `work(conn, say, args)` does the job, calls `say` with its progress, and returns what to show once it's done. A check is a function decorated with `@doctor.check` that returns a `doctor.Finding`.

## What every request goes through

`web.Handler` checks the Host header, the key cookie for anything under `/api/`, the site the request came from, and for a POST a JSON object of at most a megabyte. Every request gets an answer: an error the person can fix says what to do, and anything else is logged in the window the dashboard runs in and answered with a plain message, since an error's text can quote what it was reading.
