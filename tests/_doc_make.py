"""Row 1723: a writer for small made-up Word 97 (.doc) files (an OLE compound file with a WordDocument stream and a 0Table or 1Table stream), for the reader tests. Made-up data only, no real names.

The layout follows [MS-DOC] as read from the specification text (not checked against a file saved by Word): the FIB holds the flags (fComplex, fEncrypted,
fWhichTblStm), the character counts of the parts of the document (ccpText main text, ccpFtn footnotes, ccpHdd headers and footers) and, in its
FibRgFcLcb97, the position and size of the Clx in the table stream; the Clx holds the piece table that maps character positions to bytes of the
WordDocument stream (a piece is 8-bit Windows-1252 when bit 30 of its fc is set, fc then being twice the byte offset; else UTF-16 little endian).
"""
import struct

from _msg_make import build

OFF_WIDENT, OFF_NFIB, OFF_FLAGS = 0x00, 0x02, 0x0A
OFF_CBMAC, OFF_CCP_TEXT, OFF_CCP_FTN, OFF_CCP_HDD = 0x40, 0x4C, 0x50, 0x54
OFF_FC_CLX = 0x9A + 33 * 8                  # the 34th (fc, lcb) pair of FibRgFcLcb97
OFF_LCB_CLX = OFF_FC_CLX + 4
F_COMPLEX, F_ENCRYPTED, F_WHICH_TABLE = 0x0004, 0x0100, 0x0200
TEXT_AT = 0x800                             # where the first piece starts in the WordDocument stream
COMPRESSED = 0x40000000


def piece_bytes(text, wide):
    return text.encode("utf-16-le") if wide else text.encode("cp1252")


def fib(ccp_text, ccp_ftn, ccp_hdd, fc_clx, lcb_clx, total, flags=F_WHICH_TABLE, nfib=0x00C1, wident=0xA5EC, pairs=93):
    b = bytearray(0x9A + pairs * 8 + 2)
    struct.pack_into("<HHHHH", b, 0, wident, nfib, 0, 0x0409, 0)
    struct.pack_into("<H", b, OFF_FLAGS, flags)
    struct.pack_into("<H", b, 0x0C, 0x00BF)                       # nFibBack
    struct.pack_into("<H", b, 0x20, 14)                           # csw
    struct.pack_into("<H", b, 0x3E, 22)                           # cslw
    struct.pack_into("<I", b, OFF_CBMAC, total)
    struct.pack_into("<III", b, OFF_CCP_TEXT, ccp_text, ccp_ftn, ccp_hdd)
    struct.pack_into("<H", b, 0x98, pairs)                        # cbRgFcLcb
    struct.pack_into("<II", b, OFF_FC_CLX, fc_clx, lcb_clx)
    return bytes(b)


def parts(main="First paragraph zqdocbody\rSecond paragraph\r", footnotes="", headers="", wide=False, split=None, reverse=False, complex_=False,
          encrypted=False, which=1, nfib=0x00C1):
    """(WordDocument stream, table stream). `main` is one piece, or a list of pieces (a piece is a str, or (str, wide)); `wide` makes every piece
    UTF-16. The footnote and header texts follow the main text in character positions as pieces of their own. `reverse` stores the pieces in the
    file in the opposite order to the character order (what a fast save does). `complex_` sets fComplex and puts a Prc before the piece table."""
    mains = [main] if isinstance(main, (str, tuple)) else list(main)
    if split:
        mains = [mains[0][:split], mains[0][split:]]
    items = [(p, wide) if isinstance(p, str) else p for p in mains]
    ccp_text = sum(len(t) for t, _w in items)
    ccp_ftn, ccp_hdd = len(footnotes), len(headers)
    items += [(t, wide) for t in (footnotes, headers) if t]
    layout, at = {}, TEXT_AT
    for i in (reversed(range(len(items))) if reverse else range(len(items))):
        layout[i] = at
        at += len(piece_bytes(*items[i]))
    body = b"".join(piece_bytes(*items[i]) for i in sorted(layout, key=layout.get))
    cps, pcds, cp = [], b"", 0
    for i, (t, w) in enumerate(items):
        cps.append(cp)
        cp += len(t)
        pcds += struct.pack("<HIH", 0, layout[i] if w else (layout[i] * 2) | COMPRESSED, 0)
    cps.append(cp)
    plc = b"".join(struct.pack("<I", x) for x in cps) + pcds
    clx = (b"\x01" + struct.pack("<H", 2) + b"\x15\x08" if complex_ else b"") + b"\x02" + struct.pack("<I", len(plc)) + plc
    flags = (F_WHICH_TABLE if which else 0) | (F_COMPLEX if complex_ else 0) | (F_ENCRYPTED if encrypted else 0)
    word = bytearray(fib(ccp_text, ccp_ftn, ccp_hdd, 0, len(clx), TEXT_AT + len(body), flags, nfib).ljust(TEXT_AT, b"\x00") + body)
    return bytes(word), clx


def ole(word, table, which=1, extra=None):
    tree = {"WordDocument": word, ("1Table" if which else "0Table"): table}
    tree.update(extra or {})
    return build(tree)


def doc(which=1, extra=None, **kw):
    word, table = parts(which=which, **kw)
    return ole(word, table, which, extra)
