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
                self.assertEqual(p.js("!!document.querySelector('#data-di-note')"), False, "no One workbook note until epic 1706 part C")
                self.assertEqual(p.js("document.querySelector('#data-card').textContent.includes('One workbook')"), False)
                self.assertEqual(p.js("(() => { const w = document.querySelector('#word-export'); return [w.tagName, w.type, w.textContent.trim(), w.hasAttribute('data-word-export'), w.disabled]; })()"),
                                 ["BUTTON", "button", "Export to Word…", True, False], "#word-export is the same with the Projects included list")

    def test_export_is_one_workbook_not_one_file_per_project(self):
        """Row 1737 (PM ruling 10-12): ticking a project asks the server ONCE and saves ONE file named by the tab project; "Saved N of M" only when the server left a project out."""
        for w in ui.WIDTHS:
            with self.subTest(width=w), chrome() as cdp:
                p = self.page(cdp)
                self.open_settings(p, w, slug="data")
                p.until("!!document.querySelector('#data-card')", "the Data card drew")
                p.js("window.__asked = []; window.__saved = []; window.__skip = ''; const f = window.fetch;"
                     " window.fetch = function (u, o) { if (String(u).indexOf('/api/export') !== 0) return f.apply(this, arguments); window.__asked.push(String(u));"
                     " return Promise.resolve(new Response(new Blob(['x']), {status: 200, headers: {'Content-Disposition': 'attachment; filename=\"PUB work items.xlsx\"', 'X-Export-Skipped': window.__skip}})); };"
                     " HTMLAnchorElement.prototype.click = function () { window.__saved.push(this.download); };")
                p.js("document.querySelector('li[data-di-project=ABC] input').click()")
                p.js("document.querySelector('#export-workbook').click()")
                p.until("[...document.querySelectorAll('.toast')].some(t => t.textContent.includes('Your browser has saved'))", "the file was saved")
                self.assertEqual(p.js("window.__asked"), ["/api/export?project=PUB&also=ABC"], "one request, the tab project first")
                self.assertEqual(p.js("window.__saved"), ["PUB work items.xlsx"], "one file, named by the tab project")
                self.assertEqual(p.js("[...document.querySelectorAll('.toast')].some(t => t.textContent.includes('Saved '))"), False, "nothing was left out: no Saved N of M")
                p.js("window.__skip = 'ABC'; window.__asked = []; window.__saved = []; document.querySelector('#export-workbook').click()")
                p.until("[...document.querySelectorAll('.toast')].some(t => t.textContent.includes('Saved 1 of 2'))", "ABC was left out: one line says so")
                self.assertEqual(p.js("window.__saved.length"), 1, "still one file")

    test_O_the_page_draws_the_ruled_words_and_one_row_for_each_project = None
    test_O_needs_attention_keeps_only_the_projects_with_something_to_look_at = None
    test_O_a_click_on_a_value_opens_that_setting_for_that_project = None

class NotListed(Included):
    """The project list does not hold the tab project (PUB): the list, the count and the export still include it."""

    def setUp(self):
        super().setUp()
        self.rig.httpd.projects = lambda archived=False: [ui.TWO[1], {"code": "DEF", "name": "Third Programme", "open": 0}]

    test_projects_included_list_and_export_button = None

    def test_a_the_tab_project_is_counted_when_the_list_lacks_it(self):
        for w in ui.WIDTHS:
            with self.subTest(width=w), chrome() as cdp:
                p = self.page(cdp)
                self.open_settings(p, w, slug="data")
                p.until("!!document.querySelector('#data-card')", "the Data card drew")
                self.assertEqual(p.js("[...document.querySelectorAll('#data-projects-included li[data-di-project]')].map(l => l.dataset.diProject)"), ["PUB", "ABC", "DEF"])
                self.assertEqual(p.js("(() => { const i = document.querySelector('li[data-di-project=PUB] input'); return [i.checked, i.disabled]; })()"), [True, True])
                self.assertEqual(p.js("document.querySelector('#export-workbook').textContent.trim()"), "Export workbook (1)", "never (0)")
                self.assertEqual(p.js("document.querySelector('#data-di-for').textContent"), "Data for PUB")

    def test_b_a_failed_project_does_not_stop_the_rest_and_one_line_says_how_many_saved(self):
        for w in ui.WIDTHS:
            with self.subTest(width=w), chrome() as cdp:
                p = self.page(cdp)
                self.open_settings(p, w, slug="data")
                p.until("!!document.querySelector('#data-card')", "the Data card drew")
                p.js("window.__asked = []; const f = window.fetch; window.fetch = function (u, o) { if (String(u).indexOf('/api/export') === 0) window.__asked.push(String(u)); return f.apply(this, arguments); }")
                p.js("document.querySelector('li[data-di-project=ABC] input').click()")
                p.js("document.querySelector('li[data-di-project=DEF] input').click()")
                p.js("document.querySelector('#export-workbook').click()")
                p.until("[...document.querySelectorAll('.toast')].some(t => t.textContent.includes('Saved 1 of 3'))", "the one summary line")
                self.assertEqual(p.js("window.__asked"), ["/api/export?project=PUB&also=ABC,DEF"], "one request for all ticked projects: ABC and DEF are no project of the rig, so the server leaves them out and PUB saves")


if __name__ == "__main__":
    unittest.main()
