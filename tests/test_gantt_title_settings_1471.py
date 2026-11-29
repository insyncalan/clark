"""TD 1471: the Gantt page's title is edited in Settings > Gantt (Classic), not on the Gantt page.

Run: python3 dev/run_tests.py test_gantt_title_settings_1471
Classic is the prototype-2.0 theme layered in as <style id="theme">; Cards is the page with no theme and stays as it was (its Cover band is pinned
here, nothing more). Settings is drawn by the test-only bundle of test_gantt_tab (tests/fixtures/gantt_tab_demo.jsx), the Gantt page by the one of
test_gantt_page (tests/fixtures/gantt_page_demo.jsx). Fictional data. Chrome is required: these tests fail, never skip, without it.
"""
import contextlib
import json
import unittest

from _editor_checks import for_url

import test_gantt_page as GP  # noqa: E402
import test_gantt_tab as GT  # noqa: E402
from clark import theme  # noqa: E402
from test_server import Running, chrome, wait  # noqa: E402

NAME = "prototype-2.0"


def lit(x):
    return json.dumps(x)


class Browser(unittest.TestCase):
    THEME = False
    SOURCE = GT

    @classmethod
    def html(cls):
        h = cls.SOURCE.page_html()
        return h.replace("</head>", f'<style id="theme">{theme.css(NAME)}</style></head>', 1) if cls.THEME else h

    @classmethod
    def setUpClass(cls):
        cls.stack = contextlib.ExitStack()
        cls.server = Running(page_html=cls.html)
        cls.stack.callback(cls.server.close)
        cls.cdp = cls.stack.enter_context(chrome())
        tid = next(t["targetId"] for t in cls.cdp.call("Target.getTargets")["targetInfos"] if t["type"] == "page")
        cls.sid = cls.cdp.call("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
        cls.cdp.call("Emulation.setFocusEmulationEnabled", {"enabled": True}, cls.sid)

    @classmethod
    def tearDownClass(cls):
        cls.stack.close()

    def js(self, expr):
        return self.cdp.js(expr, self.sid)

    def go(self, expr):
        self.js(f"(function(){{ {expr}; }})()")
        self.cdp.call("Runtime.evaluate", {"expression": "new Promise(r => setTimeout(r, 150))", "awaitPromise": True}, self.sid)

    def size(self, width):
        self.cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, self.sid)


class SettingsPage(Browser):
    """Settings and the header, on the test_gantt_tab bundle (G)."""

    def load(self, over=None, width=1400):
        self.size(width)
        self.cdp.call("Page.navigate", {"url": for_url(f"http://127.0.0.1:{self.server.port}/#dashboard&p=DEMO")}, self.sid)
        self.assertTrue(wait(lambda: self.cdp.js("!!(window.G && window.G.mount)", self.sid)), "the test bundle ran")
        self.go(f"G.mount({lit({'show_gantt_editor': 1, **(over or {})})}, true)")

    def settings(self):
        self.go("location.hash = '#settings&p=DEMO&s=reports'")
        self.assertTrue(wait(lambda: self.js("!!document.getElementById('gantt-name')")), "Settings > Gantt drew")

    def type(self, text):
        self.go(f"var b = document.getElementById('gantt-title'); b.focus(); b.value = {lit(text)}; b.dispatchEvent(new Event('input', {{bubbles: true}}))")
        self.go("document.getElementById('gantt-title').blur()")      # a separate step, as a person does it

    def sent(self):
        return json.loads(self.js("JSON.stringify(G.sent.map(r => r.changes))"))

    def head(self):
        """The Gantt page's title as it is drawn (Cards: its Cover band's heading; the Cover is the one place a title is drawn)."""
        self.go("location.hash = '#gantt&p=DEMO'")
        self.assertTrue(wait(lambda: self.js("!!document.querySelector('#cover h1')")), "the Gantt page opened")
        return self.js("document.querySelector('#cover h1').textContent.trim()")


class ClassicSettings(SettingsPage):
    THEME = True


    def test_settings_has_one_title_field(self):
        self.load()
        self.settings()
        self.assertEqual(self.js("document.querySelectorAll('#gantt-title').length"), 1)
        self.assertEqual(self.js("document.querySelectorAll('#gantt-setting [data-gantt-title]').length"), 1, "one row, inside the Gantt card")
        self.assertEqual(self.js("document.querySelector('label[for=gantt-title]').textContent.trim()"), "Gantt title")


    def test_settings_title_label_is_the_approved_word(self):
        for width in (1400, 900):
            with self.subTest(width=width):
                self.load(width=width)
                self.settings()
                self.assertEqual(self.js("document.querySelector('label[for=gantt-title]').textContent.trim()"), "Gantt title")


    def test_settings_title_keeps_120_limit(self):
        self.load()
        self.settings()
        self.type("x" * 121)
        self.assertEqual(self.sent(), [], "121 characters: nothing saved")
        self.assertIn("120", self.js("document.querySelector('[data-gantt-title-bad]').textContent"), "the refusal says the limit")
        self.type("y" * 120)
        self.assertEqual(self.sent(), [{"gantt_title": "y" * 120}], "120 is kept")


class CardsSettings(SettingsPage):
    """Cards draws the title in its Cover band, so these read it there; Settings is the same card in both looks."""
    THEME = False

    def test_the_title_is_edited_in_settings_and_shows_on_the_gantt_page(self):
        for width in (1400, 900):
            with self.subTest(width=width):
                self.load(width=width)
                self.settings()
                self.type("Delivery plan")
                self.assertEqual(self.sent(), [{"gantt_title": "Delivery plan"}], "one change, the title field of the project")
                self.assertEqual(self.head(), "Delivery plan", "the Gantt page shows it")

    def test_empty_title_falls_back_to_the_project_name(self):
        self.load({"gantt_title": "Old title"})
        self.settings()
        self.assertEqual(self.js("document.getElementById('gantt-title').value"), "Old title")
        self.type("   ")
        self.assertEqual(self.sent(), [{"gantt_title": ""}])
        self.assertEqual(self.head(), "Harbour Bridge", "the project's name")

    def test_stored_gantt_title_still_shown(self):
        self.load({"gantt_title": "Stored plan"})
        self.assertEqual(self.head(), "Stored plan", "a title stored before this change still shows on the Gantt page")
        self.settings()
        self.assertEqual(self.js("document.getElementById('gantt-title').value"), "Stored plan", "and is in the Settings field")


class ClassicPage(Browser):
    THEME = True
    SOURCE = GP

    def mount(self, **opts):
        self.size(1400)
        self.cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{self.server.port}/"}, self.sid)
        self.assertTrue(wait(lambda: self.cdp.js("!!(window.P && window.P.mount)", self.sid)), "the test bundle ran")
        self.js(f"P.mount({lit({'width': 1360, **opts})})")
        self.assertTrue(wait(lambda: self.js("!!document.querySelector('#gantt-page')")), "the page is drawn")

    def test_no_cover_in_edit_either(self):
        for width in (1400, 900):
            with self.subTest(width=width):
                self.mount(mode="edit", settings={"gantt_title": "Stored plan"})
                self.size(width)
                self.assertEqual(self.js("document.querySelectorAll('#cover, .cover, [data-gp-flat], [data-g-title]').length"), 0, "Edit has no cover and no title box")
                self.assertEqual(self.js("document.querySelector('#gantt-page').dataset.mode"), "edit")


class CardsPage(Browser):
    THEME = False
    SOURCE = GP
    mount = ClassicPage.mount

    def test_cards_keeps_its_cover_band(self):
        for mode in ("view", "edit"):
            with self.subTest(mode=mode):
                self.mount(mode=mode, settings={"gantt_title": "Stored plan"})
                self.assertEqual(self.js("document.querySelectorAll('#cover').length"), 1, "Cards has its Cover band")
                self.assertEqual(self.js("document.querySelector('#cover h1').textContent.trim()"), "Stored plan", "with the stored title")


if __name__ == "__main__":
    unittest.main()
