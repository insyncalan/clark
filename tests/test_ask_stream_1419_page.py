"""Row 1419 (slice 2): the partial text in the Classic ask panel. The pure code of askPartial.js is run under node; the panel's wiring is read from its source.

No browser is needed here: the layout at 1400 and 900 is checked by eye (screenshots in the PR).
"""
import base64
import json
import os
import re
import shutil
import subprocess
import threading
import unittest

import _publish_fixture as plant   # noqa: F401  (the route base builds the plant database)
from _paths import ROOT
import test_ask_panel as TAP
import test_ask_progress_1292 as T1292
from test_server import chrome

EDIT = ROOT / "src" / "clark" / "page" / "src" / "edit"
PANEL = (EDIT / "AskPanel.jsx").read_text(encoding="utf-8")
STATE = (EDIT / "askPanelState.js").read_text(encoding="utf-8")


def node(body):
    script = "import * as S from '" + (EDIT / "askPartial.js").as_uri() + "';\n" + body
    out = subprocess.run([shutil.which("node"), "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


class Partial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        assert shutil.which("node"), "node is not installed: these tests run askPartial.js under node, install node to run them"

    def test_partial_text_is_the_last_turn_below_the_ask_work_line_and_the_final_answer_replaces_it(self):
        r = node("""
          const enc = new TextEncoder();
          const chunks = [enc.encode('{"partial": "One line\\\\n"}\\n{"par'), enc.encode('tial": "Two\\\\n"}\\n{"final": {"ok": true, "answer": "Done"}, "status": 200}\\n')];
          const body = {getReader: () => { let i = 0; return {read: async () => (i < chunks.length ? {done: false, value: chunks[i++]} : {done: true})}; }};
          const seen = [];
          const res = await S.readReply({status: 200, headers: {get: () => "application/x-ndjson; charset=utf-8"}, body}, (p) => seen.push(p));
          const plain = await S.readReply({status: 200, headers: {get: () => "application/json"}, json: async () => ({ok: true, answer: "Whole"})}, () => { throw new Error("no piece"); });
          const cut = await S.readReply({status: 200, headers: {get: () => "application/x-ndjson"}, body: {getReader: () => ({read: async () => ({done: true})})}}, () => {});
          console.log(JSON.stringify({seen, res, plain, cut}));""")
        self.assertEqual(r["seen"], ["One line\n", "Two\n"], "pieces are handed on as their lines end, whatever the chunks cut")
        self.assertEqual(r["res"], {"status": 200, "body": {"ok": True, "answer": "Done"}})
        self.assertEqual(r["plain"], {"status": 200, "body": {"ok": True, "answer": "Whole"}}, "a reply with no pieces is the ordinary JSON one")
        self.assertEqual(r["cut"], {"status": 0, "body": None}, "a stream that ended with no final answer is a failure, not an answer")
        self.assertRegex(STATE, r"export const partial = signal\(\"\"\)")
        work = PANEL.index('<p class="ask-work" id="ask-work">')
        shown = PANEL.index("data-partial")
        stages = PANEL.index('id="ask-stages"')
        self.assertLess(work, shown, "the partial text sits below the ask-work line")
        self.assertLess(stages, shown, "the partial text sits below the ticked stage list, where the final answer will appear")
        self.assertRegex(PANEL, r"\{partialShown \? \(\s*<div class=\"ask-turn assistant ask-partial\"", "Classic only, only while the question is out and there is text")
        self.assertRegex(PANEL, r"pending\.value = false;\n    setRunId\(\"\"\);[^\n]*\n    partial\.value = \"\";", "the final answer (or its failure) replaces the partial text in the same step")
        self.assertIn('"Accept": "application/x-ndjson"', PANEL)
        self.assertRegex(PANEL, r"classicTheme\(\)\s*\?\s*\{ \"Accept\"", "only Classic asks for a streamed reply")
        self.assertIn("{partialShown ? null : <>{classic ? <p class=\"ask-streamnote\" id=\"ask-streamnote\">{W.NOT_STREAMED}</p> : null}</>}", PANEL, "the 'not streamed' note is not drawn while text is streaming in")

    def test_partial_text_holds_back_a_line_until_its_end_and_shows_no_cite_change_draft_line_chip_or_card(self):
        r = node("""
          const v = S.partialView;
          console.log(JSON.stringify({
            open_line: v("One\\nTwo and no end"), none: v("no end at all"), empty: v(""),
            marks: v("A\\nCITE: P1\\nB\\nCHANGE: {}\\nDRAFT: {}\\n  CITE: P2\\nC\\n"),
            disguised: v("A\\nC\\u200bITE: P1\\nB\\n"), word: v("CITES are fine\\nCHANGED my mind\\n"),
            junk: [v(5), v(null), v({})],
            long: v("x\\n".repeat(50000)).length <= S.MAX_PARTIAL,
          }));""")
        self.assertEqual(r["open_line"], "One\n", "the line without its end is held back")
        self.assertEqual((r["none"], r["empty"]), ("", ""))
        self.assertEqual(r["marks"], "A\nB\nC\n", "no CITE, CHANGE or DRAFT line is drawn while the text is partial")
        self.assertEqual(r["disguised"], "A\nB\n", "a marker hidden with an invisible character is not drawn either")
        self.assertEqual(r["word"], "CITES are fine\nCHANGED my mind\n", "a line that only starts with those letters is text")
        self.assertEqual(r["junk"], ["", "", ""])
        self.assertTrue(r["long"], "what is held is capped")
        shown = re.search(r"\{partialShown \? \(.*?\) : null\}", PANEL, re.S)
        self.assertTrue(shown, "the partial block")
        self.assertIn("sources={[]}", shown.group(0), "no source chip is made from partial text")
        block = shown.group(0)
        for word in ("ChangeCards", "ask-used", "ask-used-chip", "ask-sources", "ask-draftcard", "ask-turn-acts", "ask-read"):
            self.assertNotIn(word, block, "no chip, source, change card, draft card or action while partial: " + word)

    def test_stop_and_failure_leave_no_partial_text(self):
        self.assertRegex(PANEL, r"async function stop\(\) \{\n    stopped\.current = true;\n    setRunId\(\"\"\);[^\n]*\n    partial\.value = \"\";", "Stop drops the partial text at once")
        self.assertRegex(PANEL, r"pending\.value = false;\n    setRunId\(\"\"\);[^\n]*\n    partial\.value = \"\";", "the end of the POST, answered or failed, drops it")
        self.assertRegex(PANEL, r"const r = await postAsk\(body, \(piece\) => \{ if \(epoch === chatEpoch\.value && !stopped\.current\) partial\.value = ", "a piece that comes after Stop or after the chat was left is not kept")
        self.assertIn("partial.value = \"\"", STATE, "a new chat starts with none")
        self.assertRegex(PANEL, r"\{partialShown", "nothing is drawn when no question is out")


class Streams(TAP.Stub):
    """The server's streamed ask as the page sees it: pieces of text, then (when told) the final answer."""

    def __init__(self):
        super().__init__()
        self.go, self.sent = threading.Event(), threading.Event()

    def ask_streamed(self, body, on_text):
        self.calls.append(("ask", body))
        for piece in ("Alpha line\nBeta line\nCITE: P1\n", "Gamma half"):
            on_text(piece)
        self.sent.set()
        self.go.wait(30)
        return self.ask(body)


class InChrome(T1292.LayeredBase):
    __test__ = True

    def setUp(self):
        super().setUp()
        self.stub = Streams()
        self.stub.hold.set()
        self.s.httpd.ask = self.stub

    def test_the_partial_text_is_drawn_below_the_ask_work_line_and_the_final_answer_replaces_it(self):
        """By eye at 1400 and 900 (set CLARK_SHOTS to a folder to keep the pictures)."""
        with chrome() as cdp:
            p = self.opened(cdp)
            self.ask(p, "Anything?")
            p.until("!!document.querySelector('[data-partial]')", "the partial text is drawn", seconds=10)
            for width in (1400, 900):
                cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, p.sid)
                p.until("document.querySelector('#ask-panel').getAnimations().length === 0", "the panel has settled")
                got = p.js("(() => { const e = document.querySelector('[data-partial]'); return {text: e.innerText, scroll: e.scrollWidth, client: e.clientWidth, after: !!(e.compareDocumentPosition(document.querySelector('#ask-step')) & Node.DOCUMENT_POSITION_PRECEDING), note: !!document.querySelector('#ask-streamnote'), chips: document.querySelectorAll('[data-partial] .ask-used, [data-partial] .ask-sources, [data-partial] button').length}; })()")
                self.assertIn("Alpha line", got["text"])
                self.assertIn("Beta line", got["text"])
                self.assertNotIn("CITE", got["text"], "no CITE line while partial")
                self.assertNotIn("Gamma", got["text"], "a line is held back until its end is seen")
                self.assertTrue(got["after"], "the partial text is below the ask-work line")
                self.assertFalse(got["note"], "the 'not streamed' line is not drawn while text comes in")
                self.assertEqual(got["chips"], 0)
                self.assertLessEqual(got["scroll"], got["client"] + 1, "not clipped at %d" % width)
                if os.environ.get("CLARK_SHOTS"):
                    shot = cdp.call("Page.captureScreenshot", {"format": "png"}, p.sid)["data"]
                    with open(os.path.join(os.environ["CLARK_SHOTS"], "partial-%d.png" % width), "wb") as f:
                        f.write(base64.b64decode(shot))
            self.stub.go.set()
            p.until("document.querySelector('[data-partial]') === null && !!document.querySelector('.ask-turn.assistant')", "the final answer replaces the partial text", seconds=10)
            self.assertIn("The pilot goes live in March.", p.js("document.querySelector('.ask-turn.assistant').innerText"))


if __name__ == "__main__":
    unittest.main()
