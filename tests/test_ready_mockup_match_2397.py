"""Row 2397 (follow-up of 1626, AP1 to AP6): the failure views 4 to 6 and the splash rings match the accepted mock-up (mockups/1626-ask-clark-ready-check), Classic only. The failure
card is the tinted banner (red for a failure, amber for the shortcut that needs no action) with a primary Check again and Copy the report; view 4 says "No action needed."; the 30 second
failure draws the mock-up's title and body; a done step is a solid green circle with a white tick; the strip bar follows the step text. A pass still leaves nothing (test_readiness_splash_1626).
The page is read from a held fake check or from a fixed server view; Chrome at 1400 and 900, light and dark, osascript is never reached (no Mac command runs in these tests).

Run: python3 dev/run_tests.py test_ready_mockup_match_2397
"""
import shutil
import tempfile
import unittest
from pathlib import Path

from _paths import SRC  # noqa: F401
from test_ai_connect_verify_1492 import Probe
from test_page import DATA, navigate
from test_readiness_splash_1626 import WIDTHS, APPEARANCES
import test_readiness_strip_1626b as strip_tests
from test_server import Running, chrome, wait

from clark import ai_connect, fix_offered, page, ready_splash, theme

EDIT = SRC / "clark" / "page" / "src" / "edit"
REPORT = "Claude check report: sample, no private data"


def view(card=None, note=None):
    """A server view with nothing running: only the card (a failure) or the note (a pass with a word to say), as ready_splash.Splash.view() gives it."""
    sp = ready_splash.Splash()
    v = sp.view()
    v.update({"ok": True, "card": card, "note": note, "show": False, "places": [], "chosen": ""})
    return v


def failure(case, fix):
    return {"provider": "claude", "title": ready_splash.CARD_TITLE.format(label="Claude"), "reason": fix["reason"], "change": "", "action": ready_splash.ACTION, "report": REPORT, "fix": fix}


SLOW = {"case": "request_failed", "class": "slow", "optional": None, "action": {"kind": "check_again", "label": "Check again"},
        "reason": fix_offered.REQUEST_FAILED.format(label="Claude", klass="slow", next=fix_offered.NEXT["slow"])}
BROKEN = {"case": "shortcut_broken", "class": "", "optional": None, "action": {"kind": "copy", "label": "Copy the link", "text": fix_offered.INSTALL_LINK},
          "reason": fix_offered.SHORTCUT_BROKEN.format(label="Claude", link=fix_offered.INSTALL_LINK)}
NOTE = {"case": "shortcut_ok", "class": "", "action": None, "reason": fix_offered.SHORTCUT_OK.format(label="Claude", link="~/.local/bin/claude", version="2.1.325"),
        "optional": {"kind": "remove_link", "label": fix_offered.REMOVE_LABEL, "asks": True, "place": "~/.local/bin/claude"}}


class Mockup(unittest.TestCase):
    setUp, passed_before, appearance, held, screens = strip_tests.Strip.setUp, strip_tests.Strip.passed_before, strip_tests.Strip.appearance, strip_tests.Strip.held, strip_tests.Strip.screens      # the held-check helpers of the strip tests, without their tests

    def server(self, v):
        """A Running server whose readiness view is fixed to `v` (the page reads it once and shows what the server says)."""
        html = lambda: page.layer_theme(page.page_html(tempfile.mkdtemp()), theme.css("prototype-2.0"))      # noqa: E731
        s = Running(data_for=lambda code, archived=None: DATA.get(code), page_html=html)
        self.addCleanup(s.close)
        s.httpd.ai_connect = ai_connect.AiConnect(self.d, Probe("claude"), Probe("chatgpt"))
        s.httpd.ai_connect.ready = lambda *_a: (200, v)
        return s

    def banners(self, v, hash_):
        """Each (appearance, width): yields (js, name, width) with the page up on `hash_` and the fixed view `v`."""
        for name, mode, _computer in APPEARANCES[:2]:
            for width in WIDTHS:
                with self.subTest(appearance=name, width=width), chrome() as cdp:
                    s = self.server(v)
                    sid = navigate(cdp, s.port, "")
                    self.appearance(cdp, sid, mode)
                    cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{s.port}/{hash_}"}, sid)
                    cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, sid)
                    js = lambda e: cdp.js(e, sid)      # noqa: E731
                    self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ask-tab=all]')"), 60))
                    js("document.querySelector('[data-ask-tab=all]').click()")
                    self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ready-card], [data-ready-note]')"), 30), "the banner is up")
                    yield js, name, width

    # ----- AP1 -----
    def test_failure_is_a_full_width_banner_with_a_primary_check_again(self):
        for js, name, width in self.banners(view(failure("shortcut_broken", BROKEN)), "#settings&p=ABC&s=claude"):
            r = js("""(() => { const e = document.querySelector('[data-ready-card]'), b = e.getBoundingClientRect(), st = getComputedStyle(e), top = document.querySelector('header.top').getBoundingClientRect();
              const probe = document.createElement('i'); probe.style.background = 'var(--tone-red-tint)'; document.body.appendChild(probe); const tint = getComputedStyle(probe).backgroundColor; probe.remove();
              const again = e.querySelector('[data-ready-again]'), hollow = document.createElement('button'); hollow.className = 'btn sm'; e.appendChild(hollow);
              const out = { w: b.width, page: document.documentElement.clientWidth, left: b.left, under: Math.abs(b.top - top.bottom), where: e.dataset.where, inMain: !!e.closest('main'), bg: st.backgroundColor, tint: tint,
                           againBg: getComputedStyle(again).backgroundColor, plainBg: getComputedStyle(hollow).backgroundColor, again: again.className }; hollow.remove(); return out; })()""")
            self.assertEqual(r["bg"], r["tint"], "the red tint of the mock-up")
            self.assertEqual((r["w"], r["left"]), (r["page"], 0), f"the banner is as wide as the page: {r}")
            self.assertLessEqual(r["under"], 1, f"directly under the top bar: {r}")
            self.assertEqual((r["where"], r["inMain"]), ("page", False), "mounted beside the top bar, not inside a view")
            self.assertIn("pri", r["again"].split(), "Check again is the primary button")
            self.assertNotEqual(r["againBg"], r["plainBg"], "the primary button is filled, the plain one is not")

    # ----- AP2 -----
    def test_failure_banner_has_copy_the_report(self):
        for js, name, width in self.banners(view(failure("shortcut_broken", BROKEN)), "#settings&p=ABC&s=claude"):
            labels = js("[...document.querySelectorAll('[data-ready-card] button')].map(b => b.textContent)")
            self.assertEqual(labels, ["Copy the link", "Check again", "Copy the report"], labels)
            self.assertEqual(js("document.querySelectorAll('[data-ready-report]').length"), 1)
        card = (EDIT / "ReadyCard.jsx").read_text(encoding="utf-8")
        tile = (EDIT / "AiSettings.jsx").read_text(encoding="utf-8")
        self.assertEqual("Copy the report", __import__("re").search(r'COPY_REPORT_LABEL = "([^"]+)"', tile).group(1))
        self.assertEqual("Copy the report", __import__("re").search(r'COPY_REPORT_LABEL = "([^"]+)"', card).group(1), "the same words as the Claude tile: no second label")
        self.assertIn("copy(card.report)", card, "the report of the failed check, the one the tile copies")

    # ----- AP3 -----
    def test_view_4_says_no_action_needed(self):
        for js, name, width in self.banners(view(note=NOTE), "#settings&p=ABC&s=claude"):
            text = js("document.querySelector('[data-ready-note]').innerText")
            self.assertIn("is using it. No action needed.", text, text)
            self.assertEqual(js("document.querySelector('[data-ready-note] h3').innerText"), "Claude is working, one thing to know")
            self.assertEqual(js("document.querySelector('[data-ready-note] [data-ready-remove]').innerText"), fix_offered.REMOVE_LABEL)

    # ----- AP4 -----
    def test_thirty_second_failure_draws_the_mock_up_words(self):
        for js, name, width in self.banners(view(failure("request_failed", SLOW)), "#settings&p=ABC&s=claude"):
            self.assertEqual(js("document.querySelector('[data-ready-card] h3').innerText"), "Claude did not answer in 30 seconds")
            self.assertEqual(js("document.querySelector('[data-ready-card] p').innerText"), "Everything carried on without it. Your report and work items are not affected.")
            self.assertEqual(js("document.querySelectorAll('[data-ready-card]').length"), 1)
        other = dict(SLOW, class_="x")
        other["class"] = "offline"
        other["reason"] = fix_offered.REQUEST_FAILED.format(label="Claude", klass="offline", next=fix_offered.NEXT["offline"])
        done = []
        for js, name, width in self.banners(view(failure("request_failed", other)), "#settings&p=ABC&s=claude"):
            if not done:
                self.assertEqual(js("document.querySelector('[data-ready-card] h3').innerText"), "ask clark cannot use Claude yet", "only the 30 second failure takes the mock-up title")
            done.append(1)

    # ----- AP5 -----
    def test_done_step_is_a_solid_green_circle_with_a_white_tick(self):
        for js, cdp, sid, s, hold, name, width in self.screens(False):
            self.assertTrue(wait(lambda: js("document.querySelectorAll('[data-ready-splash] li[data-state=done]').length >= 1"), 60), "a step is done")
            r = js("""(() => { const m = document.querySelector('[data-ready-splash] li[data-state=done] .ready-mark'), st = getComputedStyle(m), b = m.getBoundingClientRect();
              const probe = document.createElement('i'); probe.style.background = 'var(--status-green-text)'; document.body.appendChild(probe); const green = getComputedStyle(probe).backgroundColor; probe.remove();
              return { bg: st.backgroundColor, fg: st.color, green: green, size: [b.width, b.height], tick: m.textContent, radius: st.borderTopLeftRadius }; })()""")
            self.assertEqual(r["bg"], r["green"], f"filled with the green: {r}")
            self.assertEqual(r["fg"], "rgb(255, 255, 255)", "a white tick")
            self.assertEqual((r["size"], r["tick"]), ([22, 22], "✓"))

    # ----- AP6 -----
    def test_strip_bar_follows_the_step_text(self):
        for js, cdp, sid, s, hold, name, width in self.screens(True):
            self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ready-strip]')"), 60), "the strip is up")
            r = js("""(() => { const e = document.querySelector('[data-ready-strip]'), step = e.querySelector('.ready-strip-step').getBoundingClientRect(), bar = e.querySelector('.ready-strip-bar').getBoundingClientRect(),
              skip = e.querySelector('[data-ready-skip]').getBoundingClientRect(), range = document.createRange(); range.selectNodeContents(e.querySelector('.ready-strip-step')); const text = range.getBoundingClientRect();
              return { gap: bar.left - step.right, textGap: bar.left - text.right, skipGap: skip.left - bar.right }; })()""")
            self.assertLessEqual(abs(r["gap"] - 14), 1.5, f"the bar starts 14px after the step text box: {r}")
            self.assertLessEqual(abs(r["textGap"] - 14), 1.5, f"and right after the words themselves: {r}")
            self.assertGreater(r["skipGap"], 20, "Skip is at the right edge, not next to the bar")


if __name__ == "__main__":
    unittest.main()
