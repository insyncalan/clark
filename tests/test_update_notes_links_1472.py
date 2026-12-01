"""Row 1472: a markdown link [words](url) in the update notes (Classic only) is a real anchor. Allowed schemes: https and mailto; every other scheme
(http, javascript, ...) stays the text as written. https opens in a new tab with rel noopener noreferrer; mailto has no target (as Documents.jsx:17).
The anchor is built from text nodes and attributes only. Ask clark answers keep links as text; Cards keeps its raw pre. Copy keeps the markdown.

Run: python3 dev/run_tests.py test_update_notes_links_1472
Browser at 1400 and 900, light and dark. Fictional text only.
"""
import contextlib
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from _paths import SRC
from clark import theme
from test_server import Running, chrome
from test_update_page import REVIEW, STATUS, InBrowser, OK, CONTRAST, lit, test_page_html
import esbuild  # noqa: E402  (dev/tools)

EDIT = SRC / "clark" / "page" / "src" / "edit"
RULES2 = SRC / "clark" / "themes" / "prototype-2.0" / "rules-2.css"
GOOD = "https://example.test/guide"
LONG = "https://example.test/" + "a" * 100
LONG_WORDS = "averyveryverylongwordwithoutanybreaksatallinit" * 3


def notes(text):
    return "Intro line.\n\n" + text + "\n"


class Notes(InBrowser):
    @classmethod
    def setUpClass(cls):      # the page with the Classic theme layer (style#theme, as the served page has it) added at serve time (an injected style tag is refused by the page's policy)
        cls.stack = contextlib.ExitStack()
        cls.server = Running(page_html=lambda: test_page_html().replace("</head>", '<style id="theme">\n' + theme.css("prototype-2.0") + "\n</style></head>", 1))
        cls.stack.callback(cls.server.close)
        cls.cdp = cls.stack.enter_context(chrome())
        tid = next(t["targetId"] for t in cls.cdp.call("Target.getTargets")["targetInfos"] if t["type"] == "page")
        cls.sid = cls.cdp.call("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
        cls.cdp.call("Emulation.setFocusEmulationEnabled", {"enabled": True}, cls.sid)

    def prep(self, text, width=1400, theme="light", classic=True):
        self.load(width=width, theme=theme)
        if not classic:
            self.js("document.getElementById('theme').remove()")      # no Classic layer: classicTheme() is false
        body = notes(text)
        self.replies(review=OK({"ok": True, "review_id": "r1", "review": {**REVIEW, "notes": body, "notes_text": body}}), status=OK(STATUS))
        self.mount()
        self.click("[data-review]")
        return body

    def anchors(self):
        return self.val("[...document.querySelectorAll('#update-notes a')].map(a => ({ t: a.textContent, href: a.getAttribute('href'), target: a.getAttribute('target'), rel: a.getAttribute('rel') }))")

    def test_a_markdown_link_in_update_notes_is_an_anchor_with_its_words(self):
        for width in (1400, 900):
            for theme in ("light", "dark"):
                with self.subTest(width=width, theme=theme):
                    self.prep(f"See the [release guide]({GOOD}) now.", width, theme)
                    self.assertEqual([(a["t"], a["href"]) for a in self.anchors()], [("release guide", GOOD)])
                    shown = self.text("#update-notes")
                    self.assertIn("See the release guide now.", shown)
                    self.assertNotIn("[", shown)
                    self.assertNotIn("](", shown)

    def test_the_anchor_opens_in_a_new_tab_with_noopener_noreferrer(self):
        for width in (1400, 900):
            with self.subTest(width=width):
                self.prep(f"[release guide]({GOOD}) and [mail us](mailto:team@example.test)", width)
                a = self.anchors()
                self.assertEqual((a[0]["target"], a[0]["rel"]), ("_blank", "noopener noreferrer"))
                self.assertEqual(a[1]["rel"], "noopener noreferrer")
                self.assertIsNone(a[1]["target"], "a mailto anchor has no target, as Documents.jsx:17")

    def test_javascript_and_unlisted_schemes_stay_text(self):
        # javascript: and the other schemes are text on old code too: this test is a guard for them, the https case is in the test below.
        lines = ["[words](javascript:alert(1))", "[words](http://example.test/a)", "[words](data:text/html,x)", "[words](ftp://example.test/f)", "[words](//example.test/x)"]
        for width in (1400, 900):
            with self.subTest(width=width):
                self.prep("\n\n".join(lines), width)
                self.assertEqual(self.val("document.querySelectorAll('#update-notes a, #update-notes [href]').length"), 0)
                shown = self.text("#update-notes")
                for ln in lines:
                    self.assertIn(ln, shown)
                self.assertIsNone(self.val("window.hacked || null"))

    def test_https_and_mailto_links_become_anchors(self):
        self.prep(f"[a]({GOOD}) [b](mailto:team@example.test) [c](HTTPS://example.test/up)")
        got = self.anchors()
        self.assertEqual([(a["t"], a["href"]) for a in got], [("a", GOOD), ("b", "mailto:team@example.test"), ("c", "HTTPS://example.test/up")])

    def test_link_words_and_markup_are_escaped_text(self):
        for width in (1400, 900):
            with self.subTest(width=width):
                self.prep(f"[<img src=x onerror=window.hacked=1>]({GOOD})\n\nand <b>x</b> here", width)
                self.assertEqual([a["t"] for a in self.anchors()], ["<img src=x onerror=window.hacked=1>"])
                self.assertEqual(self.val("document.querySelectorAll('#update-notes img, #update-notes b').length"), 0)
                self.assertIn("<b>x</b>", self.text("#update-notes"))
                self.assertIsNone(self.val("window.hacked || null"))

    def test_copy_keeps_the_markdown_link_as_written(self):
        body = self.prep(f"See [release guide]({GOOD}) now.")
        self.click("[data-copy]")
        self.assertEqual(self.val("T.copied"), [body])

    def test_cards_notes_stay_raw_with_no_anchor(self):
        self.prep(f"[release guide]({GOOD})", classic=False)
        self.assertTrue(self.present("pre#update-notes"))
        self.assertEqual(self.val("document.querySelectorAll('#update-notes a').length"), 0)
        self.assertIn(f"[release guide]({GOOD})", self.text("#update-notes"))

    def test_link_contrast_and_focus_ring_at_both_widths_light_and_dark(self):
        for width in (1400, 900):
            for theme in ("light", "dark"):
                with self.subTest(width=width, theme=theme):
                    self.prep(f"[release guide]({GOOD})", width, theme)
                    q = "document.querySelector('#update-notes a')"
                    self.assertGreaterEqual(self.val(f"{CONTRAST}({q})"), 4.5)
                    same = self.val(f"(() => {{ const d = document.createElement('i'); d.style.color = 'var(--link)'; document.body.appendChild(d); return getComputedStyle(d).color === getComputedStyle({q}).color; }})()")
                    self.assertTrue(same, "colour is var(--link)")
                    self.assertIn("underline", self.val(f"getComputedStyle({q}).textDecorationLine"))
                    self.js("document.querySelector('#update-heading').focus()")
                    self.press("Tab", 9)
                    self.assertTrue(self.val(f"document.activeElement === {q}"), "the keyboard reaches the link")
                    self.settle()
                    self.assertEqual(self.val(f"getComputedStyle({q}).outlineWidth"), "2px")
                    self.assertEqual(self.val(f"getComputedStyle({q}).outlineStyle"), "solid")

    def test_a_long_link_wraps_inside_the_notes_at_both_widths(self):
        for width in (1400, 900):
            with self.subTest(width=width):
                self.prep(f"[{LONG_WORDS}]({LONG})", width)
                self.assertEqual([a["href"] for a in self.anchors()], [LONG])
                self.assertEqual(self.val("(b => b.scrollWidth - b.clientWidth)(document.querySelector('#update-notes'))"), 0)
                self.assertTrue(self.val("document.documentElement.scrollWidth <= document.documentElement.clientWidth"))


def parse(text, opts=None):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("no node")
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "af.js"
        done = esbuild.run(["--bundle", "--format=iife", "--global-name=AF", str(EDIT / "askFormat.js"), f"--outfile={out}"], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        script = Path(tmp) / "probe.js"
        script.write_text(out.read_text(encoding="utf-8") + ";\nconsole.log(JSON.stringify(AF.parseAnswer(" + json.dumps(text) + (", " + json.dumps(opts) if opts else "") + ")));", encoding="utf-8")
        got = subprocess.run([node, str(script)], capture_output=True, text=True)
        assert got.returncode == 0, got.stderr
        return json.loads(got.stdout)


class AskAnswers(unittest.TestCase):
    def test_ask_answers_still_show_links_as_text(self):
        # The default parse (no option, as AskPanel calls it) keeps links as text; with the option the same text has a link node.
        text = f"a [link]({GOOD}) here"
        self.assertNotIn('"t":"link"', json.dumps(parse(text), separators=(",", ":")))
        self.assertIn('"t":"link"', json.dumps(parse(text, {"links": True}), separators=(",", ":")))


class Css(unittest.TestCase):
    def test_the_link_rule_sits_before_row_1314_in_rules_2(self):
        t = RULES2.read_text(encoding="utf-8")
        rule = re.search(r"^\.update-notes a\b.*$", t, re.M)
        self.assertIsNotNone(rule)
        self.assertLess(rule.start(), t.index("/* Row 1314"))


if __name__ == "__main__":
    unittest.main()
