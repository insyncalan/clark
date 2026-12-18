"""Row 2386 (from the QA of row 1710, finding B): the fixed View/Edit switch (#mode-pill, fixed, right 20 px) sat over the Critical banner's Mark as read button,
so a real press reached the switch and the banner stayed. The banner now leaves room on its right (padding-right of 100 px or more).

Class Source reads rules-2.css (no Chrome). Class Overlap measures and presses in Chrome at 1400 and 900, light and dark; Chrome is required, these fail without it.
Run: python3 dev/run_tests.py test_bell_banner_switch_1710d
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

RULES = (ROOT / "src" / "clark" / "themes" / "prototype-2.0" / "rules-2.css").read_text(encoding="utf-8")
CRIT = ("(function(){var d=new Date(), iso=d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0');"
        "return [{id:'c0', severity:'critical', title:'Upgrade required', body:'Made-up notice.', date:iso}];})")


def classic_html():
    return page.layer_theme(testpage.html(), theme.css("prototype-2.0"))


def right_padding_px(css):
    """The right padding in px set by the last declaration (padding-right, or the padding shorthand) in a .crit-banner { } rule; None if none."""
    got = None
    for m in re.finditer(r'(?m)^\.crit-banner\s*\{([^}]*)\}', css):
        for decl in re.finditer(r'(?<![-\w])(padding-right|padding)\s*:\s*([^;]+?)\s*(?:;|$)', m.group(1)):
            prop, val = decl.group(1), decl.group(2)
            if prop == "padding":
                parts = val.split()
                val = parts[0] if len(parts) == 1 else parts[1]      # 1 value: all sides; 2, 3 or 4 values: the second is the right
            px = re.fullmatch(r'(\d+(?:\.\d+)?)px', val)
            got = float(px.group(1)) if px else 0.0
    return got


class Source(unittest.TestCase):
    def test_the_banner_leaves_100px_or_more_on_its_right_for_the_switch(self):
        """Mutant: drop the padding-right (the tokened padding is under 100 px) or set it under 100 px: red."""
        got = right_padding_px(RULES)
        self.assertIsNotNone(got, "a .crit-banner rule with a right padding")
        self.assertGreaterEqual(got, 100, "room for the fixed switch (right 20 px, about 74 px wide)")


class Overlap(Base):
    def setUp(self):
        super().setUp()
        self.s.close()
        self.s = tre.real_server(self.store.path, self.store.data_for, page_html=classic_html, seam=self.seam)      # the banner and switch are the Classic theme's
        self.addCleanup(self.s.close)

    def shown(self, cdp, width, dark):
        p = self.visit(cdp)
        size(cdp, p, width, 700)
        p.until("!!window.clarkPage && !!window.clarkPage.pushNotices", "the test hook is there")
        if dark:
            p.js("document.documentElement.dataset.theme='dark'")
        p.js(f"window.clarkPage.pushNotices({CRIT}())")
        p.until("!!document.querySelector('#crit-read') && !!document.querySelector('#mode-pill')", "the banner and the switch are drawn")
        p.until("document.getAnimations().length === 0", "every entrance animation has settled before anything is measured")
        return p

    BOXES = ("(function(){var b=document.querySelector('#crit-read').getBoundingClientRect(), s=document.querySelector('#mode-pill').getBoundingClientRect();"
             "return {b:[b.left,b.top,b.right,b.bottom], s:[s.left,s.top,s.right,s.bottom], scrollX:document.documentElement.scrollWidth - document.documentElement.clientWidth};})()")

    def press(self, p, x, y):
        common = {"x": x, "y": y, "button": "left"}
        p.cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y}, p.sid)
        p.cdp.call("Input.dispatchMouseEvent", {"type": "mousePressed", "buttons": 1, "clickCount": 1, **common}, p.sid)
        p.cdp.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "buttons": 0, "clickCount": 1, **common}, p.sid)

    def test_the_switch_does_not_cover_mark_as_read(self):      # AP1
        for width in (1400, 900):
            for dark in (False, True):
                with self.subTest(width=width, dark=dark), chrome() as cdp:
                    p = self.shown(cdp, width, dark)
                    g = p.js(self.BOXES)
                    b, s = g["b"], g["s"]
                    overlap_x = min(b[2], s[2]) - max(b[0], s[0])
                    overlap_y = min(b[3], s[3]) - max(b[1], s[1])
                    self.assertFalse(overlap_x > 0 and overlap_y > 0, f"the two boxes overlap: button {b}, switch {s}")
                    self.assertLessEqual(g["scrollX"], 0, "no sideways scroll")

    def test_a_real_press_on_mark_as_read_removes_the_banner(self):      # AP2
        for width in (1400, 900):
            for dark in (False, True):
                with self.subTest(width=width, dark=dark), chrome() as cdp:
                    p = self.shown(cdp, width, dark)
                    b = p.js(self.BOXES)["b"]
                    x, y = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
                    self.assertEqual(p.js(f"document.elementFromPoint({x}, {y}).closest('#crit-read') ? 'button' : 'other'"), "button", "the button is the top element at its centre")
                    self.press(p, x, y)
                    p.until("!document.querySelector('#crit-banner')", "the banner is gone after one real press")

    def test_the_switch_still_toggles_view_and_edit(self):      # AP3
        for width in (1400, 900):
            for dark in (False, True):
                with self.subTest(width=width, dark=dark), chrome() as cdp:
                    p = self.shown(cdp, width, dark)
                    g = p.js("(function(){var e=document.querySelector('#mode-pill'), r=e.getBoundingClientRect();"
                             "return [getComputedStyle(e).position, document.documentElement.clientWidth - r.right];})()")
                    self.assertEqual(g[0], "fixed")
                    self.assertAlmostEqual(g[1], 20, delta=1.5, msg="right 20 px")
                    for want in ("edit", "view"):
                        r = p.js(f"(function(){{var r=document.querySelector('#mode-pill [data-mode={want}]').getBoundingClientRect();return [r.left + r.width/2, r.top + r.height/2];}})()")
                        self.press(p, r[0], r[1])
                        p.until(f"document.querySelector('#mode-pill [data-mode={want}]').getAttribute('aria-pressed') === 'true'", f"the switch is on {want}")


if __name__ == "__main__":
    unittest.main()
