"""Read the text of an Outlook mail file (.msg) as plain lines (row 1722; the reader for ask clark). Standard library only (an own reader of the OLE compound file; no library is vendored).

A pure function: `read(data, truncated=False)` takes the file's bytes (never a path), opens nothing else, starts nothing, and returns
`eml_read.Read(lines, attachments)` like `eml_read.read`: the lines From, To, Cc, Date and Subject, then the plain text body (when there is
none, the HTML body with its tags removed). `attachments` is True when the mail carries an attachment.

An attachment is never opened: its storage is not entered, so none of its streams (name, bytes, an attached mail) is read. Only these
streams are read, by their exact names: the subject, the body, the HTML body, the sender, the transport date and the To and Cc names of the
mail itself, and the name, address and kind of each recipient.
Anything unsafe or unreadable raises MsgRefused (an EmlRefused, so the callers count the file as `type`, never as a password):
- a file over MAX_BYTES (the caller passes `truncated` when the file was cut at that size);
- a header, sector size, chain, directory or stream size that does not fit the file; a chain that loops; more than MAX_ENTRIES directory entries;
- a stream that is not text, an empty file, binary junk, a mail with no text to read.
"""
import datetime
import re
import struct

from clark import ask_extract, eml_read

MAX_BYTES = eml_read.MAX_BYTES            # the file as saved (as eml_read)
MAX_ENTRIES = 2000                        # directory entries of one file (a mail with many attachments still fits)
MAX_STREAM = 1024 * 1024
MAX_TEXT_STREAMS = 400                    # streams read from one file
SIGNATURE = bytes.fromhex("D0CF11E0A1B11AE1")
FREE, END = 0xFFFFFFFF, 0xFFFFFFFE
_NOT_TEXT = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")
_FILETIME_EPOCH = datetime.datetime(1601, 1, 1)


class MsgRefused(eml_read.EmlRefused):
    """The .msg was not read (too big, damaged, hostile, or no text to read). Nothing was returned."""


class _Entry:
    __slots__ = ("name", "kind", "left", "right", "child", "start", "size")

    def __init__(self, name, kind, left, right, child, start, size):
        self.name, self.kind, self.left, self.right, self.child, self.start, self.size = name, kind, left, right, child, start, size


class _Ole:
    """An OLE compound file (version 3 or 4) held in memory. Every chain is followed with a count and a visited set."""

    def __init__(self, data):
        if len(data) < 512 or data[:8] != SIGNATURE:
            raise MsgRefused("not an OLE file")
        (byte_order, sector_shift, mini_shift) = struct.unpack_from("<HHH", data, 28)
        if byte_order != 0xFFFE or sector_shift not in (9, 12) or mini_shift != 6:
            raise MsgRefused("odd sector size")
        self.data, self.ss, self.mini_ss = data, 1 << sector_shift, 1 << mini_shift
        n_fat, dir_start, _t, self.cutoff, mini_start, n_mini, difat_start, n_difat = struct.unpack_from("<IIIIIIII", data, 44)
        self.n_sectors = max(0, (len(data) - self.ss) // self.ss)          # the header takes the first sector's room: 512 bytes in version 3, 4096 in version 4
        if self.cutoff != 4096 or n_fat == 0 or n_fat > self.n_sectors or n_mini > self.n_sectors or n_difat > self.n_sectors:
            raise MsgRefused("odd sizes")
        fat_sectors = [x for x in struct.unpack_from("<109I", data, 76) if x != FREE][:n_fat]
        seen = set()
        nxt = difat_start
        for _ in range(n_difat):
            if nxt in (END, FREE) or nxt in seen or nxt >= self.n_sectors:
                break
            seen.add(nxt)
            block = struct.unpack_from(f"<{self.ss // 4}I", self._sector(nxt))
            fat_sectors += [x for x in block[:-1] if x != FREE]
            nxt = block[-1]
        fat_sectors = fat_sectors[:n_fat]
        if len(fat_sectors) != n_fat:
            raise MsgRefused("FAT is not complete")
        self.fat = []
        for s in fat_sectors:
            self.fat += struct.unpack(f"<{self.ss // 4}I", self._sector(s))
        self.entries = self._directory(dir_start)
        root = self.entries[0]
        if root.kind != 5:
            raise MsgRefused("no root entry")
        self.mini_stream = b""
        self.minifat = []
        if mini_start not in (END, FREE) and n_mini:
            raw = self._chain(mini_start, n_mini * self.ss)
            self.minifat = list(struct.unpack(f"<{len(raw) // 4}I", raw))
            self.mini_stream = self._chain(root.start, root.size) if root.size and root.start not in (END, FREE) else b""
        self.read_count = 0

    def _sector(self, n):
        if n >= self.n_sectors:
            raise MsgRefused("sector past the end")
        at = (n + 1) * self.ss
        got = self.data[at: at + self.ss]
        if len(got) != self.ss:
            raise MsgRefused("sector cut")
        return got

    def _chain(self, start, size):
        """The first `size` bytes of the chain that begins at `start` (at least that many bytes must be there)."""
        if size > MAX_STREAM or size < 0:
            raise MsgRefused("stream too big")
        out, n, seen = [], start, set()
        while len(out) * self.ss < size:
            if n >= len(self.fat) or n in seen:
                raise MsgRefused("chain broken or looping")
            seen.add(n)
            out.append(self._sector(n))
            n = self.fat[n]
        return b"".join(out)[:size]

    def _directory(self, start):
        raw, n, seen = [], start, set()
        while n != END:
            if n >= len(self.fat) or n in seen or len(seen) * (self.ss // 128) > MAX_ENTRIES:
                raise MsgRefused("directory chain broken, looping or too long")
            seen.add(n)
            raw.append(self._sector(n))
            n = self.fat[n]
        raw = b"".join(raw)
        out = []
        for i in range(len(raw) // 128):
            block = raw[i * 128:(i + 1) * 128]
            length, kind = struct.unpack_from("<HB", block, 64)
            left, right, child = struct.unpack_from("<III", block, 68)
            start_sector, size = struct.unpack_from("<IQ", block, 116)
            if kind == 0 or not 2 <= length <= 64:
                out.append(_Entry("", 0, FREE, FREE, FREE, END, 0))
                continue
            try:
                name = block[:length - 2].decode("utf-16-le")
            except UnicodeError:
                raise MsgRefused("entry name") from None
            out.append(_Entry(name, kind, left, right, child, start_sector, size))
        if len(out) > MAX_ENTRIES or not out:
            raise MsgRefused("too many entries")
        return out

    def children(self, index):
        """The entries directly under a storage, in tree order; a tree that loops, or points outside, is refused."""
        found, stack, seen = [], [self.entries[index].child], set()
        while stack:
            i = stack.pop()
            if i == FREE:
                continue
            if i >= len(self.entries) or i in seen or i == index:
                raise MsgRefused("directory tree loops")
            seen.add(i)
            found.append(i)
            e = self.entries[i]
            stack += [e.right, e.left]
        return found

    def stream(self, index):
        e = self.entries[index]
        if e.kind != 2:
            raise MsgRefused("not a stream")
        self.read_count += 1
        if self.read_count > MAX_TEXT_STREAMS:
            raise MsgRefused("too many streams read")
        if e.size > MAX_STREAM:
            raise MsgRefused("stream too big")
        if e.size == 0:
            return b""
        if e.size >= self.cutoff:
            return self._chain(e.start, e.size)
        out, n, seen = [], e.start, set()
        while len(out) * self.mini_ss < e.size:
            if n >= len(self.minifat) or n in seen:
                raise MsgRefused("mini chain broken or looping")
            seen.add(n)
            at = n * self.mini_ss
            piece = self.mini_stream[at: at + self.mini_ss]
            if len(piece) != self.mini_ss:
                raise MsgRefused("mini sector past the end")
            out.append(piece)
            n = self.minifat[n]
        return b"".join(out)[:e.size]


def _clean(text):
    return _NOT_TEXT.sub("", text)


def _text(raw, wide):
    """A string property: UTF-16 (type 001F) or one byte per character (type 001E, read as Windows-1252). Strict: text that does not decode raises."""
    try:
        text = raw.decode("utf-16-le", "strict") if wide else raw.decode("cp1252", "strict")
    except UnicodeError:
        raise MsgRefused("text does not decode") from None
    return text.rstrip("\x00")


def _string(ole, named, tag):
    """The text of property `tag` (4 hex digits) among the streams `named` {stream name: index}, or None."""
    for kind, wide in (("001F", True), ("001E", False)):
        index = named.get(f"__substg1.0_{tag}{kind}")
        if index is not None:
            return _text(ole.stream(index), wide)
    return None


def _property_stream(ole, named):
    index = named.get("__properties_version1.0")
    return ole.stream(index) if index is not None else b""


def _int_property(raw, header, tag, kind):
    """A fixed-size property (type `kind`) from a properties stream: 16-byte records after `header` bytes."""
    for at in range(header, len(raw) - 15, 16):
        got_kind, got_tag = struct.unpack_from("<HH", raw, at)
        if got_tag == tag and got_kind == kind:
            return raw[at + 8: at + 16]
    return None


def _date(ole, named):
    raw = _property_stream(ole, named)
    for tag in (0x0039, 0x0E06):                                  # client submit time, then delivery time
        value = _int_property(raw, 32, tag, 0x0040)
        if value is not None:
            ticks = struct.unpack("<Q", value)[0]
            try:
                when = _FILETIME_EPOCH + datetime.timedelta(microseconds=ticks // 10)
            except OverflowError:
                continue
            if 1990 <= when.year <= 2200:
                return when.strftime("%Y-%m-%d %H:%M UTC")
    return None


def _person(name, address):
    name, address = (name or "").strip(), (address or "").strip()
    if name and address and name.lower() != address.lower():
        return f"{name} <{address}>"
    return name or address


def read(data, truncated=False):
    if truncated or not isinstance(data, (bytes, bytearray)) or len(data) > MAX_BYTES:
        raise MsgRefused("too big")
    if not data.strip(b"\x00"):
        raise MsgRefused("not a mail")
    try:
        ole = _Ole(bytes(data))
        top = ole.children(0)
        named = {ole.entries[i].name: i for i in top if ole.entries[i].kind == 2}
        attachments = any(ole.entries[i].kind == 1 and ole.entries[i].name.lower().startswith("__attach_version1.0_") for i in top)
        recipients = {1: [], 2: []}
        for i in top:
            e = ole.entries[i]
            if e.kind == 1 and e.name.lower().startswith("__recip_version1.0_"):
                inner = {ole.entries[j].name: j for j in ole.children(i) if ole.entries[j].kind == 2}
                who = _person(_string(ole, inner, "3001"), _string(ole, inner, "39FE") or _string(ole, inner, "3003"))
                value = _int_property(_property_stream(ole, inner), 8, 0x0C15, 0x0003)
                kind = struct.unpack("<I", value[:4])[0] if value else 1
                if who and kind in recipients:
                    recipients[kind].append(who)
        head = []
        sender = _person(_string(ole, named, "0C1A"), _string(ole, named, "0C1F") or _string(ole, named, "5D01"))
        for label, value in (("From", sender),
                             ("To", "; ".join(recipients[1]) or _string(ole, named, "0E04")),
                             ("Cc", "; ".join(recipients[2]) or _string(ole, named, "0E03")),
                             ("Date", _date(ole, named)),
                             ("Subject", _string(ole, named, "0037"))):
            if value and value.strip():
                head.append(f"{label}: {' '.join(_clean(value).split())}")
        body = _string(ole, named, "1000")
        lines = []
        if body is not None and body.strip():
            lines = [_clean(x) for x in body.splitlines()]
        elif "__substg1.0_10130102" in named:
            for _name, got in ask_extract.html_groups(ole.stream(named["__substg1.0_10130102"]), False):
                lines += [_clean(x) for x in got]
        elif "__substg1.0_1013001F" in named or "__substg1.0_1013001E" in named:
            html = _string(ole, named, "1013")
            for _name, got in ask_extract.html_groups(html.encode("utf-8"), False):
                lines += [_clean(x) for x in got]
    except eml_read.EmlRefused:
        raise
    except (ValueError, TypeError, LookupError, RecursionError, MemoryError, AttributeError, IndexError, KeyError, OverflowError, struct.error) as e:
        raise MsgRefused("damaged") from e
    if not head:
        raise MsgRefused("no mail headers")
    if not any(x.strip() for x in lines):
        raise MsgRefused("no text")
    return eml_read.Read(head + lines, attachments)
