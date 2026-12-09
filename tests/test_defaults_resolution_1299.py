"""Row 1735 AP2 (from row 1299 AP18): the defaults rule, a server rule. A project value wins; a value equal to the default counts as
following it; Reset on a project writes the default back. One default, no override table. Fictional data only.

Run: python3 dev/run_tests.py test_defaults_resolution_1299
"""
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from _paths import SRC  # noqa: F401
from clark import defaults_rule as rule, projects_overview as po
from clark.store import open_store

NOW = datetime(2026, 11, 20, 1, 30, tzinfo=timezone(timedelta(hours=4)))


class DefaultsResolution(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="clark-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def make(self):
        s = open_store(self.dir / "clark.db", onedrive_roots=[])
        self.addCleanup(s.close)
        with s.step("dashboard", "Fictional Person", place="menu") as st:
            st.update("install_defaults", "1", {"review_days": 21, "brand": "acme"})
            st.create("projects", {"code": "AAA", "name": "Alpha", "health": "On track", "review_after_days": 21, "brand": "acme"})
            st.create("projects", {"code": "BBB", "name": "Beta", "health": "On track", "review_after_days": 30, "brand": "generic"})
        return s

    def test_project_wins_equal_follows_reset_writes_default(self):
        # the pure rule
        self.assertTrue(rule.follows(21, 21))
        self.assertFalse(rule.follows(30, 21))
        self.assertEqual(rule.value(30, 21), 30, "a project value wins")
        self.assertEqual(rule.value(None, 21), 21, "no project value: the default")
        self.assertEqual(rule.reset_value(21), 21, "Reset writes the default value back")
        # through the store: the overview counts a value equal to the default as following it
        s = self.make()
        self.assertEqual((s.default_brand(), s.default_review_days()), ("acme", 21))
        rows = {r["code"]: r for r in po.ProjectsOverview(self.dir / "clark.db", [], now=lambda: NOW).read()[1]["projects"]}
        self.assertEqual((rows["AAA"]["review_override"], rows["AAA"]["brand_override"]), (False, False), "equal to the default follows it")
        self.assertEqual((rows["BBB"]["review_override"], rows["BBB"]["brand_override"]), (True, True), "a different value overrides")
        # Reset writes the default back (the value stays on the project, no override table)
        rule.reset(s, "BBB", "review_after_days")
        rule.reset(s, "BBB", "brand")
        self.assertEqual((s.read("projects", ref="BBB")["review_after_days"], s.read("projects", ref="BBB")["brand"]), (21, "acme"))
        rows = {r["code"]: r for r in po.ProjectsOverview(self.dir / "clark.db", [], now=lambda: NOW).read()[1]["projects"]}
        self.assertEqual((rows["BBB"]["review_override"], rows["BBB"]["brand_override"]), (False, False), "after Reset it follows the default")
        self.assertEqual(s.con.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name LIKE '%override%'").fetchone()[0], 0)
        with self.assertRaises(ValueError):
            rule.reset(s, "BBB", "health")


if __name__ == "__main__":
    unittest.main()
