"""Row 1626, the splash (AP13 to AP17): the screen that covers the whole window while the ask clark readiness check runs (ruled 30-11 23:30: the whole window, the
mock-up title, the mock-up 30 second sentence). Four steps as they happen, never a flash under half a second, one Skip from the start, a 30 second limit that carries on
as a failure; a pass leaves nothing, a failure leaves one card (at the top of ask clark and in Settings) naming the change from the last good check; the page does not wait;
one polite live region, Skip by keyboard, no moving part with reduced motion. Fake providers and a fake clock for the logic; Chrome (1400 and 900, Classic) for the page.

Run: python3 dev/run_tests.py test_readiness_splash_1626
"""
import re
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from _paths import ROOT, SRC  # noqa: F401
from test_ai_connect_verify_1492 import Probe
from test_page import DATA, navigate
from test_server import Running, chrome, wait

from clark import ai_connect, page, ready_splash, theme

EDIT = SRC / "clark" / "page" / "src" / "edit"
WIDTHS = (1400, 900)
TEXT_FLOOR = 4.5        # WCAG 1.4.3: text against what it sits on
EDGE_FLOOR = 3.0        # WCAG 1.4.11: the edge of a panel, card or control against what it sits on
APPEARANCES = (("light", "light", None), ("dark", "dark", None), ("system, computer dark", "system", "dark"))


def luminance(rgb):
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (v / 255 for v in rgb)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def ratio(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# What Chrome computed, never a token read from the file: the colour of a node, the first opaque background up its chain, and its border colour.
READ = """((sel, nth) => {
  const e = document.querySelectorAll(sel)[nth || 0];
  if (!e) return null;
  const rgb = (c) => { const m = c.match(/[\\d.]+/g).map(Number); return { rgb: m.slice(0, 3), a: m.length > 3 ? m[3] : 1 }; };
  let bg = null, n = e;
  while (n && !bg) { const c = rgb(getComputedStyle(n).backgroundColor); if (c.a === 1) bg = c.rgb; n = n.parentElement; }
  const st = getComputedStyle(e), parentBg = (() => { let p = e.parentElement; while (p) { const c = rgb(getComputedStyle(p).backgroundColor); if (c.a === 1) return c.rgb; p = p.parentElement; } return null; })();
  const bc = rgb(st.borderTopColor);
  return { color: rgb(st.color).rgb, bg: bg, parentBg: parentBg, border: bc.rgb, borderA: bc.a, borderW: parseFloat(st.borderTopWidth), text: e.innerText, topBorder: rgb(st.borderTopColor).rgb };
})"""


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def to(self, seconds):
        self.now = 100.0 + seconds


def with_command(probe, path):
    """A provider whose command search finds `path` (or nothing for None), so a run can name where Claude was found."""
    probe.command = SimpleNamespace(command=lambda: (path, None if path else "x"), passed_over=[])
    return probe


class Base(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="clark-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.d, True)

    def fresh(self):
        """Row 2289: a new data folder, so a screen after a pass is again a first start (a passed check is kept in settings.json and a later start draws the strip)."""
        d = Path(tempfile.mkdtemp(prefix="clark-test-")).resolve()
        self.addCleanup(shutil.rmtree, d, True)
        return d


class Splash(Base):
    def test_no_flash_skip_and_the_30_second_limit(self):
        clock = Clock()
        sp = ready_splash.Splash(clock)
        self.assertEqual(ready_splash.SHOW_AFTER, 0.5)
        # a check that ends in under 0.5 seconds: the splash never appears, at any moment before, during or after
        sp.begin("Claude")
        for at, step in ((0.0, "command"), (0.1, "safe"), (0.2, "signin"), (0.3, "ask")):
            clock.to(at)
            sp.step(step)
            self.assertFalse(sp.view()["show"], f"{at}: nothing yet")
        clock.to(0.45)
        sp.finish(True)
        for at in (0.45, 0.5, 0.6, 1.0, 5.0):
            clock.to(at)
            self.assertFalse(sp.view()["show"], f"a fast check never shows the splash ({at})")
        # a slower check: it appears at 0.5 seconds with 4 steps, ticks and the seconds on the done ones
        clock.to(0.0)
        sp.begin("Claude")
        sp.step("command")
        clock.to(0.2)
        sp.step("safe")
        clock.to(0.3)
        sp.step("signin")
        clock.to(0.4)
        self.assertFalse(sp.view()["show"], "0.4 seconds in: not yet")
        clock.to(0.6)
        sp.step("ask")
        clock.to(0.8)
        v = sp.view()
        self.assertTrue(v["show"])
        self.assertEqual([s["label"] for s in v["steps"]], ["Looking for Claude", "Checking it is safe to use", "Checking you are signed in", "Asking a test question"])
        self.assertEqual([s["state"] for s in v["steps"]], ["done", "done", "done", "running"])
        self.assertEqual([s["seconds"] for s in v["steps"]], [0.2, 0.1, 0.3, None])
        self.assertEqual((v["title"], v["line"]), ("Getting ask clark ready", "This checks ask clark works. It sends one short test question."))
        # it does not blink: a check that ends 0.1 s after it appeared keeps it up for 0.6 s from its appearance
        clock.to(0.6)
        sp.finish(True)
        clock.to(1.0)
        self.assertTrue(sp.view()["show"], "kept up so it does not blink")
        clock.to(1.2)
        self.assertFalse(sp.view()["show"], "gone once the hold is over")
        # Skip is there from the start (at second 0) and a limit of 30 seconds is stated
        clock.to(0.0)
        sp.begin("Claude")
        self.assertTrue(sp.view()["skip"])
        self.assertEqual(sp.view()["limit"], 30)
        self.assertEqual(ai_connect.VERIFY_LIMIT, 30.0)
        self.assertEqual((EDIT / "ReadySplash.jsx").read_text(encoding="utf-8").count("data-ready-skip"), 1, "one Skip in the page code")
        # at the limit a hung Claude carries on as a failure with the ruled sentence (the mock-up wording)
        self.assertEqual(ai_connect.V_TOO_SLOW, "{label} did not answer in 30 seconds. Press Check again.")
        hold = threading.Event()
        connect = ai_connect.AiConnect(self.d, Probe("claude", hold=hold), Probe("chatgpt"))
        status, body = connect.verify({"provider": "claude"}, limit=0.3)
        self.assertEqual((status, body["code"], body["message"]), (409, "slow", "Claude did not answer in 30 seconds. Press Check again."))
        card = connect.splash.view()["card"]
        self.assertEqual(card["reason"], "Claude did not answer in 30 seconds. Press Check again.")
        self.assertEqual(card["action"], "Check again")
        # a slow Claude (the one request takes a moment) still passes and a fast one too
        for delay in (0.0, 0.2):
            slow = Probe("claude")
            real = slow.ask
            slow.ask = lambda *a, _r=real, _d=delay, **k: (time.sleep(_d), _r(*a, **k))[1]
            connect = ai_connect.AiConnect(self.d, slow, Probe("chatgpt"))
            self.assertIsNotNone(connect.start_check("start", True))
            self.assertIsNone(connect.splash.view()["card"], "a pass leaves nothing")

    def test_a_pass_leaves_nothing_a_failure_leaves_one_card_and_the_page_does_not_wait(self):
        claude = with_command(Probe("claude"), "/Users/zq9/extensions/anthropic.claude-code-2.1.323-darwin-arm64/resources/native-binary/claude")
        chatgpt = Probe("chatgpt")
        connect = ai_connect.AiConnect(self.d, claude, chatgpt)
        connect.start_check("start", True)
        v = connect.splash.view()
        self.assertEqual((v["card"], v["running"], v["show"]), (None, False, False), "a pass leaves nothing behind")
        # the version changes and the check now fails: one card, with the reason, the action and the change in words
        claude.signed_in, claude.failed, claude.why = False, "no_login", "x"
        with_command(claude, "/Users/zq9/extensions/anthropic.claude-code-2.1.325-darwin-arm64/resources/native-binary/claude")
        connect.start_check("start", True)
        card = connect.splash.view()["card"]
        self.assertEqual(card["title"], "ask clark cannot use Claude yet")
        self.assertEqual(card["reason"], ai_connect.V_NOT_SIGNED_IN["claude"])
        self.assertEqual(card["action"], "Check again")
        self.assertEqual(card["change"], "Claude was version 2.1.323 and is now 2.1.325.")
        self.assertNotIn("zq9", repr(card), "no user name in the card")
        self.assertEqual(connect.ready()[1]["card"], card, "the route says the same")
        # a second failure of the other provider is still one card (the latest), never a pile
        chatgpt.signed_in, chatgpt.failed, chatgpt.why = False, "no_login", "x"
        connect.verify({"provider": "chatgpt"})
        self.assertIsInstance(connect.splash.view()["card"], dict)
        self.assertEqual(connect.splash.view()["card"]["title"], "ask clark cannot use ChatGPT yet")
        # the shortcut now points elsewhere, and to a folder that has gone
        for was, now, words in (("/a/b/claude", "/c/d/claude", "The Claude shortcut now points somewhere else."), ("/a/b/claude", None, "The Claude shortcut points to a folder that has gone.")):
            sp = ready_splash.Splash(Clock())
            sp.result("claude", "Claude", None, "", was, "")
            sp.result("claude", "Claude", "not_installed", "x", now, "")
            self.assertEqual(sp.view()["card"]["change"], words)
        sp = ready_splash.Splash(Clock())
        sp.result("claude", "Claude", None, "", "/a/b/claude", "")
        sp.result("claude", "Claude", "no_login", "x", "/a/b/claude", "")
        self.assertEqual(sp.view()["card"]["change"], "", "nothing changed, nothing said")
        sp.result("claude", "Claude", None, "", "/a/b/claude", "")
        self.assertIsNone(sp.view()["card"], "a pass takes the card away")
        # the page does not wait: the route answers at once while the check is still running, and the start run is in its own thread
        hold = threading.Event()
        slow = Probe("claude", hold=hold)
        connect = ai_connect.AiConnect(self.d, slow, Probe("chatgpt"))
        worker = threading.Thread(target=lambda: connect.start_check("start", True), daemon=True)
        worker.start()
        self.assertTrue(wait(lambda: slow.requests, 5))
        began = time.monotonic()
        status, body = connect.ready()
        self.assertEqual((status, body["running"]), (200, True))
        self.assertEqual(connect.get()[0], 200)
        self.assertLess(time.monotonic() - began, 1.0, "nothing waits for the check")
        hold.set()
        worker.join(10)
        main = (SRC / "clark" / "__main__.py").read_text(encoding="utf-8")
        self.assertRegex(main, r"threading\.Thread\(target=lambda: connect\.start_check\(\"start\", True\), daemon=True\)\.start\(\)")
        # one card, from one component (row 2397: the banner under the top bar, mounted once in App.jsx; ask clark no longer mounts a card, Settings keeps the picker)
        card_source = (EDIT / "ReadyCard.jsx").read_text(encoding="utf-8")
        self.assertEqual(card_source.count("data-ready-card"), 1)
        self.assertEqual((SRC / "clark" / "page" / "src" / "components" / "App.jsx").read_text(encoding="utf-8").count("<Banner "), 1)
        self.assertNotIn("<ReadyCard", (EDIT / "AskPanel.jsx").read_text(encoding="utf-8"))
        self.assertIn("<ReadyCard", (EDIT / "AiSettings.jsx").read_text(encoding="utf-8"))

    def test_live_region_keyboard_skip_and_reduced_motion(self):
        source = (EDIT / "ReadySplash.jsx").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r'aria-live="polite"', source)), 1, "one polite live region")
        self.assertRegex(source, r"<button[^>]*data-ready-skip")
        self.assertNotRegex(source, r"tabIndex=\{?-1")
        css = theme.css("prototype-2.0")
        spin = [m for m in re.finditer(r"animation\s*:", css) if ".ready-" in css[max(0, m.start() - 160):m.start()]]
        self.assertTrue(spin, "the indicator moves when motion is allowed")
        for m in spin:
            head = css[:m.start()]
            self.assertGreater(head.rfind("@media (prefers-reduced-motion: no-preference)"), head.rfind("}\n"), "an animation of the splash only under no-preference")

    def test_in_chrome_at_1400_and_900_live_region_keyboard_skip_and_reduced_motion(self):
        hold = threading.Event()
        probe = Probe("claude", hold=hold)
        self.addCleanup(hold.set)
        html = lambda: page.layer_theme(page.page_html(tempfile.mkdtemp()), theme.css("prototype-2.0"))      # noqa: E731
        s = Running(data_for=lambda code, archived=None: DATA.get(code), page_html=html)
        self.addCleanup(s.close)
        s.httpd.ai_connect = ai_connect.AiConnect(self.d, probe, Probe("chatgpt"))
        threading.Thread(target=lambda: s.httpd.ai_connect.start_check("start", True), daemon=True).start()
        self.assertTrue(wait(lambda: probe.requests, 10))
        time.sleep(ready_splash.SHOW_AFTER + 0.2)
        for width in WIDTHS:
            for motion in ("no-preference", "reduce"):
                with self.subTest(width=width, motion=motion), chrome() as cdp:
                    sid = navigate(cdp, s.port, "", motion=motion)
                    cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 800, "deviceScaleFactor": 1, "mobile": False}, sid)
                    js = lambda e: cdp.js(e, sid)      # noqa: E731
                    self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ready-splash]')"), 60), "the splash is up")
                    self.assertEqual(js("document.querySelectorAll('[data-ready-splash] [aria-live=polite]').length"), 1)
                    self.assertEqual(js("document.querySelectorAll('[data-ready-splash] li').length"), 4)
                    box = js("(()=>{const r=document.querySelector('[data-ready-splash]').getBoundingClientRect();return [r.left,r.top,r.width,r.height]})()")
                    self.assertEqual(box[:2], [0, 0], "covers the whole window")
                    self.assertEqual(box[2], width)
                    for _ in range(40):
                        if js("document.activeElement && document.activeElement.hasAttribute('data-ready-skip')"):
                            break
                        cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9}, sid)
                        cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Tab", "code": "Tab", "windowsVirtualKeyCode": 9}, sid)
                    self.assertTrue(js("document.activeElement.hasAttribute('data-ready-skip')"), "Tab reaches Skip")
                    moving = js("[...document.querySelectorAll('[data-ready-splash] *')].filter(e => getComputedStyle(e).animationName !== 'none').length")
                    if motion == "reduce":
                        self.assertEqual(moving, 0, "reduced motion: 0 moving parts")
                    cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "text": "\r"}, sid)
                    cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13}, sid)
                    self.assertTrue(wait(lambda: js("!document.querySelector('[data-ready-splash]')"), 10), "Skip carries on without it")

    def test_in_chrome_ap17_the_report_and_the_work_items_load_while_the_splash_is_up(self):
        """AP17 as the row states it: 0 page parts blocked other than the ask clark part; the report and the work items load while the splash shows (1400 and 900,
        light and dark). Each pass holds its own check, so the splash stays up for the whole of the read (the limit is 30 seconds from the start of the check)."""
        html = lambda: page.layer_theme(page.page_html(tempfile.mkdtemp()), theme.css("prototype-2.0"))      # noqa: E731
        asked = []
        s = Running(data_for=lambda code, archived=None: (asked.append(code), DATA.get(code))[1], page_html=html)
        self.addCleanup(s.close)
        for name, mode, computer in APPEARANCES[:2]:
            for width in WIDTHS:
                with self.subTest(appearance=name, width=width), chrome() as cdp:
                    hold = threading.Event()
                    self.addCleanup(hold.set)
                    probe = Probe("claude", hold=hold)
                    connect = s.httpd.ai_connect = ai_connect.AiConnect(self.fresh(), probe, Probe("chatgpt"))      # row 2289: a pass is kept, so each screen starts as a first start
                    threading.Thread(target=lambda: connect.start_check("start", True), daemon=True).start()
                    self.assertTrue(wait(lambda: probe.requests, 10))
                    time.sleep(ready_splash.SHOW_AFTER + 0.2)
                    del asked[:]
                    sid = navigate(cdp, s.port, "")
                    self.appearance(cdp, sid, mode, computer)
                    cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{s.port}/#work&p=ABC"}, sid)
                    cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, sid)
                    js = lambda e: cdp.js(e, sid)      # noqa: E731
                    self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ready-splash]')"), 15), "the splash is up")
                    self.assertTrue(wait(lambda: "Example Programme" in (js("document.body.textContent") or ""), 15), "the report (the project) loaded under the splash")
                    self.assertTrue(wait(lambda: "Agree the cut-over plan" in (js("document.body.textContent") or ""), 15), "the work items loaded under the splash")
                    self.assertTrue(js("!!document.querySelector('[data-ready-splash]')"), "the check is still running and the splash is still up")
                    self.assertTrue(connect.ready()[1]["running"], "the check is held")
                    self.assertIn("ABC", asked, "the page read the project while the check ran")
                    self.assertEqual(js("document.querySelectorAll('[inert]').length"), 0, "0 page parts made inert while the splash shows")

    def look(self, js, sel, nth=0):
        got = js(f"({READ})({sel!r}, {nth})")
        for _ in range(10):      # the shared hover fade moves a colour for a moment after it first paints: read it once it holds still
            time.sleep(0.3)
            again = js(f"({READ})({sel!r}, {nth})")
            if again == got:
                break
            got = again
        self.assertIsNotNone(got, f"{sel} is on the page")
        return got

    def text_floor(self, js, sel, what, nth=0):
        r = self.look(js, sel, nth)
        got = ratio(r["color"], r["bg"])
        self.assertGreater(got, TEXT_FLOOR, f"{what}: text {r['color']} on {r['bg']} is {got:.2f}")
        return got

    def edge_floor(self, js, sel, what, against_own=True, against_outside=True, nth=0):
        r = self.look(js, sel, nth)
        self.assertGreater(r["borderW"], 0, f"{what} has an edge")
        out = []
        if against_own:
            out.append(("inside", ratio(r["border"], r["bg"])))
        if against_outside:
            out.append(("outside", ratio(r["border"], r["parentBg"])))
        for where, got in out:
            self.assertGreater(got, EDGE_FLOOR, f"{what}: edge {r['border']} against the {where} ({r['bg']} in, {r['parentBg']} out) is {got:.2f}")
        return out

    def appearance(self, cdp, sid, mode, computer):
        """Open the page as a person who chose Light, Dark or System (remembered in the browser, as Settings does it) on a computer that is light or dark."""
        cdp.call("Page.enable", {}, sid)
        cdp.call("Page.addScriptToEvaluateOnNewDocument", {"source": "try { localStorage.setItem('clark.appearance', %r); } catch (e) {}" % mode}, sid)
        cdp.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": computer or "light"}]}, sid)

    def test_in_chrome_the_splash_colours_light_and_dark_at_1400_and_900(self):
        html = lambda: page.layer_theme(page.page_html(tempfile.mkdtemp()), theme.css("prototype-2.0"))      # noqa: E731
        s = Running(data_for=lambda code, archived=None: DATA.get(code), page_html=html)
        self.addCleanup(s.close)
        seen = {}
        for name, mode, computer in APPEARANCES:
            for width in WIDTHS:
                with self.subTest(appearance=name, width=width), chrome() as cdp:
                    # a check is held for at most 30 s (ready_splash.LIMIT): each page gets its own, so none has run out when it is read
                    hold = threading.Event()
                    self.addCleanup(hold.set)
                    probe = Probe("claude", hold=hold)
                    s.httpd.ai_connect = ai_connect.AiConnect(self.fresh(), probe, Probe("chatgpt"))      # row 2289: a pass is kept, so each screen starts as a first start
                    threading.Thread(target=lambda: s.httpd.ai_connect.start_check("start", True), daemon=True).start()
                    self.assertTrue(wait(lambda: probe.requests, 10))
                    time.sleep(ready_splash.SHOW_AFTER + 0.2)
                    sid = navigate(cdp, s.port, "")
                    self.appearance(cdp, sid, mode, computer)
                    cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{s.port}/"}, sid)
                    cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 800, "deviceScaleFactor": 1, "mobile": False}, sid)
                    js = lambda e: cdp.js(e, sid)      # noqa: E731
                    self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ready-splash]')"), 60), "the splash is up")
                    dark = name != "light"
                    page_bg = self.look(js, "[data-ready-splash]")["bg"]
                    self.assertEqual(luminance(page_bg) < 0.1, dark, f"the splash is {'dark' if dark else 'light'}: {page_bg}")
                    nums = {}
                    for sel, what in (("[data-ready-splash] h2", "title"), ("[data-ready-splash] .ready-line", "line under the title"),
                                      ("[data-ready-splash] li[data-state=done] .ready-label", "step done"), ("[data-ready-splash] li[data-state=running] .ready-label", "step running"),
                                      ("[data-ready-splash] .ready-note", "step note"), ("[data-ready-splash] .ready-foot span", "foot line"),
                                      ("[data-ready-splash] [data-ready-skip]", "Skip")):
                        nums[what] = round(self.text_floor(js, sel, what), 2)
                    nums["done time"] = round(self.text_floor(js, "[data-ready-splash] li[data-state=done] .ready-time", "seconds on a done step"), 2) if js("!!document.querySelector('[data-ready-splash] li[data-state=done]')") else None
                    nums["panel edge"] = [round(g, 2) for _, g in self.edge_floor(js, ".ready-panel", "panel")]
                    nums["Skip edge"] = [round(g, 2) for _, g in self.edge_floor(js, "[data-ready-skip]", "Skip button", against_outside=False)]
                    seen[(name, width)] = nums
        print("\nsplash contrast", seen)

    def test_in_chrome_the_card_colours_light_and_dark_at_1400_and_900(self):
        claude = Probe("claude", failed="no_login", why="x")
        claude.signed_in = False
        html = lambda: page.layer_theme(page.page_html(tempfile.mkdtemp()), theme.css("prototype-2.0"))      # noqa: E731
        s = Running(data_for=lambda code, archived=None: DATA.get(code), page_html=html)
        self.addCleanup(s.close)
        claude.signed_in, claude.failed = True, None
        connect = ai_connect.AiConnect(self.d, with_command(claude, "/a/b/claude-2.1.323/claude"), Probe("chatgpt"))
        connect.start_check("start", True)
        claude.signed_in, claude.failed = False, "no_login"
        with_command(claude, "/a/b/claude-2.1.325/claude")
        connect.start_check("start", True)
        s.httpd.ai_connect = connect
        self.assertEqual(connect.splash.view()["card"]["change"], "Claude was version 2.1.323 and is now 2.1.325.")
        seen = {}
        for name, mode, computer in APPEARANCES:
            for width in WIDTHS:
                with self.subTest(appearance=name, width=width), chrome() as cdp:
                    sid = navigate(cdp, s.port, "")
                    self.appearance(cdp, sid, mode, computer)
                    cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{s.port}/#settings&p=ABC&s=claude"}, sid)
                    cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, sid)
                    js = lambda e: cdp.js(e, sid)      # noqa: E731
                    self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ask-tab=all]')"), 60))
                    js("document.querySelector('[data-ask-tab=all]').click()")
                    self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ready-card][data-where=page]')"), 30))
                    dark = name != "light"
                    nums = {}
                    for sel, what in (("[data-ready-card] h3", "card title"), ("[data-ready-card] p", "card reason"), ("[data-ready-card] [data-ready-change]", "card change"),
                                      ("[data-ready-card] [data-ready-again]", "card action")):
                        nums[what] = round(self.text_floor(js, sel, what), 2)
                    card_bg = self.look(js, "[data-ready-card]")["bg"]
                    nums["card edge"] = [round(g, 2) for _, g in self.edge_floor(js, "[data-ready-card]", "card")]
                    nums["action edge"] = [round(g, 2) for _, g in self.edge_floor(js, "[data-ready-card] [data-ready-again]", "card action", against_outside=False)]
                    seen[(name, width)] = nums
        print("\ncard contrast", seen)

    def test_in_chrome_a_failure_leaves_one_card_in_ask_clark_and_in_settings_and_a_pass_none(self):
        claude = Probe("claude", failed="no_login", why="x")
        claude.signed_in = False
        html = lambda: page.layer_theme(page.page_html(tempfile.mkdtemp()), theme.css("prototype-2.0"))      # noqa: E731
        s = Running(data_for=lambda code, archived=None: DATA.get(code), page_html=html)
        self.addCleanup(s.close)
        s.httpd.ai_connect = ai_connect.AiConnect(self.d, claude, Probe("chatgpt"))
        s.httpd.ai_connect.start_check("start", True)
        for width in WIDTHS:
            with self.subTest(width=width), chrome() as cdp:
                sid = navigate(cdp, s.port, "#settings&p=ABC&s=claude")
                cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, sid)
                js = lambda e: cdp.js(e, sid)      # noqa: E731
                self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ask-tab=all]')"), 60))
                js("document.querySelector('[data-ask-tab=all]').click()")
                self.assertTrue(wait(lambda: js("document.querySelectorAll('[data-ready-card][data-where=page]').length === 1"), 30), "1 banner under the top bar, in Settings")
                self.assertEqual(js("document.querySelector('[data-ready-card] h3').innerText"), "ask clark cannot use Claude yet")
                self.assertEqual(js("[...document.querySelectorAll('[data-ready-card] button')].map(b => b.textContent)"), ["Check again", "Copy the report"], "the action and Copy the report (row 2397: the mock-up banner has both; was 1 button)")
                self.assertFalse(js("!!document.querySelector('[data-ready-splash]')"), "no splash after a check that ended")
                self.assertEqual(js("document.documentElement.scrollWidth <= window.innerWidth"), True)
                cdp.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "/", "code": "Slash", "windowsVirtualKeyCode": 191, "text": "/"}, sid)
                cdp.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "/", "code": "Slash", "windowsVirtualKeyCode": 191}, sid)
                self.assertTrue(wait(lambda: js("document.querySelectorAll('[data-ready-card][data-where=page]').length === 1 && !document.querySelector('#ask-panel [data-ready-card]')"), 30), "the one banner stays under the top bar with ask clark open, none inside the panel")
        claude.signed_in, claude.failed = True, None
        s.httpd.ai_connect.start_check("start", True)
        with chrome() as cdp:
            sid = navigate(cdp, s.port, "#settings&p=ABC&s=claude")
            js = lambda e: cdp.js(e, sid)      # noqa: E731
            self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ask-tab=all]')"), 60))
            js("document.querySelector('[data-ask-tab=all]').click()")
            self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ai-tile=claude]')"), 30))
            self.assertEqual(js("document.querySelectorAll('[data-ready-card]').length"), 0, "a pass leaves nothing")


if __name__ == "__main__":
    unittest.main()
