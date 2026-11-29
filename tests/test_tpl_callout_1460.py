"""Row 1460: the published file never carries Edit's "not shown in View" tag for a callout.
Only the Edit-only gate in Section.jsx keeps the tag out; this pins it on the file a client opens.
The matching Edit side is test_tpl_callout.py::Page::test_edit_tags_the_hidden_part_in_the_ticket_words_and_view_has_no_tag.

Run: python3 dev/run_tests.py test_tpl_callout_1460
Fictional rows. Page checks at 1400 and 900, light.
"""
import json

from _demo import USER
from _publish import PublishedFile
import test_glance_page as glance
from test_server import chrome

GOOD = {"v": 1, "tone": "decision", "title": "Fictional decision", "paras": ["Fictional words about the budget."]}
STRINGS = ("Tile not shown in View", "Heading not shown in View", "Heading and tile not shown in View")
CASES = (("tile off", False, True), ("heading off", True, False), ("both off", False, False))


class Page(PublishedFile, glance.Setup):
    def seed(self, tile, heading):
        self.demo.plant_builtin_sections()
        with self.store.step("dashboard", USER) as st:
            ref = st.create("report_sections", {"project": "ABC", "type": "callout", "title": "Fictional callout", "sort_order": 994})
            st.update("report_sections", ref, {"body": json.dumps({**GOOD, "tile": tile, "heading": heading})})
        return ref

    def test_published_file_has_no_not_shown_tag(self):
        for name, tile, heading in CASES:
            ref = self.seed(tile, heading)
            path = self.publish()
            # the file's script holds the words as constants (the page code is shipped whole), so the check is on what the page draws
            with chrome() as cdp:
                for width in (1400, 900):
                    with self.subTest(case=name, width=width):
                        p = self.draw(cdp, path, width=width)
                        sec = f"document.querySelector('[data-id={json.dumps(ref)}]')"
                        self.assertTrue(p.js(f"!!{sec}"), "the callout is in the published file")
                        self.assertEqual(p.js(f"{sec}.classList.contains('no-tile')"), not tile)
                        self.assertEqual(p.js(f"{sec}.classList.contains('no-head')"), not heading)
                        self.assertEqual(p.js("document.querySelectorAll('[data-not-shown]').length"), 0)
                        text = p.js("(() => { const b = document.body.cloneNode(true); b.querySelectorAll('script, style').forEach(e => e.remove()); return b.textContent; })()")
                        for s in STRINGS:
                            self.assertNotIn(s, text)
