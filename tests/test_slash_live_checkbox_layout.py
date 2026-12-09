"""Row 2293 (AP2): in the slash editor "Test it" panel the checkbox of the work-items box and of the sections box sits on the same line as its
label text and to the left of it, in Classic, at 1400 and 900, light and dark. Cause: `.slash-test input` (width 100%) also hit the checkbox.

Run: python3 dev/run_tests.py test_slash_live_checkbox_layout
"""
import unittest
from pathlib import Path

from _demo import USER
from test_server import chrome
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

    def setUp(self):
        super().setUp()
        with self.demo.store.step("dashboard", USER) as st:
            st.create("projects", {"code": "XYZ", "name": "Other", "health": "On track"})
        base = {"type": "text", "body": "<p>Hello</p>"}
        with self.demo.store.step("dashboard", USER) as st:
            st.create("report_sections", {**base, "project": "ABC", "title": "Plan for the cut-over", "body": "<p>The cut-over is in May.</p>", "sort_order": 1})
            st.create("report_sections", {**base, "project": "ABC", "title": "Risks this month", "sort_order": 2})
            st.create("report_sections", {**base, "project": "XYZ", "title": "Secret plan of another project", "sort_order": 1})

    def more_sections(self, n, title=None):
        base = {"type": "text", "body": "<p>Hello</p>", "project": "ABC"}
        with self.demo.store.step("dashboard", USER) as st:
            for k in range(n):
                st.create("report_sections", {**base, "title": title or f"Extra section number {k}", "sort_order": 10 + k})

    def listed(self, js):
        self.until(js, f"document.querySelectorAll({self.SECTIONS!r}).length > 0", "the sections are listed")
        self.until(js, "document.getAnimations().length === 0", "the page is still")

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

    def test_the_box_still_scrolls_inside_its_12rem_height(self):
        self.more_sections(20)

        def check(js):
            self.listed(js)
            got = js("""(() => { const b = document.querySelector('#slash-live-sections'), cs = getComputedStyle(b);
                const rem = parseFloat(getComputedStyle(document.documentElement).fontSize); b.scrollTop = 40;
                return {max: cs.maxHeight, rem, h: b.getBoundingClientRect().height, inner: b.scrollHeight, client: b.clientHeight, top: b.scrollTop}; })()""")
            self.assertEqual(got["max"], f"{12 * got['rem']:g}px", "the box keeps max-height 12rem")
            self.assertLessEqual(got["h"], 12 * got["rem"] + 0.5, "the box is no taller than 12rem")
            self.assertGreater(got["inner"], got["client"], "the list is longer than the box")
            self.assertGreater(got["top"], 0, "the box scrolls inside itself")
        self.each_view(check)

    def test_a_60_character_title_gives_no_sideways_scroll_at_900(self):
        title = "W" * 60
        self.more_sections(1, title)
        s = self.serve()
        for dark in (False, True):
            with self.subTest(dark=dark), chrome() as cdp:
                js = self.open_editor(cdp, s, 900, dark)
                self.listed(js)
                self.assertIn(title, js("document.querySelector('#slash-live-sections').innerText"), "the long title is listed")
                got = js("""(() => { const d = document.documentElement, b = document.querySelector('#slash-live-sections');
                    return {page: d.scrollWidth - d.clientWidth, box: b.scrollWidth - b.clientWidth}; })()""")
                self.assertLessEqual(got["page"], 0, "the page does not scroll sideways")
                self.assertLessEqual(got["box"], 0, "the box does not scroll sideways")

    def test_no_other_checkbox_moves_and_the_theme_files_stay_under_the_cap(self):
        themes = Path(SRC) / "clark" / "themes" / "prototype-2.0" if Path(SRC).name != "clark" else Path(SRC) / "themes" / "prototype-2.0"
        for name in ("rules.css", "rules-2.css"):
            self.assertLess((themes / name).stat().st_size, 131072, f"{name} stays under its cap")
        rule = [ln for ln in (themes / "rules-2.css").read_text(encoding="utf-8").splitlines() if "Row 2293" not in ln and ".slash-live-pick .slash-live-item input" in ln]
        self.assertEqual(len(rule), 1, "one new rule")
        self.assertTrue(rule[0].startswith(".slash-live-pick .slash-live-item input["), "the rule is scoped to the picker boxes")
        probe = """(drop) => { const out = [];
            if (drop) for (const sh of document.styleSheets) for (let i = sh.cssRules.length - 1; i >= 0; i--)
                if (sh.cssRules[i].selectorText === '.slash-live-pick .slash-live-item input[type="checkbox"]') sh.deleteRule(i);
            return [...document.querySelectorAll('input[type=checkbox]')].filter((e) => !e.closest('.slash-live-pick'))
                .map((e) => { const r = e.getBoundingClientRect(); return [e.id, r.left, r.top, r.width, r.height]; }); }"""

        def check(js):
            self.listed(js)
            self.assertTrue(js("[...document.styleSheets].some((sh) => [...sh.cssRules].some((r) => r.selectorText === '.slash-live-pick .slash-live-item input[type=\"checkbox\"]'))"), "the rule is in the page")
            with_rule = js(f"({probe})(false)")
            without = js(f"({probe})(true)")
            self.assertEqual(with_rule, without, "the checkboxes outside the picker boxes keep their place")
        self.each_view(check)


if __name__ == "__main__":
    unittest.main()
