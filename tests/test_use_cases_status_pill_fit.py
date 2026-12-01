"""Row 1856 (Use cases list, Classic only): every Status pill ('On track', 'High risk') stays inside its Status column and clear of the Owner cell.

Run: python3 dev/run_tests.py test_use_cases_status_pill_fit
Chrome at 1400 and 900 px (fictional data). Page words: none new.
"""
import re
import unittest

from _paths import SRC
from test_server import chrome

import test_use_cases_list as ucl

RULES = (SRC / "clark" / "themes" / "prototype-2.0" / "rules.css").read_text(encoding="utf-8")
PILL, PAD = 89, 16      # the widest pill ('High risk') as measured, and the cell's side padding the column must also keep

PROBE = """(() => [...document.querySelectorAll('#usecases .ucl-table tbody tr')].map((tr) => {
  const td = tr.querySelector('td.c-status'), pill = td && td.querySelector('[data-status]'), own = tr.querySelector('td.c-owner');
  if (!pill) return null;
  const c = td.getBoundingClientRect(), p = pill.getBoundingClientRect(), o = own ? own.getBoundingClientRect() : null;
  return { word: pill.textContent.trim(), cellL: c.left, cellR: c.right, pillL: p.left, pillR: p.right, w: p.width, scroll: pill.scrollWidth, client: pill.clientWidth,
           ownerL: o ? o.left : null, overflow: getComputedStyle(pill).textOverflow }; }).filter(Boolean))()"""


class Fit(ucl.Setup):
    THEME = "prototype-2.0"

    def measure(self, width):
        with chrome() as cdp:
            p = self.show(cdp, width=width)
            got = p.js(PROBE)
        self.assertTrue({"On track", "High risk"} <= {g["word"] for g in got}, f"{width}: the sample shows both words")
        return got

    def test_a_status_pill_stays_inside_its_column(self):
        for width in (1400, 900):
            for g in self.measure(width):
                with self.subTest(width=width, word=g["word"]):
                    self.assertLessEqual(g["pillR"], g["cellR"] + 0.5, f"{width} {g['word']}: pill {g['w']:.0f} px, ends {g['pillR']:.0f}, cell ends {g['cellR']:.0f}")

    def test_the_longest_status_word_is_not_cut(self):
        for width in (1400, 900):
            for g in self.measure(width):
                with self.subTest(width=width, word=g["word"]):
                    self.assertLessEqual(g["scroll"], g["client"] + 1, f"{width} {g['word']}: text {g['scroll']} px in {g['client']} px")
                    self.assertNotEqual(g["overflow"], "ellipsis")

    def test_the_owner_cell_does_not_overlap_a_pill(self):
        for width in (1400, 900):
            for g in self.measure(width):
                with self.subTest(width=width, word=g["word"]):
                    if g["ownerL"] is not None:
                        self.assertLessEqual(g["pillR"], g["ownerL"] + 0.5, f"{width} {g['word']}: pill ends {g['pillR']:.0f}, owner starts {g['ownerL']:.0f}, cell {g['cellL']:.0f}-{g['cellR']:.0f}")

    def test_the_status_column_is_wide_enough_for_the_longest_pill(self):
        for sel in (".ucl-table .c-status", ".ucl-table.items .c-status"):
            widths = [int(w) for w in re.findall(r"(?m)^\s*" + re.escape(sel) + r" \{ width: (\d+)px", RULES)]
            self.assertTrue(widths, sel)
            for w in widths:
                self.assertGreaterEqual(w, PILL + PAD, f"{sel} is {w} px; 'High risk' is {PILL} px plus {PAD} px padding")


if __name__ == "__main__":
    unittest.main()
