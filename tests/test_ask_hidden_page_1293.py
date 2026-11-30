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
PAGE_WORDS = ("(() => { const a = document.querySelector('#ask-panel'); return (a ? 'ask panel: ' + a.innerText.slice(0, 700) : 'no ask panel; page: ' + document.body.innerText.slice(0, 300))"
              " + ' | notes elements: ' + document.querySelectorAll('[data-ask-notes]').length + ' | turns: ' + document.querySelectorAll('#ask-panel .ask-turn').length"
              " + ' | visibility: ' + document.visibilityState + ' | focus: ' + document.hasFocus() + ' | page clock s: ' + Math.round(performance.now() / 1000)"
              " + ' | ticks(250ms): ' + (window.__t || 0) + ' | origin: ' + location.origin + ' | page errors: ' + JSON.stringify((window.__e || []).slice(0, 5)) + ' | stored run: ' + document.querySelectorAll('#ask-panel [data-ask-run]').length + ' | busy els: ' + document.querySelectorAll('#ask-panel [aria-busy=true]').length"
              " + ' | ask requests: ' + performance.getEntriesByType('resource').filter(r => r.name.includes('/api/ask')).map(r => r.name.slice(-28) + '@' + (r.startTime | 0) + '-' + (r.responseEnd | 0)).join(','); })()")
WAIT = 30        # seconds any wait here may take: a slow runner is not a failure


def until(p, expr, what, seconds=WAIT):
    """p.until with the page's own words in the failure message (p.until takes a message only), so a failure on a runner nobody can
    watch says what the page showed: the first 600 characters of its text."""
    try:
        p.until(expr, what, seconds)
    except AssertionError as e:
        try:
            seen = p.js(PAGE_WORDS)
        except Exception as gone:      # noqa: BLE001  the page may be gone: say so, keep the first failure
            seen = f"(page text not read: {gone!r})"
        raise AssertionError(f"{e}; the page showed: {seen!r}") from None


def asked(test, p, text="What should change?"):
    """Ask on an open panel, tied to readiness: the box is there, enabled and holds the focus, then the text is typed and seen in it, then
    Enter, then the page shows the question as a turn (a slow runner may drop keys sent before the box took focus; ask_it does not wait)."""
    until(p, "(() => { const b = document.querySelector('#ask-box'); if (!b || b.disabled) return false; b.focus(); return document.activeElement === b; })()",
          "the question box is enabled and focused")
    p.type(text)
    until(p, "document.querySelector('#ask-box').value === %s" % json.dumps(text), "the box holds the typed question")
    p.key("Enter", code="Enter", vk=13)
    until(p, "document.querySelector('#ask-panel').innerText.includes(%s)" % json.dumps(text[:40]), "the question is shown as a turn")


def still_open(test, cdp):
    """The page loaded with reduced motion pinned BEFORE it loads (the page then paints data-motion=reduce, so the panel does not slide in and
    the lines do not fade in), the ask panel opened on / and ready. The Mac runner is slow and its default is motion on."""
    p = test.visit(cdp, motion="reduce")
    p.js("window.__t = 0; window.__e = []; setInterval(() => window.__t++, 250); addEventListener('error', e => window.__e.push('E:' + e.message)); addEventListener('unhandledrejection', e => window.__e.push('R:' + String(e.reason)))")      # probe 1797: counts page timer ticks
    p.key("/", code="Slash", vk=191)
    until(p, "!!document.querySelector('#ask-panel') && !document.querySelector('#ask-send').disabled", "the ask panel is ready")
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
    try:
        seen = p.js(PAGE_WORDS)
    except Exception as gone:      # noqa: BLE001
        seen = f"(page text not read: {gone!r})"
    raise AssertionError(f"{what}: {selector} never came to rest in {seconds} s (last {last}); the page showed: {seen!r}")


class HiddenOnThePage(Card):
    def test_one_and_many_hidden_characters_are_warned_and_the_text_goes_unchanged_at_1400_and_900(self):
        self.says("Yes, both can be closed.", files=(ask.Passage("notes/plan.md", ONE), ask.Passage("notes/lanyards.md", MANY), ask.Passage("notes/venue.md", CLEAN)))
        probe = ("(() => { const n = document.querySelector('[data-ask-notes]'); if (!n) return null; const r = n.getBoundingClientRect();"
                 " return {lines: Array.from(n.querySelectorAll('li')).map(li => li.textContent), left: r.left, right: r.right, w: r.width,"
                 " scroll: document.documentElement.scrollWidth, inner: window.innerWidth}; })()")
        with chrome() as cdp:
            p = still_open(self, cdp)
            asked(self, p, ASKED)
            until(p, "!!document.querySelector('[data-ask-notes]')", "the notes element appeared")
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
