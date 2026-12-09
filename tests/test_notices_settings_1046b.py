"""Row 1710 (part B of 1046), PR 1: the Settings card for the notices path and the POST route behind it (src/clark/page/src/edit/NoticesSettings.jsx,
POST /api/notices, notices_file.Notices.change, settings.set_notices_path). The setter itself is tested in test_notices_file.

Run: python3 dev/run_tests.py -j 1 test_notices_settings_1046b
Covers: the card on Settings > Version and updates saves a full path through the setter and the bell's read answers from it; a path that is not a full
path shows the setter's sentence and saves nothing; an empty field turns notices off; the route needs the token, is in the route list and takes only the path.
The card is tested at 1400 and 900 px in the Classic look (light). The database-refresh toast is not part of this PR (deferred, row stays open). Every path is made up.
"""
import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

from clark import notices_file, server as sv, settings
import _routes
import test_report_editor as tre
from test_bell_1046 import classic_html
from test_inline_67 import size
from test_report_editor import Base
from test_server import chrome

SHARE = "/shared/notices"
BAD = "notices.json"


class Card(Base):
    def setUp(self):
        super().setUp()
        self.s.close()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)
        self.s = tre.real_server(self.store.path, self.store.data_for, page_html=classic_html, seam=self.seam)
        self.s.httpd.notices = notices_file.Notices(self.data, timeout=1)
        self.addCleanup(self.s.close)

    def page(self, cdp, width):
        p = tre.Pg.at(self, cdp, self.s.port, "#settings&p=ABC&s=version")      # the Settings page, not a report: no report to wait for
        size(cdp, p, width, 800)
        p.until("!!document.querySelector('#notices-path')", "the Notices card is drawn")
        return p

    def type_and_save(self, p, text):
        p.js("(function(t){var i=document.querySelector('#notices-path'); var set=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;"
             "set.call(i,t); i.dispatchEvent(new Event('input',{bubbles:true})); document.querySelector('#notices-save').click();})(" + json.dumps(text) + ")")

    def test_the_settings_page_saves_the_notices_path(self):
        for width in (1400, 900):
            settings.set_notices_path(self.data, None)
            with self.subTest(width=width), chrome() as cdp:
                p = self.page(cdp, width)
                self.assertEqual(p.js("document.querySelector('#notices-settings-h').textContent"), "Notices")
                self.assertEqual(p.js("document.querySelectorAll('#notices-path, #notices-save').length"), 2, "1 field and 1 Save")
                self.type_and_save(p, SHARE)
                p.until(f"document.querySelector('#notices-path').value === {json.dumps(SHARE)}", "the field holds the path")
                for _ in range(50):
                    if settings.notices_path(self.data):
                        break
                    p.js("new Promise(r => setTimeout(r, 100))")
                self.assertEqual(settings.notices_path(self.data), Path(SHARE))
                self.assertEqual(json.loads((self.data / settings.FILE).read_text(encoding="utf-8"))["notices_path"], SHARE)
                self.assertEqual(self.s.httpd.notices.read()[1]["why"], "none", "the bell's read looks at the saved place (nothing there yet)")
                self.assertEqual(self.s.httpd.notices.saved(), SHARE)

    def test_a_refused_path_shows_the_sentence_and_saves_nothing(self):
        for width in (1400, 900):
            settings.set_notices_path(self.data, SHARE)
            with self.subTest(width=width), chrome() as cdp:
                p = self.page(cdp, width)
                p.until(f"document.querySelector('#notices-path').value === {json.dumps(SHARE)}", "the saved path is shown")
                self.type_and_save(p, BAD)
                p.until("!!document.querySelector('#notices-settings .error')", "a sentence is shown")
                self.assertEqual(p.js("document.querySelector('#notices-settings .error').textContent"), settings.NOTICES_PATH_BAD)
                self.assertTrue(settings.NOTICES_PATH_BAD.endswith("Nothing was changed."))
                self.assertEqual(settings.notices_path(self.data), Path(SHARE), "the saved path is unchanged")

    def test_an_empty_path_turns_notices_off(self):
        for width in (1400, 900):
            settings.set_notices_path(self.data, SHARE)
            with self.subTest(width=width), chrome() as cdp:
                p = self.page(cdp, width)
                p.until(f"document.querySelector('#notices-path').value === {json.dumps(SHARE)}", "the saved path is shown")
                self.type_and_save(p, "")
                for _ in range(50):
                    if settings.notices_path(self.data) is None:
                        break
                    p.js("new Promise(r => setTimeout(r, 100))")
                self.assertIsNone(settings.notices_path(self.data))
                self.assertNotIn("notices_path", json.loads((self.data / settings.FILE).read_text(encoding="utf-8")))
                self.assertEqual(self.s.httpd.notices.read(), (200, {"ok": True, "why": "off", "notices": []}))
                p.js("new Promise(r => setTimeout(r, 300))")
                self.assertFalse(p.js("!!document.querySelector('#bell-btn')"), "no bell is drawn")


class Route(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name)
        self.httpd = sv.LocalServer((sv.HOST, 0), notices=notices_file.Notices(self.data))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (self.httpd.shutdown(), self.httpd.server_close()))

    def post(self, body, token=True):
        conn = http.client.HTTPConnection(sv.HOST, self.httpd.server_port, timeout=10)
        headers = {"Host": f"127.0.0.1:{self.httpd.server_port}", "Content-Type": "application/json"}
        if token:
            headers[sv.TOKEN_HEADER] = sv.TOKEN
        conn.request("POST", "/api/notices", body=body, headers=headers)
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r.status, data

    def test_the_route_needs_the_token_and_is_listed(self):
        self.assertIn("/api/notices", _routes.POST_ROUTES)
        self.assertIn("/api/notices", sv.POST_ROUTES)
        self.assertEqual(self.post(json.dumps({"path": SHARE}).encode(), token=False)[0], 403)
        self.assertIsNone(settings.notices_path(self.data), "nothing was saved without the token")
        status, data = self.post(json.dumps({"path": SHARE}).encode())
        self.assertEqual((status, json.loads(data)), (200, {"ok": True, "path": SHARE}))
        self.assertEqual(settings.notices_path(self.data), Path(SHARE))
        for bad in (b"{}", b'{"path": 5}', b'{"path": "/a", "x": 1}', b"[]"):
            self.assertEqual(self.post(bad)[0], 400, bad)
        status, data = self.post(json.dumps({"path": BAD}).encode())
        self.assertEqual((status, json.loads(data)["message"]), (400, settings.NOTICES_PATH_BAD))
        self.assertEqual(settings.notices_path(self.data), Path(SHARE), "a refused path saves nothing")
        self.assertEqual(self.post(json.dumps({"path": ""}).encode())[0], 200)
        self.assertIsNone(settings.notices_path(self.data))


if __name__ == "__main__":
    unittest.main()
