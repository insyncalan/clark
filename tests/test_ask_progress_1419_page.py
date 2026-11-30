"""Row 1419 (slice 1): the ticked list in the Classic ask panel. The pure code of askProgress.js and askWords.js is run under node; the panel's wiring is read from its source.

No browser is needed here: the layout at 1400 and 900 is checked by eye (screenshots in the PR).
"""
import json
import re
import shutil
import subprocess
import http.server
import threading
import unittest

from _paths import ROOT
from test_server import CHROME, chrome

EDIT = ROOT / "src" / "clark" / "page" / "src" / "edit"
PANEL = (EDIT / "AskPanel.jsx").read_text(encoding="utf-8")
WORDS_SRC = (EDIT / "askWords.js").read_text(encoding="utf-8")
CSS = (ROOT / "src" / "clark" / "themes" / "prototype-2.0" / "rules-2.css").read_text(encoding="utf-8")


def node(body):
    script = ("import * as P from '" + (EDIT / "askProgress.js").as_uri() + "'; import * as W from '" + (EDIT / "askWords.js").as_uri() + "';\n" + body)
    out = subprocess.run([shutil.which("node"), "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@unittest.skipUnless(shutil.which("node"), "node is needed")
class TickedList(unittest.TestCase):
    def test_a_stage_is_ticked_only_when_the_server_says_it_is_done(self):
        r = node("""
          const states = (d, ms, who) => P.view(d, ms, who).map((x) => x.state);
          console.log(JSON.stringify({
            none: states([], 5000), one: states([{stage: "passages", count: 3}], 0),
            two: states([{stage: "passages", count: 3}, {stage: "folders", count: 0}], 2000),
            skipped: states([{stage: "sending"}], 0),
            junk: states([{stage: "thinking"}, null, 5, {stage: "passages"}], 0),
            names: P.view([{stage: "passages", count: 17}], 0, "ChatGPT").map((x) => x.name),
            one_passage: P.view([{stage: "passages", count: 1}], 0)[0].name,
          }));""")
        self.assertEqual(r["none"], ["waiting", "waiting", "waiting"], "nothing is ticked before the server says so; the passages line is not drawn until its count is known")
        self.assertEqual(r["one"], ["done", "waiting", "waiting", "waiting"])
        self.assertEqual(r["two"], ["done", "done", "in progress", "waiting"])
        self.assertEqual(r["skipped"], ["waiting", "done", "waiting"], "a stage is done because the server listed it, not because a later one is")
        self.assertEqual(r["junk"], ["waiting", "waiting", "waiting"], "a stage that is not one of the four, and a bad row, count for nothing; a passages row with no count is not known")
        self.assertEqual(r["names"], ["Reading 17 passages", "Reading folders", "Sending to ChatGPT", "Checking the answer"])
        self.assertEqual(r["one_passage"], "Reading 1 passage")
        w = node("""
          const names = (d, ms) => P.view(d, ms).map((x) => x.name);
          console.log(JSON.stringify({before: names([], 0), later: names([], 5000), zero: names([{stage: "passages", count: 0}], 0)[0],
            bad: names([{stage: "passages", count: "3"}], 0), rows: P.view([], 0)}));""")
        self.assertEqual(w["before"], ["Reading folders", "Sending to Claude", "Checking the answer"], "count not known: no passages line, so Reading folders is shown once")
        self.assertEqual(w["later"], w["before"], "still the same however long")
        self.assertEqual(w["rows"][0], {"id": "folders", "name": "Reading folders", "state": "waiting"}, "line 2 stays Reading folders, waiting")
        self.assertEqual(w["zero"], "Reading 0 passages")
        self.assertEqual(w["bad"], w["before"], "a count that is not a whole number is not known")
        self.assertNotIn("Reading passages", WORDS_SRC, "the bare word is not drawn")
        self.assertIn("P.view(", PANEL)
        self.assertIn("classic && runId ?", PANEL, "Classic only, and only once the server gave a run id")
        self.assertRegex(CSS, r"\.ask-stages \{[^}]*min-width: 0")
        self.assertRegex(CSS, r"\.ask-stages li \{[^}]*overflow: hidden[^}]*text-overflow: ellipsis[^}]*white-space: nowrap|\.ask-stages li \{[^}]*white-space: nowrap")

    def test_stop_and_failure_clear_the_list(self):
        self.assertRegex(PANEL, r"async function stop\(\) \{\n    stopped\.current = true;\n    setRunId\(\"\"\);", "Stop drops the list at once")
        self.assertRegex(PANEL, r"pending\.value = false;\n    setRunId\(\"\"\);", "the end of the POST (answer or failure) drops it")
        self.assertIn("{classic && runId ?", PANEL)
        self.assertIn("{busy ? (", PANEL, "the list is inside the working block, so it is gone when nothing is out")
        r = node("console.log(JSON.stringify(P.view([], 0).map((x) => x.state)));")
        self.assertNotIn("done", r, "no tick for a stage that did not finish")

    def test_polling_stops_when_the_question_ends(self):
        r = node("""
          const log = {polls: 0, shown: 0, tick: null, cleared: 0};
          const timers = {setInterval: (f) => { log.tick = f; return 7; }, clearInterval: (id) => { log.cleared = id; }};
          const stop = P.watch(async () => { log.polls++; return [{stage: "passages", count: 2}]; }, () => { log.shown++; }, 500, timers);
          await log.tick(); await log.tick();
          const before = log.polls;
          stop();
          await log.tick(); await log.tick();
          console.log(JSON.stringify({before, after: log.polls, shown: log.shown, cleared: log.cleared}));""")
        self.assertEqual((r["before"], r["after"], r["shown"], r["cleared"]), (2, 2, 2, 7), "0 polls after the stop; the timer is cleared")
        late = node("""
          let tick; let release; let got = 0;
          const stop = P.watch(() => new Promise((ok) => { release = ok; }), () => { got++; }, 500, {setInterval: (f) => { tick = f; return 1; }, clearInterval() {}});
          const p = tick(); stop(); release([{stage: "passages"}]); await p;
          console.log(JSON.stringify({got}));""")
        self.assertEqual(late["got"], 0, "an answer that comes after the stop is dropped")
        self.assertIn("P.watch(", PANEL)
        self.assertRegex(PANEL, r"return \(\) => stop\(\);|return stop;")

    @unittest.skipUnless(CHROME, "Chrome is needed")
    def test_the_default_timers_work_in_a_real_browser(self):
        """Row 1797: node lets a native timer be called as a method of a plain object, Chrome throws "Illegal invocation"; so the default timers run in Chrome."""
        class Handler(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **k):
                super().__init__(*a, directory=str(EDIT), **k)

            def do_GET(self):
                if self.path != "/":
                    return super().do_GET()
                body = b"<!doctype html><title>probe</title><body>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a, **k):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with chrome() as cdp:
                tid = next(t["targetId"] for t in cdp.call("Target.getTargets")["targetInfos"] if t["type"] == "page")
                sid = cdp.call("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
                cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{srv.server_address[1]}/"}, sid)
                out = cdp.js("""import('/askProgress.js').then((P) => { try { const stop = P.watch(async () => null, () => {}); stop(); return 'ok'; }
                                catch (e) { return 'threw: ' + e.message; } }, (e) => 'import failed: ' + e.message)""", sid)
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertEqual(out, "ok", "watch with its default timers starts and stops in Chrome")

    def test_a_stage_under_a_second_is_ticked_at_once_and_never_shown_in_progress(self):
        r = node("""
          const at = (ms) => P.view([{stage: "passages", count: 2}], ms).map((x) => x.state)[1];
          const seen = [0, 300, 999].map(at);
          const quick = P.view([{stage: "passages", count: 2}], 400).map((x) => x.state);
          console.log(JSON.stringify({seen, slow: at(1000), slower: at(4000), quick, limit: P.SHOW_MS}));""")
        self.assertEqual(r["seen"], ["waiting"] * 3, "under a second the stage is never shown in progress")
        self.assertEqual((r["slow"], r["slower"]), ("in progress", "in progress"))
        self.assertEqual(r["quick"][0], "done", "the quick stage goes from waiting straight to done")
        self.assertEqual(r["quick"][1], "waiting", "and the next one starts its own wait")
        self.assertEqual(r["limit"], 1000)

    def test_the_wiring_restarts_the_one_second_wait_only_when_the_done_count_changes(self):
        self.assertRegex(PANEL, r"setProg\(\(was\) => \(was\.done\.length === done\.length \? was : \{ done, at: nowMs\(\) \}\)\)",
                         "a poll that brings no new stage keeps the same state, so `at` is not reset")
        self.assertEqual(len(re.findall(r"at: nowMs\(\)", PANEL)), 2, "`at` is set only at the start of a question and on a change of the done count")
        self.assertNotRegex(PANEL, r"setProg\(\(?\s*\{?\s*done\s*,\s*at", "no poll answer sets `at` unconditionally")

    def test_the_list_is_read_as_a_list_with_a_state_word_for_each_stage_and_changes_are_announced_politely(self):
        rows = node("console.log(JSON.stringify(P.view([{stage: 'passages', count: 3}], 1500)));")
        self.assertEqual([x["state"] for x in rows], ["done", "in progress", "waiting", "waiting"])
        said = node("""
          console.log(JSON.stringify([P.announce(P.view([], 0)), P.announce(P.view([{stage: "passages", count: 3}], 0)), P.announce(P.view([{stage: "passages", count: 3}], 1500))]));""")
        self.assertEqual(said, ["", "Reading 3 passages, done", "Reading folders, in progress"])
        self.assertRegex(PANEL, r"<ol class=\"ask-stages\" id=\"ask-stages\">")
        self.assertIn('class="ask-stage-state"', PANEL, "the state word is text, never colour or icon alone")
        self.assertRegex(PANEL, r'role="status" aria-live="polite"')
        block = re.search(r'<ol class="ask-stages".*?</ol>', PANEL, re.S).group(0)
        self.assertNotIn("aria-hidden=\"true\">{s.name", block)
        self.assertEqual(node("console.log(JSON.stringify([W.STATE_WAITING, W.STATE_WORKING, W.STATE_DONE]));"), ["waiting", "in progress", "done"])

    def test_each_tick_row_keeps_the_dot_before_the_state_word_as_a_real_character_1400_and_900(self):
        block = re.search(r'<ol class="ask-stages".*?</ol>', PANEL, re.S).group(0)
        self.assertRegex(block, r'<span class="ask-stage-dot" aria-hidden="true">\u00b7</span> <span class="ask-stage-state">',
                         "a middle dot span, hidden from readers, sits right before the state word; the same markup at 1400 and 900")
        self.assertLess(block.index("ask-stage-name"), block.index("ask-stage-dot"))
        self.assertNotIn("::before", CSS[CSS.index(".ask-stages {"):CSS.index("@keyframes ask-stage-pulse")], "the dot is text, not generated content")
        self.assertNotIn("00b7", CSS)


if __name__ == "__main__":
    unittest.main()
