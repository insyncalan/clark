"""Row 1299 AP16: the server side of the bulk bar (ProjectsOverview.shape and .change), no browser. A real store file, sample data only.

Run: python3 dev/run_tests.py test_projects_overview_bulk_validation_1299
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from _paths import SRC  # noqa: F401

from clark import projects_overview as po
from clark.store import open_store


class Validation(unittest.TestCase):
    def setUp(self):
        self.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="clark-test-")))
        self.addCleanup(shutil.rmtree, self.d, True)
        self.db = self.d / "clark.db"
        self.store = open_store(self.db, onedrive_roots=[])
        self.addCleanup(self.store.close)
        for code in ("AAA", "BBB"):
            with self.store.step("dashboard", "tester", place="menu") as step:
                step.create("projects", {"code": code, "name": "Sample " + code, "review_after_days": 14})
        self.svc = po.ProjectsOverview(self.db, [], backups=self.d / "b", by_user=lambda: "tester")

    def days(self):
        return {p["code"]: p["review_after_days"] for p in self.store.read("projects", archived=False)}

    def refused(self, body, status, code):
        before, steps = self.days(), self.store.con.execute("SELECT count(*) FROM applies").fetchone()[0]
        got, answer = self.svc.change(body)
        self.assertEqual((got, answer["ok"], answer["code"]), (status, False, code), body)
        self.assertEqual(answer["message"], po.MESSAGES[code])
        self.assertEqual(self.days(), before, "a refusal changes nothing")
        self.assertEqual(self.store.con.execute("SELECT count(*) FROM applies").fetchone()[0], steps)

    def test_a_well_formed_id_that_is_not_a_project_is_404_bad_project(self):
        self.refused({"codes": ["AAA", "ZZZ"], "action": "days", "days": 30}, 404, "bad_project")
        self.refused({"codes": ["ZZZ"], "action": "defaults"}, 404, "bad_project")

    def test_the_list_must_be_1_to_200_distinct_codes(self):
        self.refused({"codes": [], "action": "defaults"}, 400, "bad_project")
        self.refused({"codes": ["AAA", "AAA"], "action": "defaults"}, 400, "bad_project")
        many = [f"P{n:03d}" for n in range(po.MOST_CODES + 1)]
        self.refused({"codes": many, "action": "defaults"}, 400, "bad_project")
        self.assertEqual(po.ProjectsOverview.shape(self.svc, {"codes": many[:-1], "action": "defaults"})[0], "defaults", "200 is the most that is taken")
        self.refused({"codes": "AAA", "action": "defaults"}, 400, "bad_project")

    def test_a_bad_code_in_the_list_is_bad_project(self):
        for bad in ("aaa", "A", "", "AAA/../x", 5, None, "AAA BBB"):
            self.refused({"codes": ["AAA", bad], "action": "defaults"}, 400, "bad_project")

    def test_values_must_be_the_right_type_and_range(self):
        for on in ("true", 1, 0, None):
            self.refused({"codes": ["AAA"], "action": "asking", "on": on}, 400, "bad_value")
        for days in ("30", 30.0, True, None, 0, 10 ** 6, -1):
            self.refused({"codes": ["AAA"], "action": "days", "days": days}, 400, "bad_value")

    def test_copy_from_a_ticked_code_or_a_bad_code_is_refused(self):
        self.refused({"codes": ["AAA", "BBB"], "action": "copy", "from": "AAA"}, 400, "bad_project")
        self.refused({"codes": ["AAA"], "action": "copy", "from": "bbb"}, 400, "bad_project")
        self.refused({"codes": ["AAA"], "action": "copy", "from": 5}, 400, "bad_project")
        self.refused({"codes": ["AAA"], "action": "copy", "from": "ZZZ"}, 404, "bad_project")

    def test_the_body_must_be_exactly_the_keys_of_its_action(self):
        self.refused([], 400, "bad_request")
        self.refused({"codes": ["AAA"], "action": "nope"}, 400, "bad_request")
        self.refused({"codes": ["AAA"], "action": "days"}, 400, "bad_request")
        self.refused({"codes": ["AAA"], "action": "defaults", "days": 30}, 400, "bad_request")
        self.refused({"action": "defaults"}, 400, "bad_request")

    def test_undo_of_a_bad_number(self):
        for bad in ("1", 1.0, True, 0, -3, 2 ** 63, None):
            self.refused({"undo": bad}, 400, "no_undo")
        self.refused({"undo": 999999}, 409, "no_undo")          # a well-formed number that is no step
        self.refused({"undo": 1, "codes": ["AAA"]}, 400, "bad_request")

    def test_a_good_request_still_writes_one_step(self):
        status, answer = self.svc.change({"codes": ["AAA", "BBB"], "action": "days", "days": 30})
        self.assertEqual((status, answer["ok"], answer["changed"]), (200, True, 2))
        self.assertEqual(self.days(), {"AAA": 30, "BBB": 30})

    def test_undo_takes_only_a_step_the_bulk_bar_made(self):
        with self.store.step("dashboard", "tester", place="dashboard") as st:      # a single-row edit, the route every in-app edit uses
            st.update("projects", "AAA", {"review_after_days": 21})
            single = st.peek_apply_id()
        self.refused({"undo": single}, 409, "no_undo")
        self.assertEqual(self.days()["AAA"], 21)
        status, answer = self.svc.change({"codes": ["BBB"], "action": "days", "days": 30})
        self.assertEqual(status, 200)
        self.assertEqual(self.days()["BBB"], 30)
        status, answer = self.svc.change({"undo": answer["apply_id"]})
        self.assertEqual((status, answer["message"]), (200, "Undone."))
        self.assertEqual(self.days(), {"AAA": 21, "BBB": 14})


if __name__ == "__main__":
    unittest.main()
