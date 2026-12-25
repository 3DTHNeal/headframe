"""The package's layers: imports only run downward, from the front ends to the tabs to the core.

Reusable as it is in any project made from the template. Change PACKAGE and LAYERS: each layer, highest first, names
the modules and subpackages in it, and the last layer, None, takes the rest. A module may import its own layer and the
ones below it, never one above.
"""
import ast
import unittest

from support import CODE_ROOT

from headframe import identity

PACKAGE = identity.SLUG
ROOT = CODE_ROOT / "tools" / PACKAGE
LAYERS: list[tuple[str, set[str] | None]] = [
    ("front ends", {"cli", "server", "__main__"}),
    ("tabs", {"tabs"}),
    ("core", None),
]


def modules() -> list[tuple[str, object]]:
    """Every Python file in the package, subpackages included, as (its path from the package, its path)."""
    return sorted((path.relative_to(ROOT).as_posix(), path) for path in ROOT.rglob("*.py") if "__pycache__" not in path.parts)


def imports_of(source, where="", package=PACKAGE):
    """The package's own top-level modules and subpackages a file imports, relative or absolute alike. `where` is the
    file's path from the package, which says what its relative imports are relative to."""
    text = source if isinstance(source, str) else source.read_text(encoding="utf-8")
    inside = where.split("/")[:-1]
    found = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                if node.level - 1 > len(inside):
                    continue  # Above the package, so none of its own.
                parts = inside[:len(inside) - (node.level - 1)] + (node.module.split(".") if node.module else [])
            elif node.module and (node.module == package or node.module.startswith(f"{package}.")):
                parts = node.module.split(".")[1:]
            else:
                continue
            if parts:
                found.add(parts[0])
            else:
                found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.Import):
            found.update(alias.name.split(".")[1] for alias in node.names if alias.name.startswith(f"{package}."))
    return found


def layer_of(name: str) -> int:
    for index, (_, members) in enumerate(LAYERS):
        if members is None or name in members:
            return index
    raise AssertionError("the last layer takes the rest")


class Layers(unittest.TestCase):
    def test_imports_only_run_downward(self):
        upward = []
        for where, path in modules():
            own = layer_of(where.split("/")[0].removesuffix(".py"))
            for name in imports_of(path, where):
                if layer_of(name) < own:
                    upward.append(f"{where} ({LAYERS[own][0]}) imports {name} ({LAYERS[layer_of(name)][0]})")
        self.assertEqual(upward, [])

    def test_a_tab_imports_no_other_tab(self):
        for where, path in modules():
            if where.startswith("tabs/") and where != "tabs/__init__.py":
                with self.subTest(where):
                    self.assertNotIn("tabs", imports_of(path, where))
                    tree = ast.parse(path.read_text(encoding="utf-8"))
                    siblings = [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level == 1]
                    self.assertEqual(siblings, [])

    def test_every_kind_of_import_is_read(self):
        for source in ("from .cli import main", "from . import cli", f"from {PACKAGE}.cli import main",
                       f"from {PACKAGE} import cli", f"import {PACKAGE}.cli", "def f():\n    from .cli import main\n"):
            with self.subTest(source):
                self.assertIn("cli", imports_of(source))
        for source in ("from .. import cli", "from ..cli import main"):
            with self.subTest(source):
                self.assertIn("cli", imports_of(source, "tabs/x.py"))
        for source in (f"import {PACKAGE}", "from .clip import x", "import cli", "from ... import cli"):
            with self.subTest(source):
                self.assertNotIn("cli", imports_of(source, "tabs/x.py"))

    def test_a_planted_upward_import_is_caught(self):
        self.assertLess(layer_of(next(iter(imports_of("from .. import server", "tabs/x.py")))), layer_of("tabs"))
        self.assertLess(layer_of(next(iter(imports_of("from . import tabs", "web.py")))), layer_of("web"))


if __name__ == "__main__":
    unittest.main()
