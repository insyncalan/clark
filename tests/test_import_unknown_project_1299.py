"""Row 1299 AP26 (no layout: refusal words): a project code in the file that clark does not have, one line per name, and a named project that is not ticked, are refused
right after the file is chosen (before any preview) and nothing is written.
Run: python3 dev/run_tests.py test_import_unknown_project_1299

NOT LIVE IN THE APP: excel_route.py passes no ticked, so the "not ticked" refusal below is only reached by a caller that passes ticked (these tests); wiring the tick list into the check is a follow-up row (AP26 ticked wire-up, number to be added when it is filed).

Choices the body does not fix: read_workbook takes ticked=<codes> and raises Invalid with the lines joined by a newline; the Project code header is "Project code"."""
import shutil
import tempfile
import unittest
from pathlib import Path

from _demo import USER, DemoStore
from clark import excel
from clark import excel_import as xi
from clark.store import Invalid
from openpyxl import load_workbook

ON = "2030-06-01"


class Refusals(unittest.TestCase):
    def setUp(self):
        self.demo = DemoStore()
        self.s = self.demo.store
        with self.s.step("dashboard", USER) as st:
            st.create("projects", {"code": "XYZ", "name": "Other Programme", "health": "On track"})
        self.tmp = Path(tempfile.mkdtemp(prefix="clark-1299-ap26-"))
        self.path, self.state = self.tmp / "ABC.xlsx", self.tmp / "state.json"
        excel.export_project(self.s, "ABC", self.path, self.state, on=ON)

    def tearDown(self):
        self.demo.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def code_rows(self, *codes):
        wb = load_workbook(str(self.path))
        ws = wb["Actions"]
        head = {c.value: c.column for c in ws[1]}
        col = ws.max_column + 1
        ws.cell(1, col).value = "Project code"
        for i, code in enumerate(codes):
            ws.cell(ws.max_row + 1, head["Title"]).value = f"Row {i}"
            ws.cell(ws.max_row, col).value = code
        wb.save(str(self.path))

    def refusal(self, ticked):
        before = {t: self.s.read(t) for t in ("actions", "projects")}
        with self.assertRaises(Invalid) as cm:
            xi.read_workbook(self.s, self.path, "ABC", state_path=self.state, ticked=ticked)
        self.assertEqual({t: self.s.read(t) for t in ("actions", "projects")}, before, "nothing was written")
        return str(cm.exception).split("\n")

    def test_unknown_project_refusal_is_live_and_unticked_refusal_runs_only_when_ticked_is_passed_not_wired_in_the_route(self):
        self.code_rows("NOPE", "ZZZ", "NOPE")
        self.assertEqual(self.refusal(("ABC",)), ["Nothing was imported. clark has no project called NOPE.", "Nothing was imported. clark has no project called ZZZ."],
                         "one line per name, a name once")
        self.path.unlink()
        excel.export_project(self.s, "ABC", self.path, self.state, on=ON)
        self.code_rows("XYZ")
        self.assertEqual(self.refusal(("ABC",)), ["Nothing was imported. XYZ is not ticked."])

    def test_a_formula_in_the_project_code_cell_is_refused_not_read_as_empty(self):
        self.code_rows("XYZ")
        wb = load_workbook(str(self.path))
        ws = wb["Actions"]
        col = [c.column for c in ws[1] if c.value == "Project code"][0]
        ws.cell(ws.max_row, col).value = '="X"&"YZ"'
        wb.save(str(self.path))
        lines = self.refusal(("ABC", "XYZ"))
        self.assertEqual(len(lines), 1)
        self.assertIn("the Project code is a formula, which is not read", lines[0])
        self.assertTrue(lines[0].startswith("Nothing was imported. Actions, row "))


if __name__ == "__main__":
    unittest.main()
