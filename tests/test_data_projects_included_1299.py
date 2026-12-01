"""Row 1299 AP24: the Data page lists "Projects included", at 1400 and 900 px (no theme). Run: python3 dev/run_tests.py test_data_projects_included_1299

Choices the body does not fix: the list is #data-projects-included (a ul of li[data-di-project=<code>] with an input[type=checkbox]); the heading is its h3; the button is
#export-workbook; the note is #data-di-note; the "Data for ..." line is #data-di-for. Excel only: #word-export stays for the tab project (not asserted here)."""
import unittest

import test_projects_overview_ui_1299 as ui
from test_server import chrome


class Included(ui.Overview):
    classic = True

    def test_projects_included_list_and_export_button(self):
        for w in ui.WIDTHS:
            with self.subTest(width=w), chrome() as cdp:
                p = self.page(cdp)
                self.open_settings(p, w, slug="data")
                p.until("!!document.querySelector('#data-card')", "the Data card drew")
                self.assertEqual(p.js("(document.querySelector('#data-projects-included h3') || {}).textContent"), "Projects included")
                self.assertEqual(p.js("[...document.querySelectorAll('#data-projects-included li[data-di-project]')].map(l => l.dataset.diProject)"), ["PUB", "ABC"], "1 row per project")
                self.assertEqual(p.js("(() => { const i = document.querySelector('li[data-di-project=PUB] input'); return [i.checked, i.disabled, i.getAttribute('aria-label')]; })()"),
                                 [True, True, "Include PUB"], "the tab project is ticked and disabled")
                self.assertEqual(p.js("document.querySelector('li[data-di-project=PUB]').textContent.includes('The project in the tab. Always included.')"), True)
                self.assertEqual(p.js("document.querySelector('#data-di-for').textContent"), "Data for PUB")
                self.assertEqual(p.js("document.querySelector('#export-workbook').textContent.trim()"), "Export workbook (1)")
                p.js("document.querySelector('li[data-di-project=ABC] input').click()")
                self.assertEqual(p.js("document.querySelector('#data-di-for').textContent"), "Data for 2 projects")
                self.assertEqual(p.js("document.querySelector('#export-workbook').textContent.trim()"), "Export workbook (2)")
                self.assertEqual(p.js("document.querySelector('#data-di-note').textContent"), "One workbook, a Project column on every sheet")

    test_O_the_page_draws_the_ruled_words_and_one_row_for_each_project = None
    test_O_needs_attention_keeps_only_the_projects_with_something_to_look_at = None
    test_O_a_click_on_a_value_opens_that_setting_for_that_project = None


if __name__ == "__main__":
    unittest.main()
