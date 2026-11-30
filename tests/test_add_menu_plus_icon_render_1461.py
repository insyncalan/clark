"""Row 1461: the Add menu plus icon is pinned in the render (Row 1273 item 4), not only in the source text.

Run: python3 dev/run_tests.py test_add_menu_plus_icon_render_1461
Classic theme, the Work items list in Edit, the Add menu opened, at 1400 and 900: every line holds one .mi svg wider than 0 px, no ::before letter
chip and no one-letter element is drawn (the data-kind attribute stays on the line as markup; only a letter drawn from it would be a chip). The third test builds the page from a TEMPORARY COPY of the sources with `icon: actionIcon("add")` removed
from NewTile.jsx and expects the same check to fail; the real NewTile.jsx is never touched.
"""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_server  # noqa: F401  this file drives Chrome through the template harness (the browser tier reads this line)

from clark import page, theme
import test_tpl_workitems as T
from _real_server import real_server
from _paths import SRC
import _testpage as testpage

import build_page

NAME = "prototype-2.0"
PAGE_SRC = SRC / "clark" / "page" / "src"
ICON = 'icon: actionIcon("add")'
WIDTHS = (1400, 900)

MEASURE = ("JSON.stringify([...document.querySelectorAll('%s .wil-add .ddmenu [role=menuitem]')].map(e => { const mi = e.querySelectorAll('.mi');"
           "return {chip: getComputedStyle(e, '::before').content, letter: [...e.children].some(c => !c.classList.contains('mi') && c.textContent.trim().length === 1), mi: mi.length, width: mi.length ? Math.round(mi[0].getBoundingClientRect().width) : 0,"
           "svg: mi.length ? mi[0].tagName.toLowerCase() === 'svg' || !!mi[0].querySelector('svg') : false}; }))")


def check_icons(case, lines, where):
    """AP1: the menu has lines, and each holds exactly one .mi svg wider than 0 px."""
    case.assertGreaterEqual(len(lines), 2, where)
    for line in lines:
        case.assertEqual(line["mi"], 1, f"{where}: {line}")
        case.assertTrue(line["svg"], f"{where}: {line}")
        case.assertGreater(line["width"], 0, f"{where}: {line}")


class Render(T.PageBase):
    """The served test page with the Classic theme layered, built from the real sources (the mutant test builds its own)."""
    html = staticmethod(testpage.html)
    add = T.InThePage.add
    show = T.InThePage.show

    def setUp(self):
        super().setUp()
        T.plant(self)
        self.s.close()
        css = theme.css(NAME)
        html = self.html
        self.s = real_server(self.store.path, self.store.data_for, page_html=lambda: page.layer_theme(html(), css), seam=self.seam)
        self.addCleanup(self.s.close)

    def lines(self, width):
        ref = self.add({"mode": "all", "columns": ["id", "owner", "due", "priority"], "owner": ["Pat Demo", "Lee Demo"]})
        sec = f'[data-id="{ref}"]'
        with T.chrome() as cdp:
            p = self.show(cdp, width)
            p.edit()
            p.until(f"!!document.querySelector('{sec} .wil-add .newb')", "the Add button drew")
            p.js(f"document.querySelector('{sec} .wil-add .newb').click()")
            p.until(f"!!document.querySelector('{sec} .wil-add .ddmenu')", "the Add menu opened")
            self.assertTrue(p.js("!!document.getElementById('theme')"), "the page is Classic")
            return json.loads(p.js(MEASURE % sec))


class AddMenuRender(Render):
    def test_each_add_line_shows_a_plus_icon_at_both_widths(self):
        for width in WIDTHS:
            check_icons(self, self.lines(width), width)

    def test_no_letter_chip_is_drawn_on_an_add_line(self):
        for width in WIDTHS:
            lines = self.lines(width)
            self.assertGreaterEqual(len(lines), 2, width)
            for line in lines:
                self.assertEqual(line["chip"], "none", f"{width}: {line}")
                self.assertFalse(line["letter"], f"{width}: {line}")      # data-kind stays on the line as markup (RAID order); no letter is drawn from it


class Mutant(Render):
    @staticmethod
    def html():
        tmp = Path(tempfile.mkdtemp(prefix="clark-1461-src-"))
        try:
            copy = tmp / "src"
            shutil.copytree(PAGE_SRC, copy)
            tile = copy / "components" / "NewTile.jsx"
            text = tile.read_text(encoding="utf-8")
            assert text.count(ICON) == 1, "the line to remove is not in the copy"
            tile.write_text(text.replace(", " + ICON, ""), encoding="utf-8")
            assert ICON not in tile.read_text(encoding="utf-8"), "the mutant still holds the icon"
            with mock.patch.object(build_page, "SRC", copy):
                return build_page.build("main-test.jsx")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_removing_the_icon_makes_the_render_test_fail(self):
        self.assertIn(ICON, (PAGE_SRC / "components" / "NewTile.jsx").read_text(encoding="utf-8"), "the real file is untouched")
        for width in WIDTHS:
            lines = self.lines(width)
            self.assertGreaterEqual(len(lines), 2, width)
            with self.assertRaises(AssertionError, msg=f"the AP1 check passed on the mutant at {width}"):
                check_icons(self, lines, width)


if __name__ == "__main__":
    unittest.main()
