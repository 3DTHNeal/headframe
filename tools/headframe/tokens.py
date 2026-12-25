"""Specimen's tokens as CSS custom properties, read from the mirror in design/specimen.

The mirror holds the tokens as JSON and the components as CSS that reads `var(--bg)` and the rest, so the stylesheet
the dashboard serves is the two together: these properties, with a light and a dark value for each colour, then the
components. Nothing here repeats a value; a colour changes in Specimen and reaches every page through the mirror.
A project sets its own metal by giving `--metal-lo`, `--metal-mid` and `--metal-hi` other ramp steps in its style.css.
"""
import json
import re
from pathlib import Path
from typing import Any

from .workspace import CODE_ROOT

SPECIMEN = CODE_ROOT / "design" / "specimen"
# Only a name and a value CSS can hold without escaping, so a token can't close the rule it sits in.
NAME = re.compile(r"[a-z][a-z0-9-]*")
VALUE = re.compile(r"[^;{}<>\\]+")


def _pair(name: str, value: object) -> str:
    if not NAME.fullmatch(name) or not isinstance(value, str) or not VALUE.fullmatch(value):
        raise ValueError(f"Specimen's token {name!r} has a value CSS can't hold: {value!r}")
    return f"--{name}:{value}"


def _themed(tokens: list[dict[str, Any]]) -> tuple[list[str], list[str]]:
    """Each token's light (or only) value, and the dark values of those that have one."""
    light, dark = [], []
    for token in tokens:
        value = token.get("value")
        if isinstance(value, dict):
            light.append(_pair(token["name"], value.get("light")))
            if "dark" in value:
                dark.append(_pair(token["name"], value["dark"]))
        else:
            light.append(_pair(token["name"], value))
    return light, dark


def css(folder: Path = SPECIMEN) -> str:
    """The tokens as custom properties on :root, dark by the system's choice or by `data-theme="dark"`, then the
    component CSS. `data-theme="light"` holds a page light whatever the system says."""
    data = json.loads((folder / "tokens.json").read_text(encoding="utf-8"))
    tokens = list(data["color"]["tokens"])
    for group in ("spacing", "radius", "shadow", "size"):
        tokens += data.get(group, {}).get("tokens", [])
    light, dark = _themed(tokens)
    light += [_pair(f"font-{name}", family) for name, family in data.get("type", {}).get("families", {}).items()]
    rules = [
        f":root{{color-scheme:light dark;{';'.join(light)}}}",
        f"@media (prefers-color-scheme:dark){{:root:not([data-theme=light]){{{';'.join(dark)}}}}}",
        f":root[data-theme=dark]{{{';'.join(dark)}}}",
        (folder / "components.css").read_text(encoding="utf-8"),
    ]
    return "\n".join(rules) + "\n"
