"""The dashboard's tabs, a module each, between the core below and the command line above.

Each module has a `TAB`, a web.Tab, and a `register(routes)` that adds its endpoints. Every module in this folder is
loaded, as the shell loads every tab's script, so a new tab is a new file here and one in static/tabs/.
"""
import importlib
import pkgutil
from types import ModuleType

from ..web import Routes


def modules() -> list[ModuleType]:
    return [importlib.import_module(f"{__name__}.{found.name}")
            for found in sorted(pkgutil.iter_modules(__path__), key=lambda module: module.name)]


def register_all(routes: Routes) -> Routes:
    """Every tab and its endpoints, added to `routes`."""
    for module in modules():
        routes.tab(module.TAB)
        module.register(routes)
    return routes
