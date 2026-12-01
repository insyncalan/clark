"""Row 1299 AP19: the Defaults page's "Not reviewed after (days)" row (ruling 21-11, mock-up FINAL-settings-A7.html:82 inp(...,70)).
Run: python3 dev/run_tests.py test_settings_defaults_1299
Chrome is required: these tests fail, never skip, without it."""
import unittest

from clark import page, theme
import _testpage as testpage
from test_publish_dialog import Base
from test_publish_route import Rig
from test_server import chrome
from test_settings_bar import calm
from test_settings_head import address

REFUSED = "Choose a whole number of days from 1 to 365. Nothing was changed."
LAID = "!!document.querySelector('.set-win .set-nav .set-chip[aria-current]') && !!document.querySelector('.set-win .set-cards').children.length"
ROW = "document.querySelector('.set-win #defaults-review-days')"


class DefaultsReviewDays(Base):
    def setUp(self):
        css = theme.css("prototype-2.0")
        self.rig = Rig(self, saved=self.saved, page_html=lambda: page.layer_theme(testpage.html(), css))

    def test_review_days_default_70px_and_refusal(self):
        for w in (1400, 900):
            with self.subTest(width=w), chrome() as cdp:
                p = self.page(cdp)
                p.width(w)
                calm(p, "light")
                p.js(f"location.hash = '{address('defaults')}'")
                p.until(LAID, "Settings drew inside its window")
                self.assertTrue(p.js(f"!!{ROW}"), "the Defaults page has the Not reviewed after (days) box")
                self.assertEqual(p.js(f"{ROW}.value"), "14", "the default is 14 (install_defaults.review_days, schema.sql)")
                self.assertEqual(p.js(f"getComputedStyle({ROW}).width"), "70px")
                p.js(f"(() => {{ const e = {ROW}; e.focus(); e.value = '0'; e.dispatchEvent(new Event('input', {{bubbles: true}})); e.blur(); }})()")
                p.until("!!document.querySelector('[data-review-days-bad]') && document.querySelector('[data-review-days-bad]').textContent.length > 0", "the refusal shows")
                self.assertEqual(p.js("document.querySelector('[data-review-days-bad]').textContent"), REFUSED)
                self.assertEqual(p.js(f"{ROW}.value"), "14", "the box goes back to the number in use")


if __name__ == "__main__":
    unittest.main()
