"""Each tab's endpoints over a real server, and the commands that reach the dashboard's parts from the command line."""
import contextlib
import http.client
import io
import json
import shutil
import sqlite3
import tempfile
import threading
import tomllib
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from support import WORKSPACE, run_cli

from headframe import backup, cli, dashkey, identity, launch, server, tomledit, update, web, workspace
from headframe.tabs import workspace as workspace_tab


class Tabs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = web.make_server(server.routes(), 0)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def ask(self, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=20)
        headers = {"Host": f"127.0.0.1:{self.httpd.server_port}", "Cookie": f"{dashkey.COOKIE}={dashkey.get()}"}
        try:
            if body is None:
                conn.request("GET", path, headers=headers)
            else:
                conn.request("POST", path, json.dumps(body), {**headers, "Content-Type": "application/json"})
            answer = conn.getresponse()
            return answer.status, json.loads(answer.read())
        finally:
            conn.close()

    def test_settings_are_shown_saved_and_put_back(self):
        status, view = self.ask("/api/settings")
        self.assertEqual(status, 200)
        self.assertEqual([s["id"] for s in view["sections"]][:2], ["dashboard", "claude"])
        before = (WORKSPACE / identity.CONFIG).read_text(encoding="utf-8")
        status, saved = self.ask("/api/settings", {"changes": {"claude.model": "opus"}, "based_on": view["version"]})
        self.assertEqual(status, 200, saved)
        status, back = self.ask("/api/settings/put-back", {"stamp": saved["history"][0]["stamp"], "based_on": saved["version"]})
        self.assertEqual(status, 200, back)
        self.assertEqual((WORKSPACE / identity.CONFIG).read_text(encoding="utf-8"), before)
        self.assertEqual(self.ask("/api/settings", {"changes": {}, "based_on": ""})[0], 400)

    def test_tasks_are_listed_and_an_unknown_kind_refused(self):
        status, view = self.ask("/api/tasks")
        self.assertEqual(status, 200)
        self.assertIn("checks", [k["id"] for k in view["kinds"]])
        self.assertIn("week", view["usage"])
        status, said = self.ask("/api/tasks/start", {"kind": "nothing"})
        self.assertEqual(status, 400)
        self.assertIn("no kind", said["error"])

    def test_the_guide_serves_its_pages_and_nothing_else(self):
        status, view = self.ask("/api/guide")
        self.assertEqual((status, view["pages"][0]["name"]), (200, "README"))
        self.assertEqual(self.ask("/api/guide/page?name=setup")[0], 200)
        self.assertEqual(self.ask("/api/guide/page?name=../CLAUDE")[0], 404)

    def test_the_workspace_tab_backs_up_and_puts_back(self):
        found = workspace.Workspace(WORKSPACE, "test")
        found.data.mkdir(exist_ok=True)
        with closing(sqlite3.connect(found.database_path)) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS t (v)")
            conn.commit()
        status, made = self.ask("/api/backup", {})
        self.assertEqual(status, 200, made)
        status, done = self.ask("/api/backup/restore", {"name": made["made"]["name"]})
        self.assertEqual(status, 200, done)
        self.assertEqual(done["restored"]["restored"], made["made"]["name"])
        self.assertEqual(self.ask("/api/restart", {})[0], 400)  # The code hasn't moved.
        self.assertEqual(self.ask("/api/workspace")[0], 200)

    def test_an_update_waits_for_a_running_task_and_restarts_after_answering(self):
        with mock.patch.object(workspace_tab, "busy", return_value="The checks"):
            status, said = self.ask("/api/update", {})
        self.assertEqual(status, 400)
        self.assertIn("The checks is going", said["error"])
        routes = web.Routes()
        workspace_tab.register(routes)
        httpd = mock.Mock(spec=web.DashboardServer)
        request = web.Request("/api/update", {}, {}, httpd)
        with mock.patch.object(workspace_tab, "busy", return_value=None), \
                mock.patch.object(update, "apply", return_value={"from": "a", "to": "b"}):
            answer = routes.endpoints[("POST", "/api/update")](request)
        self.assertTrue(answer["restarting"])
        request.after[0]()
        httpd.restart_soon.assert_called_once()
        with mock.patch.object(update, "moved", return_value={"from": "a", "to": "b"}):
            request = web.Request("/api/restart", {}, {}, httpd)
            self.assertTrue(routes.endpoints[("POST", "/api/restart")](request)["restarting"])


class Commands(unittest.TestCase):
    def test_doctor_lists_every_check(self):
        out, _, code = run_cli("doctor")
        self.assertIn(code, (0, 1))
        for label in ("Workspace", "Backups", "Settings", "Claude Code"):
            self.assertIn(label, out)

    def test_backup_makes_lists_and_puts_back(self):
        found = workspace.Workspace(WORKSPACE, "test")
        found.data.mkdir(exist_ok=True)
        with closing(sqlite3.connect(found.database_path)) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS t (v)")
            conn.commit()
        out, _, code = run_cli("backup")
        self.assertEqual(code, 0)
        name = out.split()[1].rstrip(".")
        out, _, _ = run_cli("backup", "--list")
        self.assertIn(name, out)
        out, _, code = run_cli("backup", "--restore", name)
        self.assertEqual(code, 0)
        self.assertIn(f"Put back {name}", out)
        _, err, code = run_cli("backup", "--restore", "nothing.db")
        self.assertEqual(code, 1)
        self.assertTrue(err)
        self.assertLessEqual(len(backup.copies(found)), 20)

    def test_stop_says_when_nothing_is_running(self):
        with mock.patch.object(launch, "listener", return_value=None):
            out, _, code = run_cli("stop", "--port", "8799")
        self.assertEqual(code, 0)
        self.assertIn("isn't running", out)

    def test_open_starts_nothing_when_one_answers(self):
        opened = []
        with mock.patch.object(launch, "answering", return_value=True), mock.patch.object(launch, "listener", return_value=4242), \
                mock.patch.object(launch, "is_dashboard", return_value=True):
            launch.open_dashboard(8799, lambda port: None, opened.append)
        self.assertTrue(opened[0].startswith("http://127.0.0.1:8799/?key="))

    def test_the_key_never_goes_to_a_program_that_only_looks_like_the_dashboard(self):
        opened = []
        with mock.patch.object(launch, "answering", return_value=True), mock.patch.object(launch, "listener", return_value=4242), \
                mock.patch.object(launch, "command_line", return_value="python fake.py") as said:
            with self.assertRaises(SystemExit):
                launch.open_dashboard(8799, lambda port: None, opened.append)
            self.assertEqual(opened, [])
            said.return_value = ""  # Another account's program, or one the system won't say anything about.
            for pid in (4242, None):
                with self.subTest(pid=pid), mock.patch.object(launch, "listener", return_value=pid):
                    launch.open_dashboard(8799, lambda port: None, opened.append)
                    self.assertEqual(opened.pop(), "http://127.0.0.1:8799/")

    def test_one_it_started_itself_gets_the_key(self):
        opened = []
        with mock.patch.object(launch, "answering", side_effect=[False, True]), mock.patch.object(launch, "listener", return_value=None), \
                mock.patch.object(launch, "start", return_value=mock.Mock(poll=lambda: None)):
            launch.open_dashboard(8799, lambda port: None, opened.append)
        self.assertTrue(opened[0].startswith("http://127.0.0.1:8799/?key="))

    def test_a_settings_file_that_wont_parse_is_said_plainly(self):
        with mock.patch.object(workspace.Workspace, "config", side_effect=tomllib.TOMLDecodeError("bad line")):
            for command in ("key", "stop", "open"):
                with self.subTest(command), self.assertRaises(SystemExit) as stopped:
                    cli.main([command])
                self.assertIn("workspace.toml", str(stopped.exception))

    def test_a_port_out_of_range_is_refused(self):
        for port in ("0", "65536", "x"):
            with self.subTest(port), contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
                cli.main(["key", "--port", port])
            self.assertEqual(stopped.exception.code, 2)

    def test_a_port_held_by_another_program_is_left_alone(self):
        with mock.patch.object(launch, "listener", return_value=4242), mock.patch.object(launch, "is_dashboard", return_value=False), \
                mock.patch.object(launch, "_stop") as stopped:
            with self.assertRaises(SystemExit):
                launch.stop_dashboard(8799)
            with mock.patch.object(launch, "answering", return_value=False), self.assertRaises(SystemExit):
                launch.open_dashboard(8799, lambda port: None, lambda url: None)
        stopped.assert_not_called()

    def test_nothing_answers_on_a_closed_port(self):
        self.assertFalse(launch.answering(1, timeout=0.5))
        self.assertEqual(launch.url(8790), "http://127.0.0.1:8790/")


class Tables(unittest.TestCase):
    TEXT = 'name = "x"\n\n[dashboard]\nport = 1\n\n[[rule]]\nname = "a"\n\n# about claude\n[claude]\nmodel = "opus"\n'

    def test_a_table_is_replaced_whole_and_its_neighbours_kept(self):
        changed = tomledit.replace_table(self.TEXT, "rule", '[[rule]]\nname = "b"\n')
        read = tomllib.loads(changed)
        self.assertEqual(read["rule"], [{"name": "b"}])
        self.assertEqual(read["claude"], {"model": "opus"})
        self.assertIn("# about claude", changed)
        added = tomledit.replace_table(self.TEXT, "extra", "[extra]\nx = 1\n")
        self.assertEqual(tomllib.loads(added)["extra"], {"x": 1})
        with self.assertRaises(tomledit.EditError):
            tomledit.replace_table(self.TEXT, "", "x = 1\n")
        with self.assertRaises(tomledit.EditError):
            tomledit.set_value(self.TEXT, "rule", "name", "c")

    def test_values_of_every_kind_are_written_as_toml(self):
        text = self.TEXT
        for key, value in (("s", 'quote " and \\ back'), ("n", 3), ("f", 1.5), ("b", True), ("l", ["a", "b"]),
                           ("multi", "line one\nline two")):
            with self.subTest(key):
                text = tomledit.set_value(text, "dashboard", key, value)
                self.assertEqual(tomllib.loads(text)["dashboard"][key], value)
        self.assertEqual(tomledit.get_text(text, "dashboard", "n"), "3")
        self.assertIsNone(tomledit.get_text(text, "dashboard", "none"))
        self.assertEqual(tomledit.delete_value(text, "dashboard", "none"), text)

    def test_a_list_edit_on_a_missing_key_sets_it(self):
        text = tomledit.edit_list(self.TEXT, "dashboard", "hosts", add=["a", "a", "b"])
        self.assertEqual(tomllib.loads(text)["dashboard"]["hosts"], ["a", "b"])
        text = tomledit.edit_list(text, "dashboard", "hosts", remove=["a"])
        self.assertEqual(tomllib.loads(text)["dashboard"]["hosts"], ["b"])
        with self.assertRaises(tomledit.EditError):
            tomledit.edit_list(self.TEXT, "dashboard", "port", add=["x"])


class Setup(unittest.TestCase):
    def test_a_workspace_made_by_init_is_used(self):
        folder = Path(tempfile.mkdtemp()) / "new"
        self.addCleanup(shutil.rmtree, folder.parent, True)
        out, _, code = run_cli("init", str(folder))
        self.assertEqual(code, 0)
        self.assertIn("Made a workspace", out)


if __name__ == "__main__":
    unittest.main()
