"""Row 1737 (PM ruling 10-12): a several-project export is ONE workbook named by the tab project, with a Project column on every
row-table sheet (the five data sheets and History; Report, Documents and Gantt are not row tables). A project that fails to read
is skipped and named, the others still go in. A single-project export is as before (no Project column on History).

Run: python3 dev/run_tests.py test_export_several_projects_1737
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _paths  # noqa: F401
import _publish_fixture as fx
from openpyxl import load_workbook

from clark import excel, publish_flow, server as sv
from clark.store import open_store
import test_preview_export_route as route

ROW_SHEETS = [name for name, _, _, _ in excel.SHEETS] + [excel.HISTORY_NAME]


def second_project(db):
    """A second project, ABC, made from the plant by renaming every PUB to ABC, plus one recorded change in each project (so History has rows of both)."""
    d = json.loads(json.dumps(fx.load()["data"]).replace("PUB", "ABC"))
    store = open_store(Path(db), onedrive_roots=[])
    try:
        con = store.con
        con.execute("PRAGMA foreign_keys = OFF")
        con.execute("BEGIN")
        row = {k: v for k, v in d["project"].items() if k not in ("publish_local", "publish_client")}
        fx._insert(con, "projects", dict(row, name="Second Programme"))
        for table in ("milestones", "workstreams", "actions", "raid", "decisions", "use_cases"):
            for r in d[table]:
                fx._insert(con, table, {k: v for k, v in r.items() if v is not None})
        con.execute("COMMIT")
        for code in ("PUB", "ABC"):
            with store.step("dashboard", "tester") as st:
                st.update("actions", f"{code}-A-001", {"owner": f"Owner of {code}"})
    finally:
        store.close()


class Several(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="clark-several-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.db = self.tmp / "clark.db"
        fx.build_db(self.db, fx.load())
        second_project(self.db)
        self.pub = publish_flow.Publisher(self.db, [], today=lambda: "2026-10-28", by_user=lambda: "tester", data_dir=self.tmp)

    def book(self, body):
        out = self.tmp / "out.xlsx"
        out.write_bytes(body["data"])
        return load_workbook(out)

    def table(self, ws, header_row):
        head = [c.value for c in ws[header_row]]
        return head, [dict(zip(head, [c.value for c in r])) for r in ws.iter_rows(min_row=header_row + 1)]

    def test_one_workbook_named_by_the_tab_project_with_a_project_column_on_every_row_sheet(self):
        status, body = self.pub.export("PUB", also=["ABC"])
        self.assertEqual(status, 200, body)
        self.assertIn("(PUB)", body["name"], "named by the tab project, not by ABC")
        self.assertNotIn("ABC", body["name"])
        wb = self.book(body)
        self.assertEqual([n for n in wb.sheetnames if n in ROW_SHEETS], ROW_SHEETS)
        for name in ROW_SHEETS:
            with self.subTest(sheet=name):
                header_row = 2 if name == excel.HISTORY_NAME else 1
                head, rows = self.table(wb[name], header_row)
                self.assertIn("Project", head)
                rows = [r for r in rows if r.get("Project")]
                self.assertEqual({r["Project"] for r in rows}, {"PUB", "ABC"}, "the rows of both projects, each marked")
                if name != excel.HISTORY_NAME:
                    for r in rows:
                        self.assertTrue(str(r["ID"]).startswith(r["Project"]), (r["ID"], r["Project"]))

    def test_every_row_of_both_projects_is_there_once(self):
        _, one = self.pub.export("PUB")
        _, two = self.pub.export("ABC")
        _, both = self.pub.export("PUB", also=["ABC"])
        for name in ROW_SHEETS[:-1]:
            n = [sum(1 for r in self.book(b)[name].iter_rows(min_row=2, values_only=True) if r[0]) for b in (one, two, both)]      # the sheets carry blank, drop-down-ready rows below the data
            self.assertEqual(n[2], n[0] + n[1], name)

    def test_history_rows_carry_their_project(self):
        _, body = self.pub.export("PUB", also=["ABC"])
        _, rows = self.table(self.book(body)["History"], 2)
        by = {r["Project"] for r in rows if r.get("Project")}
        self.assertEqual(by, {"PUB", "ABC"})
        for r in rows:
            if r.get("Project"):
                self.assertIn(r["Project"], {"PUB", "ABC"})
                self.assertTrue(str(r["Item"]).startswith(r["Project"]) or r["Project"] in str(r["Item"]), r)

    def test_a_single_project_export_has_no_project_column_on_history(self):
        status, body = self.pub.export("PUB")
        self.assertEqual(status, 200)
        head, _ = self.table(self.book(body)["History"], 2)
        self.assertEqual(head, [label for label, _, _ in excel.HISTORY_COLUMNS])
        self.assertNotIn("Project", head)
        self.assertEqual(body.get("skipped", []), [])

    def test_a_project_that_does_not_exist_is_skipped_and_named_and_the_rest_go_in(self):
        status, body = self.pub.export("PUB", also=["NOPE", "ABC"])
        self.assertEqual(status, 200, body)
        self.assertEqual(body["skipped"], ["NOPE"])
        _, rows = self.table(self.book(body)["Actions"], 1)
        self.assertEqual({r["Project"] for r in rows if r.get("Project")}, {"PUB", "ABC"})

    def test_a_project_that_fails_to_read_does_not_stop_the_rest(self):
        real = excel.project_rows

        def read(store, code):
            if code == "ABC":
                raise excel.Refused("cannot read")
            return real(store, code)
        with mock.patch.object(excel, "project_rows", read):
            status, body = self.pub.export("PUB", also=["ABC"])
        self.assertEqual(status, 200, body)
        self.assertEqual(body["skipped"], ["ABC"])
        wb = self.book(body)
        head, rows = self.table(wb["History"], 2)
        self.assertIn("Project", head, "asked for several: the column is there")
        self.assertEqual({r["Project"] for r in rows if r.get("Project")}, {"PUB"})

    def test_the_tab_project_failing_is_still_a_refusal(self):
        status, _ = self.pub.export("NOPE", also=["ABC"])
        self.assertEqual(status, 404)

    def test_a_bad_code_in_the_list_is_refused_and_the_tab_project_in_it_counts_once(self):
        self.assertEqual(self.pub.export("PUB", also=["../x"])[0], 400)
        status, body = self.pub.export("PUB", also=["PUB", "ABC", "ABC"])
        self.assertEqual(status, 200)
        _, rows = self.table(self.book(body)["Actions"], 1)
        ids = [r["ID"] for r in rows if r.get("ID")]
        self.assertEqual(len(ids), len(set(ids)))


class Route(route.Case):
    def test_also_asks_for_more_projects_in_the_one_file_and_the_left_out_ones_are_in_a_header(self):
        status, r, raw = route.get(self.rig, "/api/export?project=PUB&also=ABC,DEF")
        self.assertEqual(status, 200)
        self.assertRegex(r.getheader("Content-Disposition"), r'\(PUB\) \d{4}\.\d\d\.\d\d')
        self.assertEqual(r.getheader("X-Export-Skipped"), "ABC,DEF", "the rig holds only PUB")
        self.assertEqual(raw[:2], b"PK")

    def test_no_also_sends_no_header_and_a_bad_code_is_refused(self):
        status, r, _ = route.get(self.rig, "/api/export?project=PUB")
        self.assertEqual((status, r.getheader("X-Export-Skipped")), (200, None))
        self.assertEqual(route.get(self.rig, "/api/export?project=PUB&also=../x")[0], 400)


if __name__ == "__main__":
    unittest.main()
