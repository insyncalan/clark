"""Row 1721: ask clark reads .eml files (headers and text body, stdlib `email`), on the index path and the direct path.
An attachment is listed as not read and never opened; a damaged or hostile mail is counted in `type`, never `safety`. Made-up files only.

Run: python3 dev/run_tests.py test_ask_eml_read
"""
import base64
import re
import sqlite3
import sys
import time
import unittest
from dataclasses import replace
from email.message import EmailMessage
from unittest import mock

from _paths import SRC  # noqa: F401

from test_ask_change_page import Card
from test_ask_index_1366 import Base, ix
from test_server import chrome
from clark import ask, ask_index, ask_passages, ask_service, eml_read

LINE = "Attachments are listed as not read."
MARK = "zzattachmarker"
OLD_DDL = (
    "CREATE TABLE IF NOT EXISTS files(label TEXT PRIMARY KEY, size INTEGER, mtime_ns INTEGER, state TEXT);"
    "CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);"
    "CREATE TABLE IF NOT EXISTS left(label TEXT PRIMARY KEY, reason TEXT);"
    "CREATE VIRTUAL TABLE IF NOT EXISTS p USING fts5(text, file UNINDEXED, part UNINDEXED, mtime UNINDEXED);")      # the schema on main before row 1721: no `attach` table
NOTE_LINES = "[...document.querySelectorAll('#ask-panel [data-ask-notes] li')].map(e => e.textContent)"
NOTE_BOXES = """[...document.querySelectorAll('#ask-panel [data-ask-notes] li')].map(e => { const r = e.getBoundingClientRect(), q = document.querySelector('#ask-panel').getBoundingClientRect(), c = getComputedStyle(e);
  return {on: e.offsetParent !== null, l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height, pl: q.left, pr: q.right, vw: window.innerWidth, vh: window.innerHeight,
          shown: e.innerText.replace(/\\s+/g, ' ').trim(), text: e.textContent.replace(/\\s+/g, ' ').trim(), scroll: e.scrollWidth, client: e.clientWidth,
          visibility: c.visibility, opacity: c.opacity, clip: c.textOverflow}; })"""
TYPE_LINE = "2 files were not read because of its type."
LIMIT_LINE = "1 file was not opened because the limit for one question was reached."


def mail(body="zqmailbody the plan is on track", html=None, subject="Plan review", attach=(), cc="c@example.test"):
    m = EmailMessage()
    m["From"] = "Ann <ann@example.test>"
    m["To"] = "bob@example.test"
    if cc:
        m["Cc"] = cc
    m["Date"] = "Mon, 30 Nov 2026 09:00:00 +0400"
    m["Subject"] = subject
    if body is not None:
        m.set_content(body)
    if html is not None:
        if body is None:
            m.set_content(html, subtype="html")
        else:
            m.add_alternative(html, subtype="html")
    for kind, data in attach:
        if kind == "bin":
            m.add_attachment(data, maintype="application", subtype="octet-stream", filename="a.bin")
        elif kind == "text":
            m.add_attachment(data, subtype="plain", filename="notes.txt")
        elif kind == "mail":
            m.add_attachment(data, maintype="message", subtype="rfc822")
    return m.as_bytes()


def multipart(n_text_parts, extra=""):
    parts = "".join(f"--B\r\nContent-Type: text/plain\r\n\r\nzqmailbody part {i}\r\n" for i in range(n_text_parts))
    return (f"From: a@example.test\r\nTo: b@example.test\r\nSubject: many\r\nMIME-Version: 1.0\r\n"
            f"Content-Type: multipart/mixed; boundary=B\r\n\r\n{parts}--B--\r\n{extra}").encode()


class Eml(Base):
    def direct(self, q="zqmailbody"):
        return ask_passages.folder_data([str(self.box)], self.data, q)

    def indexed(self, q="zqmailbody"):
        self.build()
        return ask_index.folder_data(self.data, "P1", q)

    def both(self, q="zqmailbody"):
        return self.direct(q), self.indexed(q)

    def type_count(self):
        return ix.status(self.data, "P1", [self.box])["type"]


class Read(Eml):
    def test_an_eml_file_gives_passages_through_the_index_path(self):
        self.put("inbox/plan.eml", mail(), binary=True)
        got = self.indexed()
        self.assertEqual((got.other, got.safety, got.limit), (0, 0, 0))
        text = "\n".join(p.text for p in got.passages)
        for want in ("zqmailbody", "From: Ann <ann@example.test>", "To: bob@example.test", "Cc: c@example.test", "Date: Mon, 30 Nov 2026", "Subject: Plan review"):
            self.assertIn(want, text)
        self.assertTrue(got.passages[0].label.startswith("saved/inbox/plan.eml"), got.passages[0].label)
        self.assertRegex(got.passages[0].label, r", modified \d{4}-\d\d-\d\d$")
        self.assertFalse(got.attachments)

    def test_an_eml_file_gives_passages_through_the_direct_path(self):
        self.put("inbox/plan.eml", mail(), binary=True)
        got = self.direct()
        self.assertEqual((got.other, got.safety, got.limit), (0, 0, 0))
        text = "\n".join(p.text for p in got.passages)
        for want in ("zqmailbody", "From: Ann <ann@example.test>", "To: bob@example.test", "Cc: c@example.test", "Subject: Plan review"):
            self.assertIn(want, text)
        self.assertEqual([p.label for p in got.passages], ["saved/inbox/plan.eml"])
        self.assertFalse(got.attachments)

    def test_a_long_mail_is_labelled_by_part_on_both_paths(self):
        self.put("long.eml", mail(body="zqmailbody " + "\n".join(f"line {i} " + "w" * 300 for i in range(40))), binary=True)
        direct, indexed = self.both()
        self.assertTrue(all(re.fullmatch(r"saved/long\.eml \(part \d+\)", p.label) for p in direct.passages), [p.label for p in direct.passages])
        self.assertTrue(all(re.match(r"saved/long\.eml \(part \d+\), modified ", p.label) for p in indexed.passages), [p.label for p in indexed.passages])

    def test_html_body_is_read_with_tags_removed_only_when_there_is_no_plain_part(self):
        self.put("h.eml", mail(body=None, html="<html><head><style>zzstyle{}</style></head><body><p>zqmailbody <b>bold</b> words</p><script>zzscript()</script></body></html>"), binary=True)
        self.put("both.eml", mail(body="zqmailbody plainpart", html="<p>zqmailbody htmlpart</p>"), binary=True)
        for got in self.both():
            text = "\n".join(p.text for p in got.passages)
            self.assertIn("zqmailbody bold words", text)
            self.assertNotIn("<p>", text)
            self.assertNotIn("zzstyle", text)
            self.assertNotIn("zzscript", text)
            self.assertIn("plainpart", text)
            self.assertNotIn("htmlpart", text)
            self.assertEqual(got.other, 0)

    def test_control_characters_are_removed_from_headers_and_body(self):
        self.put("k.eml", b"From: a\x01b@example.test\r\nSubject: zq\x07s\r\n\r\nzqmailbody x\x01y\x1bz\r\n", binary=True)
        for got in self.both():
            text = "\n".join(p.text for p in got.passages)
            self.assertIn("zqmailbody xyz", text)
            self.assertIn("Subject: zqs", text)
            self.assertFalse(re.search("[\x00-\x08\x0b-\x1f]", text))

    def test_a_part_with_an_unknown_charset_is_left_out_and_the_rest_is_read(self):
        raw = (b"From: a@example.test\r\nSubject: s\r\nMIME-Version: 1.0\r\nContent-Type: multipart/alternative; boundary=B\r\n\r\n"
               b"--B\r\nContent-Type: text/plain; charset=x-no-such-charset\r\n\r\nzzbadcharset\r\n"
               b"--B\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<p>zqmailbody good</p>\r\n--B--\r\n")
        self.put("c.eml", raw, binary=True)
        for got in self.both():
            text = "\n".join(p.text for p in got.passages)
            self.assertIn("zqmailbody good", text)
            self.assertNotIn("zzbadcharset", text)
            self.assertEqual((got.other, got.safety), (0, 0))


class Notes(Eml):
    def test_type_note_text_for_a_still_unread_type(self):
        self.put("a.rtf", "{\\rtf1 a}")
        self.put("b.rtf", "{\\rtf1 b}")
        self.put("c.rtf", "{\\rtf1 c}")
        self.put("m.eml", mail(), binary=True)
        for got in self.both():
            self.assertEqual(got.other, 3)
            self.assertEqual(ask_service.folder_notes(got), ["3 files were not read because of its type."])
        for name in ("b.rtf", "c.rtf"):
            (self.box / name).unlink()
        for got in self.both():
            self.assertEqual(ask_service.folder_notes(got), ["1 file was not read because of its type."])

    def test_a_mail_with_an_attachment_shows_the_attachment_line_and_opens_nothing(self):
        self.put("one.eml", mail(attach=[("bin", MARK.encode() * 5)]), binary=True)
        self.put("two.eml", mail(attach=[("text", MARK + " in a text attachment")]), binary=True)
        self.put("three.eml", mail(attach=[("mail", mail(body=MARK + " in an attached mail"))]), binary=True)
        self.put("four.eml", mail(), binary=True)
        for got in self.both():
            notes = ask_service.folder_notes(got)
            self.assertEqual(notes.count(LINE), 1)
            self.assertEqual(notes, [LINE])
            self.assertEqual((got.other, got.safety), (0, 0))
            self.assertNotIn(MARK, "\n".join(p.text for p in got.passages))
        self.assertEqual(ask_index.search(self.data, "P1", MARK), [])
        self.assertEqual(ask_index.search(self.data, "P1", base64.b64encode(MARK.encode() * 5).decode()[:20]), [])

    def test_each_form_of_attachment_alone_gives_the_line_and_is_not_read(self):
        inline = (b"From: a@example.test\r\nSubject: s\r\nContent-Type: multipart/mixed; boundary=B\r\n\r\n--B\r\nContent-Type: text/plain\r\n\r\nzqmailbody\r\n"
                  b"--B\r\nContent-Type: text/plain\r\n%s\r\n\r\n" + MARK.encode() + b" attached text\r\n--B--\r\n")
        image = (b"From: a@example.test\r\nSubject: s\r\nContent-Type: multipart/mixed; boundary=B\r\n\r\n--B\r\nContent-Type: text/plain\r\n\r\nzqmailbody\r\n"
                 b"--B\r\nContent-Type: image/png\r\nContent-Transfer-Encoding: base64\r\n\r\n" + base64.b64encode(MARK.encode()) + b"\r\n--B--\r\n")
        forms = {"image with no name": image, "binary file": mail(attach=[("bin", b"1234")]), "attached mail": mail(attach=[("mail", mail(body=MARK))]),
                 "text with a file name": inline % b"Content-Disposition: inline; filename=n.txt",
                 "text marked attachment": inline % b"Content-Disposition: attachment"}
        for name, raw in forms.items():
            with self.subTest(name):
                for f in self.box.glob("*"):
                    f.unlink()
                self.put("m.eml", raw, binary=True)
                for got in self.both():
                    self.assertEqual(ask_service.folder_notes(got), [LINE])
                    self.assertIn("zqmailbody", "\n".join(p.text for p in got.passages))
                    self.assertNotIn(MARK, "\n".join(p.text for p in got.passages))

    def test_no_attachment_gives_no_attachment_line_and_the_line_follows_the_type_line(self):
        self.put("plain.eml", mail(), binary=True)
        for got in self.both():
            self.assertEqual(ask_service.folder_notes(got), [])
        self.put("x.rtf", "{\\rtf1}")
        self.put("att.eml", mail(attach=[("bin", b"1234")]), binary=True)
        for got in self.both():
            self.assertEqual(ask_service.folder_notes(got), ["1 file was not read because of its type.", LINE])

    def test_a_mail_that_is_left_out_adds_no_attachment_line(self):
        self.put("secret.eml", mail(body="zqmailbody password = " + "hunter2" * 3, attach=[("bin", b"1234")]), binary=True)
        for got in self.both():
            self.assertFalse(got.attachments)
            self.assertNotIn(LINE, ask_service.folder_notes(got))


class OnThePage(Card):
    """DoD-1: the folder notes as the real page draws them (real server, real service, the folder read is a fake FolderData), Classic theme."""

    def test_type_note_for_a_still_unread_type_at_1400_and_900(self):
        found = ask_passages.FolderData(passages=(ask.Passage("f.md", "plan"),), other=2, attachments=True, limit=1)
        real = ask_service.ask_passages.folder_data
        self.assertEqual(ask_service.folder_notes(found), [TYPE_LINE, LINE, LIMIT_LINE])
        patch = mock.patch.object(ask_service.ask_passages, "folder_data", lambda *a, **k: replace(found))
        patch.start()
        self.addCleanup(patch.stop)
        self.says("Fine.")
        with chrome() as cdp:
            p = self.opened(cdp)
            self.ask_it(p, "What is the state of the plan?")
            p.until("!!document.querySelector('#ask-panel [data-ask-notes]')", "the notes")
            for width in (1400, 900):
                cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 900, "deviceScaleFactor": 1, "mobile": False}, p.sid)
                for theme in ("light", "dark"):
                    p.js(f"document.documentElement.dataset.theme = '{theme}'")
                    where = f"{width} {theme}"
                    p.until("document.getAnimations().length === 0", "the panel slide-in to end")    # the panel slides in for 380 ms: boxes read mid-slide sit up to ~95 px to the right
                    lines = p.js(NOTE_LINES)
                    self.assertEqual([n for n in lines if n in (TYPE_LINE, LINE, LIMIT_LINE)], [TYPE_LINE, LINE, LIMIT_LINE], f"{where}: the three lines, in this order, in {lines}")
                    self.assertEqual(lines.count(LINE), 1)
                    boxes = [b for b in p.js(NOTE_BOXES) if b["text"] in (TYPE_LINE, LINE, LIMIT_LINE)]
                    self.assertEqual(len(boxes), 3)
                    for k, b in enumerate(boxes):
                        self.assertTrue(b["on"] and b["w"] > 0 and b["h"] > 0, f"{where}: line {k} drawn {b}")
                        self.assertEqual(b["shown"], b["text"], f"{where}: line {k} shows all its words {b}")
                        self.assertEqual(b["visibility"], "visible")
                        self.assertGreater(float(b["opacity"]), 0.5)
                        self.assertNotEqual(b["clip"], "ellipsis")
                        self.assertLessEqual(b["scroll"], b["client"] + 1, f"{where}: line {k} not clipped {b}")
                        self.assertTrue(b["l"] >= 0 and b["t"] >= 0 and b["r"] <= b["vw"] and b["b"] <= b["vh"], f"{where}: line {k} inside the viewport {b}")
                        self.assertTrue(b["l"] >= b["pl"] - 1 and b["r"] <= b["pr"] + 1, f"{where}: line {k} inside the panel {b}")
                    self.assertTrue(boxes[0]["t"] < boxes[1]["t"] < boxes[2]["t"], f"{where}: top to bottom order {[b['t'] for b in boxes]}")


class OldIndex(Eml):
    def old_index(self):
        """An index file as main made it before row 1721: created from the old DDL text (no `attach` table), holding one plain text file."""
        self.put("old.txt", "zqoldtext stays")
        path = ask_index.path_for(self.data, "P1")
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        db = sqlite3.connect(path)
        db.executescript(OLD_DDL)
        db.close()
        self.assertNotIn("attach", self.tables(path))
        ix.build(self.data, "P1", [self.box])          # this build runs the new code, so the table is dropped again to leave the old shape with the old file read
        db = sqlite3.connect(path)
        db.execute("DROP TABLE attach")
        db.commit()
        db.close()
        self.assertNotIn("attach", self.tables(path))
        return path

    @staticmethod
    def tables(path):
        db = sqlite3.connect(path)
        try:
            return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            db.close()

    def test_an_index_made_before_the_attach_table_opens_reads_a_mail_and_a_second_open_changes_nothing(self):
        path = self.old_index()
        old = sqlite3.connect(path)
        self.assertEqual({r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'p\\_%' ESCAPE '\\'")}, {"files", "meta", "left", "p"})
        self.assertEqual([r[1] for r in old.execute("PRAGMA table_info(files)")], ["label", "size", "mtime_ns", "state"])
        old.close()
        self.assertFalse(ask_index.has_attachments(self.data, "P1"), "an old index says no attachment, with no error")
        self.put("inbox/good.eml", mail(attach=[("bin", b"1234")]), binary=True)
        ix.build(self.data, "P1", [self.box])
        self.assertIn("attach", self.tables(path))
        got = ask_index.folder_data(self.data, "P1", "zqmailbody")
        self.assertTrue(got.passages)
        self.assertEqual([p.file for p in got.passages], ["saved/inbox/good.eml"])
        self.assertTrue(got.attachments)
        self.assertTrue(ask_index.has_attachments(self.data, "P1"))
        self.assertEqual(ask_service.folder_notes(got).count(LINE), 1)
        self.assertTrue(ask_index.search(self.data, "P1", "zqoldtext"), "what the old index held is kept")

        def state():
            db = sqlite3.connect(path)
            try:
                return [list(db.execute(q)) for q in ("SELECT * FROM files ORDER BY label", "SELECT * FROM attach ORDER BY label", "SELECT text, file, part, mtime FROM p ORDER BY file, part, text",
                                                      "SELECT k, v FROM meta ORDER BY k")]
            finally:
                db.close()
        before = state()
        ix.build(self.data, "P1", [self.box])
        again = ask_index.folder_data(self.data, "P1", "zqmailbody")
        self.assertEqual(state(), before)
        self.assertEqual((again.passages, again.attachments, ask_service.folder_notes(again)), (got.passages, True, [LINE]))


class Hostile(Eml):
    CASES = {
        "a empty": b"",
        "a blanks": b"   \r\n\r\n",
        "b wrong file": b"just some words with no headers zqmailbody",
        "c binary junk": bytes(range(256)) * 20,
        "d too big": mail(body="zqmailbody " + "x" * (1024 * 1024)),
        "e 41 parts": multipart(41),
        "f bad charset only": (b"From: a@example.test\r\nSubject: s\r\nContent-Type: text/plain; charset=utf-8\r\nContent-Transfer-Encoding: 8bit\r\n\r\n\xff\xfe\xfdzqmailbody\r\n"),
        "g unknown charset only": b"From: a@example.test\r\nSubject: s\r\nContent-Type: text/plain; charset=x-nope\r\n\r\nzqmailbody\r\n",
        "h only an attached mail": mail(body=None, attach=[("mail", mail(body="zqmailbody " + MARK))]),
        "i no text at all": b"From: a@example.test\r\nSubject: s\r\n\r\n   \r\n",
        "k nul in body": b"From: a@example.test\r\nSubject: s\r\n\r\nzqmailbody \x00\x00 more\r\n",
        "j deep nesting": (b"From: a@example.test\r\nContent-Type: multipart/mixed; boundary=B\r\n\r\n" + b"--B\r\nContent-Type: multipart/mixed; boundary=B\r\n\r\n" * 5000),
    }

    def test_a_damaged_or_hostile_eml_counts_as_type(self):
        # (a) size, (b) parts and an attached mail, (c) charset, (d) hostile or damaged: each file alone, both paths
        groups = {"a": ("d too big",), "b": ("e 41 parts", "h only an attached mail", "j deep nesting"),
                  "c": ("f bad charset only", "g unknown charset only"), "d": ("a empty", "a blanks", "b wrong file", "c binary junk", "i no text at all", "k nul in body")}
        for sub, names in groups.items():
            for name in names:
                with self.subTest(sub=sub, name=name):
                    for f in self.box.glob("*"):
                        f.unlink()
                    self.put("x.eml", self.CASES[name], binary=True)
                    direct = self.direct()
                    self.assertEqual((direct.other, direct.safety, direct.passages), (1, 0, ()))
                    got = self.indexed()
                    self.assertEqual((got.other, got.safety, got.passages), (1, 0, ()))
                    self.assertEqual(self.type_count(), 1)
                    self.assertEqual(ask_service.folder_notes(got), ["1 file was not read because of its type."])

    def test_the_limits_are_exactly_one_mib_and_forty_parts(self):
        self.assertEqual((eml_read.MAX_BYTES, eml_read.MAX_EML_PARTS), (1024 * 1024, 40))
        ok = multipart(39)                       # the mail itself and 39 text parts = 40 parts
        self.assertEqual(len(eml_read.read(ok).lines) > 3, True)
        with self.assertRaises(eml_read.EmlRefused):
            eml_read.read(multipart(40))         # 41 parts
        pad = b"From: a@example.test\r\nSubject: s\r\n\r\nzqmailbody "
        eml_read.read(pad + b"x" * (1024 * 1024 - len(pad)))
        with self.assertRaises(eml_read.EmlRefused):
            eml_read.read(pad + b"x" * (1024 * 1024 - len(pad) + 1))
        with self.assertRaises(eml_read.EmlRefused):
            eml_read.read(ok, truncated=True)

    def test_a_hostile_mail_beside_a_good_one_leaves_the_good_one_read(self):
        self.put("bad.eml", self.CASES["e 41 parts"], binary=True)
        self.put("good.eml", mail(), binary=True)
        for got in self.both():
            self.assertEqual((got.other, got.safety), (1, 0))
            self.assertEqual([p.file for p in got.passages], ["saved/good.eml"])


def raw_mail(*headers, body="zqmailbody the plan is on track"):
    head = "".join(f"{h}\r\n" for h in headers)
    return (f"{head}\r\n{body}\r\n").encode()


BAD_DATES = {"year": "Mon, 1 Jan 99999999999999999999 00:00:00 +0000",
             "zone": "Mon, 1 Jan 2026 00:00:00 +99999999999999999999",
             "day": "Mon, 99999999999999999999 Jan 2026 00:00:00 +0000"}
INNER = "zzinnerword"
MESSAGE_TYPES = ("message/global", "message/news", "message/external-body", "message/partial", "message/delivery-status", "message/disposition-notification")


def with_part(kind):
    """A text body and a part of the given type holding an inner subject and body (made-up)."""
    return (b"From: a@example.test\r\nSubject: s\r\nMIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=B\r\n\r\n"
            b"--B\r\nContent-Type: text/plain\r\n\r\nzqmailbody the outer text\r\n"
            b"--B\r\nContent-Type: " + kind.encode() + b"\r\n\r\nSubject: " + INNER.encode() + b" subject\r\n\r\n" + INNER.encode() + b" body\r\n--B--\r\n")


class DateOverflow(Eml):
    def bad(self, form="year"):
        return raw_mail("From: a@example.test", "Subject: s", "Date: " + BAD_DATES[form])

    def test_an_oversized_date_counts_as_type_on_both_paths(self):
        for form in BAD_DATES:
            with self.subTest(form=form):
                for f in self.box.glob("*"):
                    f.unlink()
                self.put("x.eml", self.bad(form), binary=True)
                direct = self.direct()
                self.assertEqual((direct.other, direct.safety, direct.passages), (1, 0, ()))
                got = self.indexed()
                self.assertEqual((got.other, got.safety, got.passages), (1, 0, ()))
                self.assertEqual(self.type_count(), 1)

    def test_the_files_beside_it_are_read_and_the_index_finishes(self):
        self.put("bad.eml", self.bad(), binary=True)
        self.put("good.eml", mail(), binary=True)
        self.put("c.txt", "zqmailbody a text file")
        for got in self.both():
            self.assertEqual({p.file for p in got.passages}, {"saved/good.eml", "saved/c.txt"})
            self.assertEqual((got.other, got.safety), (1, 0))
        self.assertEqual(self.type_count(), 1)
        self.assertTrue(ask_index.current(self.data, "P1", [self.box]))

    def test_a_question_on_that_folder_is_answered(self):
        import tempfile, shutil
        from pathlib import Path
        import test_ask_route as tr
        from clark import reach, store as st

        class Route(tr.Base):
            def runTest(self):
                pass
        route = Route()
        route.setUp()
        self.addCleanup(route.doCleanups)
        mine = Path(tempfile.mkdtemp(prefix="clark-mine-"))
        self.addCleanup(shutil.rmtree, mine, True)
        (mine / "plan.txt").write_text("ZQ-MINE the cutover is booked", encoding="utf-8")
        (mine / "bad.eml").write_bytes(self.bad())
        store = st.open_store(route.db, onedrive_roots=[])
        with store.step("dashboard", "tester", place="menu") as s:
            s.create("source_folders", {"project": tr.CODE, "path": str(mine.resolve()), "sort_order": 1})
        store.close()
        with mock.patch.object(reach.platform, "system", return_value=reach.platform.MAC):
            status, got = route.question("What is the cutover plan?")
            self.assertEqual((status, got["ok"]), (200, True), got)
            self.assertNotEqual(got.get("code"), "folders_unreadable")
            self.assertEqual(len(route.provider.sent), 1)
            data = route.d / "idx"
            data.mkdir()
            indexer = ask_index.Indexer(data)
            self.addCleanup(indexer.shutdown)
            route.service.data_dir = data
            route.service.indexer = indexer
            indexer.start(tr.CODE, [str(mine.resolve())])
            self.assertTrue(indexer.wait_idle(30))
            status, got = route.question("What is the cutover plan?")
            self.assertEqual((status, got["ok"]), (200, True), got)
            self.assertNotEqual(got.get("code"), "folders_unreadable")
            self.assertEqual(len(route.provider.sent), 2)

    def test_any_parser_error_counts_as_type(self):
        self.put("x.eml", mail(), binary=True)
        for exc in (OverflowError, ZeroDivisionError, RuntimeError):
            with self.subTest(exc=exc.__name__), mock.patch.object(eml_read.email, "message_from_bytes", side_effect=exc("made up")):
                direct = self.direct()
                self.assertEqual((direct.other, direct.safety, direct.passages), (1, 0, ()))
                got = self.indexed()
                self.assertEqual((got.other, got.safety, got.passages), (1, 0, ()))
                self.assertEqual(self.type_count(), 1)


class AttachedMessage(Eml):
    def test_no_message_part_is_opened_on_both_paths(self):
        for kind in MESSAGE_TYPES:
            with self.subTest(kind=kind):
                for f in self.box.glob("*"):
                    f.unlink()
                self.put("x.eml", with_part(kind), binary=True)
                for got in self.both():
                    text = "\n".join(p.text for p in got.passages)
                    self.assertIn("zqmailbody the outer text", text)
                    self.assertNotIn(INNER, text)

    def test_a_message_part_gives_the_attachment_line_once(self):
        for kind in MESSAGE_TYPES + ("message/rfc822",):
            with self.subTest(kind=kind):
                for f in self.box.glob("*"):
                    f.unlink()
                self.put("x.eml", with_part(kind), binary=True)
                self.assertTrue(eml_read.read(with_part(kind)).attachments)
                for got in self.both():
                    self.assertTrue(got.attachments)
                    self.assertEqual(ask_service.folder_notes(got).count(LINE), 1)
                    self.assertNotIn(INNER, "\n".join(p.text for p in got.passages))


class LongHeader(Eml):
    CAP = 32768

    def test_a_header_over_the_cap_counts_as_type_without_being_parsed(self):
        self.assertEqual(getattr(eml_read, "MAX_HEADER_CHARS", None), self.CAP)
        for name in eml_read.HEADERS:
            with self.subTest(name=name):
                for f in self.box.glob("*"):
                    f.unlink()
                head = ["From: a@example.test", "Subject: s"]
                head = [h for h in head if not h.startswith(name + ":")] + [name + ": " + "x" * (self.CAP + 1)]
                self.put("x.eml", raw_mail(*head), binary=True)
                direct = self.direct()
                self.assertEqual((direct.other, direct.safety, direct.passages), (1, 0, ()))
                got = self.indexed()
                self.assertEqual((got.other, got.safety, got.passages), (1, 0, ()))
                self.assertEqual(self.type_count(), 1)
        for f in self.box.glob("*"):
            f.unlink()
        big = raw_mail("From: a@example.test", "Subject: s", "To: " + "a@b.co," * 149000)
        self.assertLess(len(big), eml_read.MAX_BYTES)
        started = time.monotonic()
        with self.assertRaises(eml_read.EmlRefused):
            eml_read.read(big)
        took = time.monotonic() - started
        print(f"AP7 measured: {took:.3f} s for {len(big)} bytes", file=sys.stderr)
        self.assertLess(took, 5)

    def test_a_header_at_the_cap_is_read(self):
        value = "a@b.co," * 4680 + "xxa@b.co"
        self.assertEqual(len(value), self.CAP)
        self.put("x.eml", raw_mail("From: a@example.test", "To: " + value, "Subject: s"), binary=True)
        for got in self.both():
            self.assertEqual((got.other, got.safety), (0, 0))
            self.assertEqual(len(got.passages) > 0, True)
        self.assertEqual(self.type_count(), 0)


if __name__ == "__main__":
    unittest.main()
