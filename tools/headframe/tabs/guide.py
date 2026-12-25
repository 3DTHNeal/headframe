"""Guide: the pages in docs/, served from the code folder the dashboard runs from, and what code it runs."""
from typing import Any

from .. import guide
from ..web import Request, Routes, Tab

TAB = Tab("guide", "Guide", order=95)


def register(routes: Routes) -> None:
    @routes.get("/api/guide")
    def pages(request: Request) -> dict[str, Any]:
        return guide.view()

    @routes.get("/api/guide/page")
    def page(request: Request) -> dict[str, Any]:
        return guide.page(request.arg("name", "README"))
