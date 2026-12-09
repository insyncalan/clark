"""Row 1705 (follow-up to row 1266, ruling comment 7140478051): the Today pill on the Dashboard Milestones section keeps the 4.5:1 text floor (rules-2.css of the Classic Theme; rules.css and rules-1b.css sit at the 128 KiB limit; shell.css and Cards stay as main).

Run: python3 dev/run_tests.py test_today_pill_contrast_1705
Measured in headless Chrome over the demo data (fictional), Dashboard, Classic, light and dark, 1400 and 900. The pill's text colour is
composited against the pill's own fill, both read from the computed style. Before the fix the dark pair was 1.17:1.
"""
import json
from pathlib import Path
import unittest
from unittest import mock

from _demo import USER, DemoStore

from clark import page, server as sv
from clark import theme as themes
import test_ms_tracker_1230 as ms_tracker
from test_server import Running, chrome, wait

FLOOR = 4.5
READ = """(() => {
  const b = document.querySelector('.msv[data-place^=sec-] .mv-today b'), cs = getComputedStyle(b);
  const rgb = (s) => s.match(/[\\d.]+/g).map(Number);
  const lin = (v) => { v /= 255; return v <= .03928 ? v / 12.92 : Math.pow((v + .055) / 1.055, 2.4); };
  const lum = (c) => .2126 * lin(c[0]) + .7152 * lin(c[1]) + .0722 * lin(c[2]);
  const fg = rgb(cs.color), bg = rgb(cs.backgroundColor), a = lum(fg), z = lum(bg);
  return JSON.stringify({fg: cs.color, bg: cs.backgroundColor, bgAlpha: bg.length > 3 ? bg[3] : 1, ratio: (Math.max(a, z) + .05) / (Math.min(a, z) + .05)});
})()"""


class TodayPill(unittest.TestCase):
    def setUp(self):
        self.demo = DemoStore()
        self.addCleanup(self.demo.close)
        self.store = self.demo.store
        with self.store.step("dashboard", USER) as st:
            st.create("milestones", {"project": "ABC", "name": "Training done", "baseline_date": "2030-04-01", "source": "demo"})
            st.create("milestones", {"project": "ABC", "name": "Handover", "baseline_date": "2020-05-01", "source": "demo"})
        self.s = Running(data_for=self.store.data_for, page_html=lambda: page.page_html(ms_tracker.EMPTY_BRANDING, theme=themes.CLASSIC))
        self.addCleanup(self.s.close)
        quiet = mock.patch.object(sv.LOG, "disabled", True)
        quiet.start()
        self.addCleanup(quiet.stop)

    visit = ms_tracker.Tracker.visit

    def test_the_today_pill_text_is_4_5_to_1_or_more_in_light_and_dark_at_1400_and_900(self):
        for width in (1400, 900):
            for mode in ("light", "dark"):
                with self.subTest(width=width, mode=mode), chrome() as cdp:
                    sid = self.visit(cdp, "#dashboard&p=ABC", width, False, ".msv .mv-today b")
                    cdp.js(f"document.documentElement.dataset.theme = '{mode}'", sid)
                    self.assertTrue(wait(lambda: json.loads(cdp.js(READ, sid))["bgAlpha"] == 1, 5), "the pill has its fill")
                    got = json.loads(cdp.js(READ, sid))
                    print(f"1705 Today pill {mode} {width}: {got['fg']} on {got['bg']} = {got['ratio']:.2f}:1")
                    self.assertGreaterEqual(got["ratio"], FLOOR)

    def test_the_rule_colours_the_pill_text_with_white_and_white_is_a_token_in_both_themes(self):
        root = Path(__file__).resolve().parent.parent / "src" / "clark"
        rule = [ln for ln in (root / "themes" / "prototype-2.0" / "rules-2.css").read_text(encoding="utf-8").splitlines() if ".mv-today b {" in ln and 'data-place^="sec-"' in ln]
        self.assertEqual(len(rule), 1)
        self.assertIn("color: var(--white)", rule[0])
        self.assertNotIn("color: var(--white)", [ln for ln in (root / "page" / "shell.css").read_text(encoding="utf-8").splitlines() if ".mv-today b {" in ln and 'data-place^="sec-"' in ln][0], "Cards (shell.css) is frozen")
        tokens = (root / "brand" / "tokens.css").read_text(encoding="utf-8")
        self.assertGreaterEqual(tokens.count("--white: #fff"), 3, "light :root and both dark blocks define --white")


if __name__ == "__main__":
    unittest.main()
