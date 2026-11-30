"""#1453 part 2: Undo in the slash command editor reads the .history folder, in Chrome in Classic at 1400 and 900, light and dark.

Run: python3 dev/run_tests.py test_slash_editor_history_1453
One Undo puts the newest old version back and removes it from the history; a second Undo goes one version further back; the Undo after a Remove still
works when the editor tab was closed and opened again. The Undo button is the one that exists today. Chrome is required: fails, never skips."""
import json
import shutil
import unittest

import test_slash_editor_1295 as _m
from test_server import chrome

EDITOR = _m.EDITOR


class HistoryUndo(_m.Base):
    def open_at(self, cdp, width, dark, path):
        sid = _m.navigate(cdp, self.s.port, "")
        cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, sid)
        cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{self.s.port}{path}"}, sid)
        js = lambda e: cdp.js(e, sid)          # noqa: E731
        self.until(js, "!!document.querySelector('#slash-page')", "the editor page is on", 30)
        if dark:
            js("document.documentElement.setAttribute('data-theme', 'dark')")
        return js

    def live(self):
        return json.loads((self.d / "ask-commands" / "ABC" / "monday.json").read_text(encoding="utf-8"))["text"]

    def history(self):
        return sorted(p.name for p in (self.d / "ask-commands" / ".history" / "ABC").glob("monday-*.json"))

    def start(self, js):
        self.until(js, "!!document.querySelector('#sl-name')", "the form opens")
        self.type_into(js, "#sl-name", "monday")
        self.type_into(js, "#sl-menu", "Monday summary")
        self.type_into(js, "#sl-text", "Version 1")
        self.until(js, "!document.querySelector('#slash-save').disabled", "Save is on")
        self.click(js, "#slash-save")
        self.until(js, "!!document.querySelector('.slash-side [data-pick=monday]')", "monday is saved")

    def change(self, js, text):
        self.type_into(js, "#sl-text", text)
        self.until(js, "!document.querySelector('#slash-save').disabled", "Save is on")
        self.click(js, "#slash-save")
        self.until(js, "!!document.querySelector('#slash-undo')", "Undo is shown after the change")

    def undo(self, js, text):
        self.click(js, "#slash-undo")
        self.until(js, f"document.querySelector('#sl-text').value === {text!r}", f"the form shows {text!r}")
        self.assertEqual(self.live(), text)

    def test_undo_restores_the_previous_version_from_the_history(self):
        for width in (1400, 900):
            for dark in (False, True):
                with self.subTest(width=width, dark=dark), chrome() as cdp:
                    shutil.rmtree(self.d / "ask-commands", True)
                    js = self.open_at(cdp, width, dark, EDITOR + "&new=1")
                    self.start(js)
                    self.change(js, "Version 2")
                    self.assertEqual((self.live(), len(self.history())), ("Version 2", 1))
                    self.undo(js, "Version 1")
                    self.assertEqual(self.history(), [])
                    # Remove, then close the editor and open it again: the Undo comes from the history on disk
                    self.click(js, "#slash-remove")
                    self.until(js, "!document.querySelector('.slash-side [data-pick=monday]')", "monday is gone")
                    self.assertEqual((self.files("ABC"), len(self.history())), ([], 1))
                    js = self.open_at(cdp, width, dark, EDITOR)
                    self.assertEqual(js("document.querySelectorAll('#slash-undo').length"), 0)
                    resp = self.s.httpd.ask_commands.change({"scope": "project", "project": "ABC", "action": "undo", "name": "monday"})
                    self.assertEqual(resp[0], 200)
                    self.assertEqual((self.live(), self.history()), ("Version 1", []))
                    self.assertEqual(self.files("ABC"), ["monday.json"])

    def test_two_changes_and_two_undos_walk_back_newest_first_and_leave_no_history(self):
        for width in (1400, 900):
            for dark in (False, True):
                with self.subTest(width=width, dark=dark), chrome() as cdp:
                    shutil.rmtree(self.d / "ask-commands", True)
                    js = self.open_at(cdp, width, dark, EDITOR + "&new=1")
                    self.start(js)
                    self.change(js, "Version 2")
                    self.change(js, "Version 3")
                    self.assertEqual((self.live(), len(self.history())), ("Version 3", 2))
                    self.undo(js, "Version 2")
                    self.assertEqual(len(self.history()), 1)
                    self.until(js, "!!document.querySelector('#slash-undo')", "the same Undo is still there for the older version")
                    self.undo(js, "Version 1")
                    self.assertEqual(self.history(), [])
                    self.until(js, "!document.querySelector('#slash-undo')", "no Undo is left")
                    self.assertEqual(self.live(), "Version 1")


if __name__ == "__main__":
    unittest.main()
