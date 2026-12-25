"""The settings: the keys they may hold, editing one without touching the rest of the file, and putting a save back."""
import re
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path

from support import CODE_ROOT

from headframe import history, identity, settings, tomledit, workspace


class Review(unittest.TestCase):
    def test_a_misspelled_key_is_named_with_the_nearest(self):
        warnings, errors = settings.review({"dashbord": {"port": 1}, "dashboard": {"prot": 1}})
        self.assertEqual(errors, [])
        self.assertIn("did you mean dashboard?", warnings[0])
        self.assertIn("[dashboard] prot isn't a setting", warnings[1])
        self.assertIn("did you mean port?", warnings[1])

    def test_a_value_of_the_wrong_kind_is_an_error(self):
        for config in ({"dashboard": {"port": "8790"}}, {"dashboard": {"port": 0}}, {"dashboard": {"port": True}},
                       {"dashboard": {"allowed_hosts": "pc"}}, {"dashboard": 3}, {"name": 1}):
            with self.subTest(config):
                self.assertTrue(settings.review(config)[1])
        self.assertEqual(settings.review({"dashboard": {"port": 8790, "allowed_hosts": ["pc"]}}), ([], []))

    def test_a_strict_table_makes_an_unknown_key_an_error(self):
        settings.STRICT_TABLES.add(("dashboard",))
        self.addCleanup(settings.STRICT_TABLES.discard, ("dashboard",))
        self.assertTrue(settings.review({"dashboard": {"prot": 1}})[1])

    def test_the_example_documents_every_setting_and_passes(self):
        text = (CODE_ROOT / "example" / identity.CONFIG).read_text(encoding="utf-8")
        self.assertEqual(settings.review(tomllib.loads(text)), ([], []))
        table, written = (), set()
        for line in text.splitlines():
            header = re.fullmatch(r"\[([\w.]+)\]", line.strip())
            key = re.match(r"#?\s*(\w+)\s*=", line)
            if header:
                table = tuple(header[1].split("."))
            elif key:
                written.add((*table, key[1]))
        self.assertEqual(written, set(settings.paths()))

    def test_every_field_of_every_section_is_a_setting(self):
        for found in settings.SECTIONS.values():
            for field in found.fields:
                with self.subTest(field.path):
                    settings.kind_of(field.path)
        with self.assertRaises(ValueError):
            settings.section(settings.Section("x", "X", (settings.Field(("dashboard", "nope"), "Nope"),)))


class Edit(unittest.TestCase):
    TEXT = '# Mine\nname = "Mine"  # kept\n\n[dashboard]\n# port = 8790\nallowed_hosts = [\n  "a",  # first\n]\n'

    def test_one_value_changes_and_every_comment_stays(self):
        changed = tomledit.set_value(self.TEXT, "dashboard", "port", 9000)
        self.assertIn("port = 9000", changed)
        self.assertNotIn("# port = 8790", changed)
        self.assertIn('name = "Mine"  # kept', changed)
        self.assertEqual(tomllib.loads(changed)["dashboard"]["port"], 9000)

    def test_a_list_keeps_its_shape(self):
        changed = tomledit.edit_list(self.TEXT, "dashboard", "allowed_hosts", add=["b"])
        self.assertIn('"a",  # first', changed)
        self.assertEqual(tomllib.loads(changed)["dashboard"]["allowed_hosts"], ["a", "b"])
        self.assertEqual(tomllib.loads(tomledit.delete_value(changed, "dashboard", "allowed_hosts"))["dashboard"], {})

    def test_a_new_table_goes_at_the_end(self):
        changed = tomledit.set_value(self.TEXT, "claude", "model", "opus")
        self.assertTrue(changed.startswith(self.TEXT))
        self.assertEqual(tomllib.loads(changed)["claude"], {"model": "opus"})


class Saves(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / identity.CONFIG).write_text(Edit.TEXT, encoding="utf-8")
        self.found = workspace.Workspace(folder, "test")

    def test_a_save_keeps_the_earlier_text_and_can_be_put_back(self):
        before = settings.view(self.found)
        after = settings.save(self.found, {"dashboard.port": "9000", "claude.model": "opus"}, before["version"])
        values = {f["path"]: f["value"] for s in after["sections"] for f in s["fields"]}
        self.assertEqual((values["dashboard.port"], values["claude.model"]), (9000, "opus"))
        self.assertIn("# Mine", history.read(self.found, identity.CONFIG))
        self.assertEqual(len(after["history"]), 1)
        stamp = after["history"][0]["stamp"]
        back = settings.put_back(self.found, stamp, after["version"])
        self.assertEqual(history.read(self.found, identity.CONFIG), Edit.TEXT)
        self.assertEqual(len(back["history"]), 2)

    def test_a_stale_form_or_a_wrong_value_saves_nothing(self):
        version = settings.view(self.found)["version"]
        with self.assertRaisesRegex(ValueError, "changed since"):
            settings.save(self.found, {"dashboard.port": 9000}, "old")
        with self.assertRaisesRegex(ValueError, "must be"):
            settings.save(self.found, {"dashboard.port": "many"}, version)
        with self.assertRaisesRegex(ValueError, "isn't a setting"):
            settings.save(self.found, {"dashboard.nope": 1}, version)
        self.assertEqual(history.read(self.found, identity.CONFIG), Edit.TEXT)
        self.assertEqual(history.history(self.found), [])

    def test_a_list_from_a_form_is_one_a_line_and_empty_unsets(self):
        version = settings.view(self.found)["version"]
        view = settings.save(self.found, {"dashboard.allowed_hosts": "pc\n\n phone \n"}, version)
        self.assertEqual(self.found.config()["dashboard"]["allowed_hosts"], ["pc", "phone"])
        settings.save(self.found, {"dashboard.allowed_hosts": ""}, view["version"])
        self.assertNotIn("allowed_hosts", self.found.config()["dashboard"])

    def test_only_listed_files_and_never_the_example(self):
        with self.assertRaises(ValueError):
            history.write(self.found, {"../elsewhere.txt": "x"}, {"../elsewhere.txt": history.version("")}, "")
        example = workspace.Workspace(workspace.EXAMPLE_ROOT)
        with self.assertRaisesRegex(ValueError, "example"):
            settings.save(example, {"dashboard.port": 9000}, settings.view(example)["version"])
        with self.assertRaises(ValueError):
            history.kept(self.found, identity.CONFIG, "../../x")

    def test_old_saves_are_pruned(self):
        version = settings.view(self.found)["version"]
        for port in range(history.HISTORY_KEEP + 3):
            version = settings.save(self.found, {"dashboard.port": 1000 + port}, version)["version"]
        kept = [entry for entry in history.history(self.found) if entry["kept"]]
        self.assertEqual(len(kept), history.HISTORY_KEEP)


if __name__ == "__main__":
    unittest.main()
