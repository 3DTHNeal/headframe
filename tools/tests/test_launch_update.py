"""Starting, finding and stopping the dashboard, and updating the code it runs."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import WORKSPACE

from headframe import identity, launch, update, web, workspace
from headframe.tabs import workspace as workspace_tab


class Launch(unittest.TestCase):
    def test_only_this_tools_serve_counts_as_the_dashboard(self):
        slug = identity.SLUG
        for line in (f"python tools/{slug}.py serve --port 1", f"/usr/bin/{slug} serve", f"python -m {slug} serve",
                     f'"C:\\x\\{slug}.exe" serve'):
            with self.subTest(line):
                self.assertTrue(launch.SERVE.search(line))
        for line in (f"python tools/{slug}.py where", f"python tools/not{slug}.py serve", "python other.py serve"):
            with self.subTest(line):
                self.assertFalse(launch.SERVE.search(line))

    def test_the_port_comes_from_the_settings(self):
        self.assertEqual(launch.dashboard_port({}), identity.PORT)
        self.assertEqual(launch.dashboard_port({"dashboard": {"port": 9000}}), 9000)
        for wrong in (0, 70000, "9000", True):
            with self.subTest(wrong), self.assertRaises(SystemExit):
                launch.dashboard_port({"dashboard": {"port": wrong}})

    def test_netstat_names_the_listener(self):
        text = "  TCP    127.0.0.1:8790     0.0.0.0:0      LISTENING       4242\n  TCP    127.0.0.1:8790  127.0.0.1:5  ESTABLISHED  7"
        self.assertEqual(launch.netstat_listener(text, 8790), 4242)
        self.assertIsNone(launch.netstat_listener(text, 8791))

    def test_a_new_dashboard_starts_on_the_workspace_setup_made(self):
        args, env = launch._serve_command(8790, WORKSPACE)
        self.assertEqual(args[-3:], ["serve", "--port", "8790"])
        self.assertEqual(env[identity.HOME_VARIABLE], str(WORKSPACE))


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


@unittest.skipUnless(shutil.which("git"), "git isn't installed")
class Update(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        self.upstream, self.clone = self.root / "upstream", self.root / "clone"
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@example.com"}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.upstream.mkdir()
        git(self.upstream, "init", "-q", "-b", "main")
        self.commit(self.upstream, "a.txt", "one", "First")
        subprocess.run(["git", "clone", "-q", str(self.upstream), str(self.clone)], check=True)
        update.forget()
        self.addCleanup(update.forget)

    def commit(self, repo, name, text, subject):
        (repo / name).write_text(text, encoding="utf-8")
        git(repo, "add", name)
        git(repo, "commit", "-q", "-m", subject)

    def test_behind_is_counted_and_moved_forward(self):
        self.assertFalse(update.check(self.clone, fresh=True)["available"])
        self.commit(self.upstream, "a.txt", "two", "Second")
        found = update.check(self.clone, fresh=True)
        self.assertEqual((found["available"], found["behind"], found["changes"]), (True, 1, ["Second"]))
        update.remember_start(self.clone)
        done = update.apply(self.clone)
        self.assertEqual(done["behind"], 1)
        self.assertEqual((self.clone / "a.txt").read_text(encoding="utf-8"), "two")
        self.assertEqual(update.moved(self.clone)["to"], done["to"])

    def test_edits_of_your_own_are_never_updated_over(self):
        self.commit(self.upstream, "a.txt", "two", "Second")
        (self.clone / "a.txt").write_text("mine", encoding="utf-8")
        found = update.check(self.clone, fresh=True)
        self.assertIn("edits of your own", found["why_not"])
        with self.assertRaisesRegex(ValueError, "edits of your own"):
            update.apply(self.clone)
        self.assertEqual((self.clone / "a.txt").read_text(encoding="utf-8"), "mine")

    def test_a_folder_that_isnt_a_clone_says_so(self):
        self.assertIn("downloaded rather than cloned", update.why_cant(self.root))


class Setup(unittest.TestCase):
    def test_setup_makes_a_workspace_points_at_it_and_restarts_after_answering(self):
        routes = web.Routes()
        workspace_tab.register(routes)
        folder = Path(tempfile.mkdtemp()) / "mine"
        self.addCleanup(shutil.rmtree, folder.parent, True)
        server = mock.Mock(spec=web.DashboardServer)
        request = web.Request("/api/workspace/setup", {}, {"folder": str(folder)}, server)
        with mock.patch.object(workspace_tab, "_found", return_value=workspace.Workspace(workspace.EXAMPLE_ROOT)), \
                mock.patch.object(workspace, "point_at") as pointed:
            answer = routes.endpoints[("POST", "/api/workspace/setup")](request)
        self.assertTrue((folder / identity.CONFIG).is_file())
        pointed.assert_called_once_with(folder.resolve())
        self.assertTrue(answer["restarting"])
        server.restart_soon.assert_not_called()
        for then in request.after:
            then()
        server.restart_soon.assert_called_once_with(folder.resolve())

    def test_setup_is_refused_once_a_workspace_is_in_use(self):
        routes = web.Routes()
        workspace_tab.register(routes)
        with self.assertRaises(ValueError):
            routes.endpoints[("POST", "/api/workspace/setup")](web.Request("/", {}, {"folder": str(WORKSPACE)}))

    def test_the_view_has_every_part_the_page_draws(self):
        view = workspace_tab.view()
        self.assertEqual(view["workspace"], str(WORKSPACE))
        for part in ("backup", "moved", "doctor"):
            self.assertIn(part, view)
        with mock.patch.object(update, "check", return_value={"available": False, "current": "abc"}) as asked:
            self.assertEqual(workspace_tab.updates()["current"], "abc")
        asked.assert_called_once()

    def test_check_updates_false_means_github_is_never_asked(self):
        found = workspace.Workspace(WORKSPACE, "test")
        with mock.patch.object(workspace.Workspace, "config", return_value={"dashboard": {"check_updates": False}}), \
                mock.patch.object(workspace_tab, "_found", return_value=found), \
                mock.patch.object(update, "check") as asked:
            self.assertIn("check_updates = false", workspace_tab.updates()["error"])
        asked.assert_not_called()


if __name__ == "__main__":
    unittest.main()
