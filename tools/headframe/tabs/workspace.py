"""Workspace: where the data is, making your own, its backups, and updating the code. What every project's dashboard
needs before it does anything of its own."""
from contextlib import closing
from pathlib import Path
from typing import Any

from .. import backup, doctor, identity, store, tasks, update, workspace
from ..web import Request, Routes, Tab

TAB = Tab("workspace", "Workspace", order=90)
# Where setup suggests making a workspace: beside the code folder, never inside it.
SUGGESTED = workspace.CODE_ROOT.parent / f"my-{identity.SLUG}"


def busy() -> str | None:
    """What's running that a put-back or an update would write under."""
    with closing(store.connect(_found())) as conn:
        return tasks.going(conn)


OFF = "check_updates = false under [dashboard], so GitHub isn't asked. Update with `git pull` instead."


def updates_on(found: workspace.Workspace) -> bool:
    """Whether GitHub may be asked: `check_updates = false` under [dashboard] promises it never is."""
    try:
        dashboard = found.config().get("dashboard", {})
    except ValueError:
        return True
    return not (isinstance(dashboard, dict) and dashboard.get("check_updates") is False)


def _found() -> workspace.Workspace:
    return workspace.find()


def view() -> dict[str, Any]:
    found = _found()
    return {
        "name": identity.NAME, "slug": identity.SLUG, "workspace": str(found.root), "example": found.is_example,
        "origin": found.origin, "suggested": str(SUGGESTED), "backup": backup.about(found),
        "moved": update.moved(),
        "doctor": [each.as_data() for each in doctor.run()],
    }


def updates() -> dict[str, Any]:
    """Whether GitHub's main is ahead. Apart from view(), since it may fetch, which can take a while."""
    found = _found()
    return update.check(demo=found.is_example) if updates_on(found) else {"available": False, "error": OFF}


def register(routes: Routes) -> None:
    @routes.get("/api/workspace")
    def show(request: Request) -> dict[str, Any]:
        return view()

    @routes.get("/api/workspace/updates")
    def check(request: Request) -> dict[str, Any]:
        return updates()

    @routes.post("/api/workspace/setup")
    def setup(request: Request) -> dict[str, Any]:
        """Make a workspace, point this clone at it, and restart the dashboard on it."""
        if not _found().is_example:
            raise ValueError("A workspace of your own is already in use, so setup has nothing to do.")
        folder = str(request.body.get("folder") or "").strip()
        if not folder:
            raise ValueError("Say which folder to make the workspace in.")
        try:
            made = workspace.create(Path(folder), str(request.body.get("name") or ""))
        except workspace.WorkspaceError as err:
            raise ValueError(str(err)) from None
        workspace.point_at(made.root)
        if request.server is not None:
            server = request.server
            request.after.append(lambda: server.restart_soon(made.root))
        return {"made": str(made.root), "restarting": request.server is not None}

    @routes.post("/api/backup")
    def back_up(request: Request) -> dict[str, Any]:
        return {"made": backup.make(_found()), **view()}

    @routes.post("/api/backup/restore")
    def put_back(request: Request) -> dict[str, Any]:
        done = backup.restore(_found(), str(request.body.get("name") or ""), busy)
        return {"restored": done, **view()}

    @routes.post("/api/update")
    def take_update(request: Request) -> dict[str, Any]:
        if not updates_on(_found()):
            raise ValueError(OFF)
        running = busy()
        if running:
            raise ValueError(f"{running} is going, and updating the code under it could break it. Update once it's done.")
        done = update.apply(demo=_found().is_example, switch=request.body.get("switch") is True)
        server = request.server
        if server is not None:
            request.after.append(server.restart_soon)
        return {**done, "restarting": server is not None}

    @routes.post("/api/restart")
    def restart(request: Request) -> dict[str, Any]:
        """Restart on the code in the folder, once it has changed since this dashboard started."""
        moved = update.moved()
        if not moved:
            raise ValueError("The dashboard already runs the code in its folder, so there's nothing to restart for.")
        server = request.server
        if server is not None:
            request.after.append(server.restart_soon)
        return {**moved, "restarting": server is not None}
