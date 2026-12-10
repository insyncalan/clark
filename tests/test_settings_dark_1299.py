"""Row 1736 AP3: the dark tokens for the Settings window ring, ground, tabs and amber tags, Classic dark, at 1400 and 900 px.
Run: python3 dev/run_tests.py test_settings_dark_1299
Source part: the three tokens are in both dark copies of tokens.css (the dark block and the auto block), equal. Browser part: the window's ring and ground, the tab strip's line
and an amber tag's ground are what those tokens give (43,56,80 / 21,31,44 / 53,42,16) in dark, read from the page's own rules, with no second hex in the rules that draw them.
Chrome is required: this test fails, never skips, without it."""
import re
import unittest

from clark import page, theme
import _testpage as testpage
from test_projects_overview_ui_1299 import Base, Rig, calm, address, TWO, ROWS, Service
from test_server import chrome

WIDTHS = (1400, 900)
TOKENS = {"--set-ring": "#2B3850", "--set-win": "#151F2C", "--tone-amber-tint": "#352A10"}
RGB = {"--set-ring": "rgb(43, 56, 80)", "--set-win": "rgb(21, 31, 44)", "--tone-amber-tint": "rgb(53, 42, 16)"}


class Dark(Base):
    def setUp(self):
        css = theme.css("prototype-2.0")
        self.css = css
        self.rig = Rig(self, saved=True, page_html=lambda: page.layer_theme(testpage.html(), css))
        self.rig.httpd.projects = lambda archived=False: TWO
        self.rig.httpd.projects_overview = Service(ROWS)

    def test_dark_tokens_on_ring_ground_tabs_and_amber(self):
        """AP3: three tokens, both dark copies equal and exact; at both widths the window, the tab strip and an amber tag take them in Classic dark."""
        tokens = theme.css("prototype-2.0")
        blocks = [b for b in re.findall(r":root\[data-theme=(?:dark|auto)\]\s*\{([^}]*)\}", tokens) if "--set-ring" in b]
        self.assertEqual(len(blocks), 2, "the dark block and the auto copy")
        for name, hexv in TOKENS.items():
            for block in blocks:
                self.assertEqual(re.findall(re.escape(name) + r":\s*(#[0-9A-Fa-f]{6})", block), [hexv], f"{name} is {hexv} in each dark copy")
        for w in WIDTHS:
            with self.subTest(width=w), chrome() as cdp:
                p = self.page(cdp)
                p.width(w)
                calm(p, "dark")
                p.js("document.documentElement.setAttribute('data-theme', 'dark')")
                p.js(f"location.hash = '{address('projects')}'")
                p.until("!!document.querySelector('.set-win') && !!document.querySelector('.set-cards').children.length && !!document.querySelector('#projects-overview .ov-table')", "Settings drew")
                p.js("document.querySelector('tr[data-ov-project=ABC] [data-ov=review]').click()")      # a value opens its setting, and the project tabs draw
                p.until("!!document.querySelector('.set-tabs')", "the tab strip drew")
                got = p.js("""(() => { const win = getComputedStyle(document.querySelector('.set-win')), tabs = getComputedStyle(document.querySelector('.set-tabs'));
                    const host = document.createElement('div'); host.id = 'add-pages'; const tag = document.createElement('span'); tag.className = 'ap-limit'; host.appendChild(tag); document.body.appendChild(host); const t = getComputedStyle(tag);
                    const out = { winBg: win.backgroundColor, winShadow: win.boxShadow, tabs: tabs.boxShadow, tag: t.backgroundColor }; host.remove(); return out; })()""")
                self.assertEqual(got["winBg"], RGB["--set-win"])
                self.assertIn(RGB["--set-ring"], got["winShadow"], "the window's 1px ring")
                self.assertIn(RGB["--set-ring"], got["tabs"], "the tab strip's line")
                self.assertEqual(got["tag"], RGB["--tone-amber-tint"], "the amber tag's ground")
        for sel in (r"\.set-win\s*\{", r"\.set-tabs\s*\{", r"\.ap-limit\s*\{"):
            rule = re.search(sel + r"[^}]*\}", tokens + "\n" + "")
            self.assertTrue(rule, sel)
            self.assertNotRegex(rule.group(0), r"#[0-9A-Fa-f]{3,8}\b", f"{sel}: the rule reads a token, no second hex")


if __name__ == "__main__":
    unittest.main()
