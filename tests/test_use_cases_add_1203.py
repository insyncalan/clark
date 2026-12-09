"""Row 1203 AP12 (Add use case): one press of "Add use case" on the Use cases page, then Add in its box, makes one record and opens that record's page at once.

Run: python3 dev/run_tests.py test_use_cases_add_1203
Chrome required (fails, never skips). 1400 and 900 px, light mode, Classic. Fictional data.
  AP12  after Add in the box: the address names the new use case (uc=<its reference>), its page is drawn ([data-ucd]), the list is gone,
        and the project holds exactly one more use case.
"""
import unittest

from test_server import chrome
from test_use_cases_redesign_1325 import Redesign, Base, theme

COUNT = "document.querySelectorAll('#usecases tbody tr[data-uc]').length"
FILL = """((ref) => { const f = document.getElementById('ucF');
  f.ucI.value = ref; f.ucT.value = 'Brand new case ' + ref; f.querySelector('[data-place]').click(); return true; })"""
OPENED = """(() => { const d = document.querySelector('[data-ucd]');
  return { hash: location.hash, page: !!d && !d.hasAttribute('data-missing'), title: d ? (d.querySelector('h1') || {}).textContent : null, list: document.querySelectorAll('#usecases tbody tr[data-uc]').length }; })()"""


class Classic(Redesign, Base):
    css = theme.css("prototype-2.0")
    # the inherited 1325 tests run in their own file; only this file's check runs here
    test_r1_the_page_is_one_flat_table_like_work_items = test_r1_the_look_is_the_work_items_look_measured_on_both_pages = None
    test_r2_a_row_hidden_from_the_client_is_greyed_whole_and_still_visible = test_r3_the_column_chooser = None
    test_r3_commitment_replaces_the_commitment_text_in_the_grey_line = test_r4_grouped_list_keeps_its_headings_and_the_new_columns = None

    def test_add_use_case_opens_the_peek_at_once(self):
        for w in self.widths():
            with self.subTest(width=w), chrome() as cdp:
                p = self.open_page(cdp, w)
                before = p.js(COUNT)
                p.js("document.getElementById('ucAddPage').click()")
                p.until("!!document.getElementById('ucF')", "the Add a use case box opened")
                ref = '7.%d' % (w // 100)   # the subtests share one store: a new reference each
                p.js(FILL + '(%r)' % ref)
                p.until("location.hash.indexOf('uc=') > -1", "the new use case's address")
                p.until("!!document.querySelector('[data-ucd]')", "its page drew")
                got = p.js(OPENED)
                self.assertTrue(got["hash"].endswith("&uc=" + ref), got)
                self.assertTrue(got["page"], "the new use case's own page is open, not 'That use case isn't in this project'")
                self.assertIn("Brand new case " + ref, got["title"] or "")
                self.assertEqual(got["list"], 0, "the list is left behind: one page open, not two")
                p.js("history.back()")
                p.until(f"{COUNT} > 0", "the list again")
                self.assertEqual(p.js(COUNT), before + 1, "exactly one record was made (hostile: not two presses' worth)")


if __name__ == "__main__":
    unittest.main()
