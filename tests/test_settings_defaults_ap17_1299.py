"""Row 1299 AP17: the Defaults page of the Classic Settings window, in a real browser at 1400 and 900 px. Run: python3 dev/run_tests.py test_settings_defaults_ap17_1299
Asserted: the menu's group "All projects" lists Projects overview, Defaults, Backups in that order; the Defaults page (address slug "defaults") has the group "Defaults for new
and existing projects" with the rows Brand, Not reviewed after (days), Copy my backups to in that order, and the group "When something differs" with the row
"Show overrides in the Projects overview", its help "The amber override tag next to a value" and a switch that is on; the 2 ask clark rows are not here.
Open choices (the body does not fix them): the slug is "defaults" (as the other slugs are the lower-case page word); the rows are read as the page's text in order, so the
markup (class names) is the builder's. Chrome is required: these tests fail, never skip, without it."""
import unittest

from clark import page, theme
import _testpage as testpage
from test_publish_dialog import Base
from test_publish_route import Rig
from test_server import chrome
from test_settings_bar import calm
from test_settings_head import address

WIDTHS = (1400, 900)
GROUP_ONE, GROUP_TWO = "Defaults for new and existing projects", "When something differs"
ROWS_ONE = ["Brand", "Not reviewed after (days)", "Copy my backups to"]
ROW_TWO, HELP_TWO = "Show overrides in the Projects overview", "The amber override tag next to a value"
LAID = "!!document.querySelector('.set-win .set-nav .set-chip[aria-current]') && !!document.querySelector('.set-win .set-cards').children.length"
MENU = "[...document.querySelectorAll('.set-nav .set-group')].map((g) => [g.querySelector('.set-group-name').textContent.trim(), [...g.querySelectorAll('.set-chip')].map((c) => c.textContent.trim())])"


class DefaultsPageAp17(Base):
    def setUp(self):
        css = theme.css("prototype-2.0")
        self.rig = Rig(self, saved=self.saved, page_html=lambda: page.layer_theme(testpage.html(), css))

    def open_settings(self, p, w, slug, mode="light"):
        p.width(w)
        calm(p, mode)
        p.js(f"location.hash = '{address(slug)}'")
        p.until(LAID, "Settings drew inside its window with a marked entry")

    def test_defaults_page_groups_and_rows(self):
        for w in WIDTHS:
            with self.subTest(width=w), chrome() as cdp:
                p = self.page(cdp)
                self.open_settings(p, w, "defaults")
                menu = dict(p.js(MENU))
                self.assertEqual(menu.get("All projects"), ["Projects overview", "Defaults", "Backups"], "Defaults sits between Projects overview and Backups")
                self.assertEqual(p.js("document.querySelector('.set-chip[aria-current]').textContent.trim()"), "Defaults", "the address opens the Defaults page")
                text = p.js("document.querySelector('.set-win .set-cards').innerText")
                at = [text.find(s) for s in [GROUP_ONE] + ROWS_ONE + [GROUP_TWO, ROW_TWO, HELP_TWO]]
                self.assertNotIn(-1, at, "every ruled word is on the page")
                self.assertEqual(at, sorted(at), "the groups and rows are in the ruled order")
                self.assertNotIn("ask clark", text.lower(), "the 2 ask clark rows are not here (their names are not in the body: any 'ask clark' word fails)")
                on = p.js("(() => { const s = document.querySelector('.set-win .set-cards input[type=checkbox], .set-win .set-cards [role=switch]'); "
                          "return s ? (s.checked !== undefined && s.type === 'checkbox' ? s.checked : s.getAttribute('aria-checked') === 'true') : null; })()")
                self.assertIs(on, True, "the Show overrides switch is on by default")
                self.assertTrue(p.js("document.documentElement.scrollWidth <= window.innerWidth"), "no sideways scroll")


if __name__ == "__main__":
    unittest.main()
