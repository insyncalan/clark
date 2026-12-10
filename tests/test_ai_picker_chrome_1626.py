"""Row 1626 part A: the Claude picker in Settings (AiSettings.jsx, `data-ready-picker`), seen in Chrome. Shown when the page is Classic and the search found more than
one Claude; choosing one posts to /api/providers/place and the choice is kept. Checked at 1400 and 900 in Light, Dark and System on a dark computer: visible, inside the
window (no sideways scroll), the options, the shipped label words, the post, and the colours Chrome computed (text 4.5, the choice's edge 3).

Run: python3 dev/run_tests.py test_ai_picker_chrome_1626
"""
import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from _paths import SRC  # noqa: F401
from test_ai_connect_verify_1492 import Probe
from test_page import DATA, navigate
from test_server import Running, chrome, wait

from unittest import mock

from clark import ai_connect, ask_claude as ac, page, platform, settings, theme

WIDTHS = (1400, 900)
TEXT_FLOOR = 4.5        # WCAG 1.4.3
EDGE_FLOOR = 3.0        # WCAG 1.4.11
PAGE_UP = 90
LABEL = "Claude used by ask clark"
APPEARANCES = (("light", "light", None), ("dark", "dark", None), ("system, computer dark", "system", "dark"))


def luminance(rgb):
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in (v / 255 for v in rgb)]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def ratio(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# What Chrome computed: the colour of a node, the first opaque background up its chain (and above it), and its border colour.
READ = """((sel) => {
  const e = document.querySelector(sel);
  if (!e) return null;
  const rgb = (c) => { const m = c.match(/[\\d.]+/g).map(Number); return { rgb: m.slice(0, 3), a: m.length > 3 ? m[3] : 1 }; };
  const up = (n) => { while (n) { const c = rgb(getComputedStyle(n).backgroundColor); if (c.a === 1) return c.rgb; n = n.parentElement; } return null; };
  const st = getComputedStyle(e), bc = rgb(st.borderTopColor);
  return { color: rgb(st.color).rgb, bg: up(e), parentBg: up(e.parentElement), border: bc.rgb, borderW: parseFloat(st.borderTopWidth) };
})"""


class Picker(unittest.TestCase):
    def setUp(self):
        for patch in (mock.patch.object(platform, "system", return_value=platform.MAC), mock.patch.object(platform, "container_mode", return_value=False)):
            patch.start()          # the places search only runs on a Mac outside a container (ask_claude.py:604), so the test pins both
            self.addCleanup(patch.stop)
        old = os.umask(0o022)
        self.addCleanup(os.umask, old)
        self.d = Path(os.path.realpath(tempfile.mkdtemp(prefix="clark-test-")))
        self.addCleanup(shutil.rmtree, self.d, True)
        for name in ("brew-a", "brew-b"):       # two native programs: the search finds two Claudes
            folder = self.d / name
            folder.mkdir()
            (folder / "claude").write_bytes(b"\xcf\xfa\xed\xfe" + b"\x00" * 64)
            (folder / "claude").chmod(0o755)
        self.places = (str(self.d / "brew-a" / "claude"), str(self.d / "brew-b" / "claude"))
        html = lambda: page.layer_theme(page.page_html(tempfile.mkdtemp()), theme.css("prototype-2.0"))      # noqa: E731
        self.s = Running(data_for=lambda code, archived=None: DATA.get(code), page_html=html)
        self.addCleanup(self.s.close)
        self.data = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.data, True)

    def connect(self):
        claude = Probe("claude")
        claude.command = ac.ClaudeCommand(places=self.places, roots=(str(self.d),))
        self.s.httpd.ai_connect = ai_connect.AiConnect(self.data, claude, Probe("chatgpt"))
        return self.s.httpd.ai_connect

    def look(self, js, sel):
        got = js(f"({READ})({sel!r})")
        for _ in range(10):      # a shared fade can move a colour for a moment after it first paints: read it once it holds still
            time.sleep(0.3)
            again = js(f"({READ})({sel!r})")
            if again == got:
                break
            got = again
        self.assertIsNotNone(got, f"{sel} is on the page")
        return got

    def open_settings(self, cdp, mode, computer, width):
        sid = navigate(cdp, self.s.port, "")
        cdp.call("Page.enable", {}, sid)
        cdp.call("Page.addScriptToEvaluateOnNewDocument", {"source": "try { localStorage.setItem('clark.appearance', %r); } catch (e) {}" % mode}, sid)
        cdp.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": computer or "light"}]}, sid)
        cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{self.s.port}/#settings&p=ABC&s=claude"}, sid)
        cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, sid)
        js = lambda e: cdp.js(e, sid)      # noqa: E731
        self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ask-tab=all]')"), PAGE_UP))
        js("document.querySelector('[data-ask-tab=all]').click()")
        self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ready-picker]')"), PAGE_UP), "the picker is in Settings")
        return js

    def test_in_chrome_the_picker_shows_lists_both_and_posts_the_choice_light_dark_and_system(self):
        seen = {}
        for name, mode, computer in APPEARANCES:
            for width in WIDTHS:
                with self.subTest(appearance=name, width=width), chrome() as cdp:
                    connect = self.connect()
                    listed = connect._found_places()
                    self.assertEqual(len(listed), 2, "the search found two Claudes")
                    settings.ai_write(self.data, {"claude_place": ""})
                    js = self.open_settings(cdp, mode, computer, width)
                    self.assertEqual(js("document.querySelectorAll('[data-ready-picker]').length"), 1)
                    box = js("(() => { const r = document.querySelector('[data-ready-picker]').getBoundingClientRect(); return [r.left, r.right, r.width, r.height]; })()")
                    self.assertGreater(box[2] * box[3], 0, "the picker is visible")
                    self.assertGreaterEqual(box[0], 0)
                    self.assertLessEqual(box[1], width, f"the picker ends inside the window: {box}")
                    self.assertTrue(js("document.documentElement.scrollWidth <= window.innerWidth"), "no sideways scroll")
                    self.assertEqual(js("getComputedStyle(document.querySelector('[data-ready-picker]')).visibility"), "visible")
                    self.assertEqual(js("document.querySelector('[data-ready-picker] .ready-picker-label').textContent.trim()"), LABEL)
                    self.assertEqual(js("document.querySelector('[data-ready-picker]').getAttribute('role')"), "radiogroup")
                    self.assertEqual(js("[...document.querySelectorAll('[data-ready-picker] [role=radio]')].map(o => o.dataset.pattern)"), [e["pattern"] for e in listed])
                    self.assertEqual(js("[...document.querySelectorAll('[data-ready-picker] [role=radio]')].map(o => o.textContent)"), [e["label"] for e in listed])
                    self.assertEqual(js("[...document.querySelectorAll('[data-ready-picker] [role=radio]')].filter(o => o.getAttribute('aria-checked') === 'true').map(o => o.dataset.pattern)"), [listed[0]["pattern"]], "none chosen yet: the first is shown")
                    # colours as Chrome computed them
                    dark = name != "light"
                    label = self.look(js, ".ready-picker .ready-picker-label")
                    self.assertEqual(luminance(label["bg"]) < 0.1, dark, f"the page is {'dark' if dark else 'light'}: {label['bg']}")
                    text = ratio(label["color"], label["bg"])
                    self.assertGreater(text, TEXT_FLOOR, f"label text {label['color']} on {label['bg']} is {text:.2f}")
                    sel = self.look(js, "[data-ready-picker] [role=radio]:not([aria-checked=true])")
                    self.assertGreater(sel["borderW"], 0, "the choice has an edge")
                    edge = ratio(sel["border"], sel["parentBg"])
                    self.assertGreater(edge, EDGE_FLOOR, f"choice edge {sel['border']} on {sel['parentBg']} is {edge:.2f}")
                    seltext = ratio(sel["color"], sel["bg"])
                    self.assertGreater(seltext, TEXT_FLOOR, f"choice text {sel['color']} on {sel['bg']} is {seltext:.2f}")
                    on = self.look(js, "[data-ready-picker] [role=radio][aria-checked=true]")
                    ontext = ratio(on["color"], on["bg"])
                    self.assertGreater(ontext, TEXT_FLOOR, f"chosen text {on['color']} on {on['bg']} is {ontext:.2f}")
                    # choosing the second posts to /api/providers/place and is kept
                    js("window.__posts = []; const f = window.fetch; window.fetch = (u, o) => { if (String(u).includes('/api/providers/place')) window.__posts.push([String(u), o && o.body]); return f(u, o); }; 0")
                    js("document.querySelector('[data-ready-picker] [role=radio][data-pattern=%s]').click()" % json.dumps(listed[1]["pattern"]))
                    self.assertTrue(wait(lambda: js("window.__posts.length") == 1, 15), "one post to /api/providers/place")
                    url, body = js("window.__posts[0]")
                    self.assertTrue(url.endswith("/api/providers/place"), url)
                    self.assertEqual(json.loads(body), {"provider": "claude", "action": "choose", "pattern": listed[1]["pattern"]})
                    self.assertTrue(wait(lambda: settings.ai_read(self.data)["claude_place"] == listed[1]["pattern"], 15), "the store keeps the choice")
                    self.assertTrue(wait(lambda: js("[...document.querySelectorAll('[data-ready-picker] [role=radio]')].filter(o => o.getAttribute('aria-checked') === 'true').map(o => o.dataset.pattern)") == [listed[1]["pattern"]], 15), "the picker shows the chosen one after the page reads it again")
                    seen[(name, width)] = {"label text": round(text, 2), "choice edge": round(edge, 2), "choice text": round(seltext, 2), "chosen text": round(ontext, 2)}
        print("\npicker contrast", seen)
