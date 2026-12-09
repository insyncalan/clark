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

TWO = [{"code": "PUB", "name": "Harbour Bridge Programme", "open": 3}, {"code": "ABC", "name": "Second Programme", "open": 1}]
TAG = "[...document.querySelectorAll('.set-win [data-override-tag]')]"
SWITCH = "document.querySelector('.set-win #defaults-overrides[role=switch]')"
# the colour the page resolves a token to, read by painting a probe (so light and dark are each checked at their own value)
PAINT = ("((prop, token) => { const e = document.createElement('i'); e.style[prop] = 'var(' + token + ')'; document.querySelector('.set-win').appendChild(e); "
         "const v = getComputedStyle(e)[prop]; e.remove(); return v; })")


def row(code, name, **kw):
    r = {"code": code, "name": name, "asking": False, "brand": "generic", "brand_override": False, "folders": 0, "review_days": 14, "review_override": False,
         "client_folder": "Clients/" + code, "last_backup_days": 0, "attention": []}
    r.update(kw)
    return r


class Service:
    def read(self):
        rows = [row("PUB", "Harbour Bridge Programme"), row("ABC", "Second Programme", review_days=30, review_override=True, brand="acme", brand_override=True)]
        return 200, {"ok": True, "projects": rows, "attention_count": 0, "default_brand": "generic", "default_review_days": 14}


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

    def test_amber_tag_on_and_off(self):
        self.rig.httpd.projects = lambda archived=False: TWO
        self.rig.httpd.projects_overview = Service()
        for w in (1400, 900):
            for mode in ("light", "dark"):
                with self.subTest(width=w, mode=mode), chrome() as cdp:
                    p = self.page(cdp)
                    p.width(w)
                    calm(p, mode)
                    p.js(f"location.hash = '{address('defaults')}'")
                    p.until(LAID, "Settings drew inside its window")
                    p.until(f"{TAG}.length === 2", "the amber tag shows on Brand and on Not reviewed after while the switch is on (default on)")
                    self.assertEqual(p.js(f"{SWITCH}.getAttribute('aria-checked')"), "true")
                    self.assertEqual(p.js(f"{TAG}.map(e => e.closest('[data-setting-row], .set-row').querySelector('input, #defaults-brand') ? 1 : 0).reduce((a, b) => a + b, 0)"), 2, "one tag in each of the two rows")
                    ink, ground = p.js(f"[({PAINT})('color', '--status-amber-text'), ({PAINT})('backgroundColor', '--tone-amber-tint')]")
                    for e in range(2):
                        self.assertEqual(p.js(f"getComputedStyle({TAG}[{e}]).color"), ink, "the Classic amber text token")
                        self.assertEqual(p.js(f"getComputedStyle({TAG}[{e}]).backgroundColor"), ground, "the amber tint ground")
                    if mode == "dark":
                        self.assertEqual(ground, "rgb(53, 42, 16)", "#352A10 in the dark theme")
                    p.js(f"{SWITCH}.click()")
                    p.until(f"{TAG}.length === 0", "the tag is hidden when the switch is off")
                    self.assertEqual(p.js(f"{SWITCH}.getAttribute('aria-checked')"), "false")
                    self.assertEqual(p.js("document.querySelectorAll('.set-win [data-used-by]').length"), 2, "the Used by lines stay")
                    p.js(f"{SWITCH}.click()")
                    p.until(f"{TAG}.length === 2", "on again: the tags are back")


if __name__ == "__main__":
    unittest.main()
