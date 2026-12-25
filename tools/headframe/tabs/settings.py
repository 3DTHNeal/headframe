"""Settings: each section's form over the workspace's settings file, what's wrong with the file, and its history with
Put back."""
from typing import Any

from .. import settings, workspace
from ..web import Request, Routes, Tab

TAB = Tab("settings", "Settings", order=80)


def register(routes: Routes) -> None:
    @routes.get("/api/settings")
    def show(request: Request) -> dict[str, Any]:
        return settings.view(workspace.find())

    @routes.post("/api/settings")
    def save(request: Request) -> dict[str, Any]:
        body = request.body
        return settings.save(workspace.find(), body.get("changes") or {}, str(body.get("based_on") or ""))

    @routes.post("/api/settings/put-back")
    def put_back(request: Request) -> dict[str, Any]:
        body = request.body
        return settings.put_back(workspace.find(), str(body.get("stamp") or ""), str(body.get("based_on") or ""))
