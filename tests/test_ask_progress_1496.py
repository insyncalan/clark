"""Row 1745 (part B of row 1496): the Classic ask panel lists the steps clark is really on while a question is out, each ticked off as the next
one starts, and says in one line that the answer is not streamed.

The step words and the tick rule are the real code of askProgress.js and askWords.js, run under node. The server keeps (kind, tool name) per running
question and hands them back on GET /api/ask/progress; the page test draws it in Chrome at 1400 and 900, light and dark.

Run: python3 dev/run_tests.py test_ask_progress_1496
"""
import json
import shutil
import subprocess
import unittest

import _publish_fixture as plant   # noqa: F401  (the route base builds the plant database)
from _paths import ROOT
from clark import ask, ask_service
from test_ask_route import Base
import test_ask_panel as TAP
import test_ask_progress_1292 as T1292
from test_server import chrome

EDIT = ROOT / "src" / "clark" / "page" / "src" / "edit"
PANEL = (EDIT / "AskPanel.jsx").read_text(encoding="utf-8")
LINE = "The answer is not streamed. It appears whole when it is ready."
RUN = "0123456789abcdef"


def node(body):
    script = ("import * as P from '" + (EDIT / "askProgress.js").as_uri() + "'; import * as W from '" + (EDIT / "askWords.js").as_uri() + "';\n" + body)
    out = subprocess.run([shutil.which("node"), "--input-type=module", "-e", script], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def s(kind, tool=""):
    return {"kind": kind, "tool": tool}


@unittest.skipUnless(shutil.which("node"), "node is needed")
class Words(unittest.TestCase):
    def test_a_step_is_ticked_when_the_next_one_starts(self):
        r = node("""
          const st = (a, landed) => P.stepRows(a, landed).map((x) => x.state);
          const i = {kind: "init", tool: ""}, t = {kind: "tool", tool: "Read"}, w = {kind: "text", tool: ""};
          console.log(JSON.stringify({none: st([]), one: st([i]), two: st([i, t]), three: st([i, t, w]), landed: st([i, t, w], true), landed_none: st([], true)}));""")
        self.assertEqual(r["none"], [], "no step reported: no line, nothing ticked")
        self.assertEqual(r["one"], ["in progress"], "the one step now running is not ticked")
        self.assertEqual(r["two"], ["done", "in progress"], "the first is ticked when the second starts")
        self.assertEqual(r["three"], ["done", "done", "in progress"])
        self.assertEqual(r["landed"], ["done", "done", "done"], "the last is ticked when the answer lands")
        self.assertEqual(r["landed_none"], [], "0 ticks on a step that was not reported")

    def test_each_ruled_word_maps_from_its_kind_exactly(self):
        r = node("""
          const w = (kind, tool) => P.stepRows([{kind, tool}])[0].name;
          console.log(JSON.stringify({init: w("init", ""), read: w("tool", "Read"), grep: w("tool", "Grep"), glob: w("tool", "Glob"),
            other: w("tool", "WebFetch"), bash: w("tool", "Bash"), text: w("text", ""), result: w("result", ""),
            lower: w("tool", "read"), mcp: w("tool", "mcp__plan__get_issue"), mcp_only: w("tool", "mcp__"), near: w("tool", "mcp_x"), odd: P.stepRows([{kind: "thinking", tool: ""}, null, 5, {kind: "tool"}, {kind: "tool", tool: 7}])}));""")
        self.assertEqual(r["init"], "Starting")
        self.assertEqual((r["read"], r["grep"], r["glob"]), ("Reading the files",) * 3)
        self.assertEqual(r["other"], "Using WebFetch")
        self.assertEqual(r["bash"], "Using Bash")
        self.assertEqual((r["mcp"], r["mcp_only"]), ("Using a tool",) * 2, "a connector's tool name is not shown")
        self.assertEqual(r["near"], "Using mcp_x", "only the mcp__ start is a connector")
        self.assertEqual(r["text"], "Writing the answer")
        self.assertEqual(r["result"], "Checking what came back")
        self.assertEqual(r["lower"], "Using read", "only the three exact names are reading")
        self.assertEqual(r["odd"], [], "an unknown kind, a bad row and a tool with no name count for nothing")

    def test_a_run_of_the_same_words_is_one_line(self):
        r = node("""
          const a = [{kind: "tool", tool: "Read"}, {kind: "tool", tool: "Grep"}, {kind: "tool", tool: "Glob"}, {kind: "text", tool: ""}, {kind: "tool", tool: "Read"}];
          console.log(JSON.stringify(P.stepRows(a).map((x) => [x.name, x.state])));""")
        self.assertEqual(r, [["Reading the files", "done"], ["Writing the answer", "done"], ["Reading the files", "in progress"]],
                         "consecutive lines with the same words are merged; the same words later are a new line")

    def test_the_not_streamed_line_is_exact(self):
        r = node("console.log(JSON.stringify([W.NOT_STREAMED]));")
        self.assertEqual(r, [LINE])
        self.assertIn("{classic ? <p class=\"ask-streamnote\" id=\"ask-streamnote\">{W.NOT_STREAMED}</p> : null}", PANEL, "Classic only, drawn from the words file")

    def test_the_steps_are_cleared_when_the_run_id_changes(self):
        self.assertRegex(PANEL, r"setProg\(\{ done: \[\], at: nowMs\(\) \}\);\n    setSteps\(\[\]\);", "a new question starts with no steps of the last one, even when busy never went false")

    def test_nothing_is_made_from_a_timer(self):
        r = node("""
          const a = [{kind: "init", tool: ""}];
          console.log(JSON.stringify({len: P.stepRows.length, same: JSON.stringify(P.stepRows(a)) === JSON.stringify(P.stepRows(a)), empty: P.stepRows([], false)}));""")
        self.assertLessEqual(r["len"], 2, "the rows are made from the server's steps and whether the answer landed: no clock goes in")
        self.assertEqual(r["empty"], [], "no steps from the server, no lines, however long it has been")
        self.assertIn("P.stepRows(steps, false)", PANEL)
        self.assertNotRegex(PANEL, r"setSteps\([^)]*(nowMs|setTimeout|secs)", "steps are set from the server's answer only")


class Recording(unittest.TestCase):
    def test_only_the_kind_and_a_capped_tool_name_are_kept(self):
        book = ask_service.Progress()
        run = book.start()
        for step in (("init", ""), ("tool", "Read"), ("tool", "Read"), ("tool", "X" * 500), ("text", "secret answer"), ("thinking", ""), ("tool", 5), "junk", None):
            book.got_step(run, *step) if isinstance(step, tuple) else book.got_step(run, step)
        got = book.read_steps(run)
        self.assertEqual([g["kind"] for g in got], ["init", "tool", "tool", "text"], "a repeat of the same step is merged; an unknown kind is not kept")
        self.assertEqual(got[1], s("tool", "Read"))
        self.assertEqual(len(got[2]["tool"]), ask_service.MAX_TOOL_NAME)
        self.assertEqual(got[3], s("text"), "the text of a step is not kept")
        book.got_step("0" * 16, "init", "")
        self.assertIsNone(book.read_steps("0" * 16), "a run that was not started keeps nothing")
        book.end(run)
        self.assertIsNone(book.read_steps(run))

    def test_the_list_is_bounded(self):
        book = ask_service.Progress()
        run = book.start()
        for i in range(ask_service.MAX_STEPS * 2):
            book.got_step(run, "tool", f"T{i}")
        got = book.read_steps(run)
        self.assertEqual(len(got), ask_service.MAX_STEPS)
        self.assertEqual(got[-1], s("tool", f"T{ask_service.MAX_STEPS * 2 - 1}"), "when full, the newest step is kept and the oldest goes")
        self.assertEqual(got[0], s("tool", f"T{ask_service.MAX_STEPS}"))


class Watching(ask.StubProvider):
    """A stub that reports steps through the request's on_step, and reads the progress route after each, the way the page does."""

    def __init__(self, api, steps, **kw):
        super().__init__(**kw)
        self.api, self.steps, self.run, self.seen = api, steps, None, []

    def ask(self, request):
        for one in self.steps:
            request.on_step(one)
            self.seen.append(self.api("GET", "/api/ask/progress?run=" + self.run))
        return super().ask(request)


class Route(Base):
    def run_with(self, steps):
        run = self.s.api("POST", "/api/ask/start", {})[1]["run"]
        watcher = Watching(self.s.api, steps, reply=self.reply)
        watcher.run = run
        self.service.provider = watcher
        self.assertEqual(self.question(run=run)[0], 200)
        return run, watcher

    def test_the_route_hands_back_the_steps_the_run_reports_in_order(self):
        _run, w = self.run_with([("init", ""), ("tool", "Read"), ("text", ""), ("result", "")])
        self.assertEqual([len(b["steps"]) for _st, b in w.seen], [1, 2, 3, 4], "each step is there as soon as it is reported")
        self.assertEqual(w.seen[-1][1]["steps"], [s("init"), s("tool", "Read"), s("text"), s("result")])
        self.assertEqual(w.seen[-1][1]["done"][0]["stage"], "passages", "the stages of row 1419 are still there")

    def test_a_question_with_no_steps_has_an_empty_list_and_the_record_goes_with_the_run(self):
        run = self.s.api("POST", "/api/ask/start", {})[1]["run"]
        self.assertEqual(self.s.api("GET", "/api/ask/progress?run=" + run), (200, {"ok": True, "run": run, "done": [], "steps": []}))
        run2, _w = self.run_with([("tool", "Grep")])
        self.assertEqual(self.s.api("GET", "/api/ask/progress?run=" + run2)[0], 404, "a finished run gives no steps")

    def test_nothing_the_model_or_a_tool_wrote_goes_to_the_page(self):
        _run, w = self.run_with([("tool", "Read"), ("text", "ZQSECRETTEXT1745")])
        body = json.dumps(w.seen[-1][1])
        self.assertNotIn("ZQSECRETTEXT1745", body)
        self.assertEqual(set(w.seen[-1][1]["steps"][0]), {"kind", "tool"})


class WithSteps(TAP.Stub):
    """The server's ask as the page sees it: a run id at once, and the steps so far."""
    steps = ()

    def start(self, body=None):
        return 200, {"ok": True, "run": RUN}

    def progress_read(self, query=None):
        return 200, {"ok": True, "run": RUN, "done": [], "steps": [dict(x) for x in self.steps]}


class Page(T1292.LayeredBase):
    __test__ = True
    ROWS = "[...document.querySelectorAll('#ask-steps li')].map(e => ({text: e.textContent.replace(/\\s+/g, ' ').trim(), state: e.dataset.state, scroll: e.scrollWidth, client: e.clientWidth}))"
    NOTE = "(() => { const e = document.querySelector('#ask-streamnote'); return e && {text: e.textContent, shown: e.innerText, scroll: e.scrollWidth, client: e.clientWidth}; })()"

    def setUp(self):
        super().setUp()
        self.stub = WithSteps()
        self.s.httpd.ask = self.stub

    def test_the_classic_panel_lists_the_steps_at_1400_and_900_in_light_and_dark(self):
        self.stub.hold.clear()
        with chrome() as cdp:
            p = self.opened(cdp)
            self.ask(p, "Anything?")
            p.until("!!document.querySelector('#ask-streamnote')", "the not-streamed line while the question is out")
            self.assertEqual(p.js("document.querySelectorAll('#ask-steps li').length"), 0, "0 lines before the server reports a step: none from a timer")
            self.stub.steps = [s("init"), s("tool", "Read"), s("tool", "WebFetch")]
            p.until("document.querySelectorAll('#ask-steps li').length === 3", "the three reported steps", seconds=10)
            for width in (1400, 900):
                cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, p.sid)
                for theme in ("light", "dark"):
                    p.js(f"document.documentElement.dataset.theme = '{theme}'")
                    p.until("document.querySelector('#ask-panel').getAnimations().length === 0", "the panel has settled")
                    rows = p.js(self.ROWS)
                    where = f"{width} {theme}"
                    self.assertEqual([r["text"].lstrip("✓… ") for r in rows], ["Starting", "Reading the files", "Using WebFetch"], where)
                    self.assertEqual([r["state"] for r in rows], ["done", "done", "in progress"], where)
                    self.assertTrue(rows[0]["text"].startswith("✓") and not rows[2]["text"].startswith("✓"), where + ": the tick is on the done steps only")
                    for r in rows:
                        self.assertLessEqual(r["scroll"], r["client"] + 1, where + ": not clipped")
                    note = p.js(self.NOTE)
                    self.assertEqual(note["shown"], LINE, where)
                    self.assertLessEqual(note["scroll"], note["client"] + 1, where + ": not clipped")
                    self.assertEqual(p.js("document.querySelector('#ask-step').textContent.startsWith('Asking Claude')"), True, "the working line stays")
            self.stub.hold.set()
            p.until("document.querySelector('#ask-steps') === null && document.querySelector('#ask-streamnote') === null", "both go when the answer lands")


class CardsKeepsNothing(T1292.LayeredBase):
    __test__ = True
    classic = False

    def setUp(self):
        super().setUp()
        self.stub = WithSteps()
        self.stub.steps = [s("init")]
        self.s.httpd.ask = self.stub

    def test_cards_draws_no_step_list_and_no_line(self):
        self.stub.hold.clear()
        with chrome() as cdp:
            p = self.opened(cdp)
            self.ask(p, "Anything?")
            p.until("!!document.querySelector('#ask-quip')", "a quip while waiting")
            self.assertIsNone(p.js("document.querySelector('#ask-steps')"))
            self.assertIsNone(p.js("document.querySelector('#ask-streamnote')"))
            self.stub.hold.set()


if __name__ == "__main__":
    unittest.main()
