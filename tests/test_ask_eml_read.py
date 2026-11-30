"""Row 1721: ask clark reads .eml files (headers and text body, stdlib `email`), on the index path and the direct path.
An attachment is listed as not read and never opened; a damaged or hostile mail is counted in `type`, never `safety`. Made-up files only.

Run: python3 dev/run_tests.py test_ask_eml_read
"""
import base64
import re
import unittest
from email.message import EmailMessage

from _paths import SRC  # noqa: F401

from test_ask_index_1366 import Base, ix
from clark import ask_index, ask_passages, ask_service, eml_read

LINE = "Attachments are listed as not read."
MARK = "zzattachmarker"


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
    def test_type_note_for_a_still_unread_type_at_1400_and_900(self):
        # the note is one line of the service whatever the width (no sibling test of test_ask_1369 uses a browser): its text is asserted here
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


if __name__ == "__main__":
    unittest.main()
