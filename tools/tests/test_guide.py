"""The guide in docs/: its pages in the index's order, and nothing else served by name."""
import re
import unittest

import support  # noqa: F401  Before anything from headframe.

from headframe import guide


class Guide(unittest.TestCase):
    def test_the_index_comes_first_then_the_pages_it_links(self):
        names = [page["name"] for page in guide.pages()]
        self.assertEqual(names[:2], ["README", "setup"])
        self.assertEqual(sorted(names), sorted(path.stem for path in guide.DOCS.glob("*.md")))

    def test_every_link_between_pages_finds_one(self):
        names = {page["name"] for page in guide.pages()}
        for name in names:
            for linked in re.findall(r"\]\(([^)#]+)\.md", guide.page(name)["text"]):
                with self.subTest(name=name, linked=linked):
                    self.assertTrue(linked == "../README" or linked in names)

    def test_only_a_page_of_the_guide_is_read(self):
        for name in ("../README", "CON", "setup.md", "", "Setup", "nothing"):
            with self.subTest(name), self.assertRaises(KeyError):
                guide.page(name)
        self.assertEqual(guide.page("setup")["title"], "Setting up")

    def test_the_view_says_the_version(self):
        view = guide.view()
        self.assertIn("version", view)
        self.assertTrue(view["pages"])


if __name__ == "__main__":
    unittest.main()
