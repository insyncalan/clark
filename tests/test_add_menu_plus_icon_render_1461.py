"""Row 1461: the Add menu of a Work items list shows a plus icon on each line, checked in a real render (Classic, 1400 and 900).

Run: python3 dev/run_tests.py test_add_menu_plus_icon_render_1461
The string test (test_add_menu_plus_icon_1273) only reads source text; here the menu is opened in Chrome and each line is measured:
one `.mi` svg with a rendered width above 0, computed ::before content `none`, and no letter drawn from the line's data-kind
(the menu markup keeps data-kind as the line's id for the arrow keys; what must not happen is a letter drawn from it).
The mutant test builds the page from a temporary copy of the sources with `icon: actionIcon("add")` removed and expects the same check to fail;
the tracked file is never touched.
"""
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import test_server  # noqa: F401  this file drives Chrome through the template harness (the browser tier reads this line)

from _real_server import real_server
from clark import page, theme
import test_tpl_workitems as T
import _testpage as testpage
import build_page

NAME = "prototype-2.0"
ICON = 'icon: actionIcon("add")'
NEWTILE = Path("components") / "NewTile.jsx"
WIDTHS = (1400, 900)


def facts(sel):
    return ("JSON.stringify([...document.querySelectorAll(" + json.dumps(sel) + ")].map(e => { const m = e.querySelector('.mi');"
            "return {icons: e.querySelectorAll('.mi').length, svgs: e.querySelectorAll('svg.mi, .mi svg').length,"
            "width: m ? m.getBoundingClientRect().width : 0,"
            "before: getComputedStyle(e, '::before').content, after: getComputedStyle(e, '::after').content}; }))")


def mutant_html():
    """The test page built from a temporary copy of the page sources with the icon removed from NewTile.jsx."""
    tmp = Path(tempfile.mkdtemp(prefix="clark-1461-"))
    try:
        src = tmp / "src"
        shutil.copytree(build_page.SRC, src)
        jsx = src / NEWTILE
        text = jsx.read_text(encoding="utf-8")
        if ICON not in text:
            raise AssertionError("the icon is not in NewTile.jsx: nothing to remove")
        jsx.write_text(text.replace(", " + ICON, "").replace(ICON, ""), encoding="utf-8")
        was = build_page.SRC
        build_page.SRC = src
        try:
            return build_page.build("main-test.jsx")
        finally:
            build_page.SRC = was
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class Render(T.PageBase):
    """Serves the test page with the Classic theme layered and the demo Work items."""
    add = T.InThePage.add
    show = T.InThePage.show

    def base_html(self):
        return testpage.html()

    def setUp(self):
        super().setUp()
        T.plant(self)
        self.s.close()
        css = theme.css(NAME)
        html = self.base_html()
        self.s = real_server(self.store.path, self.store.data_for, page_html=lambda: page.layer_theme(html, css), seam=self.seam)
        self.addCleanup(self.s.close)

    def lines(self, width):
        """What each Add line draws once the menu is open, in Classic, at `width`."""
        ref = self.add({"mode": "all", "columns": ["id", "owner", "due", "priority"], "owner": ["Pat Demo", "Lee Demo"]})
        with T.chrome() as cdp:
            p = self.show(cdp, width)
            sec = f'[data-id="{ref}"]'
            p.edit()
            p.until(f"!!document.querySelector('{sec} .wil-add .newb')", "the Add button drew")
            self.assertTrue(p.js("!!document.getElementById('theme')"), "the page is Classic")
            line = f"{sec} .wil-add .ddmenu [role=menuitem]"
            p.js(f"document.querySelector('{sec} .wil-add .newb').click()")
            p.until(f"document.querySelectorAll({json.dumps(line)}).length > 0", "the menu opened")
            return json.loads(p.js(facts(line)))


def icon_problems(got):
    """The reasons a set of drawn Add lines does not show one plus icon each (empty: all good)."""
    out = []
    if not got:
        out.append("no Add line drawn")
    for i, g in enumerate(got):
        if g["icons"] != 1 or g["svgs"] != 1:
            out.append(f"line {i}: {g['icons']} .mi, {g['svgs']} svg")
        if not g["width"] > 0:
            out.append(f"line {i}: icon width {g['width']}")
    return out


class AddMenuPlusIconRender(Render):
    def test_each_add_line_shows_a_plus_icon_at_both_widths(self):
        for width in WIDTHS:
            got = self.lines(width)
            self.assertEqual(len(got), 4, (width, got))
            self.assertEqual(icon_problems(got), [], (width, got))

    def test_no_letter_chip_is_drawn_on_an_add_line(self):
        for width in WIDTHS:
            got = self.lines(width)
            self.assertEqual(len(got), 4, (width, got))
            for g in got:
                self.assertEqual(g["before"], "none", (width, g))
                self.assertIsNone(re.fullmatch(r'"[A-Za-z]"', g["after"]), (width, g))


class AddMenuPlusIconMutant(Render):
    def base_html(self):
        return mutant_html()

    def test_removing_the_icon_makes_the_render_test_fail(self):
        tracked = build_page.SRC / NEWTILE
        before = tracked.read_text(encoding="utf-8")
        self.assertIn(ICON, before, "the tracked file still holds the icon")
        for width in WIDTHS:
            got = self.lines(width)
            self.assertNotEqual(icon_problems(got), [], f"the render check must fail without the icon ({width}): {got}")
        self.assertEqual(tracked.read_text(encoding="utf-8"), before, "the tracked file is unchanged")


if __name__ == "__main__":
    unittest.main()
