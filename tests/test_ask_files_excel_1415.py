"""Row 1415 AP4: an .xlsx or .xlsm added to one question is read to text (stored values, one run per sheet); a hidden sheet is skipped."""
import io
import unittest

from _ask_files_1415 import Reader, ask_files, item, texts
from test_ask_index_types_1366 import xlsx


class AttachedExcel(Reader):
    def test_an_xlsx_is_read_to_a_named_passage(self):
        raw = xlsx({"Plan": [["item", "owner"], ["zqxlone", "Ana"]], "Late": [["zqxltwo", 42]]})
        got = ask_files.passages([item("Budget.XLSX", raw)])
        self.assertEqual({p.label for p in got}, {"Budget.XLSX"})
        text = texts(got)
        self.assertIn("zqxlone", text)
        self.assertIn("zqxltwo", text)
        self.assertIn("Plan", text)
        self.assertIn("Late", text)

    def test_an_xlsm_is_read_and_a_hidden_sheet_is_skipped(self):
        import openpyxl
        wb = openpyxl.Workbook()
        wb.active.title = "Shown"
        wb.active.append(["zqxlshown"])
        for title, state, word in (("Secret", "hidden", "zqxlhidden"), ("Deep", "veryHidden", "zqxlverydeep")):
            ws = wb.create_sheet(title)
            ws.append([word])
            ws.sheet_state = state
        buf = io.BytesIO()
        wb.save(buf)
        got = ask_files.passages([item("macros.xlsm", buf.getvalue())])
        self.assertEqual({p.label for p in got}, {"macros.xlsm"})
        self.assertIn("zqxlshown", texts(got))
        self.assertNotIn("zqxlhidden", texts(got))
        self.assertNotIn("zqxlverydeep", texts(got))


if __name__ == "__main__":
    unittest.main()
