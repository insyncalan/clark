"""Row 2380: the streamed partial answer in the Classic ask panel starts 20 px in from the panel's left edge, like the ticked list above it (it sat 1 px in). The final answer does not move.

Part 1 reads the stylesheet (no Chrome). Part 2 measures in Chrome at 1400 and 900 (the test that needs Chrome; set CLARK_SHOTS to a folder to keep pictures for the by-eye AP3).
"""
import re
import threading
import unittest

import _publish_fixture as plant   # noqa: F401  (the route base builds the plant database)
from _paths import ROOT
import test_ask_panel as TAP
import test_ask_progress_1292 as T1292
from test_server import chrome

RULES2 = (ROOT / "src" / "clark" / "themes" / "prototype-2.0" / "rules-2.css").read_text(encoding="utf-8")


class Css(unittest.TestCase):
    def test_one_rule_pads_only_the_partial_turn_20px_left_and_right(self):
        """Mutant: delete the rule, change 20px, or drop `.ask-partial` from the selector (the final turn would move): red."""
        rules = re.findall(r"(?m)^(\.ask-turn\.ask-partial)\s*\{([^}]*)\}", RULES2)
        self.assertEqual(len(rules), 1, "one rule for the partial turn")
        body = rules[0][1]
        self.assertRegex(body, r"padding-left:\s*20px")
        self.assertRegex(body, r"padding-right:\s*20px")
        self.assertNotRegex(RULES2, r"(?m)^\.ask-turn(\.assistant)?\s*\{[^}]*padding", "the final answer turn gets no padding from this row")


class Streams(TAP.Stub):
    """The server's streamed ask as the page sees it: two lines of text, then the final answer when told."""

    def __init__(self):
        super().__init__()
        self.go, self.sent = threading.Event(), threading.Event()

    def ask_streamed(self, body, on_text):
        self.calls.append(("ask", body))
        on_text("Alpha line\nBeta line\n")
        self.sent.set()
        self.go.wait(30)
        return self.ask(body)


LEFT = """(() => {
  const panel = document.querySelector('#ask-panel'), box = panel.getBoundingClientRect();
  const inner = box.left + panel.clientLeft;
  const left = (sel) => { const e = document.querySelector(sel); if (!e) return null; const r = document.createRange(); r.selectNodeContents(e); return Math.min(...[...r.getClientRects()].filter((c) => c.width > 0).map((c) => c.left)); };
  return {partial: left('[data-partial] .ask-md, [data-partial] .ask-text, [data-partial]'), inner, scroll: panel.scrollWidth, client: panel.clientWidth};
})()"""


class InChrome(T1292.LayeredBase):
    __test__ = True

    def setUp(self):
        super().setUp()
        self.stub = Streams()
        self.stub.hold.set()
        self.s.httpd.ask = self.stub

    def widths(self, cdp, p):
        for width in (1400, 900):
            cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, p.sid)
            p.until("document.querySelector('#ask-panel').getAnimations().length === 0", "the panel has settled")
            yield width

    def test_the_partial_text_starts_20px_in_like_the_list(self):      # AP1
        with chrome() as cdp:
            p = self.opened(cdp)
            self.ask(p, "Anything?")
            p.until("!!document.querySelector('[data-partial]')", "the partial text is drawn", seconds=10)
            for width in self.widths(cdp, p):
                got = p.js(LEFT)
                self.assertAlmostEqual(got["partial"] - got["inner"], 20, delta=0.6, msg="at %d" % width)
                self.assertLessEqual(got["scroll"], got["client"] + 1, "no sideways scroll at %d" % width)
            self.stub.go.set()

    def test_the_final_answer_position_is_unchanged(self):      # AP2
        with chrome() as cdp:
            p = self.opened(cdp)
            self.ask(p, "Anything?")
            p.until("!!document.querySelector('[data-partial]')", "the partial text is drawn", seconds=10)
            self.stub.go.set()
            p.until("document.querySelector('[data-partial]') === null && !!document.querySelector('.ask-turn.assistant')", "the final answer replaces the partial text", seconds=10)
            for width in self.widths(cdp, p):
                pad = p.js("(() => { const s = getComputedStyle(document.querySelector('.ask-turn.assistant')); return [s.paddingLeft, s.paddingRight]; })()")
                self.assertEqual(pad, ["0px", "0px"], "the final turn keeps its own (no) padding at %d" % width)


if __name__ == "__main__":
    unittest.main()
