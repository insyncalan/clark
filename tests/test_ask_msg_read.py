"""Row 1722: ask clark reads .msg files (sender, recipients, date, subject and the plain text body; standard library OLE reader), on the index path and the direct path.
An attachment is listed as not read and never opened; a damaged or hostile .msg is counted in `type`, never `safety`. Made-up files only.

Run: python3 dev/run_tests.py test_ask_msg_read
"""
import struct
import unittest
from unittest import mock

from _paths import SRC  # noqa: F401

from _msg_make import END, FREE, build, mail, prop_stream, u
from test_ask_index_1366 import Base, ix
from clark import ask_index, ask_passages, ask_service, eml_read, msg_read

LINE = "Attachments are listed as not read."
MARK = "ZQ-ATTACH"


def text_of(got):
    return "\n".join(p.text for p in got.passages)


class Msg(Base):
    def direct(self, q="zqmsgbody"):
        return ask_passages.folder_data([str(self.box)], self.data, q)

    def indexed(self, q="zqmsgbody"):
        self.build()
        return ask_index.folder_data(self.data, "P1", q)

    def both(self, q="zqmsgbody"):
        return self.direct(q), self.indexed(q)


class Read(Msg):
    def test_a_msg_file_gives_passages_and_is_not_counted_unread(self):
        self.put("inbox/plan.msg", build(mail()), binary=True)
        got = self.indexed()
        self.assertEqual((got.other, got.safety, got.limit), (0, 0, 0))
        text = text_of(got)
        for want in ("zqmsgbody", "From: Ann <ann@example.test>", "To: Bob <bob@example.test>", "Cc: Cy <cy@example.test>", "Date: 2026-11-30 09:00 UTC", "Subject: Plan review"):
            self.assertIn(want, text)
        self.assertTrue(got.passages[0].label.startswith("saved/inbox/plan.msg"), got.passages[0].label)
        self.assertRegex(got.passages[0].label, r", modified \d{4}-\d\d-\d\d$")
        self.assertFalse(got.attachments)
        self.assertEqual(ix.status(self.data, "P1", [self.box])["type"], 0)

    def test_the_direct_read_path_also_reads_msg(self):
        self.put("inbox/plan.msg", build(mail()), binary=True)
        got = self.direct()
        self.assertEqual((got.other, got.safety, got.limit), (0, 0, 0))
        text = text_of(got)
        for want in ("zqmsgbody", "From: Ann <ann@example.test>", "To: Bob <bob@example.test>", "Cc: Cy <cy@example.test>", "Subject: Plan review"):
            self.assertIn(want, text)
        self.assertEqual([p.label for p in got.passages], ["saved/inbox/plan.msg"])
        self.assertFalse(got.attachments)

    def test_the_type_note_no_longer_counts_msg(self):
        self.put("a.msg", build(mail()), binary=True)
        self.put("b.rtf", "{\\rtf1 b}")
        for got in self.both():
            self.assertEqual(got.other, 1)
            self.assertEqual(ask_service.folder_notes(got), ["1 file was not read because of its type."])

    def test_a_body_in_the_big_sectors_and_a_body_in_the_small_ones_are_both_read(self):
        long_body = "zqmsgbody " + "\n".join(f"line {i} " + "w" * 100 for i in range(120)) + "\nzqendmark"          # over 4096 bytes: a regular stream
        self.assertGreater(len(u(long_body)), 4096)
        self.put("long.msg", build(mail(body=long_body)), binary=True)
        self.put("short.msg", build(mail(body="zqmsgbody zqshort")), binary=True)
        for got in self.both("zqendmark zqshort"):
            text = text_of(got)
            self.assertIn("zqendmark", text)
            self.assertIn("zqshort", text)
            self.assertEqual(got.other, 0)

    def test_the_body_may_be_ansi_or_html_only_and_plain_wins_when_both_exist(self):
        self.put("ansi.msg", build(mail(body=None, ansi="zqmsgbody caf\xe9".encode("cp1252"))), binary=True)
        self.put("html.msg", build(mail(body=None, html="<html><style>zzstyle{}</style><body><p>zqmsgbody <b>bold</b> words</p><script>zzscript()</script></body></html>")), binary=True)
        self.put("both.msg", build(mail(body="zqmsgbody plainpart", html="<p>zqmsgbody htmlpart</p>")), binary=True)
        for got in self.both():
            text = text_of(got)
            self.assertIn("zqmsgbody caf\xe9", text)
            self.assertIn("zqmsgbody bold words", text)
            self.assertNotIn("zzstyle", text)
            self.assertNotIn("zzscript", text)
            self.assertIn("plainpart", text)
            self.assertNotIn("htmlpart", text)
            self.assertEqual(got.other, 0)

    def test_control_characters_are_removed(self):
        self.put("k.msg", build(mail(subject="zq\x07s", body="zqmsgbody x\x01y\x1bz")), binary=True)
        for got in self.both():
            text = text_of(got)
            self.assertIn("zqmsgbody xyz", text)
            self.assertIn("Subject: zqs", text)
            self.assertNotRegex(text, "[\x00-\x08\x0b-\x1f]")

    def test_a_msg_with_no_recipient_rows_still_gives_the_header_names(self):
        self.put("n.msg", build(mail(to=(), cc=(), extra={"__substg1.0_0E04001F": u("Bob; Dee"), "__substg1.0_0E03001F": u("Cy")})), binary=True)
        for got in self.both():
            text = text_of(got)
            self.assertIn("To: Bob; Dee", text)
            self.assertIn("Cc: Cy", text)


class Attachments(Msg):
    def test_a_mail_attachment_is_never_opened_or_read(self):
        big = (MARK + " ").encode() * 900                                       # over 4096 bytes, so it sits in the big sectors
        self.put("one.msg", build(mail(attach=[("x.txt", (MARK + " in a small attachment").encode()), ("y.bin", big)])), binary=True)
        self.put("two.msg", build(mail(attach=[("z.txt", MARK.encode())], extra={"__substg1.0_0E1B000B": b"\x01\x00"})), binary=True)
        self.put("three.msg", build(mail(attach=[(MARK, b"1234")])), binary=True)      # the name of an attachment is not read either
        self.put("four.msg", build(mail()), binary=True)
        for got in self.both():
            self.assertEqual(ask_service.folder_notes(got), [LINE])
            self.assertEqual((got.other, got.safety), (0, 0))
            self.assertNotIn(MARK, text_of(got))
            self.assertIn("zqmsgbody", text_of(got))
        self.assertEqual(ask_index.search(self.data, "P1", MARK), [])

    def test_an_attached_mail_is_not_entered(self):
        inner = build(mail(body=MARK + " in an attached mail"))
        self.put("m.msg", build(mail(attach=[("inner.msg", inner)])), binary=True)
        for got in self.both():
            self.assertNotIn(MARK, text_of(got))
            self.assertEqual(ask_service.folder_notes(got), [LINE])

    def test_the_reader_never_reads_an_attachment_stream(self):
        data = build(mail(attach=[("x.txt", MARK.encode())]))
        seen = []
        real = msg_read._Ole.stream
        def spy(self, index):
            seen.append(self.entries[index].name)
            return real(self, index)
        with mock.patch.object(msg_read._Ole, "stream", spy):
            got = msg_read.read(data)
        self.assertTrue(got.attachments)
        self.assertTrue(seen)
        self.assertFalse([n for n in seen if "attach" in n.lower() or "3707" in n or "3701" in n], seen)

    def test_no_attachment_gives_no_line_and_a_left_out_mail_adds_none(self):
        self.put("plain.msg", build(mail()), binary=True)
        for got in self.both():
            self.assertEqual(ask_service.folder_notes(got), [])
        self.put("secret.msg", build(mail(body="zqmsgbody password = " + "hunter2" * 3, attach=[("a", b"1234")])), binary=True)
        for got in self.both():
            self.assertNotIn(LINE, ask_service.folder_notes(got))


def patch32(data, offset, value):
    return data[:offset] + struct.pack("<I", value) + data[offset + 4:]


def sector(data, n):
    return 512 + n * 512


def fat_entry_offset(data, n):
    """Where the FAT entry of sector n sits (the first FAT sector is named in the header's DIFAT)."""
    fat0 = struct.unpack_from("<I", data, 76)[0]
    return sector(data, fat0) + 4 * n


def dir_entry_offset(data, i):
    first = struct.unpack_from("<I", data, 48)[0]
    return sector(data, first) + 128 * i


class Hostile(Msg):
    def hostile(self):
        good = build(mail())
        first_dir = struct.unpack_from("<I", good, 48)[0]
        cases = {
            "empty": b"",
            "junk": bytes(range(256)) * 20,
            "wrong signature": b"\x00" * 8 + good[8:],
            "header only": good[:512],
            "cut in half": good[: len(good) // 2],
            "sector shift 31": good[:30] + struct.pack("<H", 31) + good[32:],
            "sector shift 0": good[:30] + struct.pack("<H", 0) + good[32:],
            "mini shift 40": good[:32] + struct.pack("<H", 40) + good[34:],
            "directory chain loops": patch32(good, fat_entry_offset(good, first_dir), first_dir),
            "directory sector past the end": patch32(good, 48, 0x7FFFFFF0),
            "FAT count huge": patch32(good, 44, 0x7FFFFFFF),
            "DIFAT chain huge": patch32(patch32(good, 68, 3), 72, 0x7FFFFFFF),
            "a stream bigger than the file": good[: dir_entry_offset(good, 1) + 120] + struct.pack("<Q", 2**40) + good[dir_entry_offset(good, 1) + 128:],
            "a tree that loops": patch32(good, dir_entry_offset(good, 1) + 72, 1),                    # entry 1's right sibling is itself
            "the root child is the root": patch32(good, dir_entry_offset(good, 0) + 76, 0),
            "no text at all": build(mail(subject=None, body=None, sender=None, to=(), cc=(), date=None)),
            "only odd characters": build(mail(subject=None, body="\x01\x02\x03", sender=None, to=(), cc=(), date=None)),
            "a body that is not text": build(mail(subject=None, body=None, sender=None, to=(), cc=(), date=None, extra={"__substg1.0_1000001F": b"\x00\xd8"})),
            "too many directory entries": build(mail(extra={f"__substg1.0_{i:04X}001F": u("x") for i in range(msg_read.MAX_ENTRIES + 100)})),
        }
        return cases

    def test_a_damaged_or_hostile_msg_counts_as_type(self):
        cases = self.hostile()
        for name, raw in cases.items():
            with self.subTest(name):
                with self.assertRaises(msg_read.MsgRefused):
                    msg_read.read(raw)
        for name, raw in cases.items():
            self.put(f"bad/{name.replace(' ', '_')}.msg", raw, binary=True)
        for got in self.both():
            self.assertEqual((got.other, got.safety, got.limit, got.pdf), (len(cases), 0, 0, 0), got)
            self.assertEqual(got.passages, ())
        self.assertEqual(ix.status(self.data, "P1", [self.box])["type"], len(cases))

    def test_a_msg_is_an_eml_refusal_so_both_paths_catch_it(self):
        self.assertTrue(issubclass(msg_read.MsgRefused, eml_read.EmlRefused))

    def test_the_size_limit_is_one_mib_and_a_cut_file_is_refused(self):
        good = build(mail())
        with self.assertRaises(msg_read.MsgRefused):
            msg_read.read(good, truncated=True)
        with self.assertRaises(msg_read.MsgRefused):
            msg_read.read(good + b"\x00" * (msg_read.MAX_BYTES - len(good) + 1))
        self.assertIsInstance(msg_read.read(good + b"\x00" * (msg_read.MAX_BYTES - len(good))), eml_read.Read)

    def test_a_hostile_msg_beside_a_good_one_leaves_the_good_one_read(self):
        self.put("bad.msg", build(mail())[:700], binary=True)
        self.put("good.msg", build(mail()), binary=True)
        for got in self.both():
            self.assertEqual(got.other, 1)
            self.assertIn("zqmsgbody", text_of(got))

    def test_a_not_bytes_value_is_refused(self):
        with self.assertRaises(msg_read.MsgRefused):
            msg_read.read("text")


if __name__ == "__main__":
    unittest.main()
