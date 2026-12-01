"""Row 1299 AP25 (server rule, no layout): the import routes each row by the locked "Project code" column; an empty cell goes to the tab project; a several-project
import is ONE step with ONE Undo; a single-project file still imports unchanged.
Run: python3 dev/run_tests.py test_import_project_column_1299

Choices the body does not fix (named here so a reader can rule): the column header is "Project code"; read_workbook takes ticked=<codes> (the projects the person ticked on the
Data page); the new rows are read back by their Title on the Actions sheet."""
import shutil
import tempfile
import unittest
from pathlib import Path

from _demo import USER, DemoStore
from clark import excel
from clark import excel_import as xi
from openpyxl import load_workbook

ON = "2030-06-01"


class Routing(unittest.TestCase):
    def setUp(self):
        self.demo = DemoStore()
        self.s = self.demo.store
        with self.s.step("dashboard", USER) as st:
            st.create("projects", {"code": "XYZ", "name": "Other Programme", "health": "On track"})
        self.tmp = Path(tempfile.mkdtemp(prefix="clark-1299-ap25-"))
        self.path, self.state = self.tmp / "ABC.xlsx", self.tmp / "state.json"
        excel.export_project(self.s, "ABC", self.path, self.state, on=ON)

    def tearDown(self):
        self.demo.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add_actions(self, *pairs, header="Project code"):
        """Append one Actions row for each (title, project code or None); the locked column is the last one."""
        wb = load_workbook(str(self.path))
        ws = wb["Actions"]
        head = {c.value: c.column for c in ws[1]}
        col = head.get(header) or ws.max_column + 1
        ws.cell(1, col).value = header
        for title, code in pairs:
            r = ws.max_row + 1
            ws.cell(r, head["Title"]).value = title
            ws.cell(r, col).value = code
        wb.save(str(self.path))

    def titles(self, project):
        return {r["description"] for r in self.s.read("actions") if r.get("project") == project}

    def test_rows_route_by_project_code_with_one_undo(self):
        self.add_actions(("Routed to XYZ", "XYZ"), ("Empty cell row", None), ("Routed to ABC", "ABC"))
        plan = xi.read_workbook(self.s, self.path, "ABC", state_path=self.state, ticked=("ABC", "XYZ"))
        plan.accept_all()
        steps_before = self.demo.last_step()
        res = xi.apply_import(self.s, plan, USER, state_path=self.state)
        self.assertTrue(res.applied, res.message)
        self.assertEqual(self.titles("XYZ"), {"Routed to XYZ"}, "the XYZ row went to XYZ")
        self.assertTrue({"Empty cell row", "Routed to ABC"} <= self.titles("ABC"), "an empty cell goes to the tab project")
        self.assertEqual(self.demo.last_step(), steps_before + 1, "several projects = 1 step")
        self.s.undo(res.step_id, USER)
        self.assertEqual(self.titles("XYZ"), set(), "1 Undo takes the XYZ row back")
        self.assertFalse({"Empty cell row", "Routed to ABC"} & self.titles("ABC"), "1 Undo takes the ABC rows back")

    def test_single_project_file_without_the_column_imports_unchanged(self):
        wb = load_workbook(str(self.path))
        ws = wb["Actions"]
        head = {c.value: c.column for c in ws[1]}
        ws.cell(ws.max_row + 1, head["Title"]).value = "Plain new row"
        wb.save(str(self.path))
        plan = xi.read_workbook(self.s, self.path, "ABC", state_path=self.state)
        plan.accept_all()
        self.assertTrue(xi.apply_import(self.s, plan, USER, state_path=self.state).applied)
        self.assertIn("Plain new row", self.titles("ABC"))


if __name__ == "__main__":
    unittest.main()
