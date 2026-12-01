"""Row 1299 AP20: the "Used by N of M projects; K override it" sub-line on the Brand and Not reviewed rows of the Defaults page (ruling 21-11 H7).
Run: python3 dev/run_tests.py test_defaults_usedby_1299
Chrome is required: these tests fail, never skip, without it."""
import unittest

from clark import page, theme
import _testpage as testpage
from test_publish_dialog import Base
from test_publish_route import Rig
from test_server import chrome
from test_settings_bar import calm
from test_settings_head import address

LAID = "!!document.querySelector('.set-win .set-nav .set-chip[aria-current]') && !!document.querySelector('.set-win .set-cards').children.length"
LINES = "[...document.querySelectorAll('.set-win [data-used-by]')].map(e => e.textContent.trim())"


class UsedBy(Base):
    def setUp(self):
        css = theme.css("prototype-2.0")
        self.rig = Rig(self, saved=self.saved, page_html=lambda: page.layer_theme(testpage.html(), css))

    def test_used_by_line_and_singulars(self):
        for w in (1400, 900):
            with self.subTest(width=w), chrome() as cdp:
                p = self.page(cdp)
                p.width(w)
                calm(p, "light")
                p.js(f"location.hash = '{address('defaults')}'")
                p.until(LAID, "Settings drew inside its window")
                lines = p.js(LINES)
                self.assertEqual(len(lines), 2, "one Used by line on Brand and one on Not reviewed after, none on Copy my backups to")
                import re
                for t in lines:
                    m = re.fullmatch(r"Used by (\d+) of (\d+) projects?; (none override it|1 overrides it|\d+ override it)", t)
                    self.assertIsNotNone(m, "the ruled words: " + t)
                    n, total, tail = int(m[1]), int(m[2]), m[3]
                    self.assertTrue(n <= total)
                    self.assertEqual(t.startswith(f"Used by {n} of {total} project;"), total == 1 and n == 1 or False, "singular only for 1 of 1 project")
                    self.assertFalse(tail.startswith("1 override it") or tail.startswith("0 "), "singulars: 1 overrides it, none override it")


if __name__ == "__main__":
    unittest.main()
