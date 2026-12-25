"""Home: the workspace in use and the version running. A project replaces it with its own first page."""
from typing import Any

from .. import __version__, identity, workspace
from ..web import Request, Routes, Tab

TAB = Tab("home", "Home", order=0)


def register(routes: Routes) -> None:
    @routes.get("/api/home")
    def home(request: Request) -> dict[str, Any]:
        found = workspace.find()
        return {"name": identity.NAME, "slug": identity.SLUG, "version": __version__, "workspace": str(found.root),
                "example": found.is_example, "origin": found.origin}
