"""TD 1460: the file a client opens never carries the "not shown in View" tag; Edit does.
Run: python3 dev/run_tests.py test_tpl_callout_1460
Needs Chrome: the page tests fail, never skip, without it. Fictional data only. Widths 1400 and 900.
"""
import json

from _demo import USER
from _publish import PublishedFile
from test_report_editor import Base as PageBase, tearDownModule  # noqa: F401
from test_server import chrome

GOOD = {"v": 1, "tone": "decision", "title": "Fictional decision", "paras": ["Fictional words about the budget."]}
WORDS = {(False, True): "Tile not shown in View", (True, False): "Heading not shown in View", (False, False): "Heading and tile not shown in View"}
TAGS = "[...document.querySelectorAll('[data-not-shown]')].map(e => e.textContent)"


class Published(PublishedFile, PageBase):
    def make(self, tile, heading):
        with self.store.step("dashboard", USER) as st:
            ref = st.create("report_sections", {"project": "ABC", "type": "callout", "title": "Fictional callout", "sort_order": 999})
            st.update("report_sections", ref, {"body": json.dumps({**GOOD, "tile": tile, "heading": heading})})
        return ref

    def test_published_file_has_no_not_shown_tag(self):
        refs = {key: self.make(*key) for key in WORDS}
        path = self.publish()
        with chrome() as cdp:
            for width in (1400, 900):
                p = self.draw(cdp, path, width=width)
                for key, ref in refs.items():
                    self.assertTrue(p.js(f"!!document.querySelector('[data-id={json.dumps(ref)}]')"), f"the callout {key} is in the file at {width}")
                self.assertEqual(p.js(TAGS), [], f"no element with data-not-shown at {width}")
                self.assertEqual(p.js("document.querySelectorAll('[data-not-shown]').length"), 0)
                text = p.js("(() => { const b = document.body.cloneNode(true); b.querySelectorAll('script, style').forEach(e => e.remove()); return b.textContent; })()")      # the page's own code holds the words as a constant: check what the page draws
                for word in WORDS.values():
                    self.assertNotIn(word, text, f"the file never says '{word}' at {width}")

    def test_edit_shows_the_matching_tag_for_the_same_three_callouts(self):
        refs = {key: self.make(*key) for key in WORDS}
        for width in (1400, 900):
            with chrome() as cdp:
                p = self.visit(cdp)
                cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, p.sid)
                p.edit()
                for key, ref in refs.items():
                    tag = f"[...document.querySelectorAll('[data-id={json.dumps(ref)}] [data-not-shown]')].map(e => e.textContent)"
                    p.until(f"{tag}.length === 1", f"the tag in Edit at {width}")
                    self.assertEqual(p.js(tag), [WORDS[key]])
