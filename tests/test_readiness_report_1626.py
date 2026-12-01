"""Row 1626, piece 2 (the report only; the button, the splash, the strip and the card are not built here): the readiness report has 5 lines in order, the same for
Claude and for ChatGPT (Codex), each OK or what is wrong and what to do; the copy of it holds no email, key, token or path with a user name.
Class ReportButton: the Copy the report button, in a real browser against the real server with fake providers (1400 and 900 px, light and dark). Chrome is required."""
import re
import unittest

from _paths import SRC  # noqa: F401
from test_ai_connect_page_1492 import Tile, WIDTHS
from test_server import chrome, wait

from clark import ask, readiness

PRIVATE = ("/Users/someone/.local/bin/claude", "someone@example.com", "sk-ant-" + "api03-AbCdEf0123456789", "gh" + "p_0123456789abcdefghijABCDEFGHIJ012345", "/home/someone/.vscode")


class Report(unittest.TestCase):
    def test_five_lines_in_order_and_the_copy_holds_no_private_data(self):
        for label in ("Claude", "ChatGPT"):
            ok = readiness.build(label, "/Applications/x/claude", [], (True, ""), (True, "answered in 2.4 seconds"))
            self.assertEqual([line.title for line in ok], list(readiness.TITLES))
            self.assertEqual(len(ok), 5)
            self.assertTrue(all(line.ok for line in ok), label)
            self.assertIn("2.4", ok[3].text)
            bad = readiness.build(label, None, [("/Users/someone/.local/bin/claude", "dangling_link"), ("/opt/x/claude", "not_native")], (False, "Sign in: someone@example.com " + PRIVATE[2]), None)
            self.assertEqual([line.ok for line in bad], [False, False, False, False, True], "nothing after a failed step is claimed OK")
            self.assertIn("dangling_link", bad[0].text)
            self.assertIn("not_native", bad[0].text)
            self.assertTrue(all(line.text for line in bad), "every line says something")
            copy = readiness.copy_text(bad)
            self.assertEqual(len(re.findall(r"^\S.*$", copy, re.M)), 5, "one line per step")
            for private in PRIVATE:
                self.assertNotIn(private, copy)
            self.assertNotIn("@", copy)
            self.assertNotIn("/Users/someone", copy)
            self.assertNotRegex(copy, r"sk-[A-Za-z0-9_-]{8,}|gh[ps]_[A-Za-z0-9]{20,}")
            self.assertEqual(copy.count("\n"), 4)
            self.assertIn("/opt/x/claude", copy, "a path without a user name stays")


LABEL = "Copy the report"
KEEP = "(function(){window.__copied=null;Object.defineProperty(navigator,'clipboard',{value:{writeText:(t)=>{window.__copied=t;return Promise.resolve();}},configurable:true});})()"


class ReportButton(Tile):
    def copied(self, js, who="claude"):
        js(KEEP)
        js(f"document.querySelector('[data-ai-copy={who}]').click()")
        self.assertTrue(wait(lambda: js("window.__copied !== null"), 5), "the button copies")
        return js("window.__copied")

    def test_no_button_before_a_check_and_one_after_a_pass_or_a_failure(self):
        self.claude.signed_in, self.claude.failed, self.claude.why = False, "no_login", "x"
        for theme_name in ("light", "dark"):
            for width in WIDTHS:
                with self.subTest(theme=theme_name, width=width), chrome() as cdp:
                    self.claude.reply = ask.Failure("x")
                    self.s.httpd.ai_connect.reports.clear()      # a fresh start of clark: no check has run
                    js = self.show(cdp, width)
                    js(f"document.documentElement.dataset.theme = '{theme_name}'")
                    self.assertEqual(js("document.querySelectorAll('[data-ai-copy]').length"), 0, "no check yet, no report")
                    js("document.querySelector('[data-ai-check=claude]').click()")
                    self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ai-copy=claude]')"), 10), "a failed check leaves its report")
                    self.assertEqual(js("document.querySelectorAll('[data-ai-copy]').length"), 1)
                    self.assertEqual(js("document.querySelector('[data-ai-copy=claude]').innerText"), LABEL)
                    self.assertEqual(js("document.querySelector('[data-ai-copy=claude]').className"), "btn sm")
                    text = self.copied(js)
                    lines = text.split("\n")
                    self.assertEqual([l.split(":")[0] for l in lines], list(readiness.TITLES))
                    self.assertNotRegex(text, r"@|/Users/[^~]|sk-[A-Za-z0-9_-]{8,}")
                    self.assertEqual(js("document.documentElement.scrollWidth <= window.innerWidth"), True)
                    # signed in and answered: a pass leaves its report too
                    self.claude.signed_in, self.claude.failed, self.claude.reply = True, None, None
                    js("document.querySelector('[data-ai-check=claude]').click()")
                    self.assertTrue(wait(lambda: self.tag(js) == "Connected", 10))
                    self.assertTrue(wait(lambda: js("!!document.querySelector('[data-ai-copy=claude]')"), 5))
                    self.assertTrue(all(": OK." in l for l in self.copied(js).split("\n")), "every line OK after a pass")
                    self.claude.signed_in, self.claude.failed, self.claude.why = False, "no_login", "x"


if __name__ == "__main__":
    unittest.main()
