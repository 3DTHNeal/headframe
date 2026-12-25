"""Tasks: each kind of background task with its latest run, a button to start one, and what Claude runs have used."""
from contextlib import closing
from typing import Any

from .. import claude_code, doctor, store, tasks, workspace
from ..web import Request, Routes, Tab

TAB = Tab("tasks", "Tasks", order=70)


def _checks(conn: Any, say: tasks.Say, args: str | None) -> str:
    """The doctor's checks, as a task: the smallest kind there is, there to show how one is added."""
    say("Running the checks")
    found = doctor.run()
    bad = [each.label for each in found if each.state == doctor.BAD]
    if bad:
        raise ValueError(f"{len(bad)} of {len(found)} checks failed: {', '.join(bad)}. The Workspace tab says what to do.")
    return f"All {len(found)} checks ran, and none failed."


tasks.kind(tasks.Kind("checks", "checks", _checks, stale_minutes=5))


def _view(conn: Any) -> dict[str, Any]:
    return {**tasks.view(conn), "usage": claude_code.usage(conn)}


def register(routes: Routes) -> None:
    @routes.get("/api/tasks")
    def show(request: Request) -> dict[str, Any]:
        with closing(store.connect(workspace.find())) as conn:
            return _view(conn)

    @routes.post("/api/tasks/start")
    def start(request: Request) -> dict[str, Any]:
        found = workspace.find()
        with closing(store.connect(found)) as conn:
            tasks.start(conn, found, str(request.body.get("kind") or ""))
            return _view(conn)
