"""Row 1723: ask clark reads old Word files (.doc: the main document text only; standard library OLE and Word reader `doc_read`), on the index path (ask_service.py:332) and the direct path (:334).
Headers, footers, footnotes and the rest are never read; an encrypted, damaged or hostile .doc is counted in `type`, never `safety`; attaching an old .doc stays refused. Made-up files only.

Run: python3 dev/run_tests.py test_ask_doc_read
"""
import struct
import unittest
from unittest import mock

from _paths import SRC  # noqa: F401

import _doc_make as dm
from _msg_make import build
from test_ask_index_1366 import Base, ix
from test_ask_msg_read import fat_entry_offset, patch32
from clark import ask_index, ask_passages, ask_service


def doc_read():
    from clark import doc_read as module        # imported here so each test fails on the missing module by itself
    return module


def lines_of(raw, truncated=False):
    return doc_read().read(raw, truncated).lines


def text_of(got):
    return "\n".join(p.text for p in got.passages)


class Doc(Base):
    def direct(self, q="zqdocbody"):
        return ask_passages.folder_data([str(self.box)], self.data, q)

    def indexed(self, q="zqdocbody"):
        self.build()
        return ask_index.folder_data(self.data, "P1", q)

    def both(self, q="zqdocbody"):
        return self.direct(q), self.indexed(q)


class Wiring(Doc):
    def test_a_doc_file_gives_passages_on_the_index_path_332(self):
        self.put("inbox/plan.doc", dm.doc(), binary=True)
        got = self.indexed()
        self.assertEqual((got.other, got.safety, got.limit, got.pdf), (0, 0, 0, 0))
        self.assertIn("First paragraph zqdocbody", text_of(got))
        self.assertTrue(got.passages[0].label.startswith("saved/inbox/plan.doc"), got.passages[0].label)
        self.assertRegex(got.passages[0].label, r", modified \d{4}-\d\d-\d\d$")
        self.assertFalse(got.attachments)
        self.assertEqual(ix.status(self.data, "P1", [self.box])["type"], 0)

    def test_a_doc_file_gives_passages_on_the_passages_path_334(self):
        self.put("inbox/plan.doc", dm.doc(), binary=True)
        got = self.direct()
        self.assertEqual((got.other, got.safety, got.limit, got.pdf), (0, 0, 0, 0))
        self.assertIn("First paragraph zqdocbody", text_of(got))
        self.assertEqual([p.label for p in got.passages], ["saved/inbox/plan.doc"])

    def test_the_type_note_no_longer_counts_doc_and_still_counts_other_types(self):
        self.put("a.doc", dm.doc(), binary=True)
        self.put("b.bin", b"\x89BIN", binary=True)
        for got in self.both():
            self.assertEqual(got.other, 1)
            self.assertEqual(ask_service.folder_notes(got), ["1 file was not read because of its type."])
        self.put("c.xyz", b"\x00\x01", binary=True)
        for got in self.both():
            self.assertEqual(ask_service.folder_notes(got), ["2 files were not read because of its type."])

    def test_a_doc_is_read_beside_a_text_file_and_the_limit_note_stays_separate(self):
        self.put("a.doc", dm.doc(), binary=True)
        self.put("b.md", "zqdocbody in a note")
        with mock.patch.object(ask_passages, "MAX_FILES_READ", 1):
            got = self.direct()
        self.assertEqual((got.other, got.limit), (0, 1))
        notes = ask_service.folder_notes(got)
        self.assertEqual(notes, ["1 file was not opened because the limit for one question was reached."])
        self.assertNotIn("type", notes[0])

    def test_a_cut_doc_beside_a_good_one_leaves_the_good_one_read(self):
        self.put("bad.doc", dm.doc()[:700], binary=True)
        self.put("good.doc", dm.doc(), binary=True)
        for got in self.both():
            self.assertEqual((got.other, got.safety), (1, 0))
            self.assertIn("zqdocbody", text_of(got))

    def test_footnotes_and_headers_are_not_in_any_passage(self):
        self.put("n.doc", dm.doc(footnotes="zqfootnote text\r", headers="zqheader text\r"), binary=True)
        for got in self.both():
            self.assertIn("zqdocbody", text_of(got))
            self.assertNotIn("zqfootnote", text_of(got))
            self.assertNotIn("zqheader", text_of(got))
        self.assertEqual(self.direct("zqfootnote").passages, ())

    def test_attaching_an_old_doc_stays_refused(self):
        from test_ask_files_logic import add
        got = add([], [("old.doc", 10)])
        self.assertEqual(got["names"], [])
        self.assertEqual(got["notes"], ["old.doc cannot be used. Add text, Markdown, CSV, PDF, Word, Excel, PowerPoint, PNG or JPEG files."])


class Reads(unittest.TestCase):
    def test_a_plain_doc_gives_one_line_for_each_paragraph(self):
        got = doc_read().read(dm.doc())
        self.assertEqual(got.lines, ["First paragraph zqdocbody", "Second paragraph"])
        self.assertFalse(got.attachments)

    def test_the_table_stream_may_be_0Table_or_1Table_as_the_flag_says(self):
        for which in (0, 1):
            self.assertEqual(lines_of(dm.doc(which=which))[0], "First paragraph zqdocbody", which)

    def test_unicode_text_in_a_16_bit_piece_is_read(self):
        text = "Zqürich plan €100 日本 zqdocbody\rline two\r"
        self.assertEqual(lines_of(dm.doc(main=text, wide=True)), ["Zqürich plan €100 日本 zqdocbody", "line two"])

    def test_an_8_bit_piece_is_windows_1252(self):
        self.assertEqual(lines_of(dm.doc(main="café “quoted” € zqdocbody\r")), ["café “quoted” € zqdocbody"])

    def test_a_fast_saved_complex_file_with_pieces_out_of_order_and_mixed_kinds_is_read_in_character_order(self):
        pieces = [("alpha zqdocbody one\r", False), ("beta € wide two\r", True), ("gamma three\r", False)]
        for reverse in (False, True):
            raw = dm.doc(main=pieces, complex_=True, reverse=reverse)
            self.assertEqual(lines_of(raw), ["alpha zqdocbody one", "beta € wide two", "gamma three"], reverse)

    def test_a_paragraph_cut_in_two_pieces_is_one_line(self):
        self.assertEqual(lines_of(dm.doc(main="Joined zqdoc body here\r", split=11)), ["Joined zqdoc body here"])

    def test_footnotes_headers_and_footers_are_not_read_only_the_main_text(self):
        got = lines_of(dm.doc(footnotes="zqfootnote\r", headers="zqheader zqfooter\r"))
        self.assertEqual(got, ["First paragraph zqdocbody", "Second paragraph"])
        got = lines_of(dm.doc(footnotes="zqfootnote\r", headers="zqheader\r", complex_=True, reverse=True, wide=True))
        self.assertEqual(got, ["First paragraph zqdocbody", "Second paragraph"])

    def test_control_characters_are_removed_and_a_table_cell_mark_is_not_left_in(self):
        got = lines_of(dm.doc(main="cell one\x07cell two\x07\x07\rzqdocbody\x01\x0b\x08 end\r"))
        joined = "\n".join(got)
        for bad in ("\x07", "\x01", "\x08"):
            self.assertNotIn(bad, joined)
        self.assertIn("cell one", joined)
        self.assertIn("cell two", joined)
        self.assertIn("zqdocbody", joined)

    def test_a_file_with_no_text_is_refused(self):
        for main in ("", "\r\r\r", "\x01\x02\x03\r"):
            with self.assertRaises(doc_read().DocRefused, msg=repr(main)):
                doc_read().read(dm.doc(main=main))


class Refusals(unittest.TestCase):
    """A refusal is a DocRefused; both read paths count it as `type` (see Hostile)."""

    def hostile(self):
        word, table = dm.parts()
        good = dm.ole(word, table)
        first_dir = struct.unpack_from("<I", good, 48)[0]

        def fib32(offset, value):
            return dm.ole(word[:offset] + struct.pack("<I", value) + word[offset + 4:], table)

        def fib16(offset, value):
            return dm.ole(word[:offset] + struct.pack("<H", value) + word[offset + 2:], table)

        def clx_with(plc_edit):
            return dm.ole(word, plc_edit(bytearray(table)))
        pcd0 = 1 + 4 + 4 * 2                                  # the first PCD in the Clx: the 0x02 byte, lcb, then 2 character positions (one piece)
        word2, table2 = dm.parts(main=["abc zqdocbody\r", "def\r"])      # two pieces: character positions 0, 14, 18
        return {
            "empty": b"",
            "junk": bytes(range(256)) * 20,
            "wrong signature": b"\x00" * 8 + good[8:],
            "header only": good[:512],
            "cut in half": good[: len(good) // 2],
            "directory chain loops": patch32(good, fat_entry_offset(good, first_dir), first_dir),
            "FAT count huge": patch32(good, 44, 0x7FFFFFFF),
            "no WordDocument stream": build({"1Table": table}),
            "no table stream": build({"WordDocument": word}),
            "the other table stream named by the flag is missing": build({"WordDocument": word, "0Table": table}),
            "wIdent is not a Word file": fib16(dm.OFF_WIDENT, 0x1234),
            "an older Word (nFib 0x0065)": fib16(dm.OFF_NFIB, 0x0065),
            "a FIB shorter than its own counts": dm.ole(word[:0x60], table),
            "the Clx lies past the table stream": fib32(dm.OFF_FC_CLX, 0x7FFFFFF0),
            "the Clx size is huge": fib32(dm.OFF_LCB_CLX, 0xFFFFFFF0),
            "the Clx size is zero": fib32(dm.OFF_LCB_CLX, 0),
            "ccpText is huge": fib32(dm.OFF_CCP_TEXT, 0x7FFFFFFF),
            "ccpText is larger than the pieces cover": fib32(dm.OFF_CCP_TEXT, 100000),
            "a piece starts past the WordDocument stream": clx_with(lambda t: (t.__setitem__(slice(pcd0 + 2, pcd0 + 6), struct.pack("<I", 0x3FFFFFF0 | dm.COMPRESSED)), t)[1]),
            "character positions go backwards": dm.ole(word2, bytes(table2[:9]) + struct.pack("<I", 0xFFFFFFF0) + bytes(table2[13:])),
            "the Clx has no piece table byte": clx_with(lambda t: (t.__setitem__(0, 0x07), t)[1]),
            "a Clx that is only a Prc": clx_with(lambda t: bytearray(b"\x01\x02\x00\x15\x08")),
        }

    def test_each_damaged_or_hostile_doc_is_refused(self):
        for name, raw in self.hostile().items():
            with self.subTest(name):
                with self.assertRaises(doc_read().DocRefused):
                    doc_read().read(raw)

    def test_an_encrypted_doc_is_refused_and_is_not_a_password_finding(self):
        raw = dm.doc(encrypted=True)
        with self.assertRaises(doc_read().DocRefused):
            doc_read().read(raw)

    def test_the_size_limit_is_one_mib_and_a_cut_file_is_refused(self):
        good = dm.doc()
        with self.assertRaises(doc_read().DocRefused):
            doc_read().read(good, truncated=True)
        with self.assertRaises(doc_read().DocRefused):
            doc_read().read(good + b"\x00" * (doc_read().MAX_BYTES - len(good) + 1))
        self.assertTrue(doc_read().read(good + b"\x00" * (doc_read().MAX_BYTES - len(good))).lines)

    def test_a_not_bytes_value_is_refused(self):
        with self.assertRaises(doc_read().DocRefused):
            doc_read().read("text")

    def test_too_many_directory_entries_are_refused(self):
        many = {f"stream{i}": b"x" for i in range(doc_read().MAX_ENTRIES + 100)}
        word, table = dm.parts()
        with self.assertRaises(doc_read().DocRefused):
            doc_read().read(build({"WordDocument": word, "1Table": table, **many}))

    def test_more_pieces_than_the_limit_are_refused_and_exactly_the_limit_is_read(self):
        n = doc_read().MAX_PIECES
        self.assertTrue(doc_read().read(dm.doc(main=["a zqdocbody\r"] + ["b"] * (n - 1))).lines)
        with self.assertRaises(doc_read().DocRefused):
            doc_read().read(dm.doc(main=["a zqdocbody\r"] + ["b"] * n))

    def overlapping(self, n, each, gap=0):
        """A tiny .doc whose n pieces of `each` characters start `gap` bytes after the previous one, in a stream of `each` bytes."""
        body = b"a" * ((n - 1) * gap + each)
        cps = [i * each for i in range(n + 1)]
        pcds = b"".join(struct.pack("<HIH", 0, ((dm.TEXT_AT + i * gap) * 2) | dm.COMPRESSED, 0) for i in range(n))
        plc = b"".join(struct.pack("<I", x) for x in cps) + pcds
        clx = b"\x02" + struct.pack("<I", len(plc)) + plc
        fib = dm.fib(n * each, 0, 0, 0, len(clx), dm.TEXT_AT + len(body))
        return dm.ole(fib.ljust(dm.TEXT_AT, b"\x00") + body, clx)

    def test_1999_overlapping_pieces_are_refused_and_the_memory_stays_small(self):
        import tracemalloc
        raw = self.overlapping(1999, 400000)
        self.assertLess(len(raw), 1 << 20)
        tracemalloc.start()
        try:
            with self.assertRaises(doc_read().DocRefused):
                doc_read().read(raw)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 50 * 1024 * 1024, peak)

    def test_a_main_text_over_the_character_cap_is_refused(self):
        raw = self.overlapping(2, 100, gap=100)
        self.assertTrue(doc_read().read(raw).lines)
        with mock.patch.object(doc_read(), "MAX_CHARS", 199), self.assertRaises(doc_read().DocRefused):
            doc_read().read(raw)

    def test_two_pieces_that_share_one_byte_are_refused_and_touching_pieces_are_read(self):
        with self.assertRaises(doc_read().DocRefused):
            doc_read().read(self.overlapping(2, 100, gap=99))
        self.assertTrue(doc_read().read(self.overlapping(2, 100, gap=100)).lines)

    def test_a_doc_is_an_eml_refusal_so_both_paths_count_it_as_type(self):
        from clark import eml_read
        self.assertTrue(issubclass(doc_read().DocRefused, eml_read.EmlRefused))


class Hostile(Doc):
    def test_a_damaged_or_hostile_doc_counts_as_type(self):
        cases = Refusals().hostile()
        for name, raw in cases.items():
            self.put(f"bad/{name.replace(' ', '_')}.doc", raw, binary=True)
        self.put("bad/encrypted.doc", dm.doc(encrypted=True), binary=True)
        self.put("good.doc", dm.doc(), binary=True)             # the good one is read and the bad ones are only counted
        for got in self.both():
            self.assertEqual((got.other, got.safety, got.limit, got.pdf), (len(cases) + 1, 0, 0, 0), got)
            self.assertIn("zqdocbody", text_of(got))
        self.assertEqual(ix.status(self.data, "P1", [self.box])["type"], len(cases) + 1)


if __name__ == "__main__":
    unittest.main()
