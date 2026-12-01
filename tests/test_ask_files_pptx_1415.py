"""Row 1415 AP5: a .pptx added to one question is read to text (slide text and notes)."""
import unittest

from _ask_files_1415 import Reader, ask_files, item, texts
from test_ask_index_types_1366 import pptx


class AttachedPptx(Reader):
    def test_a_pptx_is_read_to_a_named_passage(self):
        raw = pptx({1: ["ZQ-SLIDE-ONE title"], 2: ["ZQ-SLIDE-TWO body"]}, notes={1: ["ZQ-NOTE-ONE speaker"]})
        got = ask_files.passages([item("Deck.PPTX", raw)])
        self.assertEqual({p.label for p in got}, {"Deck.PPTX"})
        text = texts(got)
        for word in ("ZQ-SLIDE-ONE", "ZQ-SLIDE-TWO", "ZQ-NOTE-ONE"):
            self.assertIn(word, text)


if __name__ == "__main__":
    unittest.main()
