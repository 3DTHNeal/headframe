"""Tests for making a new project from the template."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from support import CODE_ROOT

import new_project

# The files written fresh for the new project say where it came from.
MAY_NAME_THE_TEMPLATE = {"README.md", "CHANGELOG.md", "THIRD_PARTY_NOTICES.md"}


class Make(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.dest = Path(self.tmp.name).resolve() / "drillcore"

    def test_the_new_project_carries_its_own_name_everywhere(self):
        files = new_project.make("Drillcore", self.dest, port=8801)
        self.assertIn("tools/drillcore/identity.py", files)
        self.assertIn("tools/drillcore.py", files)
        self.assertNotIn("tools/new_project.py", files)
        self.assertNotIn("tools/tests/test_new_project.py", files)
        for relative in files:
            self.assertNotIn("headframe", relative.lower())
            blob = (self.dest / relative).read_bytes()
            if relative in MAY_NAME_THE_TEMPLATE or b"\0" in blob or blob.startswith(b"%PDF"):
                continue
            with self.subTest(relative):
                self.assertNotIn("headframe", blob.decode("utf-8").lower())
        identity = (self.dest / "tools" / "drillcore" / "identity.py").read_text(encoding="utf-8")
        for line in ('NAME = "Drillcore"', 'SLUG = "drillcore"', 'HOME_VARIABLE = "DRILLCORE_HOME"',
                     'HOME_POINTER = ".drillcore-home"', 'DATABASE = "drillcore.db"', "PORT = 8801"):
            self.assertIn(line, identity)

    def test_the_port_is_set_whatever_the_line_endings(self):
        for ending in ("\n", "\r\n"):
            with self.subTest(ending=ending):
                text = ending.join(['NAME = "Headframe"', "PORT = 8790", ""])
                self.assertEqual(new_project.with_port(text, 8801, "identity.py"), ending.join(['NAME = "Headframe"', "PORT = 8801", ""]))
        with self.assertRaises(SystemExit) as stopped:
            new_project.with_port('NAME = "Headframe"\n', 8801, "identity.py")
        self.assertIn("Couldn't set the port", str(stopped.exception))

    def test_its_configuration_no_longer_lists_this_script(self):
        new_project.make("Drillcore", self.dest)
        text = (self.dest / "pyproject.toml").read_text(encoding="utf-8")
        self.assertNotIn("new_project", text)
        project = tomllib.loads(text)
        self.assertEqual(project["tool"]["mypy"]["files"], ["tools/drillcore", "tools/check_public.py", "tools/changelog.py", "tools/ci_passed.py", "tools/mirror.py"])
        self.assertEqual(project["tool"]["ruff"]["lint"]["isort"]["known-first-party"], ["drillcore", "check_public", "changelog", "ci_passed", "mirror"])

    def test_it_starts_with_a_readme_and_a_changelog_of_its_own(self):
        new_project.make("Core Shed", self.dest, slug="coreshed")
        self.assertTrue((self.dest / "README.md").read_text(encoding="utf-8").startswith("# Core Shed\n"))
        changelog = (self.dest / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("## [Unreleased]", changelog)
        self.assertNotIn("new_project", changelog)
        self.assertEqual([p.name for p in (self.dest / "changelog.d").iterdir()], ["README.md"])
        self.assertTrue((self.dest / "tools" / "coreshed" / "cli.py").is_file())

    def test_it_carries_neither_the_templates_license_nor_its_failure_entries(self):
        # The license holds the template's author and year, and a failure logged here isn't the new project's.
        made = ("failures.d/a-branch-of-the-template.md", "changelog.d/a-branch-of-the-template.md")
        with mock.patch.object(new_project, "template_files", return_value=[*new_project.template_files(), *made]):
            files = new_project.make("Drillcore", self.dest)
        self.assertTrue((CODE_ROOT / "LICENSE").is_file())
        self.assertFalse({"LICENSE", "SECURITY.md"} & set(files))
        notices = (self.dest / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
        self.assertIn((CODE_ROOT / "LICENSE").read_text(encoding="utf-8").strip(), notices)
        self.assertEqual([name for name in files if name.startswith("failures.d/")], ["failures.d/README.md"])
        self.assertEqual([name for name in files if name.startswith("changelog.d/")], ["changelog.d/README.md"])

    def test_without_the_templates_license_nothing_is_written(self):
        with mock.patch.object(new_project, "LICENSE", CODE_ROOT / "no-such-license"), self.assertRaises(SystemExit) as stopped:
            new_project.make("Drillcore", self.dest)
        self.assertIn("LICENSE", str(stopped.exception))
        self.assertFalse(self.dest.exists())

    @unittest.skipUnless(os.name == "posix", "Windows files carry no executable bit")
    def test_a_file_keeps_its_executable_bit(self):
        # Without it git skips the pre-push hook on Linux and macOS with only a hint, and the privacy check never runs.
        new_project.make("Drillcore", self.dest)
        for name in (".githooks/pre-push", "tools/check_public.py", "tools/drillcore/identity.py"):
            with self.subTest(name):
                template = CODE_ROOT / name.replace("drillcore", "headframe")
                self.assertEqual(bool((self.dest / name).stat().st_mode & 0o100), bool(template.stat().st_mode & 0o100))
        self.assertTrue((self.dest / ".githooks" / "pre-push").stat().st_mode & 0o100)

    def test_the_printed_steps_leave_git_running_the_hook(self):
        # On Windows too, where the bit can only be set in git.
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["new_project.py", "Drillcore", str(self.dest)]), contextlib.redirect_stdout(out):
            new_project.main()
        (self.dest / ".githooks" / "pre-push").chmod(0o644)
        steps = [line.strip() for line in out.getvalue().splitlines() if line.startswith("  git ")]
        self.assertTrue(steps)
        for step in steps:
            subprocess.run(step.split(), cwd=self.dest, check=True, capture_output=True)
        listed = subprocess.run(["git", "ls-files", "-s", "--", ".githooks/pre-push"], cwd=self.dest, capture_output=True, text=True, check=True)
        self.assertTrue(listed.stdout.startswith("100755 "), listed.stdout)
        path = subprocess.run(["git", "config", "core.hooksPath"], cwd=self.dest, capture_output=True, text=True, check=True)
        self.assertEqual(path.stdout.strip(), ".githooks")

    def test_the_new_project_runs(self):
        new_project.make("Drillcore", self.dest)
        done = subprocess.run([sys.executable, str(self.dest / "tools" / "drillcore.py"), "--version"],
                              capture_output=True, text=True, cwd=self.dest)
        self.assertEqual((done.stdout.strip(), done.returncode), ("drillcore 0.1.0", 0), done.stderr)
        where = subprocess.run([sys.executable, str(self.dest / "tools" / "drillcore.py"), "where"],
                               capture_output=True, text=True, cwd=self.dest, env=self.without_a_workspace())
        self.assertEqual(where.stdout.strip(), str(self.dest / "example"), where.stderr)

    @staticmethod
    def without_a_workspace() -> dict[str, str]:
        """The environment without anything that names the new project's workspace, on a machine that really uses it."""
        return {name: value for name, value in os.environ.items() if name != "DRILLCORE_HOME"}

    def test_refuses_what_would_overwrite_or_confuse(self):
        self.dest.mkdir(parents=True)
        (self.dest / "kept.txt").write_text("mine", encoding="utf-8")
        for name, dest, slug, says in (("Drillcore", self.dest, "", "already has something"),
                                       ("Headframe", self.dest.parent / "other", "", "template's own name"),
                                       ("9 Lives", self.dest.parent / "other", "", "can't be a package name"),
                                       ("Class", self.dest.parent / "other", "", "can't be a package name"),
                                       ("Json", self.dest.parent / "other", "", "can't be a package name"),
                                       ('Say "Hi"', self.dest.parent / "other", "", "can't be a project's name"),
                                       ("Back\\slash", self.dest.parent / "other", "", "can't be a project's name"),
                                       ("Two\nLines", self.dest.parent / "other", "", "can't be a project's name"),
                                       ("\u00dcber Shed", self.dest.parent / "other", "", "can't be a project's name"),
                                       ("Mirror", self.dest.parent / "other", "", "already has a file"),
                                       ("Tests", self.dest.parent / "other", "", "already has a file"),
                                       ("Workspace", self.dest.parent / "other", "", "already has a file"),
                                       ("My headframe", self.dest.parent / "other", "mine", "template's own name"),
                                       ("Drillcore", CODE_ROOT / "example" / "inner", "", "inside the template")):
            with self.subTest(says), self.assertRaises(SystemExit) as stopped:
                new_project.make(name, dest, slug)
            self.assertIn(says, str(stopped.exception))
        self.assertEqual((self.dest / "kept.txt").read_text(encoding="utf-8"), "mine")

    def test_a_port_out_of_range_is_refused(self):
        for port in (0, 99999):
            with self.subTest(port), self.assertRaises(SystemExit):
                new_project.make("Drillcore", self.dest, port=port)
            self.assertFalse(self.dest.exists())

    def test_a_package_name_with_an_underscore_still_has_a_hook_git_can_configure(self):
        # Git allows no underscore in the first part of a setting's name.
        new_project.make("Core Log", self.dest, slug="core_log")
        hook = (self.dest / ".githooks" / "pre-push").read_text(encoding="utf-8")
        self.assertIn("git config core-log.denylist", hook)
        self.assertNotRegex(hook, r"core_log\.(denylist|python)")

    def test_what_git_ignores_is_never_copied(self):
        listed = new_project.template_files()
        self.assertIn("tools/headframe/identity.py", listed)
        self.assertFalse([name for name in listed if name.startswith((".venv/", ".git/")) or "__pycache__" in name])


if __name__ == "__main__":
    unittest.main()
