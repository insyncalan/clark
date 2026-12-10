"""Row 1786: the ask panel refuses a picture while the Pictures switch is off, in the ruled words (WO-M36413).

Run: python3 dev/run_tests.py test_ask_pictures_panel_1786
The panel reads GET /api/ask-files when it opens; an answer that says pictures_allowed false (the computer's switch or the project's own turn-off) makes a chosen,
dropped or pasted picture a refusal: no chip, and the note says exactly "Pictures are off for this project, so none were sent." A text file still becomes a chip, and
with the switch on a picture becomes a chip. The page's fetch of /api/ask-files is replaced. Widths 1400 and 900. Chrome is required: fails, never skips.
"""
import unittest

from test_ask_files_panel import DROP, PASTE, PICK, SETTLE
from test_ask_panel import Stub
from test_report_editor import Base
from test_server import chrome

WORDS = "Pictures are off for this project, so none were sent."
FAKE = """
window.__g = {pictures: %s};
const real = window.fetch;
window.fetch = function (url, opts) {
  if (String(url).indexOf('/api/ask-files') < 0) return real.apply(this, arguments);
  return Promise.resolve(new Response(JSON.stringify({ok: true, on: true, off_here: false, allowed: true, pictures_on: window.__g.pictures,
    pictures_off_here: false, pictures_allowed: window.__g.pictures}), {status: 200, headers: {'Content-Type': 'application/json'}}));
};
"""
CHIPS_N = "document.querySelectorAll('#ask-files li[data-file]').length"
NOTE = "document.querySelector('#ask-note').innerText"


class PicturePanel(Base):
    def setUp(self):
        super().setUp()
        self.s.httpd.ask = Stub()

    def open_panel(self, cdp, pictures, width):
        p = self.visit(cdp)
        cdp.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]}, p.sid)
        cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, p.sid)
        src = FAKE % ("true" if pictures else "false")
        cdp.call("Page.addScriptToEvaluateOnNewDocument", {"source": src}, p.sid)
        p.js(src)
        p.key("/", code="Slash", vk=191)
        p.until("!!document.querySelector('#ask-panel')", "the panel opened on /")
        p.until(SETTLE, "the panel is ready to take a question")
        return p

    def test_a_switch_off_refuses_a_picture_and_the_panel_says_the_ruled_words(self):
        for w in (1400, 900):
            for how, make in (("pick", PICK), ("drop", DROP), ("paste", PASTE)):
                with self.subTest(width=w, how=how), chrome() as cdp:
                    p = self.open_panel(cdp, False, w)
                    p.js(make % "[mk('shot.png',2048,'image/png')]")
                    p.until(NOTE + " === %r" % WORDS, "the panel shows the refusal")
                    self.assertEqual(p.js(CHIPS_N), 0, "a refused picture makes no chip")

    def test_a_text_file_still_goes_while_pictures_are_off(self):
        with chrome() as cdp:
            p = self.open_panel(cdp, False, 1400)
            p.js(PICK % "[mk('a.txt',10), mk('b.jpg',10,'image/jpeg')]")
            p.until(CHIPS_N + " === 1", "the text file is a chip, the picture is not")
            self.assertEqual(p.js(NOTE), WORDS)

    def test_a_switch_on_takes_a_picture(self):
        for w in (1400, 900):
            with self.subTest(width=w), chrome() as cdp:
                p = self.open_panel(cdp, True, w)
                p.js(PICK % "[mk('shot.png',2048,'image/png')]")
                p.until(CHIPS_N + " === 1", "a picture is a chip when the switch is on")


if __name__ == "__main__":
    unittest.main()
