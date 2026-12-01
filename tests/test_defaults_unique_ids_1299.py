"""Row 1299 AP17+19-21: no id on the Defaults page is also an id on the Reports (ReviewDays) or Essentials page, because Settings search
shows every page at once. Text scan of the sources; Defaults draws CopyFolder with its own id start (idBase).
Run: python3 dev/run_tests.py test_defaults_unique_ids_1299"""
import re
import unittest

from _paths import SRC

EDIT = SRC / "clark" / "page" / "src" / "edit"
ID = re.compile(r'\bid=(?:"([^"{}]+)"|\{`([^`]+)`\})')


def ids(name):
    return {a or b for a, b in ID.findall((EDIT / name).read_text(encoding="utf-8"))}


class DefaultsUniqueIds(unittest.TestCase):
    def test_no_defaults_id_is_on_another_page(self):
        mine = ids("Defaults.jsx")
        self.assertTrue(mine, "Defaults.jsx has ids")
        for other in ("ReviewDays.jsx", "Essentials.jsx"):
            self.assertEqual(mine & ids(other), set(), other)

    def test_copy_folder_ids_start_with_the_defaults_own_word(self):
        text = (EDIT / "Defaults.jsx").read_text(encoding="utf-8")
        self.assertIn('idBase="defaults-safety"', text)
        self.assertIn('id="defaults-safety-copy-box"', text)
        self.assertNotIn('"ess-safety', text)
        self.assertNotIn('id="review-days', text)

    def test_every_label_and_description_points_at_an_id_on_the_page(self):
        text = (EDIT / "Defaults.jsx").read_text(encoding="utf-8")
        self.assertIn('aria-describedby="defaults-review-days-line"', text)
        self.assertIn('helpId="defaults-review-days-line"', text)
        self.assertNotIn('<SettingRow id="defaults-brand"', text)   # the Brand value is a span, not a control: no label points at it


if __name__ == "__main__":
    unittest.main()
