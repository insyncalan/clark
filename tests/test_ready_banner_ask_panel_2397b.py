"""Row 2403 (defect of row 2397, AP1 to AP3): with the ask clark panel open, the page-wide readiness failure banner keeps its text and buttons in the part the panel does not cover
(the panel is fixed at the right edge and sets --ask-w on the page); with the panel closed the banner is the one of row 2397. Classic only; Chrome at 1400 and 900, light and dark,
osascript is never reached. AP4 is by eye (pictures go with the PR).

Run: python3 dev/run_tests.py test_ready_banner_ask_panel_2397b
"""
import unittest

from _paths import SRC  # noqa: F401
import test_ready_mockup_match_2397 as base
import test_readiness_strip_1626b as strip_tests
from test_server import wait

OPEN = "document.dispatchEvent(new KeyboardEvent('keydown', {key: 'j', ctrlKey: true, bubbles: true})); true"
GEOMETRY = """(() => { const card = document.querySelector('[data-ready-card]'), panel = document.querySelector('#ask-panel'), page = document.documentElement.clientWidth;
  const right = (e) => e.getBoundingClientRect().right, parts = [...card.querySelectorAll('h3, p, button')];
  return { page: page, cardW: card.getBoundingClientRect().width, cardLeft: card.getBoundingClientRect().left, panelLeft: panel ? panel.getBoundingClientRect().left : null,
           reason: right(card.querySelectorAll('p')[0]), text: Math.max(...parts.map(right)), padRight: getComputedStyle(card).paddingRight, askW: getComputedStyle(document.documentElement).getPropertyValue('--ask-w').trim(),
           under: parts.filter((e) => { const r = e.getBoundingClientRect(), t = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return !(t === e || e.contains(t)); }).map((e) => e.tagName + ':' + e.textContent.slice(0, 20)) }; })()"""


class AskPanel(unittest.TestCase):
    setUp, passed_before, appearance, held, screens = strip_tests.Strip.setUp, strip_tests.Strip.passed_before, strip_tests.Strip.appearance, strip_tests.Strip.held, strip_tests.Strip.screens
    server, banners = base.Mockup.server, base.Mockup.banners

    def fixed(self):
        return base.view(base.failure("shortcut_broken", base.BROKEN))

    def with_panel(self):
        """Each (js, name, width) with the banner up and the ask clark panel open (its box is on the page)."""
        for js, name, width in self.banners(self.fixed(), "#settings&p=ABC&s=claude"):
            js(OPEN)
            self.assertTrue(wait(lambda: js("!!document.querySelector('#ask-panel') && document.querySelector('#ask-panel').getBoundingClientRect().width > 100"), 30), "the panel is open")
            wait(lambda: js("document.documentElement.style.getPropertyValue('--ask-w') !== '0px'"), 10)
            yield js, name, width

    # ----- AP1 -----
    def test_banner_text_stays_clear_of_the_open_ask_panel(self):
        for js, name, width in self.with_panel():
            g = js(GEOMETRY)
            self.assertLessEqual(g["text"], g["panelLeft"], f"0 px of text under the panel: {g}")
            self.assertEqual(g["under"], [], f"every title, line and button is the top thing at its centre: {g}")

    # ----- AP2 -----
    def test_reason_line_wraps_left_of_the_panel(self):
        for js, name, width in self.with_panel():
            g = js(GEOMETRY)
            self.assertLessEqual(g["reason"], g["panelLeft"] - 8, f"the reason line ends 8 px or more left of the panel: {g}")

    # ----- AP3 -----
    def test_closed_panel_leaves_the_banner_unchanged(self):
        for js, name, width in self.banners(self.fixed(), "#settings&p=ABC&s=claude"):
            g = js(GEOMETRY)
            self.assertEqual((g["cardW"], g["cardLeft"], g["page"]), (g["page"], 0, g["page"]), f"as wide as the page: {g}")
            self.assertEqual(g["padRight"], "20px", f"the row 2397 padding: {g}")

    # ----- case 4 of the ticket -----
    def test_banner_buttons_stay_clickable_with_the_panel_open(self):
        for js, name, width in self.with_panel():
            js("window.__again = 0; document.querySelector('[data-ready-again]').addEventListener('click', () => { window.__again++; }, true)")
            r = js("(() => { const b = document.querySelector('[data-ready-again]').getBoundingClientRect(); const t = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2); return !!t && !!t.closest('[data-ready-again]'); })()")
            self.assertTrue(r, "Check again is the top thing at its centre, not the panel")


if __name__ == "__main__":
    unittest.main()
