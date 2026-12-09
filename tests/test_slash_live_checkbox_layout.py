"""Row 2293 (AP2): in the slash editor "Test it" panel the checkbox of the work-items box and of the sections box sits on the same line as its
label text and to the left of it, in Classic, at 1400 and 900, light and dark. Cause: `.slash-test input` (width 100%) also hit the checkbox.

Run: python3 dev/run_tests.py test_slash_live_checkbox_layout
"""
import unittest

from _paths import SRC  # noqa: F401
import test_slash_live_sections_1610 as sections
from test_slash_live_1425 import Base

BOXES = ("#slash-live-pick", "#slash-live-sections")
ROWS = """(box) => [...document.querySelectorAll(box + ' .slash-live-item')].map((l) => {
    const i = l.querySelector('input').getBoundingClientRect(), s = l.querySelector('span').getBoundingClientRect();
    return {left: i.right <= s.left, top: Math.abs(i.top - s.top), width: i.width}; })"""


class CheckboxLayout(Base):
    """The sections and the helpers are those of row 1788's Picker test (borrowed, so its tests do not run again here)."""
    P = sections.Picker
    SECTIONS, EDITOR, PICK, STATUS = P.SECTIONS, P.EDITOR, P.PICK, P.STATUS
    page_sections, serve, until, open_editor, each_view = P.page_sections, P.serve, P.until, P.open_editor, P.each_view

    def test_the_checkbox_sits_left_of_its_label_on_one_line_in_both_boxes(self):
        def check(js):
            self.until(js, f"document.querySelectorAll({self.SECTIONS!r}).length > 0", "the sections are listed")
            self.until(js, "document.getAnimations().length === 0", "the page is still")
            for box in BOXES:
                rows = js(f"({ROWS})({box!r})")
                self.assertTrue(rows, box)
                for r in rows:
                    self.assertTrue(r["left"], f"{box}: the checkbox is left of its label")
                    self.assertLessEqual(r["top"], 4, f"{box}: the checkbox and its label are on one line")
                    self.assertLess(r["width"], 30, f"{box}: the checkbox keeps its own size")
        self.each_view(check)


if __name__ == "__main__":
    unittest.main()
