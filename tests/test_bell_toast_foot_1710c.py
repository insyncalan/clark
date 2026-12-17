"""Row 2385 (from the QA of row 1710): in View mode on the Dashboard the "Database refreshed" toast is drawn inside the fixed .toasts slot at the window foot, not in the page flow
(it sat after the last section: off screen until the person scrolled to the end, with its 8 seconds running).

Class Source reads Toast.jsx (no Chrome). Class Foot measures in Chrome at 1400 and 900, light and dark, in a 700 px window; Chrome is required, these fail without it.
Run: python3 dev/run_tests.py test_bell_toast_foot_1710c
"""
import re
import unittest

from clark import page, theme
from _paths import ROOT
import _testpage as testpage
import test_report_editor as tre
from test_inline_67 import size
from test_report_editor import Base
from test_server import chrome

TOAST = (ROOT / "src" / "clark" / "page" / "src" / "edit" / "Toast.jsx").read_text(encoding="utf-8")


def classic_html():
    return page.layer_theme(testpage.html(), theme.css("prototype-2.0"))


class Source(unittest.TestCase):
    def test_the_view_mode_refresh_toast_is_drawn_inside_the_toasts_slot(self):
        """Mutant: return the bare <RefreshToast /> again (no .toasts wrapper), or drop the `refreshed.value` guard (an empty fixed slot in View): red."""
        line = re.search(r'(?m)^  if \(mode\.value !== "edit" && view\.value === "dashboard"\) return (.*?);\s*//', TOAST)
        self.assertTrue(line, "the View branch of Toast()")
        self.assertIn('<div class="toasts"><RefreshToast /></div>', line.group(1))
        self.assertIn("refreshed.value", line.group(1), "no empty slot while nothing is shown")
        self.assertNotRegex(line.group(1), r'role=|aria-live', "no second live region: the toast has its own")


class Foot(Base):
    def setUp(self):
        super().setUp()
        self.s.close()
        self.s = tre.real_server(self.store.path, self.store.data_for, page_html=classic_html, seam=self.seam)      # the toast's look is the Classic theme's
        self.addCleanup(self.s.close)

    def shown(self, cdp, width, dark):
        p = self.visit(cdp)
        size(cdp, p, width, 700)
        p.until("!!window.clarkPage && !!window.clarkPage.refreshed", "the test hook is there")
        if dark:
            p.js("document.documentElement.dataset.theme='dark'")
        p.js("window.clarkPage.refreshed()")
        p.until("!!document.querySelector('.toast.refresh')", "the toast is drawn")
        p.until("document.querySelector('.toast.refresh').getAnimations().length === 0", "the entrance animation (m-up, 8 px) has settled before anything is measured")
        return p

    GEOM = ("(function(){var t=document.querySelector('.toast.refresh'), r=t.getBoundingClientRect();"
            "return {top:r.top, bottom:r.bottom, h:window.innerHeight, fixed:getComputedStyle(t.closest('.toasts')).position, scrollX:document.documentElement.scrollWidth - document.documentElement.clientWidth, tall:document.documentElement.scrollHeight > window.innerHeight};})()")

    def test_the_refreshed_toast_is_inside_the_window_in_view_mode(self):      # AP1
        for width in (1400, 900):
            for dark in (False, True):
                with self.subTest(width=width, dark=dark), chrome() as cdp:
                    p = self.shown(cdp, width, dark)
                    g = p.js(self.GEOM)
                    self.assertLessEqual(g["bottom"], g["h"], "no part of the toast below the fold")
                    self.assertAlmostEqual(g["h"] - g["bottom"], 16, delta=1.5, msg="bottom 16 px above the window foot")
                    self.assertGreaterEqual(g["top"], 0)
                    self.assertLessEqual(g["scrollX"], 0, "no sideways scroll")

    def test_the_refreshed_toast_stays_at_the_foot_when_the_page_scrolls(self):      # AP2
        for width in (1400, 900):
            for dark in (False, True):
                with self.subTest(width=width, dark=dark), chrome() as cdp:
                    p = self.shown(cdp, width, dark)
                    before = p.js(self.GEOM)
                    self.assertEqual(before["fixed"], "fixed", "in the fixed slot, not in the page flow")
                    self.assertTrue(before["tall"], "the page is taller than the window, so the scroll below moves something")
                    p.js("window.scrollTo(0, document.documentElement.scrollHeight)")
                    p.js("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
                    after = p.js(self.GEOM)
                    self.assertAlmostEqual(after["top"], before["top"], delta=1, msg="same top after the page scrolls")


if __name__ == "__main__":
    unittest.main()
