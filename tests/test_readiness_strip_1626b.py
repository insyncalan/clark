"""Row 2289 (follow-up of 1626, AP1 to AP6): the loading strip for later starts. A first start (no readiness check has ever passed on this install) shows the splash and no
strip; a later start (one passed, also before a clark restart: kept in settings.json as ai_ready_passed) shows the strip under the top bar and no splash. The strip has the
splash's rules (no flash under 0.5 s, Skip from the start, the 30 second limit, one polite live region, a pass leaves nothing, a failure leaves the one card). Fake providers and a
fake clock for the logic; Chrome (1400 and 900, light and dark, Classic) for the page.

Run: python3 dev/run_tests.py test_readiness_strip_1626b
"""
import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

from _paths import SRC  # noqa: F401
from test_ai_connect_verify_1492 import Probe
from test_page import DATA, navigate
from test_readiness_splash_1626 import Clock, WIDTHS, APPEARANCES
from test_server import Running, chrome, wait

from clark import ai_connect, page, ready_splash, settings, theme

EDIT = SRC / "clark" / "page" / "src" / "edit"
NAMES = {"light", "dark"}


class Strip(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="clark-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.d, True)

    def passed_before(self):
        """An install where a readiness check has passed before (what a pass keeps in settings.json)."""
        (self.d / "settings.json").write_text(json.dumps({"ai_ready_passed": True}), encoding="utf-8")

    def appearance(self, cdp, sid, mode):
        cdp.call("Page.enable", {}, sid)
        cdp.call("Page.addScriptToEvaluateOnNewDocument", {"source": "try { localStorage.setItem('clark.appearance', %r); } catch (e) {}" % mode}, sid)

    def held(self, later):
        """A Running server whose check is held open (so the screen stays up), on a first start or a later one; returns (server, probe)."""
        if later:
            self.passed_before()
        hold = threading.Event()
        self.addCleanup(hold.set)
        probe = Probe("claude", hold=hold)
        html = lambda: page.layer_theme(page.page_html(tempfile.mkdtemp()), theme.css("prototype-2.0"))      # noqa: E731
        s = Running(data_for=lambda code, archived=None: DATA.get(code), page_html=html)
        self.addCleanup(s.close)
        s.httpd.ai_connect = ai_connect.AiConnect(self.d, probe, Probe("chatgpt"))
        threading.Thread(target=lambda: s.httpd.ai_connect.start_check("start", True), daemon=True).start()
        self.assertTrue(wait(lambda: probe.requests, 10))
        time.sleep(ready_splash.SHOW_AFTER + 0.2)
        return s, probe, hold

    def screens(self, later, hash_="", motion=None):
        """Each (appearance, width) of a held check: yields (js, cdp, sid, server, hold, name, width) with the page up."""
        for name, mode, _computer in APPEARANCES[:2]:
            for width in WIDTHS:
                with self.subTest(appearance=name, width=width), chrome() as cdp:
                    s, probe, hold = self.held(later)
                    sid = navigate(cdp, s.port, "", motion=motion)
                    self.appearance(cdp, sid, mode)
                    cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{s.port}/{hash_}"}, sid)
                    cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 800, "deviceScaleFactor": 1, "mobile": False}, sid)
                    yield (lambda e: cdp.js(e, sid)), cdp, sid, s, hold, name, width

    # ----- AP1 -----
    def test_a_first_start_shows_the_splash_and_no_strip(self):
        sp = ready_splash.Splash(Clock())
        sp.begin("Claude")
        self.assertFalse(sp.view()["later"], "no check has passed: the splash")
        other = Path(tempfile.mkdtemp(prefix="clark-test-")).resolve()      # its own folder: the first pass here must not make the Chrome runs below later starts
        self.addCleanup(shutil.rmtree, other, True)
        connect = ai_connect.AiConnect(other, Probe("claude"), Probe("chatgpt"))
        connect.start_check("start", True)
        self.assertEqual(settings.ai_read(other)["ready_passed"], True, "the first pass is kept")
        self.assertFalse((connect.ready()[1]["later"]), "the run that passed was a first start")
        self.assertEqual((EDIT / "ReadySplash.jsx").read_text(encoding="utf-8").count("v.later"), 1, "the splash code stays away on a later start")
        for js, cdp, sid, s, hold, name, width in self.screens(False):
            self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ready-splash]')"), 60), "the splash is up")
            self.assertEqual(js("document.querySelectorAll('[data-ready-splash]').length"), 1)
            self.assertEqual(js("document.querySelectorAll('[data-ready-strip]').length"), 0, "0 strips on a first start")

    # ----- AP2 -----
    def test_a_later_start_shows_the_strip_and_no_splash_after_a_restart(self):
        failing = Probe("claude", failed="no_login", why="x")
        failing.signed_in = False
        ai_connect.AiConnect(self.d, failing, Probe("chatgpt")).start_check("start", True)
        self.assertFalse(settings.ai_read(self.d)["ready_passed"], "only a passed check counts: a failure keeps nothing")
        sp = ai_connect.AiConnect(self.d, Probe("claude"), Probe("chatgpt"))
        sp.start_check("start", True)
        self.assertTrue(settings.ai_read(self.d)["ready_passed"], "a pass is kept on disk")
        self.assertTrue(json.loads((self.d / "settings.json").read_text(encoding="utf-8"))["ai_ready_passed"])
        restarted = ai_connect.AiConnect(self.d, Probe("claude", hold=threading.Event()), Probe("chatgpt"))      # a new object: nothing is kept in memory
        threading.Thread(target=lambda: restarted.start_check("start", True), daemon=True).start()
        self.assertTrue(wait(lambda: restarted.ready()[1]["running"], 10))
        self.assertTrue(restarted.ready()[1]["later"], "after a restart the run is a later start")
        restarted.providers["claude"].hold.set()
        for js, cdp, sid, s, hold, name, width in self.screens(True):
            self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ready-strip]')"), 60), "the strip is up")
            self.assertEqual(js("document.querySelectorAll('[data-ready-strip]').length"), 1)
            self.assertEqual(js("document.querySelectorAll('[data-ready-splash]').length"), 0, "0 splash elements on a later start")

    # ----- AP3 -----
    def test_the_strip_has_the_mock_up_shape_at_1400_and_900(self):
        for js, cdp, sid, s, hold, name, width in self.screens(True):
            self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ready-strip]')"), 60), "the strip is up")
            r = js("""(() => { const e = document.querySelector('[data-ready-strip]'), b = e.getBoundingClientRect(), st = getComputedStyle(e), top = document.querySelector('header.top').getBoundingClientRect();
              const probe = document.createElement('i'); probe.style.background = 'var(--tone-blue-tint)'; document.body.appendChild(probe); const tint = getComputedStyle(probe).backgroundColor; probe.remove();
              const kids = [...e.children].map(k => k.tagName + ':' + (k.getBoundingClientRect().width | 0) + 'x' + (k.getBoundingClientRect().height | 0));
              const bar = e.querySelector('.ready-strip-bar').getBoundingClientRect();
              return { h: b.height, w: b.width, under: Math.abs(b.top - top.bottom), pad: [st.paddingTop, st.paddingRight, st.paddingLeft], font: st.fontSize, bb: st.borderBottomWidth, bg: st.backgroundColor, tint: tint,
                       n: e.children.length, title: e.children[0].textContent, titleBold: getComputedStyle(e.children[0]).fontWeight, step: e.children[1].textContent, bar: [bar.width, bar.height], last: e.children[3].textContent, kids: kids }; })()""")
            self.assertTrue(33 <= r["h"] <= 35, f"height {r['h']}")
            self.assertEqual(r["w"], width, "full width")
            self.assertLessEqual(r["under"], 1, "directly under the top bar")
            self.assertEqual(r["pad"], ["7px", "20px", "20px"])
            self.assertEqual((r["font"], r["bb"]), ("13px", "1px"))
            self.assertEqual(r["bg"], r["tint"], "the blue tint")
            self.assertEqual((r["n"], r["title"], r["last"]), (4, "Checking Claude is ready", "Skip"), "4 items in order")
            self.assertGreaterEqual(int(r["titleBold"]), 700)
            self.assertTrue(r["step"], "the current step is named")
            self.assertEqual(r["bar"], [120, 4], "bar 120x4")

    # ----- AP4 -----
    def test_the_page_is_usable_behind_the_strip_and_fits_at_900(self):
        for js, cdp, sid, s, hold, name, width in self.screens(True, "#work&p=ABC"):
            self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ready-strip]')"), 60), "the strip is up")
            self.assertTrue(wait(lambda: "Agree the cut-over plan" in (js("document.body.textContent") or ""), 15), "the work items loaded behind the strip")
            self.assertTrue(js("!!document.querySelector('[data-ready-strip]')"), "the check still runs and the strip is up")
            self.assertEqual(js("document.querySelectorAll('[inert]').length"), 0, "0 page parts blocked")
            self.assertEqual(js("getComputedStyle(document.querySelector('[data-ready-strip]')).position"), "static", "it does not cover the page")
            self.assertLessEqual(js("document.documentElement.scrollWidth"), width, "0 horizontal scroll")
            box = js("(() => { const r = document.querySelector('[data-ready-skip]').getBoundingClientRect(); return [r.left, r.right, r.top, r.bottom]; })()")
            self.assertTrue(0 <= box[0] and box[1] <= width and 0 <= box[2] and box[3] <= 800, f"Skip inside the viewport {box}")

    # ----- AP5 -----
    def test_no_flash_skip_and_the_30_second_limit(self):
        clock = Clock()
        sp = ready_splash.Splash(clock)
        sp.begin("Claude", True)
        for at, step in ((0.0, "command"), (0.1, "safe"), (0.2, "signin"), (0.3, "ask")):
            clock.to(at)
            sp.step(step)
            self.assertFalse(sp.view()["show"], f"{at}: no strip yet")
        clock.to(0.45)
        sp.finish(True)
        for at in (0.45, 0.6, 1.0):
            clock.to(at)
            self.assertFalse(sp.view()["show"], "0 strips under 0.5 s")
        clock.to(0.0)
        sp.begin("Claude", True)
        self.assertTrue(sp.view()["skip"], "Skip from the start")
        clock.to(0.6)
        v = sp.view()
        self.assertEqual((v["show"], v["later"], v["limit"]), (True, True, 30))
        self.assertEqual(ai_connect.VERIFY_LIMIT, 30.0)
        source = (EDIT / "ReadyStrip.jsx").read_text(encoding="utf-8")
        self.assertEqual(source.count("data-ready-skip"), 1, "one Skip in the strip code")
        self.assertIn("v.show", source, "the strip draws only when the server says show (no-flash and limit are the server's)")
        self.passed_before()
        connect = ai_connect.AiConnect(self.d, Probe("claude", hold=threading.Event()), Probe("chatgpt"))
        status, body = connect.verify({"provider": "claude"}, limit=0.3)
        self.assertEqual((status, body["code"]), (409, "slow"), "at the limit the check ends as a failure")
        self.assertEqual(connect.splash.view()["card"]["action"], "Check again")
        for js, cdp, sid, s, hold, name, width in self.screens(True):
            self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ready-strip]')"), 60), "the strip is up")
            for _ in range(40):
                if js("document.activeElement && document.activeElement.hasAttribute('data-ready-skip')"):
                    break
                cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9}, sid)
                cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9}, sid)
            cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "text": "\r"}, sid)
            cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13}, sid)
            self.assertTrue(wait(lambda: js("!document.querySelector('[data-ready-strip]')"), 10), "Skip carries on without it")

    # ----- AP6 -----
    def test_a_pass_leaves_nothing_a_failure_leaves_one_card_and_it_is_accessible(self):
        self.passed_before()
        connect = ai_connect.AiConnect(self.d, Probe("claude"), Probe("chatgpt"))
        connect.start_check("start", True)
        v = connect.ready()[1]
        self.assertEqual((v["card"], v["show"]), (None, False), "a pass leaves nothing")
        bad = Probe("claude", failed="no_login", why="x")
        bad.signed_in = False
        connect = ai_connect.AiConnect(self.d, bad, Probe("chatgpt"))
        connect.start_check("start", True)
        self.assertIsInstance(connect.ready()[1]["card"], dict, "a failure leaves 1 card")
        self.assertTrue(connect.ready()[1]["later"])
        for js, cdp, sid, s, hold, name, width in self.screens(True, motion="reduce"):
            self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ready-strip]')"), 60), "the strip is up")
            self.assertEqual(js("document.querySelectorAll('[data-ready-strip] [aria-live=polite]').length"), 1, "1 polite live region")
            self.assertEqual(js("[...document.querySelectorAll('[data-ready-strip] *')].filter(e => getComputedStyle(e).animationName !== 'none').length"), 0, "reduced motion: 0 moving parts")
            self.assertEqual(js("(() => { const i = document.querySelector('.ready-strip-bar i').getBoundingClientRect(), b = document.querySelector('.ready-strip-bar').getBoundingClientRect(); return i.width === b.width; })()"), True, "the bar is static full")
            hold.set()      # the check passes: the strip goes and nothing is left
            self.assertTrue(wait(lambda: js("!document.querySelector('[data-ready-strip]')"), 15), "a pass removes the strip")
            self.assertEqual(js("document.querySelectorAll('[data-ready-card]').length"), 0, "0 cards after a pass")
