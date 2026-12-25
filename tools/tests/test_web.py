"""The dashboard's server core: what every request goes through, the tabs, and the shared state."""
import http.client
import json
import threading
import unittest
import unittest.mock

from support import WORKSPACE, run_cli

from headframe import dashkey, launch, server, tokens, web
from headframe.web import Request, Routes, Tab


def started(routes: Routes, require_key: bool = True) -> web.DashboardServer:
    httpd = web.make_server(routes, 0, require_key)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


class Served(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        routes = server.routes()

        @routes.post("/api/test/echo")
        def echo(request: Request):
            return {"got": request.body}

        @routes.get("/api/test/refuse")
        def refuse(request: Request):
            raise ValueError("Fix this first.")

        @routes.get("/api/test/missing")
        def missing(request: Request):
            raise KeyError("No such thing.")

        @routes.get("/api/test/broken")
        def broken(request: Request):
            raise RuntimeError("secret detail")

        cls.httpd = started(routes)
        cls.port = cls.httpd.server_port

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def ask(self, method, path, body=None, headers=None, key=True):
        sent = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        if key:
            sent["Cookie"] = f"{dashkey.COOKIE}={dashkey.get()}"
        if isinstance(body, dict):
            body = json.dumps(body).encode()
            sent.setdefault("Content-Type", "application/json")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=sent)
            answer = conn.getresponse()
            data = answer.read()
            return answer.status, dict(answer.getheaders()), data
        finally:
            conn.close()

    def test_the_page_loads_every_tab_and_says_the_name(self):
        status, headers, data = self.ask("GET", "/", key=False)
        self.assertEqual(status, 200)
        self.assertIn(b'<script src="/static/tabs/home.js"></script>', data)
        self.assertIn(launch.TITLE, data)
        self.assertIn("default-src 'none'", headers["Content-Security-Policy"])
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")

    def test_a_name_with_markup_in_it_is_shown_as_text(self):
        with unittest.mock.patch.object(web.identity, "NAME", "Dig <Co> & Sons"):
            self.assertIn(b"<title>Dig &lt;Co&gt; &amp; Sons</title>", web.page(Routes([])))

    def test_the_stylesheet_is_specimen_tokens_then_components(self):
        status, _, data = self.ask("GET", "/static/specimen.css", key=False)
        self.assertEqual(status, 200)
        text = data.decode()
        self.assertIn("--bg:", text)
        self.assertIn("--font-sans:", text)
        self.assertLess(text.index("--bg:"), text.index(".sp-seam"))

    def test_only_files_in_the_static_folder_are_served(self):
        self.assertEqual(self.ask("GET", "/static/app.js", key=False)[0], 200)
        for path in ("/static/../web.py", "/static/%2e%2e/web.py", "/static/nothing.js", "/web.py"):
            with self.subTest(path):
                self.assertEqual(self.ask("GET", path, key=False)[0], 404)

    def test_the_api_needs_the_key(self):
        status, _, data = self.ask("GET", "/api/shell", key=False)
        self.assertEqual(status, 401)
        self.assertTrue(json.loads(data)["key_needed"])
        status, _, data = self.ask("GET", "/api/shell", headers={"Cookie": f"{dashkey.COOKIE}=wrong"}, key=False)
        self.assertEqual(status, 401)
        status, _, data = self.ask("GET", "/api/shell")
        self.assertEqual(status, 200)
        self.assertIn({"id": "home", "title": "Home"}, json.loads(data)["tabs"])

    def test_the_launchers_link_swaps_the_key_for_a_cookie(self):
        status, headers, _ = self.ask("GET", f"/?key={dashkey.get()}", key=False)
        self.assertEqual(status, 303)
        self.assertEqual(headers["Location"], "/")
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertIn("SameSite=Strict", headers["Set-Cookie"])
        status, headers, _ = self.ask("GET", "/?key=wrong", key=False)
        self.assertEqual(status, 200)
        self.assertNotIn("Set-Cookie", headers)

    def test_another_host_or_site_is_refused(self):
        self.assertEqual(self.ask("GET", "/api/shell", headers={"Host": "evil.example"})[0], 421)
        self.assertEqual(self.ask("GET", "/api/shell", headers={"Host": ""})[0], 421)
        self.assertEqual(self.ask("GET", "/api/shell", headers={"Host": f"localhost:{self.port}"})[0], 200)
        self.assertEqual(self.ask("GET", "/api/shell", headers={"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.assertEqual(self.ask("GET", "/api/shell", headers={"Sec-Fetch-Site": "same-site"})[0], 403)

    def test_a_write_is_a_small_json_object(self):
        status, _, data = self.ask("POST", "/api/test/echo", {"a": 1})
        self.assertEqual((status, json.loads(data)), (200, {"got": {"a": 1}}))
        self.assertEqual(self.ask("POST", "/api/test/echo", b'{"a": 1}', {"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.ask("POST", "/api/test/echo", b"[1]", {"Content-Type": "application/json"})[0], 400)
        self.assertEqual(self.ask("POST", "/api/test/echo", b"{nope", {"Content-Type": "application/json"})[0], 400)
        huge = {"Content-Type": "application/json", "Content-Length": str(web.BODY_LIMIT + 1)}
        self.assertEqual(self.ask("POST", "/api/test/echo", b"{}", huge)[0], 413)
        self.assertEqual(self.ask("GET", "/api/test/echo")[0], 404)

    def test_every_failure_gets_an_answer_and_only_the_persons_own_say_why(self):
        status, _, data = self.ask("GET", "/api/test/refuse")
        self.assertEqual((status, json.loads(data)["error"]), (400, "Fix this first."))
        status, _, data = self.ask("GET", "/api/test/missing")
        self.assertEqual((status, json.loads(data)["error"]), (404, "No such thing."))
        with unittest.mock.patch("traceback.print_exc"):
            status, _, data = self.ask("GET", "/api/test/broken")
        self.assertEqual(status, 500)
        self.assertNotIn(b"secret detail", data)

    def test_home_says_which_workspace(self):
        status, _, data = self.ask("GET", "/api/home")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["workspace"], str(WORKSPACE))


class Registry(unittest.TestCase):
    def test_tabs_and_endpoints_are_said_once(self):
        routes = Routes()
        routes.tab(Tab("b", "B", order=2))
        routes.tab(Tab("a", "A", order=1))
        self.assertEqual([tab.id for tab in routes.tabs], ["a", "b"])
        with self.assertRaises(ValueError):
            routes.tab(Tab("a", "Again"))
        routes.get("/api/x")(lambda request: {})
        with self.assertRaises(ValueError):
            routes.get("/api/x")(lambda request: {})
        with self.assertRaises(ValueError):
            routes.get("/x")
        with self.assertRaises(ValueError):
            Tab("Not An Id", "x")

    def test_every_tab_has_a_script(self):
        for tab in server.routes().tabs:
            with self.subTest(tab.id):
                self.assertTrue((web.STATIC / "tabs" / f"{tab.id}.js").is_file())

    def test_only_a_list_of_names_allows_a_host(self):
        self.assertEqual(web.allowed_hosts({"dashboard": {"allowed_hosts": ["Pc.Local ", 3]}}), {"pc.local"})
        self.assertEqual(web.allowed_hosts({"dashboard": {"allowed_hosts": "pc.local"}}), set())
        self.assertEqual(web.allowed_hosts({"dashboard": "x"}), set())


class Tokens(unittest.TestCase):
    def test_a_value_that_could_close_its_rule_is_refused(self):
        with self.assertRaises(ValueError):
            tokens._pair("bg", "red}body{color:red")
        with self.assertRaises(ValueError):
            tokens._pair("Bad Name", "red")

    def test_every_colour_has_a_dark_value(self):
        light, dark = tokens._themed(json.loads((tokens.SPECIMEN / "tokens.json").read_text(encoding="utf-8"))["color"]["tokens"])
        self.assertTrue(dark)
        self.assertGreaterEqual(len(light), len(dark))


class Shared(unittest.TestCase):
    def test_requests_during_a_build_share_it_unless_something_changed(self):
        builds = []
        release = threading.Event()

        def build():
            builds.append(1)
            release.wait(5)
            return {"n": len(builds)}

        state = web.SharedState(build)
        answers = []
        threads = [threading.Thread(target=lambda: answers.append(state.get())) for _ in range(3)]
        for thread in threads:
            thread.start()
        while not builds:
            threading.Event().wait(0.01)
        release.set()
        for thread in threads:
            thread.join(5)
        self.assertEqual(len(builds), 1)
        self.assertEqual(answers, [{"n": 1}] * 3)
        with state.changing():
            pass
        self.assertEqual(state.get(), {"n": 2})

    def test_a_failed_build_is_said_to_whoever_asked(self):
        def build():
            raise RuntimeError("no")
        with self.assertRaises(RuntimeError):
            web.SharedState(build).get()


class Key(unittest.TestCase):
    def test_the_key_is_kept_and_a_new_one_replaces_it(self):
        first = dashkey.get()
        self.assertEqual(dashkey.get(), first)
        self.assertTrue(dashkey.matches(first))
        self.assertFalse(dashkey.matches(None))
        self.assertFalse(dashkey.matches("é" * 43))
        out, _, code = run_cli("key", "--new")
        self.assertEqual(code, 0)
        self.assertNotIn(first, out)
        self.assertIn(dashkey.get(), out)

    def test_the_link_is_to_the_port_in_the_settings(self):
        with unittest.mock.patch.object(launch, "dashboard_port", return_value=9123):
            self.assertIn("http://127.0.0.1:9123/?key=", run_cli("key")[0])
            self.assertIn("http://127.0.0.1:9124/?key=", run_cli("key", "--port", "9124")[0])


if __name__ == "__main__":
    unittest.main()
