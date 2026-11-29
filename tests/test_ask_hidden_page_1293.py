"""Row 1293 (delta 1772, AP6), the hidden-character note on the page at 1400 and 900, in the Classic theme (prototype 2.0): a passage with
hidden characters gets "<label>: this passage has N hidden characters." in the reply's notes (one and many in plain words) and the text
goes to the provider unchanged. A real browser, the real page and routes; the answer comes from a STUB provider. Fictional data only.

Run: python3 dev/run_tests.py test_ask_hidden_page_1293
"""
import json
import time
import unittest

from test_ask_change_page import Card
from test_server import chrome
from clark import ask

ONE = "The cut-over plan was signed​ off on Monday, so it can be closed."
MANY = "The lanyard order was placed​​\U000e0041 on Tuesday, so it can be closed."
CLEAN = "The venue booking was confirmed on Friday."
ASKED = "Can the cut-over plan and the lanyard order be closed?"
WAIT = 30        # seconds any wait here may take: a slow runner is not a failure


def still_open(test, cdp):
    """The page loaded with reduced motion pinned BEFORE it loads (the page then paints data-motion=reduce, so the panel does not slide in and
    the lines do not fade in), the ask panel opened on / and ready. The Mac runner is slow and its default is motion on."""
    p = test.visit(cdp, motion="reduce")
    p.key("/", code="Slash", vk=191)
    p.until("!!document.querySelector('#ask-panel') && !document.querySelector('#ask-send').disabled", "the ask panel is ready", WAIT)
    return p


def at_rest(p, selector, what, seconds=WAIT):
    """Wait until the element is there and its rect is the same in three samples 100 ms apart (so two animation frames or more pass between
    equal samples): measured after a width or theme change, or after the reply drew, it is then not mid-move."""
    probe = ("(() => { const e = document.querySelector(%s); if (!e) return null; const r = e.getBoundingClientRect();"
             " return JSON.stringify([r.left, r.top, r.right, r.bottom]); })()") % json.dumps(selector)
    end, last, same = time.time() + seconds, None, 0
    while time.time() < end:
        now = p.js(probe)
        same = same + 1 if now is not None and now == last else 0
        if same >= 2:
            return
        last = now
        time.sleep(0.1)
    raise AssertionError(f"{what}: {selector} never came to rest in {seconds} s (last {last})")


class HiddenOnThePage(Card):
    def test_one_and_many_hidden_characters_are_warned_and_the_text_goes_unchanged_at_1400_and_900(self):
        self.says("Yes, both can be closed.", files=(ask.Passage("notes/plan.md", ONE), ask.Passage("notes/lanyards.md", MANY), ask.Passage("notes/venue.md", CLEAN)))
        probe = ("(() => { const n = document.querySelector('[data-ask-notes]'); if (!n) return null; const r = n.getBoundingClientRect();"
                 " return {lines: Array.from(n.querySelectorAll('li')).map(li => li.textContent), left: r.left, right: r.right, w: r.width,"
                 " scroll: document.documentElement.scrollWidth, inner: window.innerWidth}; })()")
        with chrome() as cdp:
            p = still_open(self, cdp)
            self.ask_it(p, ASKED)
            p.until("!!document.querySelector('[data-ask-notes]')", "the notes element appeared", WAIT)
            at_rest(p, "[data-ask-notes]", "the notes")
            for width in (1400, 900):
                cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, p.sid)
                for scheme in ("light", "dark"):
                    p.js("document.documentElement.setAttribute('data-theme', %r)" % scheme)
                    tag = f"{scheme} {width}"
                    at_rest(p, "[data-ask-notes]", tag)
                    got = p.js(probe)
                    hidden = [x for x in got["lines"] if "hidden" in x]
                    self.assertEqual(len(hidden), 2, (tag, got["lines"]))
                    one = [x for x in hidden if x.endswith(": this passage has 1 hidden character.")]
                    many = [x for x in hidden if x.endswith(": this passage has 3 hidden characters.")]
                    self.assertEqual((len(one), len(many)), (1, 1), (tag, hidden))
                    self.assertFalse([x for x in got["lines"] if "venue" in x and "hidden" in x], tag)      # the clean passage has no note
                    self.assertGreater(got["w"], 0, tag)
                    self.assertTrue(got["left"] >= 0 and got["right"] <= got["inner"], f"{tag}: not clipped {got}")
                    self.assertLessEqual(got["scroll"], got["inner"], f"{tag}: no horizontal scroll")
        (sent,) = self.provider.sent
        for text, chars in ((ONE, ("​",)), (MANY, ("​", "\U000e0041"))):
            self.assertEqual(sent.count(text), 1, "the passage is sent byte for byte")
            for c in chars:
                self.assertEqual(sent.count(c), (ONE + MANY).count(c), "none stripped, none added")


if __name__ == "__main__":
    unittest.main()
