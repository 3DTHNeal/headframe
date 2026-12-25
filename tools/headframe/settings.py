"""The workspace's settings: every key they may hold and the kind of value it takes, the sections the dashboard edits
them in, and each change kept so it can be put back.

TOML reads a misspelled key as a key of its own, so without a list of the real ones `[dashbord] port` would be read as
no port at all, without a word. `review` holds a config to SCHEMA: a key it doesn't know is a warning naming the nearest
one it does, an error in a table listed in STRICT_TABLES, and a value of the wrong kind is an error. A project adds its
own keys to SCHEMA, and its own sections with `section()`.

Changes go through `history.write`, so the file's earlier text is kept and the change can be put back, and through
`tomledit`, so every comment and every other byte of the file stays as the person wrote it.
"""
import difflib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from typing import Any

from . import history, identity, tomledit
from .workspace import Workspace


@dataclass(frozen=True)
class Kind:
    """A kind of value: what it's called in a message, the test a value must pass, and the input a form shows."""
    said: str
    test: Callable[[object], bool]
    input: str = "text"

    def __call__(self, value: object) -> bool:
        return bool(self.test(value))


@dataclass(frozen=True)
class Each:
    """A table whose keys are the workspace's own (a name, an address), each holding `kind`."""
    kind: object


WORDS = Kind("text", lambda v: isinstance(v, str))
SWITCH = Kind("true or false", lambda v: isinstance(v, bool), "checkbox")
WHOLE = Kind("a whole number", lambda v: isinstance(v, int) and not isinstance(v, bool), "number")
PORT = Kind("a whole number from 1 to 65535", lambda v: isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 65535,
            "number")
WORD_LIST = Kind("a list of text", lambda v: isinstance(v, list) and all(isinstance(e, str) for e in v), "list")
DAY = Kind("a date, as 2026-10-31", lambda v: isinstance(v, date), "date")

# Every setting, as a table of its keys. A list of tables, as [[name]] writes them, is a list holding one such table.
SCHEMA: dict[str, object] = {
    "name": WORDS,
    "created": DAY,
    "dashboard": {"port": PORT, "allowed_hosts": WORD_LIST, "check_updates": SWITCH},
    "claude": {"model": WORDS, "effort": WORDS},
}
# Tables where a key that isn't a setting is an error, not a warning, because ignoring it would weaken a guard.
STRICT_TABLES: set[tuple[str, ...]] = set()


def _where(path: tuple[str, ...], listed: bool) -> str:
    if not path:
        return "the settings"
    if len(path) == 1:
        return path[0]
    table, key = ".".join(path[:-1]), path[-1]
    return f"[[{table}]] {key}" if listed else f"[{table}] {key}"


def _table(path: tuple[str, ...], listed: bool) -> str:
    return f"[[{'.'.join(path)}]]" if listed else f"[{'.'.join(path)}]"


def _review(value: object, spec: object, path: tuple[str, ...], listed: bool, warnings: list[str], errors: list[str]) -> None:
    if isinstance(spec, dict):
        if not isinstance(value, dict):
            errors.append(f"{_where(path, listed)} must be a table of settings, as {_table(path, False)}.")
            return
        for key, given in value.items():
            if key not in spec:
                near = difflib.get_close_matches(key, list(spec), n=1, cutoff=0.6)
                takes = f"{_table(path, listed)} takes" if path else "The top level takes"
                hint = f"; did you mean {near[0]}?" if near else f". {takes} {', '.join(spec)}."
                what = _table((key,), False) if not path else f"{_table(path, listed)} {key}"
                if path in STRICT_TABLES:
                    errors.append(f"{what} isn't a setting{hint}")
                else:
                    warnings.append(f"{what} isn't a setting, so it's ignored{hint}")
                continue
            _review(given, spec[key], (*path, key), False, warnings, errors)
    elif isinstance(spec, list):
        if not isinstance(value, list) or not all(isinstance(entry, dict) for entry in value):
            errors.append(f"{_where(path, listed)} must be written as {_table(path, True)} tables, one for each.")
            return
        for entry in value:
            _review(entry, spec[0], path, True, warnings, errors)
    elif isinstance(spec, Each):
        if not isinstance(value, dict):
            errors.append(f"{_where(path, listed)} must be a table, as {_table(path, False)}.")
            return
        for key, given in value.items():
            _review(given, spec.kind, (*path, key), False, warnings, errors)
    elif isinstance(spec, Kind) and not spec(value):
        errors.append(f"{_where(path, listed)} must be {spec.said}, not {value!r}.")


def review(config: dict[str, Any], schema: dict[str, object] | None = None) -> tuple[list[str], list[str]]:
    """What's wrong with a workspace's settings, as (warnings, errors)."""
    warnings: list[str] = []
    errors: list[str] = []
    _review(config, SCHEMA if schema is None else schema, (), False, warnings, errors)
    return warnings, errors


def paths(spec: object = SCHEMA, at: tuple[str, ...] = ()) -> Iterator[tuple[str, ...]]:
    """Every setting the schema holds that takes one value, as a path such as ("dashboard", "port")."""
    if isinstance(spec, dict):
        for key, inner in spec.items():
            yield from paths(inner, (*at, key))
    elif isinstance(spec, Kind):
        yield at


def kind_of(path: tuple[str, ...], spec: object = SCHEMA) -> Kind:
    for part in path:
        if not isinstance(spec, dict) or part not in spec:
            raise ValueError(f"{'.'.join(path)} isn't a setting.")
        spec = spec[part]
    if not isinstance(spec, Kind):
        raise ValueError(f"{'.'.join(path)} is a table, not one setting.")
    return spec


@dataclass(frozen=True)
class Field:
    """One setting on a section's form. `path` is where it sits in the file, such as ("dashboard", "port")."""
    path: tuple[str, ...]
    label: str
    help: str = ""
    # What it means when the file doesn't set it, shown in the form so a switch that's on by default reads as on.
    default: Any = None


@dataclass(frozen=True)
class Section:
    id: str
    title: str
    fields: tuple[Field, ...]
    order: int = 50
    about: str = ""


SECTIONS: dict[str, Section] = {}


def section(found: Section) -> Section:
    """Add a section to the Settings tab. Each field must be a setting in SCHEMA, so a form can't write a key that
    review would then call a mistake."""
    for each in found.fields:
        kind_of(each.path)
    SECTIONS[found.id] = found
    return found


section(Section("dashboard", "Dashboard", (
    Field(("dashboard", "port"), "Port", f"Where the dashboard listens on this computer. {identity.PORT} if unset. Takes "
          "effect when it next starts."),
    Field(("dashboard", "allowed_hosts"), "Other names it answers to",
          "Names besides 127.0.0.1 and localhost, such as this computer's name on your network, one a line."),
    Field(("dashboard", "check_updates"), "Check GitHub for updates", "Off means GitHub is never asked.", default=True),
), order=10))
section(Section("claude", "Claude Code", (
    Field(("claude", "model"), "Model", "Which model a run uses, such as opus. Claude Code's default if unset."),
    Field(("claude", "effort"), "Effort", "How hard a run thinks, such as high. Claude Code's default if unset."),
), order=20))


def _value(config: dict[str, Any], path: tuple[str, ...]) -> Any:
    for part in path:
        if not isinstance(config, dict):
            return None
        config = config.get(part)  # type: ignore[assignment]
    return config


def view(found: Workspace) -> dict[str, Any]:
    """Every section with each field's value, what review says of the file, its version for a save to be based on, and
    its history."""
    text = history.read(found, identity.CONFIG)
    try:
        config = found.config()
        warnings, errors = review(config)
    except ValueError as err:  # tomllib's TOMLDecodeError is a ValueError.
        config, warnings, errors = {}, [], [f"{identity.CONFIG} can't be read: {err}"]
    return {
        "sections": [{"id": each.id, "title": each.title, "about": each.about, "fields": [
            {"path": ".".join(f.path), "label": f.label, "help": f.help, "input": kind_of(f.path).input,
             "value": f.default if _value(config, f.path) is None else _value(config, f.path)} for f in each.fields]}
            for each in sorted(SECTIONS.values(), key=lambda s: (s.order, s.id))],
        "warnings": warnings, "errors": errors, "example": found.is_example,
        "version": history.version(text), "history": history.history(found),
    }


def _clean(path: tuple[str, ...], value: Any) -> Any:
    """A value from a form as the setting's kind, or ValueError saying what it must be. None or "" unsets it."""
    kind = kind_of(path)
    if value is None or value == "":
        return None
    if kind.input == "list" and isinstance(value, str):
        value = [line.strip() for line in value.splitlines() if line.strip()]
    if kind.input == "number" and isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if kind.input == "date" and isinstance(value, str):
        try:
            value = date.fromisoformat(value)
        except ValueError:
            pass
    if not kind(value):
        raise ValueError(f"{'.'.join(path)} must be {kind.said}.")
    return value


def save(found: Workspace, changes: dict[str, Any], based_on: str, reason: str = "") -> dict[str, Any]:
    """Set each setting in `changes`, by its dotted path, in one write of the settings file. Refused if the file changed
    since `based_on`, its version when the form was read, so a save never undoes an edit made elsewhere."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("Nothing to save.")
    text = history.read(found, identity.CONFIG)
    for dotted, raw in changes.items():
        path = tuple(str(dotted).split("."))
        value = _clean(path, raw)
        table, key = path[:-1], path[-1]
        try:
            if value is None:
                text = tomledit.delete_value(text, table, key)
            else:
                text = tomledit.set_value(text, table, key, value)
        except tomledit.EditError as err:
            raise ValueError(str(err)) from None
    named = ", ".join(sorted(changes))
    history.write(found, {identity.CONFIG: text}, {identity.CONFIG: based_on}, reason or f"Changed {named}")
    return view(found)


def put_back(found: Workspace, stamp: str, based_on: str) -> dict[str, Any]:
    """Put the settings file back as it was before the save kept at `stamp`. That is itself a save, so it can be undone."""
    earlier = history.kept(found, identity.CONFIG, stamp)
    history.write(found, {identity.CONFIG: earlier}, {identity.CONFIG: based_on}, f"Put back as before {stamp}")
    return view(found)

