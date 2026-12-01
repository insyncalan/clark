"""Row 1722: ask clark reads .msg files (sender, recipients, date, subject and the plain text body; standard library OLE reader), on the index path and the direct path.
An attachment is listed as not read and never opened; a damaged or hostile .msg is counted in `type`, never `safety`. Made-up files only.

Run: python3 dev/run_tests.py test_ask_msg_read
"""
import struct
import unittest
from unittest import mock

from _paths import SRC  # noqa: F401

from _msg_make import END, FREE, build, filetime, mail, prop_stream, u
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



# ---- the closing round (row 1722): hostile files at every limit, and good files at the same limits ----

def put16(data, offset, value):
    return data[:offset] + struct.pack("<H", value) + data[offset + 2:]


def put64(data, offset, value):
    return data[:offset] + struct.pack("<Q", value) + data[offset + 8:]


def sector_at(data, n):
    return (n + 1) * (1 << struct.unpack_from("<H", data, 30)[0])


def fat_at(data, n):
    """Where the FAT entry of sector n sits (version 3, the FAT sectors are named in the header)."""
    return sector_at(data, struct.unpack_from("<I", data, 76 + 4 * (n // 128))[0]) + 4 * (n % 128)


def chain_of(data, start):
    out = []
    while start != END:
        out.append(start)
        start = struct.unpack_from("<I", data, fat_at(data, start))[0]
    return out


def entry_at(data, name):
    """Where the directory entry called `name` sits (version 3 file whose directory sectors are named in the FAT)."""
    for k, sec in enumerate(chain_of(data, struct.unpack_from("<I", data, 48)[0])):
        for i in range(4):
            at = sector_at(data, sec) + 128 * i
            length = struct.unpack_from("<H", data, at + 64)[0]
            if length > 2 and data[at: at + length - 2].decode("utf-16-le", "replace") == name:
                return at
    raise KeyError(name)


def refused(case, raw, why="", reason=None):
    """`raw` is refused as a MsgRefused; with `reason`, by the check that the reason names (so the case tests the check it is written for)."""
    with case.assertRaises(msg_read.MsgRefused, msg=why) as got:
        msg_read.read(raw)
    if reason:
        case.assertEqual(str(got.exception), reason, why)


SUBJECT, BODY = "__substg1.0_0037001F", "__substg1.0_1000001F"


def recip(name=None, smtp=None, addr=None, kind=1, props=True):
    tree = {}
    if name is not None:
        tree["__substg1.0_3001001F"] = u(name)
    if smtp is not None:
        tree["__substg1.0_39FE001F"] = u(smtp)
    if addr is not None:
        tree["__substg1.0_3003001F"] = u(addr)
    if props:
        tree["__properties_version1.0"] = prop_stream([(0x0C15, 0x0003, struct.pack("<I", kind))], header=8)
    return tree


def read_lines(raw):
    return msg_read.read(raw).lines


class GoodAtTheLimits(unittest.TestCase):
    """Good files that sit exactly on a limit still read."""
    BASE = ["From: Ann <ann@example.test>", "To: Bob <bob@example.test>", "Cc: Cy <cy@example.test>", "Date: 2026-11-30 09:00 UTC", "Subject: Plan review",
            "zqmsgbody the plan is on track"]

    def test_both_sector_sizes_both_trees_and_every_fat_layout_give_the_same_text(self):
        for name, kw in (("v3", {}), ("v4, 4096-byte sectors", {"shift": 12}), ("search tree", {"balanced": True}), ("v4 search tree", {"shift": 12, "balanced": True}),
                         ("FAT only in DIFAT blocks", {"header_fats": 0, "per_block": 1})):
            with self.subTest(name):
                self.assertEqual(read_lines(build(mail(), **kw)), self.BASE)

    def test_a_big_body_over_a_chain_of_difat_blocks(self):
        body = "zqmsgbody " + "x" * 100000
        for name, kw in (("one FAT sector per block", {"header_fats": 1, "per_block": 1}), ("none in the header", {"header_fats": 0, "per_block": 1}),
                         ("at the tail of the block", {"header_fats": 1, "per_block": 1, "difat_tail": True}), ("v4", {"shift": 12, "header_fats": 0, "per_block": 1}),
                         ("many in a block", {"header_fats": 1, "per_block": 5})):
            with self.subTest(name):
                data = build(mail(body=body), **kw)
                self.assertGreaterEqual(struct.unpack_from("<I", data, 44)[0], 1 if kw.get("shift") else 4)
                self.assertEqual(struct.unpack_from("<I", data, 72)[0] > 0, True)
                self.assertEqual(read_lines(data)[-1], body)

    def test_the_directory_may_hold_exactly_the_most_entries(self):
        self.assertEqual(msg_read.MAX_ENTRIES, 2000)
        self.assertEqual(read_lines(build(mail(), dir_entries=2000)), self.BASE)               # 500 sectors of 4
        self.assertEqual(read_lines(build(mail(), dir_entries=1997)), self.BASE)
        self.assertEqual(read_lines(build(mail(), shift=12, dir_entries=1984)), self.BASE)     # 62 sectors of 32

    def test_streams_at_the_edges_of_the_small_and_the_big_sectors(self):
        for size in (1, 63, 64, 65, 127, 128, 4095, 4096, 4097, 8192):
            with self.subTest(size):
                text = ("zq" + "a" * size)[:size]
                self.assertEqual(read_lines(build(mail(body=None, ansi=text.encode())))[-1], text)
                self.assertEqual(read_lines(build(mail(body=None, ansi=text.encode()), shift=12))[-1], text)

    def test_an_empty_stream_is_an_empty_text(self):
        self.assertEqual(read_lines(build(mail(body=None, ansi=b"", html="<p>zqhtml</p>")))[-1], "zqhtml")
        self.assertEqual(read_lines(build(mail(subject=None, extra={"__substg1.0_0037001E": b"A"})))[4], "Subject: A")
        self.assertNotIn("Subject", "".join(read_lines(build(mail(subject=None, extra={"__substg1.0_0037001E": b""})))))

    def test_the_end_of_a_stream_is_cut_even_when_the_padding_is_not_zero(self):
        body = "zqmsgbody " + "w" * 4100                                           # a big stream
        for shift in (9, 12):
            with self.subTest(shift):
                lines = read_lines(build(mail(body=body, subject="Sub" * 40), shift=shift, pad=b"Z"))
                self.assertEqual(lines[-1], body)
                self.assertEqual(lines[4], "Subject: " + "Sub" * 40)                  # a small one
                self.assertEqual(lines[:3], self.BASE[:3])

    def test_text_that_ends_in_nul_characters(self):
        lines = read_lines(build(mail(sender=("ann@example.test\x00", "ANN@example.test\x00"), subject="Sub\x00\x00", body="zqmsgbody\x00")))
        self.assertEqual((lines[0], lines[-1], lines[-2]), ("From: ann@example.test", "zqmsgbody", "Subject: Sub"))
        self.assertEqual(read_lines(build(mail(body="\x00\x00\x00", html="<p>zqhtml</p>")))[-1], "zqhtml")      # only NULs: no body, the html is used

    def test_a_windows_1252_text_and_both_kinds_of_one_property(self):
        self.assertEqual(read_lines(build(mail(body=None, ansi=b"zq \x80 \x99 \xe9")))[-1], "zq € ™ \xe9")
        lines = read_lines(build(mail(extra={"__substg1.0_0037001E": b"narrow subject"})))                  # the wide one is read first
        self.assertIn("Subject: Plan review", lines)
        self.assertEqual(read_lines(build(mail(body="wide body", ansi=b"narrow body")))[-1], "wide body")

    def test_a_properties_stream_may_end_with_half_a_record_and_a_date_may_come_second(self):
        first = (0x0E04, 0x001F, b"\x00" * 8)
        both = prop_stream([first, (0x0039, 0x0040, filetime(2026, 11, 30, 9, 0))])
        self.assertEqual(read_lines(build(mail(date=None, extra={"__properties_version1.0": both})))[3], "Date: 2026-11-30 09:00 UTC")
        record = prop_stream([(0x0039, 0x0040, filetime(2026, 11, 30, 9, 0))])
        half = record[:-1]                                                                         # 15 bytes of the record: not a record
        self.assertNotIn("Date", "".join(read_lines(build(mail(date=None, extra={"__properties_version1.0": half})))))
        self.assertEqual(read_lines(build(mail(date=None, extra={"__properties_version1.0": record})))[3], "Date: 2026-11-30 09:00 UTC")
        self.assertNotIn("Date", "".join(read_lines(build(mail(date=None, extra={"__properties_version1.0": record[:32] + b"\x39\x00\x40\x00"})))))   # a stub


class Dates(unittest.TestCase):
    def date_of(self, entries):
        lines = read_lines(build(mail(date=None, extra={"__properties_version1.0": prop_stream(entries)})))
        return [x for x in lines if x.startswith("Date: ")]

    def test_the_client_submit_time_then_the_delivery_time(self):
        sub, dlv = (0x0039, 0x0040, filetime(2026, 11, 2, 8, 5)), (0x0E06, 0x0040, filetime(2026, 11, 3, 23, 59))
        self.assertEqual(self.date_of([sub]), ["Date: 2026-11-02 08:05 UTC"])
        self.assertEqual(self.date_of([dlv]), ["Date: 2026-11-03 23:59 UTC"])                  # the delivery time when there is no submit time
        self.assertEqual(self.date_of([dlv, sub]), ["Date: 2026-11-02 08:05 UTC"])            # the submit time first, whatever the order in the stream
        self.assertEqual(self.date_of([(0x0039, 0x001F, filetime(2026, 11, 2)), dlv]), ["Date: 2026-11-03 23:59 UTC"])     # not a time: skipped
        self.assertEqual(self.date_of([(0x0E05, 0x0040, filetime(2026, 11, 2)), (0x0E07, 0x0040, filetime(2026, 11, 2)), (0x0038, 0x0040, filetime(2026, 11, 2)), (0x003A, 0x0040, filetime(2026, 11, 2))]), [])

    def test_the_years_1990_to_2200_and_a_date_out_of_range_falls_back_to_the_next_one(self):
        ok = (0x0E06, 0x0040, filetime(2026, 5, 6, 7, 8))
        for year, month, day, hour, minute, shown in ((1990, 1, 1, 0, 0, "1990-01-01 00:00"), (2200, 12, 31, 23, 59, "2200-12-31 23:59")):
            self.assertEqual(self.date_of([(0x0039, 0x0040, filetime(year, month, day, hour, minute))]), [f"Date: {shown} UTC"])
        for year, month, day, hour, minute in ((1989, 12, 31, 23, 59), (2201, 1, 1, 0, 0), (1601, 1, 2, 0, 0), (9000, 1, 1, 0, 0)):
            with self.subTest(year):
                bad = (0x0039, 0x0040, filetime(year, month, day, hour, minute)) if year > 1601 else (0x0039, 0x0040, struct.pack("<Q", 10_000_000 * 86400))
                self.assertEqual(self.date_of([bad]), [])
                self.assertEqual(self.date_of([bad, ok]), ["Date: 2026-05-06 07:08 UTC"])

    def test_a_time_too_large_for_a_date_falls_back_to_the_next_one(self):
        huge = (0x0039, 0x0040, struct.pack("<Q", 2 ** 64 - 1))
        self.assertEqual(self.date_of([huge]), [])
        self.assertEqual(self.date_of([huge, (0x0E06, 0x0040, filetime(2026, 5, 6, 7, 8))]), ["Date: 2026-05-06 07:08 UTC"])


class People(unittest.TestCase):
    def head(self, **kw):
        return read_lines(build(mail(**kw)))

    def test_name_and_address_in_every_combination(self):
        for sender, shown in ((("Ann", ""), "From: Ann"), (("", "ann@example.test"), "From: ann@example.test"), (("Ann", "ann@example.test"), "From: Ann <ann@example.test>"),
                              (("ANN@example.test", "ann@Example.test"), "From: ANN@example.test"), (("  Ann  ", "  a@example.test "), "From: Ann <a@example.test>"),
                              (("Ann\t  Lee", "a@example.test"), "From: Ann Lee <a@example.test>")):
            with self.subTest(sender):
                self.assertEqual(self.head(sender=sender)[0], shown)
        self.assertNotIn("From", "".join(self.head(sender=("  ", " "))))

    def test_the_address_comes_from_the_first_property_that_has_one(self):
        lines = self.head(sender=("Ann", ""), extra={"__substg1.0_5D01001F": u("smtp@example.test")})
        self.assertEqual(lines[0], "From: Ann <smtp@example.test>")
        lines = self.head(sender=("Ann", "ann@example.test"), extra={"__substg1.0_5D01001F": u("smtp@example.test")})
        self.assertEqual(lines[0], "From: Ann <ann@example.test>")
        lines = self.head(to=(), cc=(), extra={"__recip_version1.0_#0": recip("Bob", smtp="smtp@example.test", addr="other@example.test"),
                                               "__recip_version1.0_#1": recip("Dee", addr="dee@example.test"), "__recip_version1.0_#2": recip(None, smtp="x@example.test")})
        self.assertEqual(lines[1], "To: Bob <smtp@example.test>; Dee <dee@example.test>; x@example.test")

    def test_recipients_are_listed_by_kind_and_the_header_names_are_only_a_fallback(self):
        lines = self.head(to=(), cc=(), extra={"__substg1.0_0E04001F": u("Header To"), "__substg1.0_0E03001F": u("Header Cc"),
                                               "__recip_version1.0_#0": recip("Bob", smtp="b@example.test", kind=1), "__recip_version1.0_#1": recip("Cy", smtp="c@example.test", kind=2),
                                               "__recip_version1.0_#2": recip("Hidden", smtp="h@example.test", kind=3), "__recip_version1.0_#3": recip("Zed", smtp="z@example.test", kind=0),
                                               "__recip_version1.0_#4": recip("Noprops", smtp="n@example.test", props=False), "__recip_version1.0_#5": recip(None, None, None),
                                               "__recip_version1.0_#6": recip("Cz", smtp="cz@example.test", kind=2)})
        self.assertEqual(lines[1:3], ["To: Bob <b@example.test>; Noprops <n@example.test>", "Cc: Cy <c@example.test>; Cz <cz@example.test>"])
        self.assertNotIn("Hidden", "".join(lines))
        self.assertNotIn("Zed", "".join(lines))
        self.assertNotIn("Header", "".join(lines))
        lines = self.head(to=(), cc=(), extra={"__substg1.0_0E04001F": u("Header To"), "__substg1.0_0E03001F": u("Header Cc")})
        self.assertEqual(lines[1:3], ["To: Header To", "Cc: Header Cc"])

    def test_a_recipient_with_nothing_in_it_adds_nothing(self):
        lines = self.head(to=(), cc=(), extra={"__recip_version1.0_#0": recip(None, None, None), "__recip_version1.0_#1": recip("Bob", smtp="b@example.test")})
        self.assertEqual(lines[1], "To: Bob <b@example.test>")

    def test_the_header_lines_are_cleaned_and_a_blank_one_is_left_out(self):
        lines = self.head(subject="  Plan \t\n  review  zq\x07x ", cc=(), date=None)
        self.assertEqual(lines, ["From: Ann <ann@example.test>", "To: Bob <bob@example.test>", "Subject: Plan review zqx", "zqmsgbody the plan is on track"])
        self.assertEqual(self.head(subject="  \t ", cc=(), date=None), ["From: Ann <ann@example.test>", "To: Bob <bob@example.test>", "zqmsgbody the plan is on track"])

    def test_names_of_storages_are_not_case_sensitive_and_streams_never_count_as_storages(self):
        upper = {"__ATTACH_VERSION1.0_#00000000": {"__substg1.0_3707001F": u("x")}}
        self.assertTrue(msg_read.read(build(mail(extra=upper))).attachments)
        self.assertFalse(msg_read.read(build(mail(extra={"__attach_version1.0_#00000000": b"1234"}))).attachments)          # a stream of that name is no attachment
        self.assertTrue(msg_read.read(build(mail(attach=[("a", b"1")], extra={"__attach_version1.0_#00000009": b"x"}))).attachments)
        lines = read_lines(build(mail(to=(), cc=(), extra={"__RECIP_VERSION1.0_#00000000": recip("Bob", smtp="b@example.test")})))
        self.assertEqual(lines[1], "To: Bob <b@example.test>")
        lines = read_lines(build(mail(to=(), cc=(), extra={"__recip_version1.0_#00000000": b"12345678"})))
        self.assertNotIn("To:", "".join(lines))
        self.assertEqual(read_lines(build(mail(extra={SUBJECT: {"__substg1.0_0037001F": u("inner")}})))[3:], ["Date: 2026-11-30 09:00 UTC", "zqmsgbody the plan is on track"])      # a storage is no subject

    def test_a_stream_is_no_recipient_even_when_it_has_a_child_and_a_storage_is_no_property(self):
        good = build(mail(extra={"__recip_version1.0_#00000009": b"stream"}))
        child = struct.unpack_from("<I", good, entry_at(good, "__recip_version1.0_#00000000") + 76)[0]
        fake = patch32(good, entry_at(good, "__recip_version1.0_#00000009") + 76, child)        # a stream that says it holds Bob's streams
        self.assertEqual(read_lines(fake)[1], "To: Bob <bob@example.test>")
        lines = read_lines(build(mail(to=(), cc=(), extra={"__recip_version1.0_#0": {**recip("Bob", smtp="b@example.test"), "__substg1.0_3001001F": {"x": b"1"}}})))
        self.assertEqual(lines[1], "To: b@example.test")

    def test_a_file_over_the_size_limit_or_cut_by_the_caller_or_not_bytes_is_refused_as_too_big(self):
        good = build(mail())
        for raw, truncated in ((good, True), (good + b"\x00" * (1024 * 1024 - len(good) + 1), False), ("text", False), (None, False)):
            with self.assertRaises(msg_read.MsgRefused) as got:
                msg_read.read(raw, truncated)
            self.assertEqual(str(got.exception), "too big")
        self.assertEqual(msg_read.read(bytearray(good)).lines[-1], "zqmsgbody the plan is on track")

    def test_a_mail_with_no_header_or_no_text_is_refused(self):
        bare = dict(subject=None, sender=None, to=(), cc=(), date=None)
        refused(self, build(mail(**bare)), "a body and no header", "no mail headers")
        refused(self, build(mail(body="  \n ", **bare)), reason="no mail headers")
        refused(self, build(mail(body="   \n  ")), "headers and a blank body", "no text")
        refused(self, build(mail(body=None)), "headers and no body", "no text")
        refused(self, build(mail(body=None, html="<p>  </p>")), reason="no text")
        refused(self, build(mail(body=None, ansi=b"\x81x")), "an undefined Windows-1252 byte", "text does not decode")
        refused(self, build(mail(subject=None, extra={"__substg1.0_0037001F": b"\x00\xd8"})), "a lone surrogate", "text does not decode")
        refused(self, build(mail(subject=None, extra={"__substg1.0_0037001F": b"\x00\xd8x"})), "an odd number of bytes", "text does not decode")


class HtmlBodies(unittest.TestCase):
    def test_every_form_of_the_html_body(self):
        page = "<html><body><p>zqhtml caf\xe9 <b>bold</b></p></body></html>"
        for name, extra in (("binary", {"__substg1.0_10130102": page.encode()}), ("wide", {"__substg1.0_1013001F": u(page)}),
                            ("narrow", {"__substg1.0_1013001E": page.encode("cp1252")})):
            with self.subTest(name):
                self.assertEqual(read_lines(build(mail(body=None, extra=extra)))[-1], "zqhtml caf\xe9 bold")
                self.assertEqual(read_lines(build(mail(body="  \n", extra=extra)))[-1], "zqhtml caf\xe9 bold")        # a blank plain body gives way to the html
        lines = read_lines(build(mail(body=None, extra={"__substg1.0_10130102": b"<p>binary</p>", "__substg1.0_1013001F": u("<p>wide</p>")})))
        self.assertEqual(lines[-1], "binary")

    def test_control_characters_are_removed_from_every_form_of_the_html_body(self):
        for name, extra in (("binary", {"__substg1.0_10130102": b"<p>zq\x07html\x01</p>"}), ("wide", {"__substg1.0_1013001F": u("<p>zq\x07html\x01</p>")}),
                            ("narrow", {"__substg1.0_1013001E": b"<p>zq\x07html\x01</p>"})):
            with self.subTest(name):
                self.assertEqual(read_lines(build(mail(body=None, extra=extra)))[-1], "zqhtml")

    def test_a_narrow_html_body_of_the_wrong_kind_is_refused(self):
        refused(self, build(mail(body=None, extra={"__substg1.0_1013001E": b"<p>\x81</p>"})), reason="text does not decode")
        refused(self, build(mail(body=None, extra={"__substg1.0_1013001F": b"<p>\x00\xd8</p>"})), reason="text does not decode")


class Header(unittest.TestCase):
    def test_a_file_shorter_than_the_header_or_with_a_wrong_byte_order(self):
        good = build(mail())
        for cut in (0, 8, 76, 100, 511):
            refused(self, good[:cut], f"cut at {cut}", "not a mail" if cut == 0 else "not an OLE file" if cut < 512 else "odd sector size")
        refused(self, good[:511].ljust(511, b"\x00"), reason="not an OLE file")
        refused(self, b"\x00" * 700, reason="not a mail")
        refused(self, b"\x00" * 8 + good[8:], reason="not an OLE file")
        for order in (0xFFFF, 0, 0xFEFF, 0xFFFD):
            refused(self, put16(good, 28, order), f"byte order {order:X}", "odd sector size")
        self.assertTrue(msg_read.read(good))

    def test_the_sector_size_is_512_or_4096_and_the_mini_sector_64_whatever_else_is_consistent(self):
        for shift in (10, 11, 13):
            refused(self, build(mail(), shift=shift), f"a consistent file with sector shift {shift}", "odd sector size")
        for mini in (5, 7, 8):
            refused(self, build(mail(), mini_shift=mini), f"a consistent file with mini shift {mini}", "odd sector size")
        good = build(mail())
        refused(self, put16(good, 30, 12), "a version 3 file that says 4096-byte sectors")
        for shift in (0, 8, 10, 11, 13, 16, 31):
            refused(self, put16(good, 30, shift), f"sector shift {shift} in the header only", "odd sector size")
        for mini in (0, 5, 7, 12, 40):
            refused(self, put16(good, 32, mini), f"mini shift {mini} in the header only", "odd sector size")
        v4 = build(mail(), shift=12)
        for shift in (11, 13):
            refused(self, put16(v4, 30, shift), reason="odd sector size")
        refused(self, put16(v4, 30, 9), "a version 4 file that says 512-byte sectors")

    def test_the_cutoff_between_small_and_big_streams_is_4096(self):
        good = build(mail())
        for cutoff in (0, 64, 512, 4095, 4097, 8192, 0xFFFFFFFF):
            refused(self, patch32(good, 56, cutoff), f"cutoff {cutoff}", "odd sizes")
        refused(self, build(mail(), cutoff=4097), reason="odd sizes")
        self.assertTrue(msg_read.read(patch32(good, 56, 4096)))

    def test_the_counts_in_the_header_must_fit_the_file(self):
        good = build(mail())
        n_sectors = (len(good) - 512) // 512
        for name, off, value in (("FAT count 0", 44, 0), ("FAT count over the sectors", 44, n_sectors + 1), ("FAT count 2 when 1 is listed", 44, 2),
                                 ("mini FAT count over the sectors", 64, n_sectors + 1), ("mini FAT count huge", 64, 0xFFFFFFFF),
                                 ("DIFAT count over the sectors", 72, n_sectors + 1), ("DIFAT count huge", 72, 0xFFFFFFFF)):
            refused(self, patch32(good, off, value), name, "FAT is not complete" if name.startswith("FAT count 2") else "odd sizes")
        self.assertTrue(msg_read.read(patch32(patch32(good, 72, n_sectors), 68, END)))           # as many DIFAT blocks as sectors, none of them there: the list ends at once

    def test_a_chain_of_difat_blocks_must_be_whole(self):
        big = build(mail(body="zq " + "x" * 100000), header_fats=1, per_block=1)
        n_fat, first = struct.unpack_from("<I", big, 44)[0], struct.unpack_from("<I", big, 68)[0]
        self.assertEqual((n_fat, struct.unpack_from("<I", big, 72)[0]), (4, 3))
        self.assertTrue(msg_read.read(big))
        for declared in (0, 1, 2):
            refused(self, patch32(big, 72, declared), f"{declared} DIFAT blocks declared, 3 needed", "FAT is not complete")
        self.assertTrue(msg_read.read(patch32(big, 72, 4)))                                      # more declared than there are: the chain ends at END
        refused(self, patch32(big, 68, END), "the chain does not start", "FAT is not complete")
        refused(self, patch32(big, 68, 0x7FFFFFF0), "the chain starts outside the file", "FAT is not complete")
        refused(self, patch32(big, sector_at(big, first) + 508, 0x7FFFFFF0), "the second block is outside the file", "FAT is not complete")
        refused(self, patch32(big, sector_at(big, first) + 508, FREE), "the chain ends in a free sector", "FAT is not complete")
        refused(self, patch32(big, sector_at(big, first) + 508, first), "the first block points at itself", "FAT is not complete")
        second = struct.unpack_from("<I", big, sector_at(big, first) + 508)[0]
        refused(self, patch32(big, sector_at(big, second) + 508, first), "the third block points back at the first", "FAT is not complete")
        refused(self, patch32(big, sector_at(big, second) + 508, second), "the third block points at itself", "FAT is not complete")

    def test_a_difat_block_that_loops_cannot_make_up_the_missing_fat_sectors(self):
        small = build(mail(), header_fats=0, per_block=1)
        block = struct.unpack_from("<I", small, 68)[0]
        self.assertTrue(msg_read.read(small))
        looping = patch32(patch32(patch32(small, 44, 2), 72, 2), sector_at(small, block) + 508, block)
        refused(self, looping, "the one block names the one FAT sector again and again", "FAT is not complete")
        refused(self, patch32(small, 44, 2), "a second FAT sector is declared and none is listed", "FAT is not complete")

    def test_a_bad_difat_pointer_is_ignored_when_the_fat_is_whole_and_refused_when_it_is_not(self):
        good = build(mail())
        for start in (0x7FFFFFF0, 0x1000, END, FREE, (len(good) - 512) // 512):
            self.assertTrue(msg_read.read(patch32(patch32(good, 72, 1), 68, start)), start)
        small = build(mail(), header_fats=0, per_block=1)
        refused(self, patch32(small, 68, 0x7FFFFFF0), reason="FAT is not complete")
        refused(self, patch32(small, 68, (len(small) - 512) // 512), reason="FAT is not complete")
        extra = patch32(small, sector_at(small, struct.unpack_from("<I", small, 68)[0]) + 4, 2)         # a second FAT sector named, one is enough
        self.assertTrue(msg_read.read(extra))

    def test_the_first_entry_must_be_the_root_storage(self):
        good = build(mail())
        for kind in (0, 1, 2, 3, 4, 6):
            refused(self, good[:entry_at(good, "Root Entry") + 66] + bytes([kind]) + good[entry_at(good, "Root Entry") + 67:], f"first entry kind {kind}", "no root entry")
        self.assertTrue(msg_read.read(good))


class Directory(unittest.TestCase):
    def test_the_directory_has_at_most_2000_entries(self):
        for n in (2001, 2004, 2005, 2008, 4000):
            refused(self, build(mail(), dir_entries=n), f"{n} entries", "too many entries" if n <= 2004 else "directory chain broken, looping or too long")
        refused(self, build(mail(), shift=12, dir_entries=1985), "63 sectors of 32", "too many entries")
        refused(self, build(mail(), shift=12, dir_entries=2016), reason="too many entries")
        refused(self, build(mail(), shift=12, dir_entries=2017), reason="directory chain broken, looping or too long")

    def test_a_directory_chain_must_end_with_END_and_stay_inside_the_file(self):
        good = build(mail())
        chain = chain_of(good, struct.unpack_from("<I", good, 48)[0])
        self.assertGreater(len(chain), 2)
        refused(self, patch32(good, fat_at(good, chain[-1]), FREE), "ends in a free sector", "directory chain broken, looping or too long")
        refused(self, patch32(good, fat_at(good, chain[-1]), 0x7FFFFFF0), "ends outside the FAT", "directory chain broken, looping or too long")
        refused(self, patch32(good, fat_at(good, chain[-1]), chain[0]), "loops back to the start", "directory chain broken, looping or too long")
        refused(self, patch32(good, fat_at(good, chain[1]), chain[1]), "loops on one sector", "directory chain broken, looping or too long")
        refused(self, patch32(good, 48, END), "no directory", "too many entries")
        refused(self, patch32(good, 48, FREE), "a free directory", "directory chain broken, looping or too long")
        n_sectors = (len(good) - 512) // 512
        refused(self, patch32(good, 48, n_sectors), "the first sector past the end", "sector past the end")
        self.assertTrue(msg_read.read(good + b"\x00" * 100), "a few bytes after the last sector are not a sector and are not read")
        refused(self, patch32(good + b"\x00" * 100, 48, n_sectors), "the half sector at the end", "sector past the end")
        refused(self, patch32(good, fat_at(good, chain[-1]), n_sectors), "a chain into the first sector past the end", "sector past the end")

    def test_unused_entries_and_entries_with_odd_names_are_skipped_or_refused(self):
        good = build(mail(), balanced=True)                                                       # the subject is a leaf of the tree, so the others are still reachable
        subject = entry_at(good, SUBJECT)
        base = read_lines(good)
        without = [x for x in base if not x.startswith("Subject")]
        self.assertEqual(read_lines(good[:subject + 66] + b"\x00" + good[subject + 67:]), without)                  # kind 0: unused, though it carries data; the next entries are still read
        for length in (0, 1, 65, 66, 100, 0xFFFF):
            self.assertEqual(read_lines(put16(good, subject + 64, length)), without, f"name length {length}")
        for length in (3, 5, 63):
            refused(self, put16(good, subject + 64, length), f"name length {length}: not whole UTF-16 characters", "entry name")
        lone = good[:subject] + b"\x00\xd8".ljust(64, b"\x00") + good[subject + 64:]
        refused(self, put16(lone, subject + 64, 4), "a lone surrogate in a name", "entry name")
        self.assertEqual(read_lines(put16(lone, subject + 64, 2)), without, "an empty name")

    def test_both_siblings_of_a_search_tree_are_visited_in_tree_order(self):
        tree = mail()
        names = list(tree)
        order = []

        def pre(ids):
            if ids:
                mid = len(ids) // 2
                order.append(ids[mid])
                pre(ids[:mid])
                pre(ids[mid + 1:])
        pre(names)
        for kw, want in (({"balanced": True}, order), ({}, names)):
            ole = msg_read._Ole(build(tree, **kw))
            self.assertEqual([ole.entries[i].name for i in ole.children(0)], want)
        self.assertEqual(read_lines(build(tree, balanced=True)), GoodAtTheLimits.BASE)

    def test_a_tree_that_points_outside_or_back_is_refused(self):
        good = build(mail())
        top = entry_at(good, "Root Entry")
        n_entries = 4 * len(chain_of(good, struct.unpack_from("<I", good, 48)[0]))
        refused(self, patch32(good, top + 76, n_entries), "the child is the first entry after the last", "directory tree loops")
        refused(self, patch32(good, top + 76, n_entries + 5000), reason="directory tree loops")
        refused(self, patch32(good, entry_at(good, SUBJECT) + 72, n_entries), "a right sibling past the end", "directory tree loops")
        refused(self, patch32(good, entry_at(good, SUBJECT) + 68, n_entries), "a left sibling past the end", "directory tree loops")
        refused(self, patch32(good, entry_at(good, SUBJECT) + 68, entry_at_index(good, SUBJECT)), "a left sibling that is itself", "directory tree loops")
        first_recip = entry_at(good, "__recip_version1.0_#00000000")
        refused(self, patch32(good, first_recip + 76, entry_at_index(good, "__recip_version1.0_#00000000")), "a recipient that holds itself", "directory tree loops")

    def test_a_stream_named_like_a_property_but_stored_as_a_storage_is_not_read(self):
        data = build(mail(extra={SUBJECT: {"x": b"1"}, "__substg1.0_0C1A001F": {}}))
        self.assertEqual(read_lines(data)[0], "From: ann@example.test")


def entry_at_index(data, name):
    return (entry_at(data, name) - sector_at(data, struct.unpack_from("<I", data, 48)[0])) // 128


class Streams(unittest.TestCase):
    def test_at_most_400_streams_are_read_from_one_file(self):
        def mail_with(n_named, n_bare, cc_header):
            recips = {f"__recip_version1.0_#{i:08X}": recip(f"N{i}", smtp=f"n{i}@example.test") for i in range(n_named)}
            recips.update({f"__recip_version1.0_#{n_named + i:08X}": recip(f"B{i}") for i in range(n_bare)})
            if cc_header:
                recips["__substg1.0_0E03001F"] = u("Cc header")
            return build(mail(to=(), cc=(), extra=recips))

        def count(data):
            seen = []
            real = msg_read._Ole.stream
            with mock.patch.object(msg_read._Ole, "stream", lambda self, i: (seen.append(i), real(self, i))[1]):
                msg_read.read(data)
            return len(seen)
        self.assertEqual(msg_read.MAX_TEXT_STREAMS, 400)
        exact = mail_with(130, 2, True)                           # 5 streams of the mail, 1 more for the Cc header, 3 for each named recipient, 2 for each bare one
        self.assertEqual(count(exact), 400)
        self.assertTrue(msg_read.read(exact))
        for data in (mail_with(130, 3, True), mail_with(131, 1, True), mail_with(131, 2, False)):
            with self.subTest(count_all(data)):
                self.assertGreater(count_all(data), 400)
                refused(self, data, reason="too many streams read")
        self.assertEqual(count(mail_with(130, 1, True)), 398)
        self.assertEqual(count(mail_with(130, 1, False)), 397)
        self.assertEqual(count(mail_with(129, 3, True)), 399)
        self.assertTrue(msg_read.read(mail_with(129, 3, True)))

    def test_a_stream_may_not_be_larger_than_the_limits_or_than_the_file(self):
        good = build(mail())
        subject = entry_at(good, SUBJECT)
        for size in (1024 * 1024 + 1, 1024 * 1024 + 2, 2 ** 32, 2 ** 63, 2 ** 64 - 1, len(good) + 1):
            refused(self, put64(good, subject + 120, size), f"size {size}", "stream too big" if size > 1024 * 1024 else None)
        root = entry_at(good, "Root Entry")
        for size in (1024 * 1024 + 1, 2 ** 40, 2 ** 64 - 1):
            refused(self, put64(good, root + 120, size), f"root size {size}", "stream too big")
        n_sectors = (len(good) - 512) // 512
        for count in (n_sectors * 512 // 512 + 5, 2 ** 31):                                    # a mini FAT bigger than the file
            refused(self, patch32(good, 64, count))

    def test_a_big_stream_that_loops_or_is_cut_short_is_refused(self):
        data = build(mail(body=None, ansi=b"x" * 5000))
        start = struct.unpack_from("<I", data, entry_at(data, "__substg1.0_1000001E") + 116)[0]
        chain = chain_of(data, start)
        self.assertEqual(len(chain), 10)
        self.assertEqual(read_lines(data)[-1], "x" * 5000)
        refused(self, patch32(data, fat_at(data, chain[2]), chain[0]), "loops to the start", "chain broken or looping")
        refused(self, patch32(data, fat_at(data, chain[2]), chain[1]), "loops on the one before", "chain broken or looping")
        refused(self, patch32(data, fat_at(data, chain[2]), chain[2]), "loops on itself", "chain broken or looping")
        refused(self, patch32(data, fat_at(data, chain[2]), END), "ends too early", "chain broken or looping")
        refused(self, patch32(data, fat_at(data, chain[2]), FREE), "free sector", "chain broken or looping")
        refused(self, patch32(data, fat_at(data, chain[2]), 0x7FFFFFF0), "outside the FAT", "chain broken or looping")
        refused(self, data[:sector_at(data, chain[9]) + 100], "the last sector cut", "sector past the end")
        refused(self, data[:sector_at(data, chain[9])], "the last sector missing", "sector past the end")
        refused(self, patch32(data, fat_at(data, chain[2]), len(data) // 512), "a sector past the end that the FAT can name", "sector past the end")

    def test_a_small_stream_that_loops_or_is_cut_short_is_refused(self):
        data = build(mail(body=None, ansi=b"x" * 200))
        entry = entry_at(data, "__substg1.0_1000001E")
        start = struct.unpack_from("<I", data, entry + 116)[0]
        minifat = struct.unpack_from("<I", data, 60)[0]
        at = lambda n: sector_at(data, minifat) + 4 * n
        self.assertEqual([struct.unpack_from("<I", data, at(start + k))[0] for k in range(4)], [start + 1, start + 2, start + 3, END])
        self.assertEqual(read_lines(data)[-1], "x" * 200)
        refused(self, patch32(data, at(start + 1), start), "loops to the start", "mini chain broken or looping")
        refused(self, patch32(data, at(start + 2), start + 1), "loops on the one before", "mini chain broken or looping")
        refused(self, patch32(data, at(start + 1), END), "ends too early", "mini chain broken or looping")
        refused(self, patch32(data, at(start + 1), FREE), "free", "mini chain broken or looping")
        refused(self, patch32(data, at(start + 1), 0x7FFFFFF0), "outside the mini FAT", "mini chain broken or looping")
        refused(self, patch32(data, at(start + 1), 128), "the first entry past the mini FAT sector", "mini chain broken or looping")
        refused(self, patch32(data, at(start + 1), 127), "an entry of the mini FAT beyond the mini stream", "mini sector past the end")
        root = entry_at(data, "Root Entry")
        size = struct.unpack_from("<Q", data, root + 120)[0]
        self.assertGreater(size, 64)
        refused(self, put64(data, root + 120, size - 1), "the mini stream is a byte short: the last small stream is cut", "mini sector past the end")
        refused(self, put64(data, root + 120, size - 64), "a whole mini sector short", "mini sector past the end")
        refused(self, put64(data, root + 120, 0), "no mini stream at all", "mini sector past the end")
        refused(self, patch32(data, root + 116, END), "no mini stream at all (no start)", "mini sector past the end")
        refused(self, patch32(data, root + 116, FREE), reason="mini sector past the end")
        refused(self, patch32(data, 60, END), "no mini FAT at all", "mini chain broken or looping")
        refused(self, patch32(data, 64, 0), "a mini FAT of no sectors", "mini chain broken or looping")

    def test_a_mail_whose_streams_are_all_big_has_no_mini_stream_to_read(self):
        tree = {SUBJECT: u("S" * 2100), BODY: u("zqbig " + "b" * 2100), "__substg1.0_0C1A001F": u("A" * 2100)}
        data = build(tree)
        self.assertEqual((struct.unpack_from("<I", data, 60)[0], struct.unpack_from("<I", data, 64)[0]), (END, 0))
        self.assertEqual(read_lines(data), ["From: " + "A" * 2100, "Subject: " + "S" * 2100, "zqbig " + "b" * 2100])
        for start, size in ((END, 64), (FREE, 64), (END, 0)):
            root = entry_at(data, "Root Entry")
            self.assertTrue(msg_read.read(put64(patch32(data, root + 116, start), root + 120, size)), (start, size))
        for n_mini, mini_start in ((1, END), (1, FREE), (0, 5), (0, 0)):
            self.assertTrue(msg_read.read(patch32(patch32(data, 64, n_mini), 60, mini_start)), (n_mini, mini_start))

    def test_the_mini_stream_is_only_entered_for_a_small_stream_that_is_read(self):
        tree = {SUBJECT: u("S" * 2100), BODY: u("zqbig " + "b" * 2100), "__substg1.0_0C1A001F": u("A" * 2100), "__attach_version1.0_#00000000": {"__substg1.0_3707001F": u("small")}}
        data = build(tree)
        self.assertNotEqual(struct.unpack_from("<I", data, 60)[0], END)                           # a mini FAT is there: the attachment's name is a small stream
        root = entry_at(data, "Root Entry")
        want = ["From: " + "A" * 2100, "Subject: " + "S" * 2100, "zqbig " + "b" * 2100]
        self.assertEqual(read_lines(data), want)
        for start, size in ((END, 64), (FREE, 64), (END, 0), (END, 2 ** 40)):
            self.assertEqual(read_lines(put64(patch32(data, root + 116, start), root + 120, size)), want, (start, size))      # nothing reads the mini stream

    def test_the_stream_limit_is_one_mebibyte_exactly(self):
        """MAX_BYTES (the file) is the same size, so no whole file can hold a stream of that size: the reader's own class is used on a bigger file."""
        limit = 1024 * 1024
        data = build({"fits": b"x" * limit, "over": b"y" * (limit + 1)})
        ole = msg_read._Ole(data)
        index = {e.name: i for i, e in enumerate(ole.entries)}
        self.assertEqual(len(ole.stream(index["fits"])), limit)
        with self.assertRaises(msg_read.MsgRefused) as got:
            ole.stream(index["over"])
        self.assertEqual(str(got.exception), "stream too big")
        fits, over = ole.entries[index["fits"]].start, ole.entries[index["over"]].start
        self.assertEqual(len(ole._chain(fits, limit)), limit)
        self.assertEqual(ole._chain(fits, 0), b"")
        for start, size in ((over, limit + 1), (fits, limit + 1), (fits, -1)):
            with self.assertRaises(msg_read.MsgRefused) as got:
                ole._chain(start, size)
            self.assertEqual(str(got.exception), "stream too big", size)

    def test_an_attachment_stream_is_not_read_even_when_it_is_cut_short_or_loops(self):
        data = build(mail(attach=[("x.txt", b"y" * 5000)]))
        stream = entry_at(data, "__substg1.0_37010102")
        broken = put64(data, stream + 120, 2 ** 62)
        self.assertTrue(msg_read.read(broken).attachments)


def count_all(data):
    seen = []
    real = msg_read._Ole.stream
    with mock.patch.object(msg_read._Ole, "stream", lambda self, i: (seen.append(i), real(self, i))[1]):
        try:
            msg_read.read(data)
        except msg_read.MsgRefused:
            pass
    return len(seen)


class AttachFlag(Msg):
    def test_a_folder_with_no_mail_has_no_attachment_and_no_row_for_one(self):
        self.put("a.txt", "zqmsgbody plain text")
        self.put("b.md", "zqmsgbody markdown")
        self.put("c.msg", build(mail()), binary=True)
        self.put("d.eml", "From: a@example.test\nSubject: s\n\nzqmsgbody mail\n")
        direct, indexed = self.both()
        self.assertFalse(direct.attachments)
        self.assertFalse(indexed.attachments)
        self.assertEqual(self.rows("SELECT label FROM attach"), [])
        self.assertFalse(ask_index.has_attachments(self.data, "P1"))

    def rows(self, sql):
        import sqlite3
        db = sqlite3.connect(ask_index.path_for(self.data, "P1"))
        try:
            return db.execute(sql).fetchall()
        finally:
            db.close()

    def test_only_a_mail_that_was_kept_and_had_an_attachment_has_a_row(self):
        self.put("keep.msg", build(mail(attach=[("a", b"1234")])), binary=True)
        self.put("plain.msg", build(mail()), binary=True)
        self.put("left.msg", build(mail(body="zqmsgbody " + "password = " + "hunter2" * 3, attach=[("a", b"1234")])), binary=True)
        self.put("bad.msg", build(mail())[:700], binary=True)
        self.put("both.txt", "zqmsgbody text")
        self.build()
        self.assertEqual(self.rows("SELECT label FROM attach ORDER BY label"), [("saved/keep.msg",)])
        self.assertTrue(ask_index.has_attachments(self.data, "P1"))
        self.assertEqual(self.rows("SELECT label, state FROM files WHERE label LIKE '%left.msg'"), [("saved/left.msg", "safety")])

    def test_a_stale_row_for_a_mail_that_is_no_longer_indexed_says_nothing(self):
        self.put("keep.msg", build(mail(attach=[("a", b"1234")])), binary=True)
        self.build()
        self.assertTrue(ask_index.has_attachments(self.data, "P1"))
        import sqlite3
        db = sqlite3.connect(ask_index.path_for(self.data, "P1"))
        db.execute("UPDATE files SET state='type'")
        db.commit()
        db.close()
        self.assertFalse(ask_index.has_attachments(self.data, "P1"))
        db = sqlite3.connect(ask_index.path_for(self.data, "P1"))
        db.execute("DELETE FROM files")
        db.commit()
        db.close()
        self.assertIs(ask_index.has_attachments(self.data, "P1"), False)

    def test_no_index_or_an_index_that_cannot_be_read_says_no(self):
        self.assertIs(ask_index.has_attachments(self.data, "P1"), False)
        self.put("keep.msg", build(mail(attach=[("a", b"1234")])), binary=True)
        self.build()
        self.assertTrue(ask_index.has_attachments(self.data, "P1"))
        import sqlite3
        db = sqlite3.connect(ask_index.path_for(self.data, "P1"))
        db.execute("DROP TABLE attach")
        db.commit()
        db.close()
        self.assertIs(ask_index.has_attachments(self.data, "P1"), False)                          # the table is made again, empty
        ask_index.path_for(self.data, "P1").write_bytes(b"this is not a database" * 100)
        self.assertIs(ask_index.has_attachments(self.data, "P1"), False)                          # not a database: it cannot be opened
        ask_index.path_for(self.data, "P1").unlink()
        import sqlite3
        db = sqlite3.connect(ask_index.path_for(self.data, "P1"))
        db.executescript("CREATE TABLE files(label TEXT PRIMARY KEY); CREATE TABLE attach(label TEXT PRIMARY KEY); INSERT INTO attach VALUES('a'); INSERT INTO files VALUES('a');")
        db.close()
        self.assertIs(ask_index.has_attachments(self.data, "P1"), False)                          # opens, but the query fails: no column `state`

    def test_the_folder_of_a_new_index_is_kept_out_of_the_backup_once(self):
        with mock.patch("clark.platform.exclude_from_backup") as skip:
            db = ask_index._open(self.data / "fresh", "P1")
            db.close()
            skip.assert_called_once_with(ask_index.path_for(self.data / "fresh", "P1").parent)
            db = ask_index._open(self.data / "fresh", "P1")
            db.close()
            self.assertEqual(skip.call_count, 1)


if __name__ == "__main__":
    unittest.main()
