"""Row 1786 AP2 (= row 1415 AP9): the Pictures switch for asking, one for the computer and one for each project, and the plain-words refusal while it is off.

Run: python3 dev/run_tests.py test_ask_pictures_switch_1415
The switch sits beside the Files switch (row 1294), is read and changed through the same route (/api/ask-files, the pictures fields beside the files ones) and has its
own Undo. A picture arriving while the computer's switch or the project's own turn-off is off is refused in the approved words and nothing is sent. Words (logged in
NEW-WORDS): "Pictures"; headings "Files and pictures" and "Files and pictures in <project>"; the project row "On for all projects."; the refusal
"{name} cannot be used. Pictures are off. Nothing was sent." The Chrome test is Classic only (Cards is frozen), at 1400 and 900, light and dark. Fictional text only.
"""
import base64
import tempfile
import unittest
from unittest import mock

from _editor_checks import for_project
from test_ask_settings import make_db, service
from test_ask_route import Base
from test_page import DATA, navigate
from test_server import Running, chrome, wait

from clark import ask_picture, page, platform as pl
from clark import store as st

WIDTHS = (1400, 900)
OFF = "{} cannot be used. Pictures are off. Nothing was sent."


def f(name, raw=b"x"):
    return {"name": name, "data": base64.b64encode(raw).decode()}


class PicturesSwitch(Base):
    def setUp(self):
        super().setUp()
        from clark import app_settings
        self.s.httpd.app_settings = app_settings.AppSettings(self.db, [])
        self.read = []
        for p in (mock.patch.object(ask_picture.platform, "system", return_value=pl.MAC),
                  mock.patch.object(ask_picture, "_READER", lambda raw: (self.read.append(raw), "ZQ-PIC-TEXT the vendor moved to March")[1])):
            p.start()
            self.addCleanup(p.stop)

    def sent(self):
        return self.provider.sent

    def flags(self, pictures=None, pictures_off=None, files=None):
        store = st.open_store(self.db, onedrive_roots=[])
        try:
            with store.step("dashboard", "tester", place="menu") as s:
                if pictures is not None:
                    s.update("app_settings", "1", {"ask_pictures": pictures})
                if pictures_off is not None:
                    s.update("projects", "PUB", {"ask_pictures_off": pictures_off})
                if files is not None:
                    s.update("app_settings", "1", {"ask_files": files})
        finally:
            store.close()

    def test_the_pictures_switch_is_global_and_per_project(self):
        api = self.s.api
        status, got = api("GET", "/api/ask-files?project=PUB")
        self.assertEqual((status, got["pictures_on"], got["pictures_off_here"], got["pictures_allowed"]), (200, True, False, True), "on until turned off, like Files")
        status, got = api("GET", "/api/ask-files")
        self.assertEqual((status, got["pictures_on"], got["pictures_off_here"], got["pictures_allowed"]), (200, True, False, False), "no project: nothing is allowed there")
        status, got = api("POST", "/api/ask-files", {"pictures": False})                       # one for the computer
        self.assertEqual((status, got["pictures_on"], got["on"], got["pictures_allowed"]), (200, False, True, False), "the Files switch is not touched")
        status, undone = api("POST", "/api/ask-files", {"undo": got["apply_id"]})
        self.assertEqual((status, undone["pictures_on"]), (200, True))
        status, got = api("POST", "/api/ask-files", {"project": "PUB", "pictures_off_here": True})     # one for each project
        self.assertEqual((status, got["pictures_off_here"], got["pictures_allowed"], got["off_here"]), (200, True, False, False))
        self.assertEqual(api("GET", "/api/ask-files?project=OTH")[1]["pictures_allowed"], True, "another project keeps its own value")
        self.assertEqual(api("POST", "/api/ask-files", {"undo": got["apply_id"]})[1]["pictures_off_here"], False)
        self.assertEqual(api("POST", "/api/ask-files", {"pictures": "yes"})[0], 400)
        self.assertEqual(api("POST", "/api/ask-files", {"pictures": True, "on": True})[0], 400)
        self.assertEqual(api("POST", "/api/ask-files", {"project": "NOPE", "pictures_off_here": True})[0], 404)
        self.assertEqual(api("POST", "/api/ask-files", {"project": "PUB", "pictures_off_here": 1})[0], 400)
        con = st.connect(self.db, readonly=True)
        try:
            self.assertEqual(tuple(con.execute("SELECT ask_pictures FROM app_settings").fetchone()), (1,))
            self.assertEqual(tuple(con.execute("SELECT ask_pictures_off FROM projects WHERE code = 'PUB'").fetchone()), (0,))
        finally:
            con.close()
        reader = st.Store(st.connect(self.db, readonly=True), self.db, [])
        try:
            self.assertEqual((reader.ask_pictures_on(), reader.ask_pictures_allowed("PUB"), reader.ask_pictures_off_here("NOPE")), (True, True, True), "an unknown project reads as off")
        finally:
            reader.close()

    def test_a_switch_off_refuses_a_picture_in_plain_words(self):
        self.flags(pictures=0)
        status, got = self.question(files=[f("shot.png")])
        self.assertEqual((status, got["code"], got["message"]), (400, "refused", OFF.format("shot.png")))
        self.flags(pictures=1, pictures_off=1)              # the project's own turn-off says the same
        status, got = self.question(files=[f("Photo.JPG")])
        self.assertEqual((status, got["message"]), (400, OFF.format("Photo.JPG")))
        status, got = self.question(files=[f("b.jpeg")])
        self.assertEqual(got["message"], OFF.format("b.jpeg"))
        self.assertEqual(self.question(project="OTH", files=[f("shot.png")])[0], 200, "another project still reads pictures")

    def test_the_switch_off_refuses_a_picture_and_sends_nothing(self):
        self.flags(pictures=0)
        status, got = self.question(files=[f("ok.txt", b"ZQ-FILE-LINE"), f("shot.png")])
        self.assertEqual(status, 400, got)
        self.assertEqual(self.sent(), [], "the whole question is refused: nothing reached the AI")
        self.assertEqual(self.read, [], "the picture was not even read")
        status, got = self.question(files=[f("ok.txt", b"ZQ-FILE-LINE")])
        self.assertEqual(status, 200, "a text file still goes while pictures are off")
        self.assertIn("ZQ-FILE-LINE", self.sent()[0])
        self.flags(pictures=1)
        status, got = self.question(files=[f("shot.png")])
        self.assertEqual(status, 200, got)
        self.assertIn("ZQ-PIC-TEXT", self.sent()[1])


FAKE = """
window.__f = {calls: [], on: true, off_here: false, pictures: true, pictures_off_here: false};
const real = window.fetch;
window.fetch = function (url, opts) {
  if (String(url).indexOf('/api/ask-files') < 0) return real.apply(this, arguments);
  const f = window.__f, body = opts && opts.body ? JSON.parse(opts.body) : null;
  if (body) {
    f.calls.push(body);
    if (body.pictures !== undefined) f.pictures = body.pictures;
    if (body.pictures_off_here !== undefined) f.pictures_off_here = body.pictures_off_here;
    if (body.on !== undefined) f.on = body.on;
    if (body.off_here !== undefined) f.off_here = body.off_here;
  }
  return Promise.resolve(new Response(JSON.stringify({ok: true, on: f.on, off_here: f.off_here, allowed: f.on && !f.off_here, pictures_on: f.pictures,
    pictures_off_here: f.pictures_off_here, pictures_allowed: f.pictures && !f.pictures_off_here, apply_id: 7}), {status: 200, headers: {'Content-Type': 'application/json'}}));
};
"""


class Drawn(unittest.TestCase):
    def setUp(self):
        self.s = Running(data_for=lambda code, archived=None: DATA.get(code), page_html=lambda: page.page_html(tempfile.mkdtemp(), theme="prototype-2.0"))
        self.addCleanup(self.s.close)
        self.s.httpd.app_settings = service(make_db(tempfile.mkdtemp(), cleanup=self.addCleanup))

    def show(self, cdp, tab, scheme):
        sid = self.sid = navigate(cdp, self.s.port, for_project("#settings&p=ABC&s=claude"))
        js = lambda e: cdp.js(e, sid)          # noqa: E731
        cdp.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": scheme}]}, sid)
        js("document.documentElement.dataset.theme = '%s'" % ("dark" if scheme == "dark" else "light"))
        js(FAKE)
        js("location.hash = '#dashboard&p=ABC'")
        wait(lambda: js("!document.querySelector('#ask-settings')"), 10)
        js("location.hash = '#settings&p=ABC&s=claude'")
        self.assertTrue(wait(lambda: js("!!document.querySelector('#ask-settings')"), 20))
        if tab == "all":
            js("document.querySelector('[data-ask-tab=all]').click()")
        return js

    def test_the_switch_is_drawn_at_1400_and_900_light_and_dark(self):
        cases = (("all", "#ask-files-all", "[data-pictures-switch]", "Files and pictures", "Pictures"),
                 ("project", "#ask-files-project", "[data-pictures-here]", "Files and pictures in ABC", "Pictures in ABC"))
        for tab, card, switch, heading, label in cases:
            for scheme in ("light", "dark"):
                for w in WIDTHS:
                    with self.subTest(tab=tab, scheme=scheme, width=w), chrome() as cdp:
                        js = self.show(cdp, tab, scheme)
                        self.assertTrue(wait(lambda: js("!!document.querySelector('%s')" % switch), 10), "the Pictures switch is drawn")
                        cdp.call("Emulation.setDeviceMetricsOverride", {"width": w, "height": 900, "deviceScaleFactor": 1, "mobile": False}, self.sid)
                        self.assertEqual(js("document.querySelectorAll('%s %s').length" % (card, switch)), 1, "one Pictures switch on the tab")
                        self.assertEqual(js("document.querySelector('%s h2').innerText" % card), heading)
                        self.assertEqual(js("document.querySelector('%s').getAttribute('aria-label')" % switch), label)
                        self.assertEqual(js("document.querySelector('%s').getAttribute('role')" % switch), "switch")
                        self.assertEqual(js("document.querySelector('%s').getAttribute('aria-checked')" % switch), "true")
                        self.assertTrue(wait(lambda: js("document.documentElement.scrollWidth <= window.innerWidth"), 10), "no sideways scroll")
                        self.assertTrue(wait(lambda: js("(function(){const e = document.querySelector('%s'), r = e.getBoundingClientRect(), c = getComputedStyle(e);"
                                                        " return r.width > 0 && r.height > 0 && r.left >= 0 && r.right <= window.innerWidth && c.visibility === 'visible' && c.opacity !== '0'})()" % switch), 10),
                                        "the switch is on the page")
                        if tab == "project":
                            self.assertEqual(js("document.querySelector('#ask-pictures-here-line').innerText"), "On for all projects.")
                        js("document.querySelector('%s').click()" % switch)
                        self.assertTrue(wait(lambda: js("document.querySelector('%s').getAttribute('aria-checked')" % switch) == "false", 10))
                        self.assertEqual(js("JSON.stringify(window.__f.calls)"), '[{"pictures":false}]' if tab == "all" else '[{"project":"ABC","pictures_off_here":true}]')
                        self.assertEqual(js("document.querySelector('[data-files-undo]').innerText"), "Undo")


if __name__ == "__main__":
    unittest.main()
