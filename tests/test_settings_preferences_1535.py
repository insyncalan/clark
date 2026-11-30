"""Row 1781 (step 5 of 1535): Settings tells the person the preferences are kept, and Reset all preferences, and the #1294 settings groups are registered.

Run: python3 dev/run_tests.py test_settings_preferences_1535
The page tests run the real Settings Backups card and the house question (Bulk.jsx ask) in headless Chrome over a fake server, at 1400 and 900 wide, light and dark
(set S5_SHOTS to a folder to also save a screenshot of each). Chrome is required: they fail, never skip, without it.
"""
import base64
import contextlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from _paths import ROOT, SRC, TOOLS

sys.path.insert(0, str(TOOLS))
import build_page  # noqa: E402
import esbuild  # noqa: E402

from clark import preference_file, preferences  # noqa: E402
from test_safety_logic import LIST, OK  # noqa: E402
from test_server import Running, chrome, wait  # noqa: E402

PAGE = SRC / "clark" / "page"
PAGE_SRC = PAGE / "src"
DEMO = ROOT / "tests" / "fixtures" / "settings_prefs_demo.jsx"
LINE = "Your preferences are kept with your data"
BUTTON = "Reset all preferences"
KEYS = {"clark.peekWidth": "512", "clark.work.v1": '{"P1": {}}', "clark.reader.name": "Reader", "other.key": "stays"}
_PAGE = {}


def page_html():
    if "html" not in _PAGE:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "t.js"
            done = esbuild.run(["--bundle", "--format=iife", "--target=es2020", "--charset=utf8", "--tsconfig-raw={}", *build_page.preact_flags(),
                                f"--alias:@src={PAGE_SRC}", str(DEMO), f"--outfile={out}"], cwd=tmp, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr
            script = out.read_text(encoding="utf-8").replace("</script", "<\\/script")
        css = build_page.TOKENS.read_text(encoding="utf-8") + (PAGE / "shell.css").read_text(encoding="utf-8") + (PAGE_SRC / "edit" / "edit.css").read_text(encoding="utf-8")
        css = css.replace("</style", "<\\/style")
        _PAGE["html"] = (f'<!doctype html>\n<html lang="en-GB"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
                         f'<title>t</title><style>\n{css}</style></head>\n<body><div id="root"></div>\n<script>{script}</script>\n</body></html>\n')
    return _PAGE["html"]


class SettingsPage1535(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stack = contextlib.ExitStack()
        cls.server = Running(page_html=page_html)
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

    def settle(self):
        self.cdp.call("Runtime.evaluate", {"expression": "new Promise(r => setTimeout(r, 150))", "awaitPromise": True}, self.sid)

    def click(self, sel):
        self.js(f"document.querySelector({json.dumps(sel)}).click()")
        self.settle()

    def load(self, width=1400, theme="light", reset=None):
        self.cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, self.sid)
        self.cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{self.server.port}/"}, self.sid)
        self.assertTrue(wait(lambda: self.cdp.js("!!(window.T && window.T.mount)", self.sid)))
        self.js(f"document.documentElement.dataset.theme = {json.dumps(theme)}")
        self.js(f"Object.assign(T.replies, {json.dumps({'list': OK(LIST), 'resetPrefs': reset or OK({'ok': True, 'values': {}})})})")
        self.js(f"Object.assign(T.local.m, {json.dumps(KEYS)})")
        self.js("T.mount()")
        self.settle()

    def shot(self, name):
        folder = os.environ.get("S5_SHOTS")
        if folder:
            Path(folder, name + ".png").write_bytes(base64.b64decode(self.cdp.call("Page.captureScreenshot", {"format": "png"}, self.sid)["data"]))

    def test_settings_shows_the_kept_line(self):
        """AP1: the Settings Backups card shows the line once, as plain text, at 1400 and 900, light and dark, with no sideways scroll."""
        for width in (1400, 900):
            for theme in ("light", "dark"):
                with self.subTest(width=width, theme=theme):
                    self.load(width, theme)
                    self.assertEqual(self.js("[...document.querySelectorAll('#safety *')].filter(e => e.children.length === 0 && e.textContent === " + json.dumps(LINE) + ").length"), 1)
                    self.assertEqual(self.js("document.querySelector('#prefs-kept').textContent"), LINE)
                    self.assertLessEqual(self.js("document.documentElement.scrollWidth"), width)
                    self.shot(f"settings-backups-{width}-{theme}")
        words = (PAGE_SRC / "logic" / "safety.js").read_text(encoding="utf-8")
        self.assertEqual(sorted(str(p.relative_to(PAGE_SRC)) for p in PAGE_SRC.rglob("*.js*") if f'"{LINE}"' in p.read_text(encoding="utf-8")), ["logic/safety.js"])
        self.assertEqual(words.count(f'"{BUTTON}"'), 1)

    def test_reset_button_is_on_settings(self):
        """The button is on the card at 1400 and 900, light and dark, at least 24 px high and inside the page."""
        for width in (1400, 900):
            for theme in ("light", "dark"):
                with self.subTest(width=width, theme=theme):
                    self.load(width, theme)
                    self.assertEqual(self.js("document.querySelector('#prefs-reset').textContent"), BUTTON)
                    self.assertGreaterEqual(self.js("document.querySelector('#prefs-reset').getBoundingClientRect().height"), 24)
                    self.assertTrue(self.js("(() => { const r = document.querySelector('#prefs-reset').getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth; })()"))

    def test_reset_asks_first_and_cancel_changes_nothing(self):
        """AP2: the button opens the house question; Cancel and Escape change nothing (no request, every key kept, no reload); the question is inside the page at 1400 and 900, light and dark."""
        for width in (1400, 900):
            for theme in ("light", "dark"):
                with self.subTest(width=width, theme=theme):
                    self.load(width, theme)
                    self.click("#prefs-reset")
                    self.assertEqual(self.js("document.querySelector('#bask-q').textContent"), BUTTON)
                    self.assertEqual(self.js("[...document.querySelectorAll('.bask button')].map(b => b.textContent)"), [BUTTON, "Cancel"])
                    self.assertTrue(self.js("(() => { const r = document.querySelector('.bask').getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight; })()"))
                    self.shot(f"settings-reset-question-{width}-{theme}")
                    self.click("[data-bask=no]")
                    self.assertFalse(self.js("!!document.querySelector('.bask')"))
                    self.click("#prefs-reset")
                    self.js("document.querySelector('.bask').dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))")
                    self.settle()
                    self.assertFalse(self.js("!!document.querySelector('.bask')"))
                    self.assertEqual((self.js("T.calls.filter(c => c === 'resetPrefs').length"), self.js("Object.keys(T.local.m).length"), self.js("T.reloads")), (0, 4, 0))

    def test_reset_clears_preferences_and_no_project_row(self):
        """AP2: the question's yes empties the data folder's preferences (POST /api/preferences {reset: true}) and removes the browser's `clark.` keys (not a reader's, not another site's), then reloads; settings.json and every project row are untouched (0 rows changed); a refused reset keeps everything and says so."""
        self.load()
        self.click("#prefs-reset")
        self.click("[data-bask=yes]")
        self.assertEqual(self.js("T.calls.filter(c => c === 'resetPrefs').length"), 1)
        self.assertEqual(sorted(json.loads(self.js("JSON.stringify(Object.keys(T.local.m))"))), ["clark.reader.name", "other.key"])
        self.assertEqual(self.js("T.reloads"), 1)
        self.load(reset=OK({"ok": False, "code": "unreadable"}, 400))
        self.click("#prefs-reset")
        self.click("[data-bask=yes]")
        self.assertEqual(self.js("document.querySelector('#prefs-said').getAttribute('role')"), "alert")
        self.assertIn("nothing was changed", self.js("document.querySelector('#prefs-said').textContent"))
        self.assertEqual((self.js("Object.keys(T.local.m).length"), self.js("T.reloads")), (4, 0))
        # the server side: the data folder's file only
        from _demo import DemoStore
        demo = DemoStore()
        self.addCleanup(demo.close)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            settings = folder / "settings.json"
            settings.write_text(json.dumps({"ai_model": "model-x", "profile_name": "A Person", "ai_chatgpt_on": True}), encoding="utf-8")
            prefs = preference_file.Preferences(folder)
            prefs.save({"set": {"clark.peekWidth": "512", "clark.work.v1": "{}", "clark.reader.name": "Reader"}})
            self.assertEqual(sorted(prefs.get()[1]["values"]), ["clark.peekWidth", "clark.work.v1"])
            rows = lambda: [demo.store.con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in ("projects", "workstreams", "use_cases", "milestones")]  # noqa: E731
            before, kept = rows(), settings.read_bytes()
            self.assertEqual(prefs.save({"reset": True})[1]["values"], {})
            self.assertEqual(prefs.get()[1]["values"], {})
            self.assertGreater(sum(len(r) for r in before), 0)
            self.assertEqual(rows(), before)
            self.assertEqual(settings.read_bytes(), kept)
            self.assertEqual(prefs.save({"import": {"clark.peekWidth": "9"}})[1]["values"], {}, "old browser values are not taken back")
            self.assertEqual(sorted(p.name for p in folder.iterdir()), ["preferences.json", "settings.json"])

    def test_the_seven_settings_groups_are_registered(self):
        """AP3: the seven #1294 groups are in the registry, each key with its place and scope."""
        groups = preferences.GROUPS_1294
        self.assertEqual(list(groups), ["models", "connectors", "standing instructions", "folders", "slash commands", "files and pictures", "chats kept"])
        have = {p.key: p for p in preferences.ENTRIES}
        for name, group_keys in groups.items():
            self.assertTrue(group_keys, name)
            for k in group_keys:
                self.assertIn(k, have, f"{name}: {k}")
                self.assertIn(have[k].scope, preferences.SCOPES)
                self.assertTrue(have[k].place)
        self.assertEqual([preferences.group_of(k) for k in ("settings.json:ai_model", "ask_folders_all.json", "clark.askChatsKeep")], ["models", "folders", "chats kept"])
        self.assertIsNone(preferences.group_of("clark.peekWidth"))


if __name__ == "__main__":
    unittest.main()
