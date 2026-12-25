"""Every folder copied from upstream by tools/mirror.py is as it was copied, and the script copies only what it should."""
import contextlib
import io
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import CODE_ROOT

import mirror


class EveryMirrorHere(unittest.TestCase):
    def test_no_mirror_was_edited_here(self):
        for folder in mirror.mirrors(CODE_ROOT):
            with self.subTest(folder.relative_to(CODE_ROOT).as_posix()):
                self.assertEqual(mirror.problems(folder, CODE_ROOT), [])


def git(where, *args):
    subprocess.run(["git", "-C", str(where), *args], check=True, capture_output=True)


@unittest.skipUnless(shutil.which("git"), "git isn't installed")
class Script(unittest.TestCase):
    # The hash the upstream names its commits by. GitHub offers both, and a repository can't change its own later.
    HASH = "sha1"
    LENGTH = 40

    def setUp(self):
        self.base = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.base, True)
        patcher = mock.patch.dict(os.environ, {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                                               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.upstream = self.base / "upstream"
        (self.upstream / "tools" / "pkg").mkdir(parents=True)
        git(self.upstream, "init", "-q", "-b", "main", f"--object-format={self.HASH}")
        self.commit("__init__.py", "VERSION = 1\n")
        self.first = subprocess.run(["git", "-C", str(self.upstream), "rev-parse", "HEAD"], capture_output=True,
                                    text=True, check=True).stdout.strip()
        self.assertEqual(len(self.first), self.LENGTH)
        self.commit("__init__.py", "VERSION = 2\n")
        self.root = self.base / "here"
        self.root.mkdir()
        self.source = self.upstream.as_uri()

    def commit(self, name, text):
        (self.upstream / "tools" / "pkg" / name).write_text(text, encoding="utf-8")
        git(self.upstream, "add", "-A")
        git(self.upstream, "commit", "-q", "-m", f"Write {name}")

    def run_script(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = mirror.main(list(args), self.root)
        return code, out.getvalue() + err.getvalue()

    def test_a_copy_is_made_held_and_refreshed(self):
        code, said = self.run_script("vendor/pkg", "--from", self.source, "--path", "tools/pkg")
        self.assertEqual(code, 0, said)
        copy = self.root / "vendor" / "pkg"
        self.assertEqual((copy / "__init__.py").read_text(encoding="utf-8"), "VERSION = 2\n")
        self.assertEqual(mirror.mirrors(self.root), [copy])
        self.assertEqual(self.run_script("--check")[0], 0)
        code, said = self.run_script("vendor/pkg", "--commit", self.first[:8])
        self.assertEqual(code, 0, said)
        self.assertEqual((copy / "__init__.py").read_text(encoding="utf-8"), "VERSION = 1\n")
        self.assertEqual(mirror.recorded(copy)["commit"], self.first)
        code, said = self.run_script("--check")
        self.assertEqual(code, 0, said)
        self.assertIn("moved on", said)

    def test_a_repository_reached_through_a_link_is_still_itself(self):
        link = self.base / "link"
        try:
            link.symlink_to(self.root, target_is_directory=True)
        except OSError as why:
            self.skipTest(f"this system refuses a link: {why}")
        self.root = link
        code, said = self.run_script("vendor/pkg", "--from", self.source, "--path", "tools/pkg")
        self.assertEqual(code, 0, said)
        self.assertEqual(self.run_script("--check")[0], 0)
        self.assertEqual(self.run_script("../outside", "--from", self.source, "--path", "tools/pkg")[0], 2)

    @unittest.skipIf(os.name == "nt", "a source by its path starts with a slash")
    def test_an_upstream_by_its_path_is_copied_not_linked(self):
        # Git shares a path's own object files with a clone, unless told not to, and deleting the clone could change them.
        with tempfile.TemporaryDirectory() as scratch:
            self.assertEqual(len(mirror.fetch(str(self.upstream), Path(scratch))), 2)
            shared = [found for found in (self.upstream / ".git" / "objects").rglob("*") if found.is_file() and found.stat().st_nlink > 1]
        self.assertEqual(shared, [])

    def test_an_edit_here_fails_and_isnt_written_over(self):
        self.run_script("vendor/pkg", "--from", self.source, "--path", "tools/pkg")
        copy = self.root / "vendor" / "pkg"
        (copy / "__init__.py").write_text("VERSION = 99\n", encoding="utf-8")
        self.assertTrue(mirror.problems(copy, self.root))
        self.assertEqual(self.run_script("--check", "--offline")[0], 1)
        code, said = self.run_script("vendor/pkg")
        self.assertEqual(code, 1)
        self.assertIn("Carry the change upstream", said)
        self.assertEqual(self.run_script("vendor/pkg", "--force")[0], 0)
        self.assertEqual(mirror.problems(copy, self.root), [])

    def test_a_crlf_checkout_has_the_same_digest(self):
        self.assertEqual(mirror.digest({"a": b"x\r\ny\r\n"}), mirror.digest({"a": b"x\ny\n"}))
        self.assertNotEqual(mirror.digest({"a": b"x"}), mirror.digest({"b": b"x"}))

    def test_refuses_what_it_cant_copy_safely(self):
        for args in (("../outside", "--from", self.source, "--path", "tools/pkg"),
                     ("vendor/pkg", "--from", self.source, "--path", "tools/nothing"),
                     ("vendor/pkg", "--from", self.source, "--path", "tools/pkg", "--commit", "abc")):
            with self.subTest(args):
                self.assertEqual(self.run_script(*args)[0], 2)
        (self.root / "mine").mkdir()
        (self.root / "mine" / "keep.py").write_text("x", encoding="utf-8")
        self.assertEqual(self.run_script("mine", "--from", self.source, "--path", "tools/pkg")[0], 2)
        self.assertTrue((self.root / "mine" / "keep.py").exists())


class ScriptFromSha256(Script):
    """All of it again, from an upstream that names its commits by SHA-256."""
    HASH = "sha256"
    LENGTH = 64


if __name__ == "__main__":
    unittest.main()
