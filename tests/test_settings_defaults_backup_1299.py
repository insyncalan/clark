"""Row 1299 AP21: the Defaults page's "Copy my backups to" row (ruling 21-11 H3): one input for the computer, help "One place for every project's
backups", no Used by line, no override tag, reads and writes settings.json backup_copy_folder.
Run: python3 dev/run_tests.py test_settings_defaults_backup_1299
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
ROW = "[...document.querySelectorAll('.set-win .setting-row, .set-win [data-setting-row]')].find(r => /Copy my backups to/.test(r.textContent))"


class BackupCopyRow(Base):
    def setUp(self):
        css = theme.css("prototype-2.0")
        self.rig = Rig(self, saved=self.saved, page_html=lambda: page.layer_theme(testpage.html(), css))

    def test_backup_copy_folder_row(self):
        for w in (1400, 900):
            with self.subTest(width=w), chrome() as cdp:
                p = self.page(cdp)
                p.width(w)
                calm(p, "light")
                p.js(f"location.hash = '{address('defaults')}'")
                p.until(LAID, "Settings drew inside its window")
                self.assertTrue(p.js(f"!!({ROW})"), "the Defaults page has the Copy my backups to row")
                self.assertEqual(p.js(f"({ROW}).querySelectorAll('input').length"), 1, "one input")
                self.assertIn("One place for every project's backups", p.js(f"({ROW}).textContent"))
                self.assertEqual(p.js(f"({ROW}).querySelectorAll('[data-used-by]').length"), 0, "no Used by line")
                self.assertEqual(p.js(f"({ROW}).querySelectorAll('[data-override], .override-tag').length"), 0, "no override tag")


if __name__ == "__main__":
    unittest.main()
