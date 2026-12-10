"""Row 1299 AP24: a second click on Export workbook while the first run is going does nothing; it must not report "Saved N of M" for projects that were only busy.
Run: python3 dev/run_tests.py test_data_double_click_1299"""
import unittest

import test_projects_overview_ui_1299 as ui
from test_server import chrome


class DoubleClick(ui.Overview):
    classic = True

    test_O_the_page_draws_the_ruled_words_and_one_row_for_each_project = None
    test_O_needs_attention_keeps_only_the_projects_with_something_to_look_at = None
    test_O_a_click_on_a_value_opens_that_setting_for_that_project = None

    def test_a_second_click_while_exporting_asks_once_and_says_no_failure(self):
        for w in ui.WIDTHS:
            with self.subTest(width=w), chrome() as cdp:
                p = self.page(cdp)
                self.open_settings(p, w, slug="data")
                p.until("!!document.querySelector('#data-card')", "the Data card drew")
                p.js("window.__asked = []; window.__done = 0; const f = window.fetch; window.fetch = function (u, o) { if (String(u).indexOf('/api/export') === 0) { window.__asked.push(String(u)); const a = arguments; return new Promise((r) => setTimeout(r, 600)).then(() => f.apply(window, a)).finally(() => { window.__done++; }); } return f.apply(this, arguments); }")
                p.js("document.querySelector('li[data-di-project=ABC] input').click()")
                p.js("document.querySelector('#export-workbook').click(); document.querySelector('#export-workbook').click()")
                p.until("window.__done >= 2", "both projects were asked")
                p.until("new Promise((r) => setTimeout(() => r(true), 800))", "the run settled")
                self.assertEqual(sorted(p.js("window.__asked")), ["/api/export?project=ABC", "/api/export?project=PUB"], "each project asked once")
                self.assertEqual(p.js("[...document.querySelectorAll('.toast')].map(t => t.textContent).filter(t => t.includes('Saved '))"), ["Saved 1 of 2Close"], "one summary line, ABC is no project of the rig so it is the only real failure; a busy project is not counted")


if __name__ == "__main__":
    unittest.main()
