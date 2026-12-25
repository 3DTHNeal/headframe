"""Copies of the database, and putting one back."""
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

import support  # noqa: F401  Before anything from headframe.

from headframe import backup, workspace


class Copies(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder, True)
        (self.folder / "data").mkdir()
        self.found = workspace.Workspace(self.folder, "test")
        self.write("first")

    def write(self, value):
        with closing(sqlite3.connect(self.found.database_path)) as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS t (v TEXT)")
            conn.execute("DELETE FROM t")
            conn.execute("INSERT INTO t VALUES (?)", (value,))
            conn.commit()

    def read(self):
        with closing(sqlite3.connect(self.found.database_path)) as conn:
            return conn.execute("SELECT v FROM t").fetchone()[0]

    def test_a_copy_is_whole_and_listed(self):
        made = backup.make(self.found)
        self.assertRegex(made["name"], backup.NAME)
        self.assertEqual([copy["name"] for copy in backup.copies(self.found)], [made["name"]])
        self.assertTrue(backup.is_fresh(self.found))
        self.assertFalse(list((self.folder / backup.FOLDER).glob("*.partial")))

    def test_only_the_newest_of_each_kind_are_kept(self):
        for _ in range(backup.KEEP[""] + 2):
            backup.make(self.found)
        auto = backup.make(self.found, "auto")
        kinds = [copy["kind"] for copy in backup.copies(self.found)]
        self.assertEqual(kinds.count(""), backup.KEEP[""])
        self.assertIn(auto["name"], [copy["name"] for copy in backup.copies(self.found)])
        with self.assertRaises(ValueError):
            backup.make(self.found, "weekly")

    def test_putting_one_back_keeps_what_it_replaced(self):
        made = backup.make(self.found)
        self.write("second")
        done = backup.restore(self.found, made["name"])
        self.assertEqual(self.read(), "first")
        self.assertEqual(done["saved_first"]["kind"], "auto")
        backup.restore(self.found, done["saved_first"]["name"])
        self.assertEqual(self.read(), "second")

    def test_a_damaged_database_is_set_aside_and_a_damaged_copy_refused(self):
        made = backup.make(self.found)
        self.found.database_path.write_bytes(b"not a database at all" * 100)
        done = backup.restore(self.found, made["name"])
        self.assertTrue(done["set_aside"])
        self.assertEqual(self.read(), "first")
        (self.folder / backup.FOLDER / made["name"]).write_bytes(b"garbage" * 100)
        with self.assertRaises(ValueError):
            backup.restore(self.found, made["name"])
        self.found.database_path.write_bytes(b"garbage" * 100)
        with self.assertRaisesRegex(ValueError, "Nothing was changed|damaged"):
            backup.make(self.found)

    def test_refuses_what_isnt_a_copy_or_while_something_runs(self):
        made = backup.make(self.found)
        for name in ("", "../data/headframe.db", "other.db"):
            with self.subTest(name), self.assertRaises(ValueError):
                backup.restore(self.found, name)
        with self.assertRaisesRegex(ValueError, "A sweep is going"):
            backup.restore(self.found, made["name"], busy=lambda: "A sweep")

    def test_the_example_has_nothing_to_back_up(self):
        example = workspace.Workspace(workspace.EXAMPLE_ROOT)
        with self.assertRaises(ValueError):
            backup.make(example)
        self.assertFalse(backup.daily(example))

    def test_a_daily_copy_only_when_the_newest_is_old(self):
        self.assertTrue(backup.daily(self.found))
        self.assertFalse(backup.daily(self.found))
        later = datetime.now(UTC) + timedelta(hours=backup.DAILY_HOURS + 1)
        self.assertTrue(backup.daily(self.found, later))
        self.assertEqual([copy["kind"] for copy in backup.copies(self.found)], ["daily", "daily"])


if __name__ == "__main__":
    unittest.main()
