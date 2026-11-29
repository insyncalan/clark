"""Row 1415 AP3: a .docx added to one question is read to text and a table keeps its rows."""
import unittest

from _ask_files_1415 import Reader, ask_files, item, texts
from test_docx_read import P, TBL, TR, docx


class AttachedWord(Reader):
    def test_a_docx_is_read_to_a_named_passage(self):
        raw = docx(P("ZQ-WORD-LINE the vendor moved") + TBL(TR("ZQ-ROW-A1", "ZQ-ROW-A2"), TR("ZQ-ROW-B1", "ZQ-ROW-B2")))
        got = ask_files.passages([item("Notes.DOCX", raw)])
        self.assertEqual({p.label for p in got}, {"Notes.DOCX"})
        text = texts(got)
        self.assertIn("ZQ-WORD-LINE the vendor moved", text)
        self.assertIn("ZQ-ROW-A1 | ZQ-ROW-A2", text.splitlines())
        self.assertIn("ZQ-ROW-B1 | ZQ-ROW-B2", text.splitlines())


if __name__ == "__main__":
    unittest.main()
