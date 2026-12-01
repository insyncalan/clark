"""Row 1299: in Cards the Settings head is not a bar: its h1 is not position sticky.
Run: python3 dev/run_tests.py test_settings_bar_1299
Chrome is required: these tests fail, never skip, without it."""
import unittest

from clark import page, theme
import _testpage as testpage
from test_publish_dialog import Base
from test_publish_route import Rig
from test_server import chrome
from test_settings_bar import calm
from test_settings_head import address


class ClassicBar(Base):
    """AP7 (mock-up FINAL-settings-A7.html:15 .bar): under the Classic theme layer, the top bar of the Settings window is sticky, 62px high,
    padding 14px 26px, its h1 20px weight 600, at 1400 and 900 px."""

    def setUp(self):
        css = theme.css("prototype-2.0")
        self.rig = Rig(self, saved=self.saved, page_html=lambda: page.layer_theme(testpage.html(), css))

    def test_bar_sticky_62px_h1_20px(self):
        with chrome() as cdp:
            p = self.page(cdp)
            for w in (1400, 900):
                p.width(w)
                calm(p, "light")
                p.js(f"location.hash = '{address('people')}'")
                p.until("!!document.querySelector('.set-win .set-nav .set-chip[aria-current]') && !!document.querySelector('.set-win .set-cards').children.length", "Settings drew inside its window")
                got = p.js("(() => { const b = document.querySelector('.set-win > .set-head'), c = getComputedStyle(b), h = getComputedStyle(b.querySelector('h1')); return [c.position, c.height, c.padding, h.fontSize, h.fontWeight].join('|'); })()")
                self.assertEqual(got, "sticky|62px|14px 26px|20px|600", f"at {w}: bar position|height|padding|h1 size|h1 weight")


class CardsBar(Base):
    def test_cards_head_is_not_a_bar(self):
        self.rig = Rig(self, saved=self.saved)
        with chrome() as cdp:
            p = self.page(cdp)
            p.width(1400)
            calm(p, "light")
            p.js(f"location.hash = '{address('people')}'")
            p.until("!!document.querySelector('.set-layout .set-chip[aria-current]') && !!document.querySelector('.set-cards').children.length", "Settings drew")
            self.assertNotEqual(p.js("getComputedStyle(document.querySelector('.set-head h1')).position"), "sticky")


if __name__ == "__main__":
    unittest.main()
