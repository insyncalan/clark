"""Row 1299: in Cards the Settings content keeps its width: .set-cards max-width is not 760px.
Run: python3 dev/run_tests.py test_settings_content_1299
Chrome is required: these tests fail, never skip, without it."""
import unittest

from clark import page, theme
import _testpage as testpage
from test_publish_dialog import Base
from test_publish_route import Rig
from test_server import chrome
from test_settings_bar import calm
from test_settings_head import address


class CardsContent(Base):
    def test_cards_keeps_its_content(self):
        self.rig = Rig(self, saved=self.saved)
        with chrome() as cdp:
            p = self.page(cdp)
            p.width(1400)
            calm(p, "light")
            p.js(f"location.hash = '{address('people')}'")
            p.until("!!document.querySelector('.set-layout .set-chip[aria-current]') && !!document.querySelector('.set-cards').children.length", "Settings drew")
            self.assertNotEqual(p.js("getComputedStyle(document.querySelector('.set-cards')).maxWidth"), "760px")


class ClassicContent(Base):
    """AP8 (mock-up FINAL-settings-A7.html:18,20,21,30), Classic only: the content column, a group and a row, at 1400 and 900."""

    def setUp(self):
        css = theme.css("prototype-2.0")
        self.rig = Rig(self, saved=self.saved, page_html=lambda: page.layer_theme(testpage.html(), css))

    def test_content_width_padding_group_and_row(self):
        want_pad = {1400: "6px 26px 40px", 900: "6px 16px 40px"}
        for w in (1400, 900):
            with self.subTest(width=w), chrome() as cdp:
                p = self.page(cdp)
                p.width(w)
                calm(p, "light")
                p.js(f"location.hash = '{address('profile')}'")
                p.until("!!document.querySelector('.set-win .set-cards .frame .set-row')", "Settings drew a group with a row")
                r = p.js("(() => { const c = document.querySelector('.set-win .set-cards'), cs = getComputedStyle(c), g = getComputedStyle(c.querySelector('.frame')),"
                         " rw = c.querySelectorAll('.set-row')[1] || c.querySelector('.set-row'), rs = getComputedStyle(rw);"
                         " return {max: cs.maxWidth, pad: cs.paddingTop + ' ' + cs.paddingRight + ' ' + cs.paddingBottom + ' ' + cs.paddingLeft, radius: g.borderTopLeftRadius,"
                         " gpad: g.paddingTop + ' ' + g.paddingRight + ' ' + g.paddingBottom + ' ' + g.paddingLeft, min: rs.minHeight, top: rs.borderTopWidth + ' ' + rs.borderTopStyle}; })()")
                side = want_pad[w].split(" ")[1]
                top, bottom = want_pad[w].split(" ")[0], want_pad[w].split(" ")[2]
                self.assertEqual(r["max"], "760px")
                self.assertEqual(r["pad"], f"{top} {side} {bottom} {side}")
                self.assertEqual(r["radius"], "12px")
                self.assertEqual(r["gpad"], "2px 16px 2px 16px")
                self.assertEqual(r["min"], "46px")
                self.assertEqual(r["top"], "1px solid")


if __name__ == "__main__":
    unittest.main()
