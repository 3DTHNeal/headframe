"""The dashboard's server core: a standard-library server on this computer only, and the tabs that register with it.

A tab is a module under `tabs/` with a `TAB` and a `register(routes)`, and a script of its own in `static/tabs/`. It adds
its JSON endpoints to a `Routes` and never touches the handler, so a new tab is a new file and changes no line another
tab's branch also changes. The shell in `static/` loads every tab's script and stylesheet, so nothing lists them twice.

What every request goes through, so no tab has to remember it:

- **Host.** Only 127.0.0.1, localhost, [::1] and the names under `[dashboard] allowed_hosts` in the workspace's
  settings. Refusing any other Host header stops DNS rebinding from reading the data.
- **Key.** Everything under /api/ answers only a browser holding the dashboard's key (see dashkey).
- **Site.** A request the browser says came from another site is refused, so an <img> on a web page can't start work.
- **Writes.** A POST carries a JSON object of at most BODY_LIMIT bytes, and is refused with any other content type, so
  another site can't send one without a preflight it would fail.
- **Errors.** Every request gets an answer. ValueError is the person's to fix and its message is shown; KeyError is a
  404; anything else is logged to the window the dashboard runs in and answered with a plain 500, since an error's text
  can quote what it was reading.
"""
import html
import http.cookies
import json
import re
import socket
import sys
import threading
import tomllib
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from . import dashkey, identity, tokens, workspace

STATIC = Path(__file__).parent / "static"
ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
BODY_LIMIT = 1_000_000
KEY_COOKIE_SECONDS = 400 * 86400
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".png": "image/png", ".svg": "image/svg+xml", ".json": "application/json"}
# The lines in index.html that page() replaces with each tab's script and stylesheet.
SCRIPTS_MARK = "<!-- tab scripts -->"
STYLES_MARK = "<!-- tab styles -->"
TAB_ID = re.compile(r"[a-z][a-z0-9-]{0,40}")


@dataclass(frozen=True)
class Tab:
    """One tab of the dashboard. `id` names its script, static/tabs/<id>.js, and its stylesheet, <id>.css, if it has
    one. `order` places it in the bar, lowest first."""
    id: str
    title: str
    order: int = 50

    def __post_init__(self) -> None:
        if not TAB_ID.fullmatch(self.id):
            raise ValueError(f"A tab's id is lower-case letters, digits and hyphens, not {self.id!r}")


@dataclass(frozen=True)
class Request:
    path: str
    query: dict[str, list[str]]
    body: dict[str, Any]
    # The server answering, for an endpoint that restarts or stops it. None in a test that calls an endpoint directly.
    server: "DashboardServer | None" = None
    # What to do once the answer has been sent, such as a restart, so the page hears what happened first.
    after: list[Callable[[], object]] = field(default_factory=list)

    def arg(self, name: str, default: str = "") -> str:
        """One query parameter, or `default`."""
        return self.query.get(name, [default])[0]


Endpoint = Callable[[Request], dict[str, Any]]


@dataclass
class Routes:
    """What the server answers: each tab, and each endpoint a tab or the core added, by method and path."""
    tabs: list[Tab] = field(default_factory=list)
    endpoints: dict[tuple[str, str], Endpoint] = field(default_factory=dict)

    def tab(self, tab: Tab) -> None:
        if any(known.id == tab.id for known in self.tabs):
            raise ValueError(f"Two tabs are called {tab.id}")
        self.tabs.append(tab)
        self.tabs.sort(key=lambda each: (each.order, each.id))

    def _add(self, method: str, path: str) -> Callable[[Endpoint], Endpoint]:
        if not path.startswith("/api/"):
            raise ValueError(f"An endpoint's path starts with /api/, so the key guards it: {path}")

        def add(endpoint: Endpoint) -> Endpoint:
            if (method, path) in self.endpoints:
                raise ValueError(f"{method} {path} is answered twice")
            self.endpoints[(method, path)] = endpoint
            return endpoint
        return add

    def get(self, path: str) -> Callable[[Endpoint], Endpoint]:
        return self._add("GET", path)

    def post(self, path: str) -> Callable[[Endpoint], Endpoint]:
        return self._add("POST", path)


def static_files(folder: Path = STATIC) -> dict[str, Path]:
    """Every file the shell may serve, by its address. Only these: nothing outside the folder, and nothing whose type
    isn't known, can be asked for by name."""
    return {f"/static/{path.relative_to(folder).as_posix()}": path for path in sorted(folder.rglob("*"))
            if path.is_file() and path.suffix in TYPES and "__pycache__" not in path.parts}


def page(routes: Routes, folder: Path = STATIC) -> bytes:
    """index.html with a script tag for each tab's script and a link for each tab's stylesheet, in place of the marks."""
    text = (folder / "index.html").read_text(encoding="utf-8").replace("{{name}}", html.escape(identity.NAME))
    scripts = [f'<script src="/static/tabs/{tab.id}.js"></script>' for tab in routes.tabs if (folder / "tabs" / f"{tab.id}.js").is_file()]
    styles = [f'<link rel="stylesheet" href="/static/tabs/{tab.id}.css">' for tab in routes.tabs
              if (folder / "tabs" / f"{tab.id}.css").is_file()]
    return text.replace(SCRIPTS_MARK, "\n".join(scripts), 1).replace(STYLES_MARK, "\n".join(styles), 1).encode()


def allowed_hosts(config: dict[str, Any]) -> set[str]:
    """The extra names under [dashboard] allowed_hosts, in lower case. Only a list of names counts: a single string would
    let any piece of it match, so it allows nothing."""
    dashboard = config.get("dashboard", {})
    names = dashboard.get("allowed_hosts", []) if isinstance(dashboard, dict) else []
    if not isinstance(names, list):
        return set()
    return {name.strip().lower() for name in names if isinstance(name, str) and name.strip()}


class SharedState:
    """A page's state, worked out once for every request that asks while a build is going.

    A build that reads a lot takes a while, and two at once would each take about twice as long. So a request that comes
    while one is going waits for it and takes its answer, unless something was changed through the dashboard since that
    build began: then it gets a build of its own, so a change just made never seems undone. `warm` starts a build as the
    server starts, before the page asks.
    """

    def __init__(self, build: Callable[[], dict[str, Any]]) -> None:
        self._build = build
        self._lock = threading.Lock()
        self._changes = 0
        self._changing = 0
        self._going: tuple[int, threading.Event, list[Any]] | None = None

    @contextmanager
    def changing(self) -> Iterator[None]:
        """Around anything that may change what the state says."""
        with self._lock:
            self._changes += 1
            self._changing += 1
        try:
            yield
        finally:
            with self._lock:
                self._changing -= 1

    def get(self) -> dict[str, Any]:
        with self._lock:
            going = self._going
            if going is None or going[0] != self._changes:
                going = None
                mine: tuple[int, threading.Event, list[Any]] = (self._changes, threading.Event(), [])
                # A build that began while a change was going may have missed it, so nothing else takes its answer.
                if not self._changing:
                    self._going = mine
        if going is not None:
            going[1].wait()
            if not going[2] or isinstance(going[2][0], BaseException):
                raise going[2][0] if going[2] else RuntimeError("The state couldn't be worked out.")
            return dict(going[2][0])
        try:
            state = self._build()
            mine[2].append(state)
        except BaseException as err:
            mine[2].append(err)
            raise
        finally:
            mine[1].set()
            with self._lock:
                if self._going is mine:
                    self._going = None
        return state

    def warm(self) -> None:
        """Start a build now, in the background. A problem it finds is said when the page asks, not here."""
        def build() -> None:
            try:
                self.get()
            except Exception:  # noqa: S110  The page asks again and is told.
                pass
        threading.Thread(target=build, name=f"{identity.SLUG}-warm", daemon=True).start()


class Handler(BaseHTTPRequestHandler):
    routes: Routes = Routes()
    server_version = identity.NAME
    sys_version = ""
    # Whether /api/ answers only a browser holding the key. A test turns it off for its own servers.
    require_key = True
    # Seconds a connection may sit between bytes, so a client that stalls mid-request can't hold a thread for good.
    timeout = 30

    def log_message(self, format: str, *args: Any) -> None:  # the base class names it `format`
        pass  # The window is for what the dashboard says, not for every request.

    def do_GET(self) -> None:  # the name http.server calls
        self._guarded("GET")

    def do_POST(self) -> None:  # the name http.server calls
        self._guarded("POST")

    def _guarded(self, method: str) -> None:
        try:
            self._handle(method)
        except ConnectionError:
            pass  # The browser went away mid-answer.
        except Exception:
            traceback.print_exc()
            self._json({"error": "Something went wrong on the server, so that didn't work. The details are in the window "
                                 "the dashboard is running in."}, 500)

    def _handle(self, method: str) -> None:
        if not self._host_ok():
            self._json({"error": "This dashboard answers only on this computer's own addresses."}, 421)
            return
        if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
            self._json({"error": "Another site can't use this dashboard."}, 403)
            return
        url = urlsplit(self.path)
        if method == "GET" and url.path == "/":
            if not self._take_key():
                self._send(200, page(self.routes), TYPES[".html"])
            return
        if method == "GET" and url.path == "/static/specimen.css":
            self._send(200, tokens.css().encode(), TYPES[".css"])
            return
        if method == "GET" and url.path.startswith("/static/"):
            found = static_files().get(url.path)
            if found is None:
                self._json({"error": "No such file."}, 404)
            else:
                self._send(200, found.read_bytes(), TYPES[found.suffix])
            return
        endpoint = self.routes.endpoints.get((method, url.path))
        if endpoint is None:
            self._json({"error": "No such page."}, 404)
            return
        if not self._key_ok():
            self._json({"error": f"This browser doesn't have {identity.NAME}'s key yet. Open the dashboard with "
                                 f"`{identity.SLUG} open`, or open the link `{identity.SLUG} key` prints.", "key_needed": True}, 401)
            return
        body: dict[str, Any] = {}
        if method == "POST":
            read = self._body()
            if read is None:
                return
            body = read
        server = self.server if isinstance(self.server, DashboardServer) else None
        request = Request(url.path, parse_qs(url.query), body, server)
        try:
            self._json(endpoint(request))
            for then in request.after:
                then()
        except ValueError as err:
            self._json({"error": str(err)}, 400)
        except KeyError as err:
            self._json({"error": str(err.args[0]) if err.args else "Not found."}, 404)

    def _host_ok(self) -> bool:
        host = re.sub(r":\d+$", "", self.headers.get("Host", "")).strip().lower()
        if not host:
            return False
        if host in ALLOWED_HOSTS:
            return True
        try:
            return host in allowed_hosts(workspace.find().config())
        except (OSError, tomllib.TOMLDecodeError, workspace.WorkspaceError):
            return False

    def _key_ok(self) -> bool:
        if not self.require_key:
            return True
        cookies: http.cookies.SimpleCookie = http.cookies.SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except http.cookies.CookieError:
            return False
        morsel = cookies.get(dashkey.COOKIE)
        return dashkey.matches(morsel.value if morsel else None)

    def _take_key(self) -> bool:
        """The launcher's link, /?key=…: keep the key in a cookie the page's scripts can't read, and send the browser on
        to the page without it in the address. A wrong key sets nothing."""
        given = parse_qs(urlsplit(self.path).query).get("key", [""])[0]
        if not given or not dashkey.matches(given):
            return False
        cookie = f"{dashkey.COOKIE}={given}; Path=/; Max-Age={KEY_COOKIE_SECONDS}; HttpOnly; SameSite=Strict"
        self._send(303, b"", "text/plain; charset=utf-8", {"Location": "/", "Set-Cookie": cookie})
        return True

    def _body(self) -> dict[str, Any] | None:
        if self.headers.get("Content-Type", "").split(";")[0].strip().lower() != "application/json":
            self._json({"error": "Send a JSON object."}, 415)
            return None
        given = self.headers.get("Content-Length", "0").strip()
        # Plain ASCII digits only: int() would also take "1_0", "+5" or other scripts' digits.
        length = int(given) if given.isascii() and given.isdigit() else -1
        if not 0 < length <= BODY_LIMIT:
            self._json({"error": "Send a JSON object of at most a megabyte."}, 413 if length > BODY_LIMIT else 400)
            self.close_connection = True
            return None
        try:
            body = json.loads(self.rfile.read(length))
        except TimeoutError:
            self.close_connection = True
            self._json({"error": "The request was shorter than it said."}, 408)
            return None
        except (ValueError, RecursionError):  # ValueError covers bad JSON and bad UTF-8.
            body = None
        if not isinstance(body, dict):
            self._json({"error": "Send a JSON object."}, 400)
            return None
        return body

    def _send(self, status: int, body: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data: dict[str, Any], status: int = 200) -> None:
        self._send(status, json.dumps(data, default=str).encode(), "application/json")


class DashboardServer(ThreadingHTTPServer):
    """The dashboard's server, which won't share its port.

    HTTPServer turns on SO_REUSEADDR. On Windows that lets a second process listen on a port that's already taken, so a
    second dashboard would start without complaint and requests would go to either one. Windows gets an exclusive port
    instead, and elsewhere SO_REUSEADDR only lets a restart reuse the port of one that just closed.
    """
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True
    # Set by restart_soon, so serve() starts a new dashboard once this one stops.
    restarting = False
    # The workspace to start the new one on, when setup has just made one.
    restart_home: Path | None = None

    def restart_soon(self, home: Path | None = None) -> None:
        """Stop serving, from another thread, since the one serving can't wait for itself, and come back on the code in
        the folder now, or on the workspace `home` that setup just made."""
        self.restarting = True
        self.restart_home = home
        threading.Thread(target=self.shutdown, daemon=True).start()

    def stop_soon(self) -> None:
        """Stop serving, from another thread, and don't come back."""
        self.restarting = False
        threading.Thread(target=self.shutdown, daemon=True).start()

    def server_bind(self) -> None:
        if sys.platform == "win32":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)  # type: ignore[attr-defined,unused-ignore]
        super().server_bind()


def make_server(routes: Routes, port: int, require_key: bool = True) -> DashboardServer:
    """A server for these routes on 127.0.0.1. Port 0 picks a free one; read it from server_port."""
    handler = type("BoundHandler", (Handler,), {"routes": routes, "require_key": require_key})
    try:
        return DashboardServer(("127.0.0.1", port), handler)
    except OverflowError:
        raise SystemExit(f"{port} isn't a port: a port is a number from 1 to 65535. Pick one with --port.") from None
    except OSError as err:
        raise SystemExit(f"Port {port} is already in use, so the dashboard didn't start ({err.strerror or err}).\n"
                         f"If {identity.NAME} is already running, open http://127.0.0.1:{port}. Otherwise pick another "
                         "port with --port.") from None
