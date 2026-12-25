"""The dashboard's key.

The dashboard listens only on this computer, but anything on this computer can open a connection to it: another
program, another person's account, or a web page a Claude run was steered to. So everything under /api/ answers only a
browser that holds the key. The launcher (`open`) opens the page with the key in its address once; the page swaps it for
a cookie the browser keeps, and takes it out of the address bar. `key` prints that link for another browser.

The key is kept in this user's own config folder, not the workspace, so no Claude run, which reads only the workspace,
can read it, and one key serves the example and every workspace alike.
"""
import hmac
import os
import secrets
from pathlib import Path

from . import identity

DEFAULT_PATH = Path.home() / ".config" / identity.SLUG / "dashboard-key"
# A test points this at a folder of its own.
PATH = DEFAULT_PATH
COOKIE = f"{identity.SLUG}_key"
MIN_LENGTH = 40  # token_urlsafe(32) is 43 characters. Anything shorter wasn't made here.


def _write(key: str) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = PATH.with_name(f".{PATH.name}.{secrets.token_hex(4)}.tmp")
    # Readable by this user alone from the start, never widened afterwards.
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as file:
        file.write(key + "\n")
    os.replace(temporary, PATH)


def new() -> str:
    """A fresh key, replacing the old one. Every browser that held the old one needs the launcher's link again."""
    key = secrets.token_urlsafe(32)
    _write(key)
    return key


def get() -> str:
    """The key, made the first time it's asked for."""
    try:
        key = PATH.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return new()
    return key if len(key) >= MIN_LENGTH else new()


def matches(given: str | None) -> bool:
    """Whether `given` is the key, compared in constant time. As bytes, since compare_digest raises on a str outside
    ASCII, which any process could send."""
    return bool(given) and hmac.compare_digest(str(given).encode("utf-8", "surrogateescape"), get().encode())


def link(address: str) -> str:
    """The dashboard's address with the key, for the browser to open once."""
    return f"{address}?key={get()}"
