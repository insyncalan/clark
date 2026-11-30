"""Row 1705: the Milestones 'Today' pill on the Dashboard reaches 4.5:1 (its text against its own fill), light and dark, 1400 and 900.

Run: python3 dev/run_tests.py test_milestones_today_pill_contrast_1705
Real Chrome on the demo data (fixed CLARK_NOW). Colours go through a canvas so any syntax reads as sRGB; the fill is composited over the ancestor chain.
"""
import json
import shutil
import tempfile
import unittest

from _demo import USER  # noqa: F401  (same setup as test_milestones_dashboard)

from clark import page
from test_server import Running, chrome, wait
from test_work_items import FIXED_DATE, load_demo, page_target

JS = """(() => {
  const px = (c) => { const k = document.createElement('canvas').getContext('2d', {willReadFrequently: true}); k.clearRect(0, 0, 1, 1); k.fillStyle = c; k.fillRect(0, 0, 1, 1); const d = k.getImageData(0, 0, 1, 1).data; return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (f, b) => [0, 1, 2].map((i) => f[i] * f[3] + b[i] * (1 - f[3]));
  const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const b = document.querySelector('.msv[data-place^="sec-"] .mv-today b');
  if (!b) return null;
  const chain = []; for (let e = b; e; e = e.parentElement) chain.push(px(getComputedStyle(e).backgroundColor));
  let bg = [255, 255, 255]; for (let i = chain.length - 1; i >= 0; i--) bg = over(chain[i], bg);
  const fg = px(getComputedStyle(b).color), text = over(fg, bg);
  const x = lum(text), y = lum(bg);
  return {text: b.textContent.trim(), color: getComputedStyle(b).color, ratio: (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05)};
})()"""


class TodayPill(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store, cls.folder, _ = load_demo()
        cls.projects = cls.store.read("projects")

    @classmethod
    def tearDownClass(cls):
        cls.store.close()
        shutil.rmtree(str(cls.folder), ignore_errors=True)

    def serve(self):
        s = Running(data_for=self.store.data_for, projects=lambda archived=False: self.projects, page_html=lambda: page.page_html(tempfile.mkdtemp()))
        self.addCleanup(s.close)
        return s.port

    def test_the_today_pill_reads_at_4_5_to_1_light_and_dark_1400_900(self):
        for width in (1400, 900):
            for theme in ("light", "dark"):
                with self.subTest(width=width, theme=theme), chrome() as cdp:
                    sid = page_target(cdp)
                    cdp.call("Page.enable", {}, sid)
                    cdp.call("Page.addScriptToEvaluateOnNewDocument", {"source": FIXED_DATE}, sid)
                    cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, sid)
                    cdp.call("Page.navigate", {"url": "about:blank"}, sid)
                    cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{self.serve()}/#dashboard&p=TUL"}, sid)
                    self.assertTrue(wait(lambda: cdp.js("!!document.querySelector('.msv[data-place^=sec-] .mv-today b')", sid)), "the Today pill drew")
                    cdp.js(f"document.documentElement.dataset.theme = {json.dumps(theme)}", sid)
                    got = cdp.js(JS, sid)
                    self.assertIsNotNone(got)
                    self.assertGreaterEqual(got["ratio"], 4.5, "%d %s %s %.2f:1" % (width, theme, got["color"], got["ratio"]))


if __name__ == "__main__":
    unittest.main()
