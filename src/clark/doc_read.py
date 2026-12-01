"""Read the main text of an old Word file (.doc, Word 97 and later binary format) as plain lines (row 1723; the reader for ask clark). Standard library only.

A pure function: `read(data, truncated=False)` takes the file's bytes (never a path), opens nothing else, starts nothing, and returns
`eml_read.Read(lines, attachments)` with one line for each paragraph of the main document text; `attachments` is always False (nothing is opened).
The OLE compound file is opened with the parser of `msg_read` (`_Ole`); only the streams WordDocument and 0Table or 1Table are read.
The text is found as [MS-DOC] says: the FIB (flags, ccpText, the Clx position and size) and the Clx piece table (Clx -> Pcdt -> PlcPcd). Only the
first ccpText characters are read: footnotes, headers, footers, comments and the rest that follow the main text in character positions are not.
Anything unsafe or unreadable raises DocRefused (an EmlRefused, so the callers count the file as `type`, never as a password):
- a file over MAX_BYTES (the caller passes `truncated` when the file was cut at that size); a file that is not an OLE file or has a damaged or hostile one;
- more than MAX_CHARS characters of main text; pieces of the main text that share bytes of the stream (a 1 MB file must not decode to gigabytes);
- an encrypted file; a Word older than Word 97; a FIB, Clx or piece table that does not fit the file; more than MAX_PIECES pieces;
- no text to read.
"""
import re
import struct

from clark import eml_read, msg_read

MAX_BYTES = eml_read.MAX_BYTES
MAX_ENTRIES = msg_read.MAX_ENTRIES
MAX_CHARS = MAX_BYTES                             # characters decoded from the main text of one file (the text size cap)
MAX_PIECES = 2000                                 # pieces of the piece table of one file (the whole table, footnotes and headers too)
WIDENT, MIN_NFIB = 0xA5EC, 0x00C1
F_ENCRYPTED, F_WHICH_TABLE = 0x0100, 0x0200
FIB_FLAGS, FIB_CSW, FIB_CCP_TEXT, FIB_CBRGFCLCB, FIB_FCLCB = 0x0A, 0x20, 0x4C, 0x98, 0x9A
CLX_PAIR = 33                                     # fcClx, lcbClx: the 34th (fc, lcb) pair of FibRgFcLcb97
COMPRESSED, FC_MASK = 0x40000000, 0x3FFFFFFF
_FIELD_CODE = re.compile("\x13[^\x14\x15]*[\x14\x15]")      # a field's instruction text (the result stays)
_NOT_TEXT = re.compile("[\x00-\x08\x0e-\x1f\x7f-\x9f\ud800-\udfff�]")


class DocRefused(eml_read.EmlRefused):
    """The .doc was not read (too big, encrypted, damaged, hostile, or no text to read). Nothing was returned."""


def _fib(word):
    if len(word) < FIB_FCLCB + 2:
        raise DocRefused("FIB cut")
    wident, nfib = struct.unpack_from("<HH", word, 0)
    if wident != WIDENT or nfib < MIN_NFIB:
        raise DocRefused("not Word 97 or later")
    flags = struct.unpack_from("<H", word, FIB_FLAGS)[0]
    if flags & F_ENCRYPTED:
        raise DocRefused("encrypted")
    csw = struct.unpack_from("<H", word, FIB_CSW)[0]
    cslw = struct.unpack_from("<H", word, 0x3E)[0]
    cb = struct.unpack_from("<H", word, FIB_CBRGFCLCB)[0]
    if csw != 14 or cslw != 22 or cb <= CLX_PAIR or FIB_FCLCB + cb * 8 > len(word):
        raise DocRefused("FIB counts do not fit")
    ccp_text = struct.unpack_from("<I", word, FIB_CCP_TEXT)[0]
    fc_clx, lcb_clx = struct.unpack_from("<II", word, FIB_FCLCB + CLX_PAIR * 8)
    return bool(flags & F_WHICH_TABLE), ccp_text, fc_clx, lcb_clx


def _pieces(clx):
    """[(first cp, last cp, byte offset, 1 or 2 bytes per character)] from the Clx: any Prc first (skipped), then the Pcdt."""
    at = 0
    while at < len(clx) and clx[at] == 0x01:
        if at + 3 > len(clx):
            raise DocRefused("Prc cut")
        at += 3 + struct.unpack_from("<H", clx, at + 1)[0]
    if at + 5 > len(clx) or clx[at] != 0x02:
        raise DocRefused("no piece table")
    lcb = struct.unpack_from("<I", clx, at + 1)[0]
    plc = clx[at + 5: at + 5 + lcb]
    if len(plc) != lcb or lcb < 16 or (lcb - 4) % 12:
        raise DocRefused("piece table does not fit")
    n = (lcb - 4) // 12
    if n > MAX_PIECES:
        raise DocRefused("too many pieces")
    cps = struct.unpack_from(f"<{n + 1}I", plc, 0)
    out = []
    for i in range(n):
        fc = struct.unpack_from("<I", plc, 4 * (n + 1) + 8 * i + 2)[0]
        packed = bool(fc & COMPRESSED)
        out.append((cps[i], cps[i + 1], (fc & FC_MASK) // 2 if packed else fc & FC_MASK, 1 if packed else 2))
    if cps[0] != 0 or any(a > b for a, b, _o, _w in out):
        raise DocRefused("character positions go backwards")
    return out


def _main_text(word, ccp_text, pieces):
    if ccp_text == 0 or ccp_text > pieces[-1][1]:
        raise DocRefused("ccpText does not fit the pieces")
    if ccp_text > MAX_CHARS:
        raise DocRefused("too big")
    used, spans = 0, []
    for first, last, offset, width in pieces:
        if first >= ccp_text:
            break
        count = min(last, ccp_text) - first
        used += count
        if used > MAX_CHARS:
            raise DocRefused("too big")
        if count:
            spans.append((offset, offset + count * width))
    spans.sort()
    if any(b[0] < a[1] for a, b in zip(spans, spans[1:])):
        raise DocRefused("pieces share bytes")      # fast-saved pieces may sit out of order in the file, never on top of each other
    out = []
    for first, last, offset, width in pieces:
        if first >= ccp_text:
            break
        count = min(last, ccp_text) - first
        raw = word[offset: offset + count * width]
        if len(raw) != count * width:
            raise DocRefused("piece past the end")
        out.append(raw.decode("cp1252", "replace") if width == 1 else raw.decode("utf-16-le", "replace"))
    return "".join(out)


def read(data, truncated=False):
    if truncated or not isinstance(data, (bytes, bytearray)) or len(data) > MAX_BYTES:
        raise DocRefused("too big")
    if not data.strip(b"\x00"):
        raise DocRefused("not a Word file")
    try:
        ole = msg_read._Ole(bytes(data))
        named = {ole.entries[i].name: i for i in ole.children(0) if ole.entries[i].kind == 2}
        if "WordDocument" not in named:
            raise DocRefused("no WordDocument stream")
        word = ole.stream(named["WordDocument"])
        second, ccp_text, fc_clx, lcb_clx = _fib(word)
        name = "1Table" if second else "0Table"
        if name not in named:
            raise DocRefused("no table stream")
        table = ole.stream(named[name])
        if lcb_clx == 0 or fc_clx + lcb_clx > len(table):
            raise DocRefused("Clx does not fit the table stream")
        text = _main_text(word, ccp_text, _pieces(table[fc_clx: fc_clx + lcb_clx]))
    except eml_read.EmlRefused as e:
        raise DocRefused(str(e)) from e
    except (ValueError, TypeError, LookupError, RecursionError, MemoryError, AttributeError, IndexError, KeyError, OverflowError, struct.error) as e:
        raise DocRefused("damaged") from e
    text = _FIELD_CODE.sub("", text).replace("\x07", " ")
    lines = [" ".join(_NOT_TEXT.sub("", x).split()) for x in re.split("[\r\n\x0b\x0c]", text)]
    while lines and not lines[-1]:
        lines.pop()
    if not any(lines):
        raise DocRefused("no text")
    return eml_read.Read(lines, False)
