"""Row 1626 AP19: the connection splash and its failure card (Classic only; Cards is frozen and draws nothing).

Run: python3 dev/run_tests.py test_readiness_splash_1626
Timeline, Words and Sheet need no browser (the clock is bundled by the pinned esbuild and run in node, with a fake clock, so 30 s takes no time).
Splash, Look and CardsFrozen need Chrome (a real page against the real server) and fail, never skip, without it.
What is NOT here: macOS and the by-eye check at 1400 and 900. Rulings 29-11: no starting up word, Skip cancels the check, the first picture reading in a session starts it.
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _paths import ROOT, SRC, TOOLS

sys.path.insert(0, str(TOOLS))
import build_page  # noqa: E402
import esbuild  # noqa: E402
import _testpage as testpage  # noqa: E402
from _real_server import real_server  # noqa: E402
from clark import ai_connect, page, theme as themes  # noqa: E402
from test_ask_panel import Stub  # noqa: E402
from test_page import navigate  # noqa: E402
from test_report_editor import Base, Pg  # noqa: E402
from test_server import chrome, wait  # noqa: E402

ENTRY = ROOT / "tests" / "fixtures" / "readiness_node.js"
PAGE_SRC = SRC / "clark" / "page" / "src"
THEME_DIR = SRC / "clark" / "themes" / "prototype-2.0"
RULES2 = (THEME_DIR / "rules-2.css").read_text(encoding="utf-8")
_BUNDLE = {}

SIM = """const sim = () => { let t = 0; const timers = [], views = [];
  const clock = { now: () => t, setTimer: (f, ms) => { const h = { at: t + ms, f, off: false }; timers.push(h); return h; }, clearTimer: (h) => { h.off = true; } };
  const run = (to) => { for (;;) { const n = timers.filter((h) => !h.off && h.at <= to).sort((a, b) => a.at - b.at)[0]; if (!n) break; n.off = true; t = n.at; n.f(); } t = to; };
  const start = (limitMs) => RD.createCheck({ label: "Claude", ...clock, limitMs, onView: (v) => views.push({ t, drawn: v.drawn, card: v.card, rows: v.rows.map((r) => r.state + ":" + r.seconds) }) });
  return { run, start, views, at: () => t }; };"""


def bundle():
    if "code" not in _BUNDLE:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "rd.js"
            done = esbuild.run(["--bundle", "--format=iife", "--global-name=RD", "--target=es2020", "--charset=utf8", "--tsconfig-raw={}",
                                *build_page.preact_flags(), f"--alias:@src={PAGE_SRC}", str(ENTRY), f"--outfile={out}"],
                               cwd=tmp, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr
            _BUNDLE["code"] = out.read_text(encoding="utf-8")
    return _BUNDLE["code"]


def js(expr):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("no node")
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "probe.js"
        script.write_text(bundle() + ";\n" + SIM + "\nconsole.log(JSON.stringify(%s));" % expr, encoding="utf-8")
        done = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)


class Timeline(unittest.TestCase):
    """The four timings the reader did not check: 0.5 s, 0.7 s, 1.2 s and 30 s, on a fake clock (to the millisecond)."""

    def test_the_numbers_are_the_ruled_ones(self):
        self.assertEqual(js("[RD.SHOW_AFTER_MS, RD.HOLD_MS, RD.LIMIT_MS, RD.STEP_IDS.length]"), [500, 700, 30000, 4])

    def test_nothing_is_drawn_before_half_a_second_and_it_is_drawn_at_half_a_second(self):
        self.assertEqual(js("(() => { const s = sim(); const c = s.start(); s.run(499); const before = s.views.length; s.run(500); return [before, s.views.length, s.views[s.views.length - 1].drawn, s.views[s.views.length - 1].t]; })()"),
                         [0, 1, True, 500])

    def test_a_check_that_ends_before_half_a_second_never_draws_anything(self):
        for end in (0, 1, 250, 499):
            got = js("(() => { const s = sim(); const c = s.start(); s.run(%d); c.pass(); s.run(60000); return [s.views.some((v) => v.drawn), s.views[s.views.length - 1].drawn, s.views[s.views.length - 1].card]; })()" % end)
            self.assertEqual(got, [False, False, None], f"ends at {end} ms")

    def test_a_drawn_splash_stays_0_7_seconds_after_it_was_drawn_so_the_earliest_removal_is_1_2_seconds_after_the_start(self):
        for end, gone in ((500, 1200), (600, 1200), (1000, 1200), (1199, 1200), (1200, 1200), (3000, 3000)):
            got = js("(() => { const s = sim(); const c = s.start(); s.run(%d); c.pass(); s.run(%d); const still = s.views[s.views.length - 1].drawn; s.run(%d); const last = s.views[s.views.length - 1]; return [still, last.drawn, last.t]; })()"
                     % (end, gone - 1, gone + 5000))
            if end == gone:
                self.assertEqual(got[1:], [False, gone], f"ends at {end}: removed at once")
            else:
                self.assertEqual(got, [True, False, gone], f"ends at {end}: still drawn 1 ms before {gone}, removed at {gone}")

    def test_a_failure_becomes_the_card_when_the_splash_goes_not_before(self):
        got = js("(() => { const s = sim(); const c = s.start(); s.run(600); c.step('signin'); c.fail('No answer.'); const early = s.views[s.views.length - 1]; s.run(1199); const mid = s.views[s.views.length - 1]; s.run(1200); const end = s.views[s.views.length - 1]; return [early.card, mid.card, mid.drawn, end.t, end.drawn, end.card]; })()")
        self.assertEqual(got, [None, None, True, 1200, False, {"heading": "Claude did not connect", "reason": "No answer.", "change": "", "report": ""}])

    def test_at_30_seconds_the_check_ends_as_a_failure_with_the_shipped_words(self):
        got = js("(() => { const s = sim(); const c = s.start(); s.run(500); c.step('find'); s.run(29999); const a = s.views[s.views.length - 1]; s.run(30000); const b = s.views[s.views.length - 1]; return [a.drawn, a.card, b.t, b.drawn, b.card]; })()")
        self.assertEqual(got[:2], [True, None])
        self.assertEqual(got[2:4], [30000, False])
        self.assertEqual(got[4], {"heading": "Claude did not connect", "reason": ai_connect.V_TOO_SLOW.format(label="Claude"), "change": "", "report": ""})

    def test_a_fast_pass_does_not_wait_for_the_limit_and_nothing_fires_after_the_end(self):
        got = js("(() => { const s = sim(); const c = s.start(); s.run(100); c.pass(); s.run(100000); return [s.views.length, s.views[s.views.length - 1].card]; })()")
        self.assertEqual(got[1], None)

    def test_each_step_done_shows_its_seconds_with_one_decimal(self):
        got = js("(() => { const s = sim(); const c = s.start(); s.run(0); c.step('find'); s.run(400); c.step('safe'); s.run(1400); c.step('signin'); s.run(3550); c.step('ask'); s.run(3600); return s.views[s.views.length - 1].rows; })()")
        self.assertEqual(got, ["done:0.4 seconds", "done:1.0 seconds", "done:2.2 seconds", "work:"])
        self.assertEqual(js("RD.words.secondsText(2100)"), "2.1 seconds")

    def test_steps_come_in_the_order_find_safe_signin_ask_and_start_waiting(self):
        self.assertEqual(js("RD.STEP_IDS"), ["find", "safe", "signin", "ask"])
        self.assertEqual(js("(() => { const s = sim(); const c = s.start(); return c.view().rows.map((r) => r.state); })()"), ["wait"] * 4)

    def test_skip_closes_the_splash_at_once_and_cancels_the_check_so_no_card_comes_later(self):
        got = js("(() => { const s = sim(); const c = s.start(); s.run(700); c.skip(); const a = s.views[s.views.length - 1]; s.run(5000); c.fail('x'); s.run(40000); const b = s.views[s.views.length - 1]; const v = c.view(); return [a.t, a.drawn, b.drawn, b.card, v.card, v.cancelled]; })()")
        self.assertEqual(got, [700, False, False, None, None, True])

    def test_after_skip_the_30_second_limit_and_a_pass_or_a_step_do_nothing_and_say_cancelled(self):
        got = js("(() => { const s = sim(); const c = s.start(); c.step('find'); s.run(600); c.skip(); const n = s.views.length; s.run(31000); c.step('safe'); c.pass(); return [s.views.length - n, c.view().cancelled, c.view().card, c.view().rows.map((r) => r.state)]; })()")
        self.assertEqual(got, [0, True, None, ["work", "wait", "wait", "wait"]])

    def test_a_check_that_was_not_skipped_is_not_cancelled(self):
        self.assertEqual(js("(() => { const s = sim(); const c = s.start(); s.run(31000); return [c.view().cancelled, !!c.view().card]; })()"), [False, True])


class Words(unittest.TestCase):
    """The words are the ruled ones, quoted from spec section 8 (ruled 29-11); N12 is not drawn and N14 (the strip) does not exist."""
    RULED = {"TITLE": "Checking that Claude is ready...", "ONE_LINE": "This checks ask clark works. It sends one short test question.",
             "SKIP": "Skip", "COPY_REPORT": "Copy the report", "CHECKING_NOW": "Checking now", "CHECK_AGAIN": "Check again",
             "STEP_LABELS": {"find": "Looking for Claude", "safe": "Checking it is safe to use", "signin": "Checking you are signed in\u2026", "ask": "Asking a test question"}}

    def test_the_words_file_holds_exactly_the_ruled_strings(self):
        for name, want in self.RULED.items():
            self.assertEqual(js(f"RD.words.{name}"), want, name)
        self.assertEqual(js("RD.words.DID_NOT_CONNECT('Claude')"), "Claude did not connect")      # N10
        self.assertEqual(js("RD.words.secondsText(2100)"), "2.1 seconds")                           # N13
        self.assertEqual(js("RD.words.CHANGED('Claude', '2.1.323', '2.1.325')"), "Claude was version 2.1.323 and is now 2.1.325")   # N11
        every = js("Object.keys(RD.words)")
        self.assertEqual(sorted(every), sorted(list(self.RULED) + ["DID_NOT_CONNECT", "secondsText", "TOO_SLOW", "CHANGED"]),
                         "a new word in the file must be listed here as ruled")

    def test_no_shortcut_line_and_no_strip_words_anywhere(self):
        text = "".join(p.read_text(encoding="utf-8") for p in (PAGE_SRC / "edit").glob("[Rr]eadiness*")) + (PAGE_SRC / "logic" / "readinessCheck.js").read_text(encoding="utf-8")
        for bad in ("shortcut now points", "step 3 of", " of 4", "starting up", "STARTING_UP"):
            self.assertNotIn(bad, text)

    def test_the_shipped_sentences_are_the_same_as_the_python_ones_and_check_again_is_the_one_on_main(self):
        self.assertEqual(js("RD.words.TOO_SLOW('ChatGPT')"), ai_connect.V_TOO_SLOW.format(label="ChatGPT"))
        main = (PAGE_SRC / "edit" / "AiSettings.jsx").read_text(encoding="utf-8")
        self.assertIn('CHECK_AGAIN_LABEL = "Check again"', main)
        self.assertEqual(ai_connect.STEPS["signin"], self.RULED["STEP_LABELS"]["signin"], "N4 is the shipped line, with its ellipsis")


class Sheet(unittest.TestCase):
    @property
    def CODE(self):
        return re.sub(r"/\*.*?\*/", "", RULES2[RULES2.index("/* Row 1626"):RULES2.index("/* Row 1592")], flags=re.S)

    def test_the_block_is_in_rules_2_before_the_row_1592_and_1314_blocks_and_in_no_other_sheet(self):
        self.assertLess(RULES2.index("/* Row 1626"), RULES2.index("/* Row 1592"))
        self.assertEqual(RULES2.rindex("/* Row "), RULES2.index("/* Row 1314"))
        for rel in ("page/shell.css", "page/src/edit/edit.css", "brand/tokens.css", "themes/prototype-2.0/rules.css", "themes/prototype-2.0/tokens.css"):
            self.assertNotIn(".rd-", (SRC / "clark" / rel).read_text(encoding="utf-8"), rel)

    def test_no_hex_no_before_no_zero_px_and_no_px_size_but_borders_and_the_media_query(self):
        self.assertNotRegex(self.CODE, r"#[0-9a-fA-F]{3,6}\b")
        self.assertNotIn("::before", self.CODE)
        self.assertNotRegex(self.CODE, r"(?<![\d.])0px")
        sized = re.sub(r"\(max-width: 900px\)", "", self.CODE)
        sized = re.sub(r"\b[12]px solid", "", sized)
        self.assertNotRegex(sized, r"\d\s*px")

    def test_every_variable_is_one_that_already_exists(self):
        known = ""
        for rel in ("brand/tokens.css", "themes/prototype-2.0/tokens.css", "page/shell.css", "themes/prototype-2.0/rules.css"):
            known += (SRC / "clark" / rel).read_text(encoding="utf-8")
        for name in set(re.findall(r"var\((--[a-z0-9-]+)", self.CODE)):
            self.assertRegex(known, re.escape(name) + r"\s*:", f"{name} is not defined anywhere")

    def test_the_splash_sits_above_the_toast_and_under_the_ask_panel(self):
        self.assertIn("z-index: 44", self.CODE)
        self.assertRegex((SRC / "clark" / "page" / "src" / "edit" / "edit.css").read_text(encoding="utf-8"), r"\.ask-panel\s*\{[^}]*z-index:\s*45")


READ = """(function (sel) { var e = document.querySelector(sel); if (!e) return null; var c = getComputedStyle(e), r = e.getBoundingClientRect();
  return { w: Math.round(r.width * 10) / 10, h: Math.round(r.height * 10) / 10, left: Math.round(r.left * 10) / 10, top: Math.round(r.top * 10) / 10, bottom: r.bottom, right: r.right, pt: c.paddingTop, pl: c.paddingLeft, bw: c.borderTopWidth,
           radius: c.borderTopLeftRadius, z: c.zIndex, pos: c.position, fs: c.fontSize, fw: c.fontWeight, display: c.display, bg: c.backgroundColor, color: c.color }; })"""
START = "window.clarkPage.readiness.clock.limitMs = %s; window.__check = window.clarkPage.readiness.start({ label: 'Claude', retry: function () { window.__retried = (window.__retried || 0) + 1; } }); 1"
REC = """window.__rec = { t0: performance.now(), drawn: null, gone: null };
new MutationObserver(function () { var e = document.querySelector('#readiness-splash'), n = performance.now();
  if (e && window.__rec.drawn === null) window.__rec.drawn = n; if (!e && window.__rec.drawn !== null && window.__rec.gone === null) window.__rec.gone = n; }).observe(document.body, { childList: true, subtree: true }); 1"""
FOCUS_TRAIL = "(function () { var a = document.activeElement; return a ? (a.getAttribute('data-splash-skip') !== null ? 'skip' : a.getAttribute('data-readiness-again') !== null ? 'again' : a.tagName + '#' + a.id) : null; })()"


class Classic(Base):
    THEME = "prototype-2.0"

    def setUp(self):
        super().setUp()
        self.stub = Stub()
        self.s.close()
        css = themes.css(self.THEME) if self.THEME else None
        self.s = real_server(self.store.path, self.store.data_for, page_html=lambda: page.layer_theme(testpage.html(), css) if css else testpage.html(), seam=self.seam)
        self.addCleanup(self.s.close)
        self.s.httpd.ask = self.stub

    def at(self, p, width):
        p.cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, p.sid)

    def begin(self, p, limit="undefined"):
        p.js(START % limit)

    def drawn(self, p, seconds=5):
        p.until("!!document.querySelector('#readiness-splash')", "the splash is drawn", seconds)

    def gone(self, p, seconds=5):
        p.until("!document.querySelector('#readiness-splash')", "the splash is gone", seconds)


class Splash(Classic):
    def test_no_flash_skip_and_the_30_second_limit(self):
        with chrome() as cdp:
            p = self.visit(cdp)
            # a check that ends before half a second leaves 0 elements, at any moment
            p.js(REC)
            self.begin(p)
            p.js("window.__check.step('find'); 1")
            for _ in range(8):
                self.assertEqual(p.js("document.querySelectorAll('#readiness-splash, [data-readiness-card]').length"), 0, "nothing before 0.5 s")
            p.js("window.__check.pass(); 1")
            wait(lambda: False, 1.3)
            self.assertEqual(p.js("document.querySelectorAll('#readiness-splash, [data-readiness-card]').length"), 0, "a fast pass: 0 elements, ever")
            self.assertIsNone(p.js("window.__rec.drawn"), "it was never drawn")
            # a slower check: drawn no sooner than 0.5 s, kept 0.7 s after it was drawn, so gone no sooner than 1.2 s after the start
            p.js("window.__rec.drawn = null; window.__rec.gone = null; window.__rec.t0 = performance.now(); 1")
            self.begin(p)
            p.js("window.__check.step('find'); 1")
            self.drawn(p)
            self.assertEqual(p.js("document.querySelectorAll('#readiness-splash [data-splash-skip]').length"), 1, "Skip is there in the first frame")
            p.js("window.__check.pass(); 1")
            self.gone(p)
            rec = p.js("window.__rec")
            self.assertGreaterEqual(rec["drawn"] - rec["t0"], 480, "drawn no sooner than 0.5 s")
            self.assertGreaterEqual(rec["gone"] - rec["drawn"], 650, "kept 0.7 s after it was drawn")
            self.assertGreaterEqual(rec["gone"] - rec["t0"], 1150, "gone no sooner than 1.2 s after the start")
            # Skip closes it at once, and the page is not touched
            self.begin(p)
            self.drawn(p)
            p.js("document.querySelector('[data-splash-skip]').click(); 1")
            self.gone(p, 2)
            self.assertTrue(p.js("window.clarkPage.readiness.view().cancelled"), "Skip cancels the check")
            p.js("window.__check.fail('late'); 1")
            wait(lambda: False, 1.0)
            self.assertEqual(p.js("document.querySelectorAll('#readiness-splash, [data-readiness-card]').length"), 0, "a failure after Skip draws no card")
            self.assertIsNone(p.js("window.clarkPage.readiness.view().card"))
            # the limit: the check ends as a failure with the shipped words (the 30 s itself is pinned in Timeline; here it is set to 1.5 s)
            self.begin(p, "1500")
            self.drawn(p)
            p.until("!!window.clarkPage.readiness.view().card", "the failure at the limit", 5)
            self.assertFalse(p.js("!!document.querySelector('#readiness-splash')"))
            self.assertEqual(p.js("window.clarkPage.readiness.view().card.reason"), ai_connect.V_TOO_SLOW.format(label="Claude"))
            self.assertEqual(p.js("window.clarkPage.readiness.view().card.heading"), "Claude did not connect")
            p.key("/", code="Slash", vk=191)
            p.until("!!document.querySelector('#ask-panel [data-readiness-card=ask]')", "the card is in ask clark", 5)
            self.assertEqual(p.js("document.querySelector('[data-readiness-card] .rd-card-why').textContent"), ai_connect.V_TOO_SLOW.format(label="Claude"))
            self.assertEqual(p.js("document.querySelector('[data-readiness-card] .rd-card-h').textContent"), "Claude did not connect")

    def test_a_pass_leaves_nothing_a_failure_leaves_one_card_and_the_page_does_not_wait(self):
        with chrome() as cdp:
            p = self.visit(cdp)
            for width in (1400, 900):
                self.at(p, width)
                wait(lambda: False, 0.6)                      # the page re-lays itself out at the new width
                p.js("document.querySelector('main').focus({ preventScroll: true }); window.scrollTo(0, 0); 1")
                main_top = p.js("document.querySelector('main').getBoundingClientRect().top")
                self.begin(p)
                self.drawn(p)
                self.assertEqual(p.js(FOCUS_TRAIL), "MAIN#main", f"{width}: the splash takes no focus")
                self.assertEqual(p.js("document.querySelector('main').getBoundingClientRect().top"), main_top, f"{width}: the page does not move")
                self.assertTrue(p.js("document.querySelectorAll('.sec').length > 0 && !document.querySelector('main').inert && document.querySelector('main').getAttribute('aria-busy') !== 'true'"), "the report is up and usable behind it")
                self.assertTrue(p.js("(function () { var e = document.elementFromPoint(20, 700); return !!e && !e.closest('#readiness-splash') && !!e.closest('main'); })()"), f"{width}: a click beside the splash reaches the page")
                p.js("window.__check.pass(); 1")
                self.gone(p)
                self.assertEqual(p.js("document.querySelectorAll('#readiness-splash, [data-readiness-card], .rd-splash, .rd-card, .rd-row').length"), 0, f"{width}: a pass leaves 0 elements behind")
                self.assertEqual(p.js(FOCUS_TRAIL), "MAIN#main", f"{width}: focus stays where it was")
                # a failure: one card in ask clark and one in Settings, Claude, the same words, 0 pages of errors
                self.begin(p)
                self.drawn(p)
                p.js("window.__check.step('signin'); window.__check.fail('Claude is not signed in. Open Terminal, type claude, sign in, then press Check again.'); 1")
                p.until("!!window.clarkPage.readiness.view().card", f"{width}: the failure")
                self.assertFalse(p.js("!!document.querySelector('#readiness-splash')"))
                p.key("/", code="Slash", vk=191)
                p.until("!!document.querySelector('#ask-panel [data-readiness-card=ask]')", f"{width}: the card is in ask clark")
                self.assertEqual(p.js("document.querySelectorAll('[data-readiness-card]').length"), 1, "one card in ask clark")
                self.assertEqual(p.js("document.querySelector('#ask-panel header + [data-readiness-card]') !== null"), True, "it is the first thing under the head")
                ask_text = p.js("document.querySelector('[data-readiness-card]').innerText")
                p.js("window.__retried = 0; document.querySelector('[data-readiness-again]').click(); 1")
                self.assertEqual(p.js("window.__retried"), 1, "Check again calls the check again")
                p.key("Escape", code="Escape", vk=27)
                p.until("document.querySelector('#ask-panel') === null", "closed")
                p.js("location.hash = '#settings&p=ABC&s=claude'; 1")
                p.until("!!document.querySelector('[data-ask-tab=all]')", "the Settings tabs", 20)
                p.js("document.querySelector('[data-ask-tab=all]').click(); 1")
                p.until("!!document.querySelector('#ai-settings [data-readiness-card=settings]')", f"{width}: the card is in Settings, Claude")
                self.assertEqual(p.js("document.querySelectorAll('[data-readiness-card]').length"), 1, "one card in Settings")
                self.assertEqual(p.js("document.querySelector('[data-readiness-card]').innerText"), ask_text, "the same words in both places")
                self.assertEqual(p.js("document.querySelector('#ai-settings h2 + [data-readiness-card]') !== null"), True, "first thing in the frame under its heading")
                p.js("location.hash = '#dashboard&p=ABC'; 1")
                p.until("document.querySelectorAll('.sec').length > 0", "back on the report")
                self.begin(p)
                p.js("window.__check.pass(); 1")
                p.until("document.querySelectorAll('[data-readiness-card]').length === 0", "a new check that passes clears the old card", 5)

    def test_live_region_keyboard_skip_and_reduced_motion(self):
        with chrome() as cdp:
            p = self.visit(cdp)
            self.begin(p)
            p.js("window.__check.step('find'); window.__check.step('safe'); 1")
            self.drawn(p)
            self.assertEqual(p.js("document.querySelectorAll('#readiness-splash [aria-live=polite]').length"), 1, "one polite region")
            self.assertEqual(p.js("document.querySelector('#readiness-splash [aria-live=polite]').getAttribute('aria-atomic')"), "false")
            self.assertFalse(p.js("document.querySelector('#readiness-splash [aria-live=polite]').contains(document.querySelector('[data-splash-skip]'))"), "Skip is outside the region")
            # Tab reaches Skip, and Tab again leaves it (no trap); Esc on Skip changes nothing
            p.js("document.activeElement && document.activeElement.blur(); document.body.focus(); 1")
            reached = None
            for n in range(1, 80):
                p.key("Tab", code="Tab", vk=9)
                if p.js(FOCUS_TRAIL) == "skip":
                    reached = n
                    break
            self.assertIsNotNone(reached, "Tab alone reaches Skip")
            p.key("Escape", code="Escape", vk=27)
            self.assertTrue(p.js("!!document.querySelector('#readiness-splash')"), "Esc does not close or break it")
            self.assertEqual(p.js(FOCUS_TRAIL), "skip", "Esc leaves the focus where it was")
            p.key("Tab", code="Tab", vk=9)
            self.assertNotEqual(p.js(FOCUS_TRAIL), "skip", "Tab leaves Skip: no trap")
            p.key("Tab", code="Tab", vk=9, modifiers=8)
            self.assertEqual(p.js(FOCUS_TRAIL), "skip", "Shift+Tab comes back to it")
            for kind in ("rawKeyDown", "char", "keyUp"):
                cdp.call("Input.dispatchKeyEvent", {"type": kind, "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, **({"text": "\r"} if kind != "keyUp" else {})}, p.sid)
            self.gone(p, 2)
            # motion allowed: the ring turns and the static text is hidden
            p.js("window.__check.pass(); 1")
            self.begin(p)
            p.js("window.__check.step('find'); 1")
            self.drawn(p)
            self.assertGreaterEqual(p.js("document.querySelector('#readiness-splash').getAnimations({ subtree: true }).length"), 1, "motion allowed: something moves")
            self.assertEqual(p.js("getComputedStyle(document.querySelector('.rd-still')).display"), "none", "the static text is hidden while the ring turns")
            # reduced motion by the computer's setting
            cdp.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]}, p.sid)
            p.js("window.__check.pass(); 1")
            self.begin(p)
            p.js("window.__check.step('find'); 1")
            self.drawn(p)
            self.assertEqual(p.js("document.querySelector('#readiness-splash').getAnimations({ subtree: true }).length"), 0, "reduced motion: 0 moving parts")
            self.assertEqual(p.js("getComputedStyle(document.querySelector('.rd-still')).display"), "inline")
            self.assertEqual(p.js("document.querySelector('.rd-row.work .rd-secs').textContent"), "Checking now")
            self.assertEqual(p.js("getComputedStyle(document.querySelector('.rd-row.work .spin')).animationName"), "none")
            # reduced motion by clark's own setting, with the computer allowing motion
            cdp.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "no-preference"}]}, p.sid)
            p.js("document.documentElement.dataset.motion = 'reduce'; 1")
            self.assertEqual(p.js("document.querySelector('#readiness-splash').getAnimations({ subtree: true }).length"), 0, "data-motion=reduce: 0 moving parts")
            self.assertEqual(p.js("getComputedStyle(document.querySelector('.rd-still')).display"), "inline")
            # a failed check: Check again then Tab order inside the card is one button, reachable
            p.js("window.__check.fail('x'); 1")
            p.key("/", code="Slash", vk=191)
            p.until("!!document.querySelector('#ask-panel [data-readiness-card]')", "card", 5)
            self.assertEqual(p.js("document.querySelectorAll('[data-readiness-card] button').length"), 2)
            self.assertEqual(p.js("document.querySelector('[data-readiness-card]').getAttribute('role')"), "status")
            self.assertEqual(p.js("document.querySelector('[data-readiness-card]').getAnimations({ subtree: true }).length"), 0)


class Look(Classic):
    """The numbers of the approved mock-up (spec sections 4, 6, 10 and 11) at 1400 and 900, light and dark."""

    def test_the_splash_measures_what_the_mock_up_measures_at_1400_and_900_light_and_dark(self):
        with chrome() as cdp:
            p = self.visit(cdp)
            self.begin(p)
            p.js("window.__check.step('find'); window.__check.step('safe'); window.__check.step('signin'); 1")
            self.drawn(p)
            for width in (1400, 900):
                self.at(p, width)
                for scheme in ("light", "dark"):
                    p.js(f"document.documentElement.dataset.theme = '{scheme}'; 1")
                    s = p.js(f"({READ})('#readiness-splash')")
                    pad = "24px" if width == 1400 else "16px"
                    what = f"{width} {scheme}"
                    self.assertEqual((s["w"], s["left"]), (480.0, p.js("(document.documentElement.clientWidth - 480) / 2")), f"{what}: 480 wide, centred")
                    topbar = p.js("parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--topbar'))")
                    self.assertEqual(s["top"], topbar + 32, f"{what}: 32 under the top bar")
                    self.assertEqual((s["pt"], s["pl"], s["bw"], s["radius"], s["z"], s["pos"]), (pad, pad, "1px", "12px", "44", "fixed"), what)
                    rows = p.js("[...document.querySelectorAll('#readiness-splash .rd-row')].map(function (e) { return Math.round(e.getBoundingClientRect().height); })")
                    self.assertEqual(rows, [32, 32, 32, 32], f"{what}: rows 32 high")
                    marks = p.js("[...document.querySelectorAll('#readiness-splash .rd-mk')].map(function (e) { var r = e.getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; })")
                    self.assertEqual(marks, [[16, 16]] * 4, f"{what}: markers 16 by 16")
                    self.assertEqual(p.js("getComputedStyle(document.querySelector('#readiness-splash .rd-row')).columnGap"), "12px")
                    self.assertEqual(p.js("(function () { var e = document.querySelector('.rd-row.work .rd-lbl'); return getComputedStyle(e).fontWeight + ' ' + getComputedStyle(e).fontSize; })()"), "600 14px")
                    self.assertAlmostEqual(s["h"], 304.0 if width == 1400 else 288.0, delta=5, msg=f"{what}: height 304 (288 at 900), rulings 29-11")
                    self.assertEqual(p.js("document.querySelector('#readiness-splash .rd-title').textContent"), "Checking that Claude is ready...")
                    self.assertEqual(p.js("getComputedStyle(document.querySelector('#readiness-splash .rd-title')).fontSize + ' ' + getComputedStyle(document.querySelector('#readiness-splash .rd-title')).fontWeight"), "20px 600")
                    self.assertEqual(p.js("document.querySelectorAll('#readiness-splash .rd-one').length"), 1)
                    skip = p.js(f"({READ})('[data-splash-skip]')")
                    self.assertEqual(skip["h"], 32.0, f"{what}: Skip 32 high")
                    self.assertEqual(round(s["right"] - skip["right"]), 25 if width == 1400 else 17, f"{what}: Skip is 24 (16 at 900) inside the border")
                    self.assertEqual(p.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0, f"{what}: no sideways scroll")
                    self.assertEqual(p.js("document.querySelector('#readiness-splash').getBoundingClientRect().right <= innerWidth"), True)
                    # no dimming layer: nothing else is fixed over the page, and a click on the page behind reaches it
                    self.assertEqual(p.js("[...document.body.children].filter(function (e) { var c = getComputedStyle(e); return c.position === 'fixed' && e.id !== 'readiness-splash' && parseInt(c.zIndex) >= 44 && e.getBoundingClientRect().width > innerWidth - 4; }).length"), 0, f"{what}: no layer over the whole page")
                    ground = p.js("getComputedStyle(document.querySelector('#readiness-splash')).backgroundColor")
                    self.assertNotEqual(ground, "rgba(0, 0, 0, 0)")
                    self.assertNotIn(ground, ("rgb(0, 0, 0)",), f"{what}: no pure black")

    def test_the_splash_is_under_the_ask_panel_and_the_card_measures_380_wide_at_the_default_panel(self):
        with chrome() as cdp:
            p = self.visit(cdp)
            self.begin(p)
            self.drawn(p)
            p.key("/", code="Slash", vk=191)
            p.until("!!document.querySelector('#ask-panel')", "the panel")
            p.until("document.querySelector('#ask-panel').getAnimations().length === 0", "risen")
            self.assertEqual(p.js("getComputedStyle(document.querySelector('#ask-panel')).zIndex"), "45")
            self.assertEqual(p.js("getComputedStyle(document.querySelector('#readiness-splash')).zIndex"), "44")
            p.js("window.__check.step('ask'); window.__check.fail('Claude did not answer within 30 seconds. Press Check again.', { change: 'Claude was version 2.1.323 and is now 2.1.325' }); 1")
            p.until("!!document.querySelector('[data-readiness-card=ask]')", "the card in the panel", 5)
            for width in (1400, 900):
                self.at(p, width)
                for scheme in ("light", "dark"):
                    p.js(f"document.documentElement.dataset.theme = '{scheme}'; 1")
                    card = p.js(f"({READ})('[data-readiness-card=ask]')")
                    head = p.js(f"({READ})('#ask-panel .ask-head')")
                    what = f"{width} {scheme}"
                    self.assertEqual((card["w"], card["pt"], card["pl"], card["bw"], card["radius"]), (float(p.js("document.querySelector('#ask-panel').clientWidth - 40")), "14px", "16px", "1px", "12px"), what)
                    self.assertEqual(p.js("Math.round(document.querySelector('#ask-panel').getBoundingClientRect().width)"), 420, f"{what}: the panel is its default 420 (the card is 380 from its outer edge, 20 in from each side)")
                    self.assertEqual(round(card["top"] - head["bottom"]), 22, f"{what}: 22 under the head")
                    self.assertEqual(round(card["left"] - p.js("document.querySelector('#ask-panel').getBoundingClientRect().left + document.querySelector('#ask-panel').clientLeft")), 20, f"{what}: 20 in from the panel")
                    btn = p.js(f"({READ})('[data-readiness-again]')")
                    cp = p.js(f"({READ})('[data-readiness-copy]')")
                    self.assertEqual((btn["h"], cp["h"]), (32.0, 32.0), f"{what}: both buttons are 32 high")
                    self.assertEqual(cp["top"], btn["top"], f"{what}: one row, no wrap")
                    self.assertEqual(p.js("document.querySelector('[data-readiness-copy]').textContent"), "Copy the report")
                    self.assertEqual(p.js("document.querySelector('.rd-card-chg').textContent"), "Claude was version 2.1.323 and is now 2.1.325")
                    self.assertEqual(p.js("getComputedStyle(document.querySelector('.rd-card-chg')).fontSize"), "13px")
                    self.assertTrue(145 - 4 <= card["h"] <= 194 + 4, f"{what}: card height {card['h']} in 145 to 194")
                    self.assertEqual(p.js("getComputedStyle(document.querySelector('[data-readiness-card] .rd-card-h')).fontSize + ' ' + getComputedStyle(document.querySelector('[data-readiness-card] .rd-card-h')).fontWeight"), "14px 700")
                    self.assertEqual(p.js("getComputedStyle(document.querySelector('[data-readiness-card] .rd-card-why')).fontSize"), "14px")
                    self.assertEqual(p.js("document.querySelector('[data-readiness-card]').scrollWidth <= document.querySelector('[data-readiness-card]').clientWidth"), True, f"{what}: nothing runs out of the card")

    def test_the_settings_card_is_the_frame_wide_with_16_below(self):
        with chrome() as cdp:
            p = self.visit(cdp)
            p.js("location.hash = '#settings&p=ABC&s=claude'; 1")
            p.until("!!document.querySelector('[data-ask-tab=all]')", "the Settings tabs", 20)
            p.js("document.querySelector('[data-ask-tab=all]').click(); 1")
            p.until("!!document.querySelector('#ai-settings')", "Settings, Claude", 20)
            self.begin(p)
            p.js("window.__check.fail('Claude is not signed in. Open Terminal, type claude, sign in, then press Check again.'); 1")
            p.until("!!document.querySelector('#ai-settings [data-readiness-card=settings]')", "the card in Settings", 15)
            for width, want in ((1400, 1174.0), (900, 834.0)):
                self.at(p, width)
                card = p.js(f"({READ})('[data-readiness-card=settings]')")
                frame = p.js("(function () { var f = document.querySelector('#ai-settings'), c = getComputedStyle(f); return f.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight); })()")
                self.assertEqual(card["w"], frame, f"{width}: as wide as the frame inside its padding (the mock-up's {want} is the frame with no Settings sidebar: NOT the real page, see the PR)")
                self.assertEqual(p.js("getComputedStyle(document.querySelector('[data-readiness-card=settings]')).marginBottom"), "16px")
                self.assertEqual(p.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)


PIC = "function mk(name,n,t){return new File([new Uint8Array(n).fill(97)],name,{type:t||'text/plain'})}"
ATTACH = PIC + ";(function(files){var dt=new DataTransfer();files.forEach(function(f){dt.items.add(f)});var i=document.querySelector('#ask-file-input');i.files=dt.files;i.dispatchEvent(new Event('change',{bubbles:true}))})(%s)"
ASK_READY = "!!document.querySelector('#ask-box') && !document.querySelector('#ask-send').disabled"


class FirstPicture(Classic):
    """The start trigger, through the real entry: a question that carries a picture, sent from ask clark. Nothing here calls start()."""

    def open_ask(self, p):
        p.key("/", code="Slash", vk=191)
        p.until(ASK_READY, "the panel is ready", 10)

    def send(self, p, text, files=None):
        if files:
            p.js(ATTACH % files)
            p.until("!!document.querySelector('#ask-files')", "a chip")
        p.js("document.querySelector('#ask-box').focus()")
        p.type(text)
        p.js("document.querySelector('#ask-send').click()")

    def started(self, p):
        return p.js("window.clarkPage.readiness.view().rows.length")

    def test_the_first_picture_reading_starts_the_check_once_and_a_text_question_does_not(self):
        with chrome() as cdp:
            p = self.visit(cdp)
            self.open_ask(p)
            self.stub.hold.clear()
            self.send(p, "How is the plan?")                 # a text question: nothing starts
            p.until("document.querySelectorAll('.ask-turn.user').length >= 1", "asked")
            wait(lambda: False, 0.9)
            self.assertEqual(self.started(p), 0, "a text question starts no check")
            self.assertEqual(p.js("document.querySelectorAll('#readiness-splash').length"), 0)
            self.stub.hold.set()
            p.until("document.querySelectorAll('.ask-turn.assistant').length >= 1", "answered")
            p.until(ASK_READY, "ready again")
            self.stub.hold.clear()
            self.send(p, "Read this picture", "[mk('shot.png',10,'image/png')]")      # the first picture: the check starts
            p.until("window.clarkPage.readiness.view().rows.length === 4", "the check started", 5)
            self.drawn(p)                                                              # slow enough to be drawn
            self.assertEqual(p.js("window.clarkPage.readiness.view().rows.map(function (r) { return r.state; }).join()"), "done,done,done,work", "the ask step is working")
            self.stub.hold.set()
            self.gone(p, 5)
            self.assertEqual(p.js("document.querySelectorAll('#readiness-splash, [data-readiness-card]').length"), 0, "an answered picture leaves no card")
            self.assertTrue(p.js("window.clarkPage.readiness.view().ended"))
            # a second picture reading in the same session does not start it again
            p.until(ASK_READY, "ready again")
            self.stub.hold.clear()
            self.send(p, "And this one", "[mk('two.png',10,'image/png')]")
            p.until("document.querySelectorAll('.ask-turn.user').length >= 3", "asked again")
            wait(lambda: False, 1.0)
            self.assertEqual(p.js("document.querySelectorAll('#readiness-splash').length"), 0, "the second picture draws no splash")
            self.assertTrue(p.js("window.clarkPage.readiness.view().ended"), "the check was not restarted")
            self.stub.hold.set()

    def test_check_again_after_a_first_picture_start_runs_the_check_again(self):
        with chrome() as cdp:
            p = self.visit(cdp)
            self.open_ask(p)
            self.stub.answer = None                           # the first picture reading fails
            self.send(p, "Read this picture", "[mk('shot.png',10,'image/png')]")
            p.until("!!window.clarkPage.readiness.view().card", "the failure card", 8)
            p.until("!!document.querySelector('#ask-panel [data-readiness-card=ask]')", "the card is in ask clark")
            asks = len([c for c in self.stub.calls if c[0] == "ask"])
            self.stub.answer = "The pilot goes live in March."
            self.stub.hold.clear()
            p.js("document.querySelector('[data-readiness-again]').click(); 1")      # no start() call here: the button is the only way back
            p.until("window.clarkPage.readiness.view().rows.length === 4 && !window.clarkPage.readiness.view().card", "the check started again and the card cleared", 5)
            wait(lambda: len([c for c in self.stub.calls if c[0] == "ask"]) > asks, 5)
            self.assertGreater(len([c for c in self.stub.calls if c[0] == "ask"]), asks, "the check asked again")
            self.stub.hold.set()
            p.until("window.clarkPage.readiness.view().ended", "the second check ended", 8)
            self.assertEqual(p.js("document.querySelectorAll('[data-readiness-card]').length"), 0, "a pass leaves no card")
            # a second picture reading still does not start it
            self.stub.hold.clear()
            p.until(ASK_READY, "ready again")
            self.send(p, "And this one", "[mk('two.png',10,'image/png')]")
            wait(lambda: False, 1.0)
            self.assertTrue(p.js("window.clarkPage.readiness.view().ended"), "the second picture did not restart the check")
            self.stub.hold.set()

    def test_skip_during_the_first_picture_reading_cancels_it_and_a_failed_answer_draws_no_card(self):
        with chrome() as cdp:
            p = self.visit(cdp)
            self.open_ask(p)
            self.stub.hold.clear()
            self.stub.answer = None
            self.send(p, "Read this picture", "[mk('shot.png',10,'image/png')]")
            self.drawn(p, 8)
            p.js("document.querySelector('[data-splash-skip]').click(); 1")
            self.gone(p, 2)
            self.assertTrue(p.js("window.clarkPage.readiness.view().cancelled"))
            self.stub.hold.set()
            wait(lambda: False, 1.5)
            self.assertEqual(p.js("document.querySelectorAll('#readiness-splash, [data-readiness-card]').length"), 0, "the result of a cancelled check is discarded")


class CardsFrozen(Classic):
    THEME = None

    def test_cards_draws_no_splash_and_no_card(self):
        with chrome() as cdp:
            p = self.visit(cdp)
            self.assertFalse(p.js("!!document.getElementById('theme')"), "this is the Cards page")
            self.begin(p)
            wait(lambda: False, 0.9)
            self.assertEqual(p.js("document.querySelectorAll('#readiness-splash, [data-readiness-card]').length"), 0)
            p.js("window.__check.fail('x'); 1")
            wait(lambda: False, 1.5)
            self.assertEqual(p.js("document.querySelectorAll('#readiness-splash, [data-readiness-card], .rd-splash, .rd-card').length"), 0)


if __name__ == "__main__":
    unittest.main()
