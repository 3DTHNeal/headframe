"""`serve`: the dashboard, with every tab registered, on this computer only. The front end over the tabs and the core,
as the command line is, so nothing below it imports it."""
import threading
from typing import Any

from . import __version__, backup, dashkey, identity, launch, tabs, update, web, workspace
from .web import Request, Routes


def routes() -> Routes:
    """The core's own endpoints and every tab's."""
    found = Routes()

    @found.get("/api/shell")
    def shell(request: Request) -> dict[str, Any]:
        return {"name": identity.NAME, "version": __version__,
                "tabs": [{"id": tab.id, "title": tab.title} for tab in found.tabs]}

    return tabs.register_all(found)


def make_server(port: int = identity.PORT) -> web.DashboardServer:
    return web.make_server(routes(), port)


DAILY_CHECK_SECONDS = 3600


def _daily_backups(stop: threading.Event) -> None:
    """Make the daily copy while the dashboard runs. A failure is said in the window and tried again an hour later."""
    while not stop.wait(5):
        try:
            backup.daily(workspace.find())
        except (ValueError, workspace.WorkspaceError) as err:
            print(f"The daily backup wasn't made: {err}", flush=True)
        if stop.wait(DAILY_CHECK_SECONDS):
            return


def serve(port: int = identity.PORT) -> None:
    # First, as the code it notes is what this process has just loaded.
    update.remember_start()
    server = make_server(port)
    print(f"{identity.NAME}: {dashkey.link(launch.url(server.server_port))}\nOpen that in your browser. The dashboard "
          "runs while this window is open, and Ctrl+C stops it.", flush=True)
    stop = threading.Event()
    threading.Thread(target=_daily_backups, args=(stop,), name=f"{identity.SLUG}-daily-backup", daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopped.", flush=True)
    finally:
        stop.set()
        server.server_close()
    if server.restarting is not True:
        return
    home = server.restart_home
    print(f"Your workspace is made at {home}, so the dashboard is starting again on it." if home else
          f"{identity.NAME}'s code changed, so the dashboard is starting again on it.", flush=True)
    if launch.supervised():
        try:
            launch.replace(port, home)  # Under systemd, the new dashboard takes this process's place, and the unit's.
        except OSError as err:
            # One started apart would be ended with the unit, so stop with an error for Restart=on-failure to answer.
            print(f"It couldn't start again ({err}), so systemd starts it again in a few seconds.", flush=True)
            raise SystemExit(1) from err
    if launch.restart(port, home):
        print(f"It's running in the background at {launch.url(port)}, and keeps going after this window closes.", flush=True)
    else:
        print(f"It didn't come back on port {port}. Run `{identity.SLUG} open` to start it, or `{identity.SLUG} serve` to "
              "see why not.", flush=True)
