"""#48: the Word screens on the page, in a real browser against the real Word and publish routes: Export to Word (profile menu),
Also a Word document (Publish box), Import from Word (the box; not in the profile menu since row 1063). Fictional data only.

Run: python3 dev/run_tests.py -j 1 test_word_screens
Each browser test starts headless Chrome through the harness (tests/test_server.py chrome()) and the real server of
tests/test_publish_route.py's Rig (a real store with the #39 plant, the real publisher, the real change and undo routes) with the
real Word seams of word_route.py added; the system's folder window is replaced through the Word export's own seam. Widths 1400 and
900, light and dark (the browser's own colour scheme). Chrome is required: these fail, never skip, without it. The words tests and the
published-file tests need no browser.

What is asserted: an export saves a Word file and says where; a taken name asks first and writes nothing until answered; To client
copies only when ticked; a refusal is in the server's own words; busy is said in words; the import shows what it read BEFORE anything
is added, adds only the ticked items and only when Add is pressed, shows the toast with Undo, and one Undo removes the lot; a file that
is not a Word file and one over the size limit are refused in words (the big one before it is sent); View and the published file have
none of it.
"""
import base64
import inspect
import json
import re
import sqlite3
import threading
import unittest
from unittest import mock
from pathlib import Path

from _paths import SRC
import _testpage as testpage
from test_docx_read import docx
from test_page import navigate
from test_publish_dialog import Pg, WIDTHS
from test_publish_route import DAY, USER, WANTED, Rig
from test_server import chrome, wait
from test_word_route import body as notes_body

from clark import page, word_route

PAGE_SRC = SRC / "clark" / "page" / "src"
SCHEMES = ("light", "dark")
NO_FOLDER = "No client folder yet. Set it in Settings, Publishing."
NAME = "week notes.docx"
JARGON = r"(?i)\bzip\b|\bxml\b|\bentity\b|\bdtd\b|\brelationship|traceback|exception|errno|\bsql\b|\bjson\b|\bschema\b|fingerprint|base64|\bapi\b|\broute\b"
NEW_STRINGS = ("Export to Word", "Import from Word", "Also a Word document", "/api/word-export", "/api/word-import", "word-export-dialog",
               "word-import-dialog", "Read the file", "Tick all", "Untick all", "Add a number", "Replace it", "wordclash")


def encoded(data):
    return base64.b64encode(data).decode("ascii")


class Screens(unittest.TestCase):
    """A rig with the Word seams, a folder for Word reports, and a record of what the page sent to the Word routes."""
    saved = True

    def setUp(self):
        word_route.PLANS.clear()
        self.addCleanup(word_route.PLANS.clear)
        self.start()

    def start(self, saved=None):
        """A fresh rig (so a test can run its steps under each width and colour scheme from the start)."""
        self.rig = Rig(self, saved=self.saved if saved is None else saved, page_html=testpage.html)
        self.reports = self.rig.root / "Reports"
        self.reports.mkdir()
        self.sent, self.asked, self.gate = [], [], None
        self.pick = str(self.reports)
        roots = [str(self.rig.onedrive)]
        real_in = word_route.make_word_import(self.rig.db, roots, USER, today=lambda: DAY)
        real_out = word_route.make_word_export(self.rig.db, roots, USER, today=lambda: DAY, choose_folder=self.choose)

        def record(which, real):
            def call(req):
                self.sent.append((which, {k: (v if k != "data" else f"<{len(v)} characters>") for k, v in req.items()}))
                return real(req)
            return call
        self.rig.httpd.word_import = record("import", real_in)
        self.rig.httpd.word_export = record("export", real_out)

    def choose(self, prompt):
        self.asked.append(prompt)
        if self.gate:
            self.gate.wait(20)
        return self.pick

    # ---- the browser ----
    def page(self, cdp, width=1400, scheme="light", edit=False, standard=False):
        sid = navigate(cdp, self.rig.httpd.server_port, "#dashboard&p=PUB", section_style=None if standard else "slim")      # standard=True: nothing is remembered, as for a person who chose nothing (row 667)
        p = Pg(self, cdp, sid)
        p.until("!!document.querySelector('#profile-btn')", "the profile circle is in the top bar")
        p.width(width)
        cdp.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": scheme}]}, sid)
        if edit:
            p.js("document.querySelector('[data-mode=edit]').click()")
            p.until("document.querySelector('[data-mode=edit]').getAttribute('aria-pressed') === 'true'", "Edit")
        return p

    DIALOG_STATE = ("(() => { const d = document.querySelector('#word-import-dialog'); "
                    "return d ? 'dialog text: ' + d.textContent.replace(/\\s+/g, ' ').trim().slice(0, 200) : ''; })()")

    def dialog_state(self, p):
        """'' once the import box is gone, else its text (the state a failed wait reports; one read, no wait)."""
        return p.js(self.DIALOG_STATE)

    def preview_ready(self, p, what="the preview"):
        """Row 1718: wait until the preview is shown AND the page has put focus on Add (it does so in an effect after the plan renders); an Enter sent before that goes nowhere. By state, no fixed sleep."""
        p.until("!!document.querySelector('#word-import-dialog [data-add]')", what)
        p.until("!!document.activeElement && document.activeElement.matches('#word-import-dialog [data-add]')", "focus is on Add")

    def dialog_closed(self, p, what, seconds=30):
        """Wait (by state, polling, no fixed sleep) until the import box is gone; on a timeout the message names `what` and the box's state."""
        if not wait(lambda: not self.dialog_state(p), seconds):
            self.fail("%s: the import box is still open, %s" % (what, self.dialog_state(p) or "dialog text: (none)"))

    def menu(self, p):
        p.js("document.querySelector('#profile-btn').click()")
        p.until("!!document.querySelector('#profile-menu')", "the menu opened")

    def labels(self, p):
        return p.js("[].map.call(document.querySelectorAll('#profile-menu [role=menuitem]'), function(e){return e.textContent})")

    def pick_entry(self, p, kind, box):
        self.menu(p)
        p.js("document.querySelector('#profile-menu [data-kind=%s]').click()" % kind)
        p.until("!!document.querySelector('#%s[open]')" % box, "the box opened")

    def open_export(self, p):
        self.pick_entry(p, "word-export", "word-export-dialog")

    def open_import(self, p):
        # row 1063: the profile menu no longer has the entry; the box is still the page's, opened through the test hook
        p.js("window.clarkPage.openWordImport()")
        p.until("!!document.querySelector('#word-import-dialog[open]')", "the box opened")

    def text(self, p, box):
        return p.js("document.querySelector('#%s').innerText" % box)

    def msg(self, p):
        return p.js("(document.querySelector('.word-msg') || {}).innerText || ''")

    def focus_is(self, p):
        # Word.jsx puts focus back in an effect after the phase changes, so wait for it to leave BODY
        p.until("!!document.activeElement && document.activeElement !== document.body", "focus was placed")
        return p.js("(function(){var e=document.activeElement;return e.id || e.getAttribute('data-go') !== null && 'go' || e.tagName})()")

    def colours(self, p, box, scheme):
        """The box is drawn from the page's colour tokens: its background follows the scheme, and its words and its small grey words
        keep a contrast ratio of at least 4.5 to 1 against it."""
        got = p.js("""(function(){var d=document.querySelector('#%s'), bg=getComputedStyle(d).backgroundColor, out={bg:bg};
            var pick=function(sel){var e=d.querySelector(sel); return e?getComputedStyle(e).color:null};
            out.body=getComputedStyle(d).color; out.small=pick('.dlg-sub')||pick('small')||pick('.muted'); return out})()""" % box)

        def lum(rgb):
            r, g, b = [int(x) for x in re.findall(r"\d+", rgb)[:3]]
            f = lambda c: (c / 255 / 12.92) if c / 255 <= 0.03928 else (((c / 255) + 0.055) / 1.055) ** 2.4
            return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b)

        ratio = lambda a, b: (max(lum(a), lum(b)) + 0.05) / (min(lum(a), lum(b)) + 0.05)
        self.assertGreaterEqual(ratio(got["body"], got["bg"]), 4.5, f"{scheme}: the words on the box")
        if got["small"]:
            self.assertGreaterEqual(ratio(got["small"], got["bg"]), 4.5, f"{scheme}: the small grey words on the box")
        return lum(got["bg"])

    def inside(self, p, box):
        self.assertTrue(p.js("(function(){var r=document.querySelector('#%s').getBoundingClientRect();"
                             "return r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight&&document.documentElement.scrollWidth<=innerWidth})()" % box),
                        "the box is inside the window, and the page has no sideways scroll")

    def database(self, sql, *args):
        con = sqlite3.connect(str(self.rig.db))
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute(sql, args).fetchall()]
        finally:
            con.close()

    def counts(self):
        return {t: self.database(f"SELECT count(*) AS n FROM {t} WHERE project = 'PUB'")[0]["n"] for t in ("actions", "raid", "decisions")}

    def word_files(self, folder):
        return sorted(p.name for p in Path(folder).iterdir() if p.suffix == ".docx")

    def toast(self, p):
        p.until("!!document.querySelector('.toast .toast-text')", "a message appeared")
        return p.js("(function(){var t=document.querySelector('.toast');return {text:t.querySelector('.toast-text').textContent,kind:t.dataset.kind,undo:!!t.querySelector('[data-undo]')}})()")

    def choose_file(self, p, data, name=NAME):
        """Put a file in the picker as a person would (the browser's own file object), then let the page see the change."""
        p.js("""(function(b64, name){var bin=atob(b64), u=new Uint8Array(bin.length); for(var i=0;i<bin.length;i++)u[i]=bin.charCodeAt(i);
            var dt=new DataTransfer(); dt.items.add(new File([u], name, {type:'application/octet-stream'}));
            var el=document.querySelector('#word-file'); el.files=dt.files; el.dispatchEvent(new Event('change',{bubbles:true}))})(%s, %s)"""
             % (json.dumps(encoded(data)), json.dumps(name)))

    def read_it(self, p, data=None, name=NAME):
        self.choose_file(p, docx(notes_body()) if data is None else data, name)
        p.until("!document.querySelector('[data-read]').disabled", "a chosen file lets Read the file be pressed")
        p.js("document.querySelector('[data-read]').click()")


# ── Export to Word ───────────────────────────────────────────────────────────────

class Export(Screens):
    def test_the_menu_has_export_but_not_import_and_the_tooltip_is_unchanged(self):
        with chrome() as cdp:
            p = self.page(cdp)
            self.menu(p)
            view = self.labels(p)
            self.assertIn("Export to Word", view)
            self.assertEqual(view.index("Export to Word"), view.index("Export to Excel") + 1)
            self.assertNotIn("Import from Word", view, "row 1063: the profile menu no longer offers the import")
            self.assertEqual(p.js("document.querySelector('#profile-btn').title"), "Your menu: Publish, Preview, Export")

    def test_an_export_saves_a_file_and_says_where(self):
        for w in WIDTHS:
            for scheme in SCHEMES:
                with self.subTest(width=w, scheme=scheme), chrome() as cdp:
                    self.start()
                    p = self.page(cdp, w, scheme)
                    self.open_export(p)
                    self.inside(p, "word-export-dialog")
                    text = self.text(p, "word-export-dialog")
                    self.assertIn("Export to Word", text)
                    self.assertIn("Save the Word report", text)
                    self.assertIn("Also copied to the client folder: Harbour Bridge", text)
                    self.assertEqual(p.js("[document.querySelector('#word-client').checked, document.querySelector('#word-client').disabled]"),
                                     [False, False], "To client is unticked every time")
                    self.assertNotIn("The client will see", text)
                    self.colours(p, "word-export-dialog", scheme)
                    self.assertEqual((self.word_files(self.reports), self.rig.rows()), ([], []), "opening writes nothing")
                    p.js("document.querySelector('[data-go]').click()")
                    p.until("document.querySelector('[data-go]').innerText === 'Close'", "it was saved")
                    name = f"PUB-report-{WANTED[len('PUB-report-'):-len('.html')]}.docx"
                    self.assertEqual(self.msg(p), f"Saved “{name}” in “Reports”. It is Publication 1.", "it says what and where")
                    self.assertEqual(self.word_files(self.reports), [name])
                    data = (self.reports / name).read_bytes()
                    self.assertTrue(data.startswith(b"PK"))
                    (row,) = self.rig.rows()
                    self.assertEqual((row["word"], row["local_path"], row["client_path"], row["by_user"]), (1, str(self.reports / name), None, USER))
                    self.assertEqual(self.rig.listing(self.rig.client), [], "nothing went to the client")
                    self.assertEqual(self.focus_is(p), "go", "focus is on Close")
                    p.js("document.querySelector('[data-go]').click()")
                    p.until("!document.querySelector('#word-export-dialog')", "it closed")
                    self.assertEqual(self.focus_is(p), "profile-btn", "focus goes back to the profile circle")
                    self.assertEqual(self.sent, [("export", {"project": "PUB", "to_client": False})])

    def test_to_client_copies_only_when_it_is_ticked(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp)
            self.open_export(p)
            p.js("document.querySelector('#word-client').click()")
            p.until("document.querySelector('[data-go]').innerText === 'Save and send to the client'", "the button says so")
            self.assertIn("The client will see this report.", self.text(p, "word-export-dialog"))
            p.js("document.querySelector('[data-go]').click()")
            p.until("document.querySelector('[data-go]').innerText === 'Close'", "it was saved")
            name = self.word_files(self.reports)[0]
            self.assertEqual(self.rig.listing(self.rig.client), [name], "the copy is in the client folder")
            self.assertEqual((self.rig.client / name).read_bytes(), (self.reports / name).read_bytes())
            self.assertIn("also copied to the client folder", self.msg(p))
            self.assertEqual(self.sent[-1], ("export", {"project": "PUB", "to_client": True}))
            p.js("document.querySelector('[data-go]').click()")
            p.until("!document.querySelector('#word-export-dialog')", "closed")
            self.open_export(p)
            self.assertFalse(p.js("document.querySelector('#word-client').checked"), "reopened: unticked, never remembered")

    def test_after_the_export_is_saved_to_client_can_no_longer_be_ticked(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp)
            self.open_export(p)
            p.js("document.querySelector('[data-go]').click()")
            p.until("document.querySelector('[data-go]').innerText === 'Close'", "it was saved")
            self.assertTrue(p.js("document.querySelector('#word-client').disabled"))
            p.js("document.querySelector('#word-client').click()")
            self.assertFalse(p.js("document.querySelector('#word-client').checked"))
            self.assertNotIn("The client will see this report.", self.text(p, "word-export-dialog"))

    def test_with_no_client_folder_to_client_is_off_and_says_so(self):
        with chrome() as cdp:
            self.start(saved=False)
            p = self.page(cdp)
            self.open_export(p)
            self.assertTrue(p.js("document.querySelector('#word-client').disabled"))
            self.assertIn(NO_FOLDER, self.text(p, "word-export-dialog"))
            self.assertEqual(p.js("document.activeElement.hasAttribute('data-go')"), True, "focus starts on the button")

    def test_a_taken_name_asks_first_and_writes_nothing_until_answered(self):
        for w, scheme in ((1400, "light"), (900, "dark")):
            with self.subTest(width=w, scheme=scheme), chrome() as cdp:
                self.start()
                p = self.page(cdp, w, scheme)
                self.open_export(p)
                p.js("document.querySelector('[data-go]').click()")
                p.until("document.querySelector('[data-go]').innerText === 'Close'", "the first export was saved")
                first = self.word_files(self.reports)[0]
                p.js("document.querySelector('[data-go]').click()")
                p.until("!document.querySelector('#word-export-dialog')", "closed")
                before = (self.word_files(self.reports), len(self.rig.rows()))
                self.open_export(p)
                p.js("document.querySelector('[data-go]').click()")
                p.until("!!document.querySelector('input[name=word-clash]')", "the question was asked")
                text = self.text(p, "word-export-dialog")
                self.assertIn(f"A file called “{first}” is already in “Reports”. The Word report has not been saved yet. Choose Add a number, Replace it or Cancel.", text)
                self.assertIn("The Word file name is taken", text)
                self.assertIn("The old file is replaced by the new one. A copy already in the client folder is kept, and the new one gets a number.", text)
                self.assertEqual(p.js("document.querySelector('[data-go]').innerText"), "Continue")
                self.assertIn("Add a number", text)
                self.assertIn("Replace it", text)
                self.inside(p, "word-export-dialog")
                self.colours(p, "word-export-dialog", scheme)
                self.assertEqual(p.js("document.querySelector('input[name=word-clash]:checked').value"), "number", "Add a number is the default")
                self.assertEqual((self.word_files(self.reports), len(self.rig.rows())), before, "nothing was written by asking")
                self.assertEqual(self.focus_is(p), "INPUT", "focus is on the chosen answer")
                # Replace needs its own confirmation
                p.js("document.querySelector('input[value=overwrite]').click()")
                p.until("!!document.querySelector('#word-confirm')", "the confirmation")
                self.assertTrue(p.js("document.querySelector('[data-go]').disabled"), "Replace cannot be pressed until it is confirmed")
                # Esc is Cancel: nothing written, focus back on the circle
                p.key("Escape", code="Escape", vk=27)
                p.until("!document.querySelector('#word-export-dialog')", "Esc cancels the question")
                self.assertEqual(self.focus_is(p), "profile-btn")
                self.assertEqual((self.word_files(self.reports), len(self.rig.rows())), before)
                # Add a number goes through
                self.open_export(p)
                p.js("document.querySelector('[data-go]').click()")
                p.until("!!document.querySelector('input[name=word-clash]')", "asked again")
                p.js("document.querySelector('[data-go]').click()")
                p.until("document.querySelector('[data-go]').innerText === 'Close'", "saved with a number")
                self.assertEqual(self.word_files(self.reports), sorted([first, first.replace(".docx", " (2).docx")]))
                self.assertIn("(2).docx", self.msg(p))
                self.assertEqual(self.sent[-1][1]["on_clash"], "number")
                p.js("document.querySelector('[data-go]').click()")
                p.until("!document.querySelector('#word-export-dialog')", "closed")
                # Replace, once confirmed, replaces the file and adds no second one
                old = (self.reports / first).read_bytes()
                (self.reports / first).write_bytes(b"an earlier file")
                self.open_export(p)
                p.js("document.querySelector('[data-go]').click()")
                p.until("!!document.querySelector('input[name=word-clash]')", "asked a third time")
                p.js("document.querySelector('input[value=overwrite]').click()")
                p.until("!!document.querySelector('#word-confirm')", "the confirmation")
                p.js("document.querySelector('#word-confirm').click()")
                p.until("!document.querySelector('[data-go]').disabled", "confirmed")
                p.js("document.querySelector('[data-go]').click()")
                p.until("document.querySelector('[data-go]').innerText === 'Close'", "replaced")
                self.assertEqual((self.reports / first).read_bytes(), old, "the old file was replaced by the report")
                self.assertEqual(len(self.word_files(self.reports)), 2)
                self.assertEqual(self.sent[-1][1], {"project": "PUB", "to_client": False, "on_clash": "overwrite", "confirmed": True})

    def test_a_refusal_is_shown_in_the_servers_own_words_and_writes_nothing(self):
        for w, scheme in ((1400, "dark"), (900, "light")):
            with self.subTest(width=w, scheme=scheme), chrome() as cdp:
                self.start()
                self.pick = str(self.rig.data_dir)                      # clark's own data folder is no place for a report
                p = self.page(cdp, w, scheme)
                self.open_export(p)
                p.js("document.querySelector('[data-go]').click()")
                p.until("/inside clark.s own data folder/.test(document.querySelector('.word-msg').innerText)", "the refusal was said")
                self.assertEqual(self.msg(p), "That folder is inside clark's own data folder. Nothing was saved. Press Save again and choose a different folder.")
                self.assertEqual(p.js("document.querySelector('.word-msg').getAttribute('role')"), "alert")
                self.assertNotRegex(self.msg(p), JARGON)
                self.assertEqual((self.word_files(self.rig.data_dir), self.word_files(self.reports), self.rig.rows()), ([], [], []))
                self.assertFalse(p.js("document.querySelector('[data-go]').disabled"), "the box is still usable")
                self.assertEqual(p.js("document.querySelector('.word-msg .error') !== null"), True)

    def test_busy_is_said_in_words_and_the_buttons_are_off(self):
        with chrome() as cdp:
            self.start()
            self.gate = threading.Event()
            self.addCleanup(self.gate.set)
            p = self.page(cdp)
            self.open_export(p)
            p.js("document.querySelector('[data-go]').click()")
            p.until("/Saving the Word report/.test(document.querySelector('.word-msg').innerText)", "it says it is saving")
            self.assertIn("If a window asks where to save it, choose a folder there.", self.msg(p))
            self.assertEqual(p.js("document.querySelector('#word-export-dialog').getAttribute('aria-busy')"), "true")
            self.assertTrue(p.js("document.querySelector('[data-go]').disabled && document.querySelector('[data-cancel]').disabled && document.querySelector('#word-client').disabled"))
            p.key("Escape", code="Escape", vk=27)
            self.assertTrue(p.js("!!document.querySelector('#word-export-dialog')"), "Esc does not close it while it is saving")
            self.gate.set()
            p.until("document.querySelector('[data-go]').innerText === 'Close'", "it finished")
            self.assertEqual(p.js("document.querySelector('#word-export-dialog').getAttribute('aria-busy')"), "false")
            self.assertEqual(self.asked, ["Choose the folder for the Word report"], "the folder window was asked for once")

    def test_a_second_esc_while_saving_does_not_lose_the_box(self):
        with chrome() as cdp:
            self.start()
            self.gate = threading.Event()
            self.addCleanup(self.gate.set)
            p = self.page(cdp)
            self.open_export(p)
            p.js("document.querySelector('[data-go]').click()")
            p.until("/Saving the Word report/.test(document.querySelector('.word-msg').innerText)", "it says it is saving")
            p.key("Escape", code="Escape", vk=27)
            p.key("Escape", code="Escape", vk=27)
            p.js("(function () { var d = document.querySelector('#word-export-dialog'); if (d.open) d.close(); })()")    # what Chrome does to a modal on a second Esc with no click between, whatever onCancel says
            p.until("document.querySelector('#word-export-dialog') !== null", "the box is still wanted")
            p.until("document.querySelector('#word-export-dialog') && document.querySelector('#word-export-dialog').open", "the box is shown again")
            self.gate.set()
            p.until("document.querySelector('[data-go]').innerText === 'Close'", "it finished")
            self.assertTrue(p.js("document.querySelector('#word-export-dialog').open"), "the result is shown")

    def test_the_keyboard(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp)
            self.menu(p)
            p.js("document.querySelector('#profile-menu [data-kind=word-export]').focus()")
            p.key("Enter", code="Enter", vk=13)
            p.until("!!document.querySelector('#word-export-dialog[open]')", "Enter on the entry opened the box")
            p.until("document.activeElement && document.activeElement.id === 'word-client'", "focus starts on the To client tick")
            p.key(" ", code="Space", vk=32)
            p.until("document.querySelector('#word-client').checked", "Space ticks it")
            p.key("Tab", code="Tab", vk=9)
            self.assertTrue(p.js("document.activeElement.hasAttribute('data-cancel')"), "Tab goes to Cancel, then to the button")
            p.key("Tab", code="Tab", vk=9)
            self.assertTrue(p.js("document.activeElement.hasAttribute('data-go')"))
            p.key("Escape", code="Escape", vk=27)
            p.until("!document.querySelector('#word-export-dialog')", "Esc cancels")
            self.assertEqual(self.focus_is(p), "profile-btn", "focus returns to the circle")
            self.assertEqual((self.word_files(self.reports), self.rig.rows(), self.sent), ([], [], []), "Esc exported nothing")


# ── Also a Word document, in the Publish box ─────────────────────────────────────────────────

class WordToo(Screens):
    def publish_with(self, p, client=False, word=True):
        p.open_publish()
        if client:
            p.js("document.querySelector('#pub-client').click()")
        if word:
            p.js("document.querySelector('#pub-word').click()")
        p.go()

    def test_the_tick_is_in_the_box_and_is_unticked_every_time(self):
        for w, scheme in ((1400, "light"), (900, "dark")):
            with self.subTest(width=w, scheme=scheme), chrome() as cdp:
                self.start()
                p = self.page(cdp, w, scheme, standard=True)
                p.open_publish()
                text = p.dialog_text()
                self.assertIn("Also a Word document", text)
                self.assertIn("A Word copy of the report, saved in the folder last used for this project.", text)
                self.assertEqual(p.js("[document.querySelector('#pub-word').checked, document.querySelector('#pub-word').disabled]"), [False, False])
                self.inside(p, "publish-dialog")
                self.colours(p, "publish-dialog", scheme)
                p.js("document.querySelector('#pub-word').click()")
                p.js("document.querySelector('#pub-client').click()")
                self.assertIn("The client will see this page and the Word report.", p.dialog_text())
                p.js("document.querySelector('[data-cancel]').click()")
                p.until("!document.querySelector('#publish-dialog')", "closed")
                p.open_publish()
                self.assertFalse(p.js("document.querySelector('#pub-word').checked"), "reopened: unticked, never remembered")
                self.assertEqual(p.js("Object.keys(localStorage).concat(Object.keys(sessionStorage)).filter((k) => k !== 'clark.lastProject').length"), 0)

    def test_ticked_it_saves_the_word_report_beside_the_web_page_and_says_both(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp)
            self.publish_with(p)
            p.until("/^Published/.test(document.querySelector('[data-go]').innerText)", "both were saved")
            said = p.message()
            self.assertIn("PUB-report-2026-10-23", said)
            self.assertIn(word_route.SAVED.format(name="PUB-report-2026-10-23.docx", folder="“Local”"), said, "the route's own entry, not a match on its words")
            self.assertEqual(self.word_files(self.rig.local), ["PUB-report-2026-10-23.docx"], "beside the web page")
            self.assertTrue((self.rig.local / "chosen.html").exists())
            self.assertEqual(sorted(r["word"] for r in self.rig.rows()), [0, 1], "one row for the web page, one for the Word file")
            self.assertEqual(self.sent, [("export", {"project": "PUB", "to_client": False})], "the Word report goes by the one Word route")
            self.assertEqual(self.rig.listing(self.rig.client), [])

    def test_with_to_client_the_word_copy_goes_to_the_client_folder_too(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp)
            self.publish_with(p, client=True)
            p.until("/^Published/.test(document.querySelector('[data-go]').innerText)", "both were saved")
            self.assertEqual(self.rig.listing(self.rig.client), sorted([WANTED, "PUB-report-2026-10-23.docx"]))
            self.assertEqual(self.sent, [("export", {"project": "PUB", "to_client": True})])

    def test_unticked_it_makes_no_word_file_and_asks_the_word_route_nothing(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp)
            self.publish_with(p, word=False)
            p.until("/^Published/.test(document.querySelector('[data-go]').innerText)", "published")
            self.assertEqual(self.word_files(self.rig.local), [])
            self.assertEqual((self.sent, [r["word"] for r in self.rig.rows()]), ([], [0]))

    def test_busy_says_which_step_it_is_on(self):
        with chrome() as cdp:
            self.start()
            self.gate = threading.Event()
            self.addCleanup(self.gate.set)
            p = self.page(cdp)
            # the folder window only opens when there is no folder; publishing first records one, so hold the Word route itself
            held = self.rig.httpd.word_export

            def slow(req):
                self.gate.wait(20)
                return held(req)
            self.rig.httpd.word_export = slow
            self.publish_with(p)
            p.until("/Saving the Word report/.test(document.querySelector('#pub-msg').innerText)", "it says it is on the Word step")
            self.assertTrue(p.js("document.querySelector('[data-go]').disabled && document.querySelector('#pub-word').disabled"))
            self.assertTrue((self.rig.local / "chosen.html").exists(), "the web page was already published")
            self.gate.set()
            p.until("/^Published/.test(document.querySelector('[data-go]').innerText)", "both done")

    def test_a_taken_word_name_asks_and_cancel_leaves_the_published_page_published(self):
        with chrome() as cdp:
            self.start()
            (self.rig.local / "PUB-report-2026-10-23.docx").write_bytes(b"an earlier file")
            p = self.page(cdp)
            self.publish_with(p)
            p.until("!!document.querySelector('input[name=word-clash]')", "the question about the Word file was asked")
            self.assertIn("The Word file name is taken", p.dialog_text())
            self.assertIn("The web page is published.", p.dialog_text())
            self.assertIn("The Word report has not been saved yet.", p.dialog_text())
            self.assertEqual(p.js("document.querySelector('[data-go]').innerText"), "Continue")
            self.assertIn("Add a number", p.dialog_text())
            self.assertTrue((self.rig.local / "chosen.html").exists(), "the web page is published already")
            self.assertEqual((self.rig.local / "PUB-report-2026-10-23.docx").read_bytes(), b"an earlier file", "the Word file is untouched")
            p.js("document.querySelector('[data-cancel]').click()")
            p.until("/^Published/.test(document.querySelector('[data-go]').innerText)", "it ended in the box, not closed")
            self.assertIn("The Word report was not saved, because you cancelled.", p.message())
            self.assertIn("Published", p.message() + p.dialog_text())
            p.js("document.querySelector('[data-go]').click()")
            p.until("!document.querySelector('#publish-dialog')", "closed")
            self.assertEqual(self.focus_is(p), "profile-btn")

    def test_a_taken_word_name_is_answered_with_a_number(self):
        with chrome() as cdp:
            self.start()
            (self.rig.local / "PUB-report-2026-10-23.docx").write_bytes(b"an earlier file")
            p = self.page(cdp)
            self.publish_with(p)
            p.until("!!document.querySelector('input[name=word-clash]')", "asked")
            p.go()
            p.until("/^Published/.test(document.querySelector('[data-go]').innerText)", "saved with a number")
            self.assertEqual(self.word_files(self.rig.local), ["PUB-report-2026-10-23 (2).docx", "PUB-report-2026-10-23.docx"])
            self.assertEqual(self.sent[-1][1]["on_clash"], "number")


# ── Import from Word ─────────────────────────────────────────────────────────────

class Import(Screens):
    def test_the_entry_and_the_box_are_there_without_edit_mode(self):
        # row 826: View has the entry and opens the box; Edit is the same; the tooltip is unchanged
        for w in WIDTHS:
            for scheme in SCHEMES:
                with self.subTest(width=w, scheme=scheme), chrome() as cdp:
                    p = self.page(cdp, w, scheme)
                    self.menu(p)
                    labels = self.labels(p)
                    self.assertNotIn("Import from Word", labels, "row 1063")
                    self.assertEqual(p.js("document.querySelector('#profile-btn').title"), "Your menu: Publish, Preview, Export")
                    p.key("Escape", code="Escape", vk=27)
                    self.assertEqual(p.js("document.querySelector('[data-mode=view]').getAttribute('aria-pressed')"), "true")
                    self.open_import(p)
                    self.inside(p, "word-import-dialog")
                    self.assertTrue(p.js("!!document.querySelector('#word-file')"))

    def test_settings_has_the_import_and_no_view_edit_pill(self):
        for w in WIDTHS:
            for scheme in SCHEMES:
                with self.subTest(width=w, scheme=scheme), chrome() as cdp:
                    p = self.page(cdp, w, scheme)
                    p.js("document.querySelector('#profile-btn').click()")      # row 976: Settings is no tab; the profile circle's menu opens it
                    p.until("!!document.querySelector('#profile-menu')", "the profile menu")
                    p.js("document.querySelector('#profile-menu [data-kind=settings], #profile-menu [data-kind=who]').click()")
                    p.until("document.querySelector('h1') && document.querySelector('h1').textContent === 'Settings'", "Settings")
                    self.assertEqual(p.js("document.querySelectorAll('.top [data-mode]').length"), 0, "no View | Edit on Settings")
                    self.open_import(p)
                    self.inside(p, "word-import-dialog")

    def test_it_shows_what_it_read_before_anything_is_added_then_adds_only_what_is_chosen_with_one_undo(self):
        for w in WIDTHS:
            for scheme in SCHEMES:
                with self.subTest(width=w, scheme=scheme), chrome() as cdp:
                    self.start()
                    p = self.page(cdp, w, scheme, edit=True)
                    before = self.counts()
                    self.open_import(p)
                    self.inside(p, "word-import-dialog")
                    self.assertEqual(self.focus_is(p), "word-file", "focus starts on the file picker")
                    self.assertIn("Choose a Word file of up to 25 MB.", self.text(p, "word-import-dialog"))
                    self.assertIn("The rows are shown to the client until you hide them with the eye.", self.text(p, "word-import-dialog"))
                    self.assertTrue(p.js("document.querySelector('[data-read]').disabled"), "Read the file waits for a file")
                    self.colours(p, "word-import-dialog", scheme)
                    self.read_it(p)
                    # the preview: what was read, with nothing added
                    p.until("!!document.querySelector('#word-import-dialog [data-add]')", "the preview is shown")
                    text = self.text(p, "word-import-dialog")
                    self.assertIn("4 new items found in week notes.docx. Nothing is added until you choose.", text)
                    self.assertEqual(p.js("document.querySelectorAll('.wi-item input').length"), 4)
                    self.assertEqual(p.js("[].map.call(document.querySelectorAll('.wi-item'), function(e){return e.innerText.split('.')[0]})"), ["1", "2", "3", "4"])
                    self.assertIn("New action", text)
                    self.assertIn("Chase the supplier", text)
                    self.assertIn("Shown to the client unless you hide it with the eye.", text)
                    self.assertEqual(p.js("document.querySelector('#word-import-dialog [data-add]').innerText"), "Add 4 items")
                    self.assertEqual(self.counts(), before, "reading adds nothing")
                    self.assertEqual([k for k, _ in self.sent], ["import"])
                    self.assertEqual(self.sent[0][1]["op"], "check")
                    self.inside(p, "word-import-dialog")
                    self.colours(p, "word-import-dialog", scheme)
                    self.assertTrue(p.js("document.activeElement.hasAttribute('data-add')"), "focus is on Add")
                    # choose: untick items 2 and 4 by their boxes
                    p.js("document.querySelector('.wi-item input[data-n=\"2\"]').click()")
                    p.js("document.querySelector('.wi-item input[data-n=\"4\"]').click()")
                    p.until("document.querySelector('#word-import-dialog [data-add]').innerText === 'Add 2 items'", "the button follows the ticks")
                    p.js("document.querySelector('[data-all=off]').click()")
                    p.until("document.querySelector('#word-import-dialog [data-add]').disabled && document.querySelector('#word-import-dialog [data-add]').innerText === 'Add items'", "nothing ticked: nothing to add")
                    p.js("document.querySelector('[data-all=on]').click()")
                    p.until("document.querySelector('#word-import-dialog [data-add]').innerText === 'Add 4 items'", "all ticked again")
                    p.js("document.querySelector('.wi-item input[data-n=\"2\"]').click()")
                    p.js("document.querySelector('.wi-item input[data-n=\"4\"]').click()")
                    p.until("document.querySelector('#word-import-dialog [data-add]').innerText === 'Add 2 items'", "two ticked")
                    self.assertEqual(self.counts(), before, "ticking adds nothing")
                    self.assertEqual([k for k, _ in self.sent], ["import"], "no second request before the choice")
                    p.js("document.querySelector('#word-import-dialog [data-add]').click()")
                    p.until("!document.querySelector('#word-import-dialog')", "it added the two and closed")
                    self.assertEqual(self.focus_is(p), "profile-btn")
                    self.assertEqual(self.sent[1], ("import", {"op": "apply", "project": "PUB", "plan": self.sent[1][1]["plan"], "accept": [1, 3]}))
                    after = self.counts()
                    self.assertEqual((after["actions"] - before["actions"], after["raid"] - before["raid"], after["decisions"] - before["decisions"]), (1, 1, 0))
                    new = self.database("SELECT client_visible, source FROM actions WHERE project = 'PUB' AND description = 'Draft the brief'")
                    self.assertEqual(new, [], "an item that was not ticked was not added")
                    chosen = self.database("SELECT client_visible, source FROM actions WHERE project = 'PUB' AND description = 'Chase the supplier'")
                    self.assertEqual([r["client_visible"] for r in chosen], [1], "shown to the client until hidden")
                    steps = self.database("SELECT count(DISTINCT apply_id) AS n FROM change_log WHERE via = 'word'")
                    self.assertEqual(steps[0]["n"], 1, "one step")
                    # the toast, with Undo
                    t = self.toast(p)
                    self.assertEqual(t["kind"], "done")
                    self.assertTrue(t["undo"])
                    self.assertIn("Added 2 new items from week notes.docx. They are shown to the client until you hide them with the eye. Press Undo to take them all back.", t["text"])
                    p.js("document.querySelector('.toast [data-undo]').click()")
                    p.until("/Undone/.test(document.querySelector('.toast .toast-text').textContent)", "the undo was said")
                    self.assertEqual(self.counts(), before, "one Undo takes the whole import back")
                    self.assertEqual(self.sent[-1], ("import", {"op": "undo", "project": "PUB", "apply_id": self.sent[-1][1]["apply_id"]}))
                    self.assertIn("Undone. 2 items from the Word import were removed.", p.js("document.querySelector('.toast .toast-text').textContent"))

    def test_accept_all_is_sent_as_all_and_the_work_items_show_the_new_ones(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp, edit=True)
            before = self.counts()
            self.open_import(p)
            self.read_it(p)
            self.preview_ready(p)
            p.key("Enter", code="Enter", vk=13)                          # Enter in the box is the Add button
            self.dialog_closed(p, "added")
            self.assertEqual(self.sent[1][1]["accept"], "all")
            after = self.counts()
            self.assertEqual((after["actions"] - before["actions"], after["raid"] - before["raid"], after["decisions"] - before["decisions"]), (2, 1, 1))
            p.js("document.querySelector('.toast [data-undo]').click()")
            p.until("/Undone/.test(document.querySelector('.toast .toast-text').textContent)", "undone")
            self.assertEqual(self.counts(), before)

    def test_enter_before_focus_is_on_add_adds_nothing_and_preview_ready_waits_for_the_focus(self):
        """Row 1718: the cause of the CI failure. Enter does nothing while focus is off Add (the page moves it there after the plan renders), so the tests wait for that focus.
        Mutant: preview_ready drops its focus wait, or the page stops focusing Add: red."""
        with chrome() as cdp:
            self.start()
            p = self.page(cdp, edit=True)
            self.open_import(p)
            self.read_it(p)
            self.preview_ready(p)
            p.js("document.activeElement.blur()")
            self.assertFalse(p.js("document.activeElement.hasAttribute('data-add')"), "focus is off Add")
            p.key("Enter", code="Enter", vk=13)
            self.assertTrue(p.js("!!document.querySelector('#word-import-dialog [data-add]')"), "Enter with focus off Add leaves the preview open")
            self.assertEqual(len(self.sent), 1, "and sends nothing to add")
            p.js("document.querySelector('#word-import-dialog [data-add]').focus()")
            p.key("Enter", code="Enter", vk=13)
            self.dialog_closed(p, "added once focus is on Add")

    def test_dialog_state_helper_adds_no_wait_and_no_skip(self):
        class Fake:
            def __init__(self, state):
                self.state, self.reads = state, 0

            def js(self, expr):
                self.reads += 1
                return self.state

        slept = []
        with mock.patch("time.sleep", slept.append):
            gone = Fake("")
            self.dialog_closed(gone, "added")
            self.assertEqual((gone.reads, slept), (1, []), "a closed box costs one read and no wait")
            with self.assertRaises(AssertionError) as e:
                self.dialog_closed(Fake("dialog text: Add 4 items"), "added", seconds=0.01)
        said = str(e.exception)
        self.assertIn("added", said, "the message names the missing condition")
        self.assertIn("still open", said)
        self.assertIn("dialog text: Add 4 items", said, "the message holds the box's state")
        src = inspect.getsource(Screens.dialog_closed) + inspect.getsource(Screens.dialog_state)
        self.assertNotRegex(src, r"skip|time\.sleep")

    def test_closing_the_preview_adds_nothing_and_the_same_file_can_be_read_again(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp, edit=True)
            before = self.counts()
            self.open_import(p)
            self.read_it(p)
            p.until("!!document.querySelector('#word-import-dialog [data-add]')", "the preview")
            p.js("document.querySelector('[data-cancel]').click()")
            p.until("!document.querySelector('#word-import-dialog')", "Cancel closed it")
            self.assertEqual(self.focus_is(p), "profile-btn")
            self.open_import(p)
            self.read_it(p)
            p.until("!!document.querySelector('#word-import-dialog [data-add]')", "the preview again")
            p.key("Escape", code="Escape", vk=27)
            p.until("!document.querySelector('#word-import-dialog')", "Esc closed it")
            self.assertEqual(self.counts(), before, "closing is not a choice to add")
            self.assertNotIn("apply", [r["op"] for k, r in self.sent if k == "import"], "the page never asked to add")
            self.assertEqual(self.database("SELECT count(*) AS n FROM change_log WHERE via = 'word'")[0]["n"], 0)

    def test_a_file_that_is_not_a_word_file_is_refused_in_words_and_nothing_is_added(self):
        for w, scheme in ((1400, "light"), (900, "dark")):
            with self.subTest(width=w, scheme=scheme), chrome() as cdp:
                self.start()
                p = self.page(cdp, w, scheme, edit=True)
                before = self.counts()
                self.open_import(p)
                self.read_it(p, b"this is only some plain text, not a Word file at all", "notes.docx")
                p.until("!!document.querySelector('.word-msg .error')", "the refusal was shown")
                said = self.msg(p)
                self.assertIn("notes.docx", said)
                self.assertNotRegex(said, JARGON)
                self.assertEqual(p.js("document.querySelector('.word-msg').getAttribute('role')"), "alert")
                self.assertFalse(p.js("!!document.querySelector('#word-import-dialog [data-add]')"), "no preview, nothing to add")
                self.assertTrue(p.js("document.querySelector('[data-read]').disabled"), "choose another file to go on")
                self.assertEqual(self.counts(), before)
                self.assertEqual(self.sent[-1][1]["op"], "check")
                self.inside(p, "word-import-dialog")
                self.colours(p, "word-import-dialog", scheme)

    def test_choosing_the_same_file_again_after_it_was_refused_lets_Read_the_file_be_pressed(self):     # LOW (#432)
        """A browser fires no change when the file chosen is the one the picker already holds, so the page must empty the picker."""
        def choose_as_a_browser_does(p, data, name):
            fired = p.js("""(function(b64, name){var el=document.querySelector('#word-file'), held=el.files.length>0;
                var bin=atob(b64), u=new Uint8Array(bin.length); for(var i=0;i<bin.length;i++)u[i]=bin.charCodeAt(i);
                var dt=new DataTransfer(); dt.items.add(new File([u], name, {type:'application/octet-stream'})); el.files=dt.files;
                if(!held) el.dispatchEvent(new Event('change',{bubbles:true})); return !held})(%s, %s)""" % (json.dumps(encoded(data)), json.dumps(name)))
            return fired
        notes = b"this is only some plain text, not a Word file at all"
        with chrome() as cdp:
            self.start()
            p = self.page(cdp, edit=True)
            self.open_import(p)
            self.assertTrue(choose_as_a_browser_does(p, notes, "notes.docx"), "the first choice is a change")
            p.until("!document.querySelector('[data-read]').disabled", "the file was accepted by the page")
            p.js("document.querySelector('[data-read]').click()")
            p.until("!!document.querySelector('.word-msg .error')", "the file could not be read, so it was refused in words")
            self.assertTrue(p.js("document.querySelector('[data-read]').disabled"), "Read the file waits for a file")
            self.assertEqual(p.js("document.querySelector('#word-file').files.length"), 0, "the picker was emptied")
            self.assertTrue(choose_as_a_browser_does(p, notes, "notes.docx"), "the same file again is a change")
            p.until("!document.querySelector('[data-read]').disabled", "Read the file is on the second time")

    def test_a_file_over_the_limit_is_refused_in_words_before_it_is_sent(self):
        for w, scheme in ((1400, "dark"), (900, "light")):
            with self.subTest(width=w, scheme=scheme), chrome() as cdp:
                self.start()
                p = self.page(cdp, w, scheme, edit=True)
                self.open_import(p)
                p.js("""(function(){var dt=new DataTransfer(); dt.items.add(new File([new ArrayBuffer(26*1024*1024)], 'big report.docx'));
                    var el=document.querySelector('#word-file'); el.files=dt.files; el.dispatchEvent(new Event('change',{bubbles:true}))})()""")
                p.until("!!document.querySelector('.word-msg .error')", "the refusal was shown")
                self.assertEqual(self.msg(p), "big report.docx is bigger than the 25 MB that clark can open. Save a smaller copy (for example without big pictures), then choose it again. Nothing was added.")
                self.assertTrue(p.js("document.querySelector('[data-read]').disabled"), "it cannot be read")
                self.assertEqual(self.sent, [], "nothing was sent: the page refused it")
                self.inside(p, "word-import-dialog")

    def test_a_file_that_is_not_named_as_a_word_file_is_refused_before_it_is_sent(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp, edit=True)
            self.open_import(p)
            self.choose_file(p, b"%PDF-1.4 not Word at all", "plan.pdf")
            p.until("!!document.querySelector('.word-msg .error')", "the refusal was shown")
            self.assertEqual(self.msg(p), "plan.pdf is not a Word file. Choose a Word file.")
            self.assertTrue(p.js("document.querySelector('[data-read]').disabled"), "it cannot be read")
            self.assertEqual(self.sent, [], "nothing was sent: the page refused it")

    def test_a_file_whose_items_were_all_added_before_says_so(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp, edit=True)
            self.open_import(p)
            self.read_it(p)
            self.preview_ready(p)
            p.key("Enter", code="Enter", vk=13)
            p.until("!document.querySelector('#word-import-dialog')", "added")
            self.open_import(p)
            self.read_it(p)
            p.until("!!document.querySelector('#word-count')", "the answer")
            text = self.text(p, "word-import-dialog")
            self.assertIn("Everything in week notes.docx has been added before, so there is nothing new to add.", text)
            self.assertNotIn("Put actions, risks, issues or decisions under a heading", text, "the advice to add headings is wrong here")
            self.assertEqual(p.js("document.querySelector('[data-cancel]').innerText"), "Close")

    def test_both_boxes_are_modal_and_their_message_areas_have_ids_of_their_own(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp, edit=True)
            self.open_export(p)
            self.assertEqual(p.js("document.querySelector('#word-export-dialog').getAttribute('aria-modal')"), "true")
            self.assertEqual(p.js("document.querySelectorAll('#word-export-msg').length"), 1)
            p.js("document.querySelector('[data-cancel]').click()")
            p.until("!document.querySelector('#word-export-dialog')", "closed")
            self.open_import(p)
            self.assertEqual(p.js("document.querySelector('#word-import-dialog').getAttribute('aria-modal')"), "true")
            self.assertEqual(p.js("document.querySelectorAll('#word-import-msg').length"), 1)

    def test_a_file_with_nothing_new_says_so_and_offers_only_close(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp, edit=True)
            self.open_import(p)
            from test_docx_read import P
            self.read_it(p, docx(P("Weekly notes", style="Heading1") + P("Just some words")))
            p.until("!!document.querySelector('#word-count')", "the answer")
            text = self.text(p, "word-import-dialog")
            said = "Nothing new was found in week notes.docx. Put actions, risks, issues or decisions under a heading with that name, then choose the file again."
            self.assertIn(said, text)
            self.assertEqual(text.count("Nothing new was found"), 1, "said once, not as a heading and again as a note")
            self.assertFalse(p.js("!!document.querySelector('#word-import-dialog [data-add]')"), "nothing to add")
            self.assertEqual(p.js("document.querySelector('[data-cancel]').innerText"), "Close")
            self.assertEqual(self.sent[-1][1]["op"], "check")
            self.assertEqual(self.database("SELECT count(*) AS n FROM change_log WHERE via = 'word'")[0]["n"], 0)

    def test_busy_is_said_in_words(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp, edit=True)
            held = self.rig.httpd.word_import
            self.gate = threading.Event()
            self.addCleanup(self.gate.set)

            def slow(req):
                if req.get("op") == "check":
                    self.gate.wait(20)
                return held(req)
            self.rig.httpd.word_import = slow
            self.open_import(p)
            self.read_it(p)
            p.until("/Reading the file/.test(document.querySelector('.word-msg').innerText)", "it says it is reading")
            self.assertEqual(p.js("document.querySelector('#word-import-dialog').getAttribute('aria-busy')"), "true")
            self.assertTrue(p.js("document.querySelector('[data-read]').disabled && document.querySelector('[data-cancel]').disabled && document.querySelector('#word-file').disabled"))
            p.key("Escape", code="Escape", vk=27)
            self.assertTrue(p.js("!!document.querySelector('#word-import-dialog')"), "Esc does not close it while it reads")
            self.gate.set()
            p.until("!!document.querySelector('#word-import-dialog [data-add]')", "the preview")
            self.assertEqual(p.js("document.querySelector('#word-import-dialog').getAttribute('aria-busy')"), "false")

    def test_a_plan_that_has_gone_is_said_and_the_file_is_asked_for_again(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp, edit=True)
            before = self.counts()
            self.open_import(p)
            self.read_it(p)
            p.until("!!document.querySelector('#word-import-dialog [data-add]')", "the preview")
            word_route.PLANS.clear()                                     # the server forgot it (it waits 30 minutes)
            p.js("document.querySelector('#word-import-dialog [data-add]').click()")
            p.until("!!document.querySelector('#word-file') && !!document.querySelector('.word-msg .error')", "back to the file, with the words")
            self.assertEqual(self.msg(p), word_route.EXPIRED)
            self.assertEqual(self.counts(), before)

    def test_the_keyboard(self):
        with chrome() as cdp:
            self.start()
            p = self.page(cdp, edit=True)
            p.js("document.querySelector('#profile-btn').focus()")      # row 1063: no menu entry; the box opens from where the person was (the circle)
            p.js("window.clarkPage.openWordImport()")
            p.until("!!document.querySelector('#word-import-dialog[open]')", "the box opened")
            p.until("document.activeElement && document.activeElement.id === 'word-file'", "focus starts on the picker")
            self.assertTrue(p.js("document.querySelector('#word-file').tagName === 'INPUT' && document.querySelector('#word-file').type === 'file'"), "a real file input")
            p.key("Tab", code="Tab", vk=9)
            self.assertTrue(p.js("document.activeElement.hasAttribute('data-cancel')"), "Tab goes on to Cancel (Read the file waits for a file)")
            p.key("Escape", code="Escape", vk=27)
            p.until("!document.querySelector('#word-import-dialog')", "Esc cancels")
            self.assertEqual(self.focus_is(p), "profile-btn")
            self.open_import(p)
            self.read_it(p)
            self.preview_ready(p)
            p.js("document.querySelector('.wi-item input[data-n=\"1\"]').focus()")
            p.key(" ", code="Space", vk=32)
            p.until("document.querySelector('#word-import-dialog [data-add]').innerText === 'Add 3 items'", "Space unticks an item")


# ── View and the published file have none of it ─────────────────────────────────────

class NotInView(unittest.TestCase):
    def test_the_published_page_has_none_of_the_new_strings_or_code(self):
        view = (SRC / "clark" / "page" / "page-view.html").read_text(encoding="utf-8")
        for never in NEW_STRINGS + ("wordApi", "wordState", "changeWord", "wordSteps"):
            self.assertNotIn(never, view, never)

    def test_the_served_page_has_them(self):
        served = page.PAGE.read_text(encoding="utf-8")
        for need in ("/api/word-export", "/api/word-import", "Export to Word", "Import from Word", "Also a Word document", "word-export-dialog", "word-import-dialog"):
            self.assertIn(need, served, need)

    def test_no_file_outside_edit_names_the_word_routes(self):
        named = [str(f.relative_to(PAGE_SRC)) for f in PAGE_SRC.rglob("*") if f.suffix in (".js", ".jsx") and "/api/word-" in f.read_text(encoding="utf-8")]
        self.assertEqual(named, ["edit/wordApi.js"], "one file names them, and it is in edit/")
        for f in PAGE_SRC.rglob("*"):
            if f.suffix in (".js", ".jsx") and "edit" not in f.parts and f.name not in ("changes.js",):
                self.assertNotIn("wordApi", f.read_text(encoding="utf-8"), str(f))

    def test_a_published_file_holds_none_of_it(self):
        from test_publish_route import Rig as PublishRig

        class Case(unittest.TestCase):
            def runTest(self):
                pass
        case = Case()
        rig = PublishRig(case)
        try:
            status, got = rig.publish()
            self.assertEqual((status, got["ok"]), (200, True), got)
            published = (rig.local / "chosen.html").read_text(encoding="utf-8")
            for never in NEW_STRINGS:
                self.assertNotIn(never, published, never)
        finally:
            case.doCleanups()


# ── The words ────────────────────────────────────────────────────────────────────────

SOURCES = ("Word.jsx", "WordClash.jsx", "wordApi.js", "wordState.js")
QUOTED = re.compile(r'"((?:[^"\\\n]|\\.)+)"|`((?:[^`\\\n]|\\.)+)`')


def person_words():
    """Every sentence a person can read in the Word screens: the strings in their source, and the text in their JSX."""
    out = []
    for name in SOURCES:
        text = (PAGE_SRC / "edit" / name).read_text(encoding="utf-8")
        text = re.sub(r"^\s*//.*$", "", text, flags=re.M)
        for m in QUOTED.finditer(text):
            s = m.group(1) or m.group(2)
            if re.search(r"[A-Za-z]{3,}\s+[A-Za-z]{2,}", s) and not re.search(r"[#.\[\]=>:_]{2}|^(\s|[.#]|/api|document|[a-z-]+:)|querySelector|\bclass\b", s):
                out.append((name, s))
        out += [(name, t.strip()) for t in re.findall(r">([^<>{}]*[A-Za-z]{3,}[^<>{}]*)<", text)]
    return out


THINGS = {"Word", "Excel", "Edit", "Settings", "To", "MB", "Add", "Replace", "Cancel", "Close", "Undo", "OK"}      # the names of things on the page that a sentence may carry in capitals


class Words(unittest.TestCase):
    def test_there_are_words_to_read(self):
        got = [s for _, s in person_words()]
        for need in ("Export to Word", "Read the file", "Replace it", "Saving the Word report…", "Import from Word"):
            self.assertTrue(any(need in s for s in got), need)

    def test_none_starts_with_the_product_name_names_a_person_or_a_date_or_has_jargon(self):
        for name, s in person_words():
            s = re.sub(r"\$\{[^}]*\}", "x", s)
            self.assertNotRegex(s, r"^clark\b", f"{name}: {s!r} starts with the product name")
            self.assertNotRegex(s, r"(?:[.!?]\s+)clark\s+[A-Z]", f"{name}: {s!r} starts a sentence with the product name")
            self.assertNotRegex(s, JARGON, f"{name}: {s!r}")
            self.assertNotIn("!", s, f"{name}: {s!r}")
            self.assertNotRegex(s, r"\b\d{4}-\d\d-\d\d\b|\b\d\d-\d\d-\d{4}\b", f"{name}: {s!r} holds a date")
            inside = re.sub(r"(^|[.!?…]\s+)[A-Z][A-Za-z]*", " ", s)           # the first word of each sentence may be capital; any other must be a name of a thing
            self.assertEqual([w for w in re.findall(r"\b[A-Z][A-Za-z]*\b", inside) if w not in THINGS], [], f"{name}: {s!r} has a capital word that is not a name of a thing on the page")
            self.assertNotRegex(s, r"\bclark\b.*\bclark\b.*\bclark\b")

    def test_the_ids_in_the_word_boxes_are_each_used_once_and_both_boxes_say_they_are_modal(self):
        src = (PAGE_SRC / "edit" / "Word.jsx").read_text(encoding="utf-8")
        ids = re.findall(r'\bid="([^"]+)"', src)
        self.assertEqual(sorted(i for i in set(ids) if ids.count(i) > 1), [], "an id is used twice")
        self.assertEqual(src.count('aria-modal="true"'), 2)

    def test_the_help_lines_about_the_word_copy_say_you_are_asked_and_that_the_client_copy_is_never_replaced(self):
        help_text = (PAGE_SRC / "help" / "helpContent.json").read_text(encoding="utf-8")
        self.assertIn("you are asked whether to add a number or replace it", help_text)
        self.assertNotIn("clark asks whether to add a number or replace it", help_text)
        self.assertIn("A copy already in the client folder is never replaced", help_text)
        self.assertNotIn("a Word copy beside the web page", help_text)

    def test_every_refusal_the_page_makes_for_itself_says_what_to_do_next(self):
        from re import search
        src = (PAGE_SRC / "edit" / "wordState.js").read_text(encoding="utf-8") + (PAGE_SRC / "edit" / "wordApi.js").read_text(encoding="utf-8")
        for const in ("READ_FAILED", "ADD_FAILED", "EXPORT_FAILED", "EMPTY", "UNREADABLE"):
            m = search(const + r' = "([^"]+)"', src)
            self.assertTrue(m, const)
            self.assertRegex(m.group(1), r"(Choose|Try|Check|Look|Reload|restart|again)", f"{const} says what to do")
            self.assertNotRegex(m.group(1), JARGON)
        self.assertIn("Save a smaller copy (for example without big pictures), then choose it again. Nothing was added.", src, "the over-size words are the server's own")
        m = re.search(r'tooBig = \(name\) => `([^`]+)`', src)
        self.assertEqual(m.group(1).replace("${name}", "N").replace("${WORD_FILE_MB}", "25"),
                         "N is bigger than the 25 MB that clark can open. Save a smaller copy (for example without big pictures), then choose it again. Nothing was added.")


if __name__ == "__main__":
    unittest.main()
