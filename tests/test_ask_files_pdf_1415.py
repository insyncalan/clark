"""Row 1415 AP2: a .pdf added to one question is read to text (in another process) and is a passage named by the file name."""
import unittest

from _ask_files_1415 import Reader, ask_files, item, pdf, texts


class AttachedPdf(Reader):
    def test_a_pdf_is_read_to_a_named_passage(self):
        got = ask_files.passages([item("Plan.PDF", pdf(["ZQ-PDF-ONE vendor moved", "ZQ-PDF-TWO second page"]))])
        self.assertTrue(got)
        self.assertEqual({p.label for p in got}, {"Plan.PDF"})
        self.assertIn("ZQ-PDF-ONE", texts(got))
        self.assertIn("ZQ-PDF-TWO", texts(got))

    def test_a_pdf_over_ten_mb_is_refused_as_before(self):
        with self.assertRaises(Exception) as caught:
            ask_files.passages([item("big.pdf", b"%PDF-1.4\n" + b"a" * (10 * 1024 * 1024))])
        self.assertIn("big.pdf is over 10 MB. Nothing was sent. Add a smaller one.", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
