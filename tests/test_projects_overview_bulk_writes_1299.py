"""Row 1706 AP16: what ProjectsOverview.change writes for the asking, defaults and copy actions, and its two store refusals (not_ready, cant_save). No browser. A real store file, sample data only.

Run: python3 dev/run_tests.py test_projects_overview_bulk_writes_1299
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _paths import SRC  # noqa: F401

from clark import platform as pl, projects_overview as po
from clark.store import Invalid, open_store


class Writes(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(pl, "system", return_value=pl.MAC)      # the never-read list is built for macOS only
        patch.start()
        self.addCleanup(patch.stop)
        self.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="clark-test-")))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.db = self.d / "clark.db"
        self.store = open_store(self.db, onedrive_roots=[])
        self.addCleanup(self.store.close)
        with self.store.step("dashboard", "tester", place="menu") as st:
            st.create("projects", {"code": "AAA", "name": "Sample AAA", "review_after_days": 14})
            st.create("projects", {"code": "BBB", "name": "Sample BBB", "review_after_days": 21, "brand": "other", "ask_off": 1})
            st.create("projects", {"code": "SRC", "name": "Sample SRC", "review_after_days": 60, "brand": "other", "ask_off": 1})
            st.create("source_folders", {"project": "SRC", "path": "/s/one", "sort_order": 0})
            st.create("source_folders", {"project": "BBB", "path": "/s/stale", "sort_order": 0})
        self.svc = po.ProjectsOverview(self.db, [], backups=self.d / "b", by_user=lambda: "tester")

    def row(self, code):
        return next(p for p in self.store.read("projects", archived=False) if p["code"] == code)

    def paths(self, code):
        return sorted(r["path"] for r in self.store.read("source_folders", code))

    def steps(self):
        return self.store.con.execute("SELECT count(*) FROM applies").fetchone()[0]

    def test_the_result_words_are_a_real_plural(self):
        status, answer = self.svc.change({"codes": ["AAA"], "action": "defaults"})
        self.assertEqual((status, answer["message"]), (200, "Changed 1 project."))
        status, answer = self.svc.change({"codes": ["AAA", "BBB", "SRC"], "action": "defaults"})
        self.assertEqual((status, answer["message"]), (200, "Changed 3 projects."))

    def test_the_overview_row_carries_the_projects_own_ask_off(self):
        rows = {r["code"]: r for r in self.svc.read()[1]["projects"]}
        self.assertEqual((rows["AAA"]["ask_off"], rows["BBB"]["ask_off"], rows["SRC"]["ask_off"]), (False, True, True))
        self.svc.change({"codes": ["BBB"], "action": "asking", "on": True})
        self.assertIs({r["code"]: r for r in self.svc.read()[1]["projects"]}["BBB"]["ask_off"], False)

    def test_asking_on_and_off_write_the_projects_own_switch_in_one_step(self):
        before = self.steps()
        status, answer = self.svc.change({"codes": ["AAA", "BBB"], "action": "asking", "on": False})
        self.assertEqual((status, answer["changed"]), (200, 2))
        self.assertEqual((self.row("AAA")["ask_off"], self.row("BBB")["ask_off"]), (1, 1))
        self.assertEqual(self.steps(), before + 1)
        status, answer = self.svc.change({"codes": ["AAA", "BBB"], "action": "asking", "on": True})
        self.assertEqual(status, 200)
        self.assertEqual((self.row("AAA")["ask_off"], self.row("BBB")["ask_off"]), (0, 0))

    def test_defaults_put_days_and_brand_back_and_turn_asking_on(self):
        status, answer = self.svc.change({"codes": ["BBB"], "action": "defaults"})
        self.assertEqual((status, answer["changed"]), (200, 1))
        b = self.row("BBB")
        self.assertEqual((b["brand"], b["ask_off"]), (po.BRAND_DEFAULT, 0))
        default = self.store.con.execute("SELECT review_days FROM install_defaults WHERE id = 1").fetchone()
        self.assertEqual(b["review_after_days"], default[0] if default else po.review_days_for(None))
        self.assertEqual(self.row("AAA")["review_after_days"], 14, "a project that was not ticked is left alone")

    def test_copy_moves_the_four_values_and_makes_the_read_folders_the_same(self):
        status, answer = self.svc.change({"codes": ["AAA", "BBB"], "action": "copy", "from": "SRC"})
        self.assertEqual((status, answer["changed"]), (200, 2))
        for c in ("AAA", "BBB"):
            r = self.row(c)
            self.assertEqual((r["review_after_days"], r["brand"], r["ask_off"], self.paths(c)), (60, "other", 1, ["/s/one"]), c)
        self.assertEqual(self.paths("SRC"), ["/s/one"], "the source is not changed")
        status, undone = self.svc.change({"undo": answer["apply_id"]})
        self.assertEqual((status, undone["message"]), (200, "Undone."))
        self.assertEqual((self.row("AAA")["review_after_days"], self.paths("AAA"), self.paths("BBB")), (14, [], ["/s/stale"]))

    def test_a_store_without_the_ask_switch_is_refused_not_ready_and_nothing_is_written(self):
        before, days = self.steps(), self.row("AAA")["review_after_days"]
        real = po.columns
        po.columns = lambda con, table: set()
        self.addCleanup(setattr, po, "columns", real)
        status, answer = self.svc.change({"codes": ["AAA"], "action": "days", "days": 30})
        self.assertEqual((status, answer["ok"], answer["code"], answer["message"]), (409, False, "not_ready", po.MESSAGES["not_ready"]))
        self.assertEqual((self.steps(), self.row("AAA")["review_after_days"]), (before, days))

    def test_a_step_the_store_cannot_save_is_refused_cant_save_and_nothing_is_written(self):
        before, days = self.steps(), self.row("AAA")["review_after_days"]
        real = po.open_store

        def failing(*a, **k):
            store = real(*a, **k)

            def step(*x, **y):
                raise Invalid("full")
            store.step = step
            return store
        po.open_store = failing
        self.addCleanup(setattr, po, "open_store", real)
        status, answer = self.svc.change({"codes": ["AAA"], "action": "days", "days": 30})
        self.assertEqual((status, answer["ok"], answer["code"], answer["message"]), (409, False, "cant_save", po.MESSAGES["cant_save"]))
        po.open_store = real
        self.assertEqual((self.steps(), self.row("AAA")["review_after_days"]), (before, days))


if __name__ == "__main__":
    unittest.main()
