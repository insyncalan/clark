"""Row 2307 (AP1 to AP5, no layout: nothing new is drawn): the Data page sends the codes of the ticked projects with the import check call, the route reads them,
refuses a bad value in one plain line, and passes them to read_workbook(ticked=...).
Run: python3 dev/run_tests.py import_ticked_wire_1299

Choices the body does not fix: the request key is `ticked` (a list of project codes, beside `sheets`); a bad value gets the route's existing plain line (BAD_SHEETS); the Data page
hands the list to the import box as the prop `ticked`, and the box sends it from dataApi.checkSheets."""
import base64
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _demo import USER, DemoStore
from _paths import SRC
from clark import excel, excel_route
from clark import excel_import as xi
from openpyxl import load_workbook

ON = "2030-06-01"
PAGE = SRC / "clark" / "page" / "src" / "edit"


class Wire(unittest.TestCase):
    def setUp(self):
        excel_route.PLANS.clear()
        self.demo = DemoStore()
        self.addCleanup(self.demo.close)
        self.addCleanup(excel_route.PLANS.clear)
        self.s = self.demo.store
        with self.s.step("dashboard", USER) as st:
            st.create("projects", {"code": "XYZ", "name": "Other Programme", "health": "On track"})
        self.tmp = Path(tempfile.mkdtemp(prefix="clark-2307-"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.seam = excel_route.make_excel_import(self.s.path, [], USER)
        self.path, self.state = self.tmp / "ABC.xlsx", self.tmp / "state.json"
        made = excel.export_project(self.s, "ABC", self.path, self.state, on=ON)
        record = excel.load_state(self.state, made)
        excel.save_state(Path(self.s.path).parent / excel.STATE_FILE, excel.id_key("ABC", record["export_id"]), record)

    def code_row(self, title, code):
        wb = load_workbook(str(self.path))
        ws = wb["Actions"]
        head = {c.value: c.column for c in ws[1]}
        col = ws.max_column + 1
        ws.cell(1, col).value = "Project code"
        ws.cell(ws.max_row + 1, head["Title"]).value = title
        ws.cell(ws.max_row, col).value = code
        wb.save(str(self.path))

    def check(self, **extra):
        data = base64.b64encode(self.path.read_bytes()).decode("ascii")
        return self.seam(dict(op="check", project="ABC", name=self.path.name, data=data, **extra))

    def titles(self):
        return {r["description"] for r in self.s.read("actions")}

    def test_the_route_passes_the_ticked_codes(self):
        real = xi.read_workbook
        with mock.patch.object(xi, "read_workbook", wraps=real) as spy:
            status, got = self.check(ticked=["ABC", "XYZ"])
        self.assertEqual(status, 200, got)
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(list(spy.call_args.kwargs["ticked"]), ["ABC", "XYZ"])

    def test_an_unticked_project_row_is_refused_through_the_route(self):
        self.code_row("Row for the other project", "XYZ")
        before = self.titles()
        status, got = self.check(ticked=["ABC"])
        self.assertEqual((status, got["ok"]), (400, False), got)
        self.assertIn("Nothing was imported. XYZ is not ticked.", got["message"])
        self.assertEqual(self.titles(), before, "nothing was written")
        self.assertEqual(excel_route.PLANS, {})

    def test_a_bad_ticked_value_is_refused(self):
        before = self.titles()
        for bad in ("ABC", ["ABC", 7]):
            with self.subTest(bad=bad):
                status, got = self.check(ticked=bad)
                self.assertEqual((status, got["ok"]), (400, False), got)
                self.assertEqual(got["message"], excel_route.BAD_SHEETS)
        self.assertEqual(self.titles(), before)
        self.assertEqual(excel_route.PLANS, {})

    def test_the_data_page_sends_the_tick_list(self):
        data = (PAGE / "Data.jsx").read_text(encoding="utf-8")
        box = (PAGE / "ImportWorkbook.jsx").read_text(encoding="utf-8")
        api = (PAGE / "dataApi.js").read_text(encoding="utf-8")
        self.assertRegex(data, r'openBox\("import",\s*\{[^}]*ticked:\s*sent')
        self.assertIn("ticked: projectsTicked", box.split("export function ImportWorkbook(")[1].split(") {")[0])
        self.assertRegex(box, r"api\.check\(project,\s*key,\s*tables,\s*projectsTicked\)")
        self.assertRegex(api, r'checkSheets\s*=\s*\(project, file, tables, ticked\)[^\n]*op: "check"[^\n]*ticked')
        # the tab project is always among the codes the page sends (the list is built as: the tab project, or any ticked)
        self.assertIn('c === tab || ticked[c]', data)
        self.assertIn("[tab, ...codes]", data)

    def test_a_tab_project_only_import_is_unchanged(self):
        self.code_row("Row for the tab project", "ABC")
        got = [self.check(), self.check(ticked=["ABC"])]
        self.assertEqual([g[0] for g in got], [200, 200], got)
        strip = lambda b: [(i["kind"], i.get("title"), i.get("summary")) for i in b["items"]]
        self.assertEqual(strip(got[0][1]), strip(got[1][1]))
        self.assertEqual(self.titles() & {"Row for the tab project"}, set(), "a check writes nothing")


if __name__ == "__main__":
    unittest.main()
