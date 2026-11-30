"""A small deterministic JPEG encoder for tests of src/clark/section_kinds/jpegread/__init__.py (row 1451). Standard library only.

encode(rows_rgb, w, h, progressive=False, grey=False, subsample=(1, 1), restart=0, exif=False, quality=90) -> bytes
  rows_rgb   h rows, each w*3 bytes (R, G, B)
  progressive  False: one baseline Huffman scan (standard tables); True: DC first (Al=1), DC refinement, AC 1-5, AC 6-63
  subsample  (1, 1) or (2, 2) for the two colour components (the luma is sampled twice as often)
  restart    MCUs between restart markers (DRI); 0 = none
  exif       adds an APP1 Exif segment holding b"GPSLatitude-TEST" and b"CAMERA-MAKE-TEST"
Helpers: gradient(w, h), segments(raw), truncated(raw), arithmetic(raw), twelve_bit(raw), cmyk(raw).
"""
import math
import struct

GPS_MARK = b"GPSLatitude-TEST"
MAKE_MARK = b"CAMERA-MAKE-TEST"

ZIGZAG = [0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
          35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63]

Q_LUMA = [16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22, 29, 51, 87, 80, 62,
          18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92, 49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99]
Q_CHROMA = [17, 18, 24, 47, 99, 99, 99, 99, 18, 21, 26, 66, 99, 99, 99, 99, 24, 26, 56, 99, 99, 99, 99, 99, 47, 66, 99, 99, 99, 99, 99, 99] + [99] * 32

DC_LUMA = ([0, 1, 5, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0], list(range(12)))
DC_CHROMA = ([0, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0], list(range(12)))


_AC_TAIL_L = [0x01, 0x02, 0x03, 0x00, 0x04, 0x11, 0x05, 0x12, 0x21, 0x31, 0x41, 0x06, 0x13, 0x51, 0x61, 0x07, 0x22, 0x71, 0x14, 0x32,
              0x81, 0x91, 0xA1, 0x08, 0x23, 0x42, 0xB1, 0xC1, 0x15, 0x52, 0xD1, 0xF0, 0x24, 0x33, 0x62, 0x72, 0x82, 0x09, 0x0A, 0x16,
              0x17, 0x18, 0x19, 0x1A, 0x25, 0x26, 0x27, 0x28, 0x29, 0x2A]
_AC_TAIL_C = [0x00, 0x01, 0x02, 0x03, 0x11, 0x04, 0x05, 0x21, 0x31, 0x06, 0x12, 0x41, 0x51, 0x07, 0x61, 0x71, 0x13, 0x22, 0x32, 0x81,
              0x08, 0x14, 0x42, 0x91, 0xA1, 0xB1, 0xC1, 0x09, 0x23, 0x33, 0x52, 0xF0, 0x15, 0x62, 0x72, 0xD1, 0x0A, 0x16, 0x24, 0x34,
              0xE1, 0x25, 0xF1, 0x17, 0x18, 0x19, 0x1A, 0x26, 0x27, 0x28, 0x29, 0x2A]


def _ac_table(bits, head):
    vals = list(head)
    for hi in range(3, 16):
        for lo in range(1, 11):
            v = (hi << 4) | lo
            if v not in vals:
                vals.append(v)
    return bits, vals


AC_LUMA = _ac_table([0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 0x7D], _AC_TAIL_L)
AC_CHROMA = _ac_table([0, 2, 1, 2, 4, 4, 3, 4, 7, 5, 4, 4, 0, 1, 2, 0x77], _AC_TAIL_C)
for _b, _v in (AC_LUMA, AC_CHROMA, DC_LUMA, DC_CHROMA):
    assert sum(_b) == len(_v) == len(set(_v)), (sum(_b), len(_v))
# Every (run, size) pair, EOB and ZRL are present, so any block can be coded.
for _b, _v in (AC_LUMA, AC_CHROMA):
    assert set(_v) == {(r << 4) | s for r in range(16) for s in range(1, 11)} | {0x00, 0xF0}


def _codes(table):
    bits, vals = table
    codes, code, k = {}, 0, 0
    for length in range(1, 17):
        for _ in range(bits[length - 1]):
            codes[vals[k]] = (code, length)
            code += 1
            k += 1
        code <<= 1
    return codes


class _Bits:
    def __init__(self):
        self.out = bytearray()
        self.acc = 0
        self.n = 0

    def put(self, value, length):
        if length == 0:
            return
        self.acc = (self.acc << length) | (value & ((1 << length) - 1))
        self.n += length
        while self.n >= 8:
            self.n -= 8
            b = (self.acc >> self.n) & 0xFF
            self.out.append(b)
            if b == 0xFF:
                self.out.append(0)
        self.acc &= (1 << self.n) - 1

    def flush(self):
        if self.n:
            self.put((1 << (8 - self.n)) - 1, 8 - self.n)
        self.acc = 0
        self.n = 0


def _size(v):
    return abs(v).bit_length()


def _extra(v, s):
    return v if v >= 0 else v + (1 << s) - 1


def _qtable(base, quality):
    scale = 5000 // quality if quality < 50 else 200 - quality * 2
    return [min(255, max(1, (q * scale + 50) // 100)) for q in base]


_COS = [[(math.sqrt(0.125) if u == 0 else 0.5) * math.cos((2 * x + 1) * u * math.pi / 16) for x in range(8)] for u in range(8)]


def _fdct(block):
    """block: 64 samples (level shifted) row-major -> 64 floats row-major."""
    tmp = [[sum(_COS[u][x] * block[y * 8 + x] for x in range(8)) for u in range(8)] for y in range(8)]
    return [sum(_COS[v][y] * tmp[y][u] for y in range(8)) for v in range(8) for u in range(8)]


def gradient(w, h):
    """A smooth picture: rows of RGB bytes."""
    rows = []
    for y in range(h):
        row = bytearray()
        for x in range(w):
            row += bytes((x * 255 // max(1, w - 1), y * 255 // max(1, h - 1), (x + y) * 255 // max(1, w + h - 2)))
        rows.append(bytes(row))
    return rows


def _planes(rows, w, h, grey):
    y_p, cb_p, cr_p = [], [], []
    for r in rows:
        yr, br, rr = [], [], []
        for x in range(w):
            R, G, B = r[3 * x], r[3 * x + 1], r[3 * x + 2]
            yr.append(0.299 * R + 0.587 * G + 0.114 * B)
            br.append(-0.168736 * R - 0.331264 * G + 0.5 * B + 128)
            rr.append(0.5 * R - 0.418688 * G - 0.081312 * B + 128)
        y_p.append(yr)
        cb_p.append(br)
        cr_p.append(rr)
    return [y_p] if grey else [y_p, cb_p, cr_p]


def _component_blocks(plane, w, h, hs, vs, hmax, vmax, mcux, mcuy, q):
    """Coefficient blocks (zigzag order, quantised) of one component on its padded grid: list of rows of blocks."""
    # Subsample this component by (hmax/hs, vmax/vs) with box averaging, edges replicated.
    fx, fy = hmax // hs, vmax // vs
    cw, ch = -(-w // fx), -(-h // fy)
    gw, gh = mcux * hs * 8, mcuy * vs * 8
    def px(x, y):
        tot = 0.0
        for dy in range(fy):
            for dx in range(fx):
                tot += plane[min(y * fy + dy, h - 1)][min(x * fx + dx, w - 1)]
        return tot / (fx * fy)
    grid = [[px(min(x, cw - 1), min(y, ch - 1)) for x in range(gw)] for y in range(gh)]
    blocks = []
    for by in range(gh // 8):
        row = []
        for bx in range(gw // 8):
            samp = [grid[by * 8 + j][bx * 8 + i] - 128 for j in range(8) for i in range(8)]
            co = _fdct(samp)
            row.append([int(round(co[ZIGZAG[k]] / q[ZIGZAG[k]])) for k in range(64)])
        blocks.append(row)
    return blocks, cw, ch


def _seg(marker, payload):
    return b"\xff" + bytes((marker,)) + struct.pack(">H", len(payload) + 2) + payload


def _exif():
    ifd_entries = [(0x010F, MAKE_MARK + b"\0"), (0x0131, GPS_MARK + b"\0")]  # Make, Software
    head = b"II*\0" + struct.pack("<I", 8)
    n = len(ifd_entries)
    data_off = 8 + 2 + 12 * n + 4
    ifd, data = b"", b""
    for tag, val in ifd_entries:
        ifd += struct.pack("<HHII", tag, 2, len(val), data_off + len(data))
        data += val
    return head + struct.pack("<H", n) + ifd + struct.pack("<I", 0) + data


def _dht(cls, ident, table):
    return bytes(((cls << 4) | ident,)) + bytes(table[0]) + bytes(table[1])


def encode(rows_rgb, w, h, *, progressive=False, grey=False, subsample=(1, 1), restart=0, exif=False, quality=90):
    assert len(rows_rgb) == h and all(len(r) == 3 * w for r in rows_rgb)
    nc = 1 if grey else 3
    hy, vy = (1, 1) if grey else (subsample[0], subsample[1])
    samp = [(hy, vy)] + [(1, 1)] * (nc - 1)
    hmax, vmax = hy, vy
    mcux, mcuy = -(-w // (8 * hmax)), -(-h // (8 * vmax))
    qt = [_qtable(Q_LUMA, quality), _qtable(Q_CHROMA, quality)]
    qsel = [0, 1, 1][:nc]
    planes = _planes(rows_rgb, w, h, grey)
    comps = []   # per component: blocks grid, real block cols/rows
    for i in range(nc):
        blocks, cw, ch = _component_blocks(planes[i], w, h, samp[i][0], samp[i][1], hmax, vmax, mcux, mcuy, qt[qsel[i]])
        comps.append({"blocks": blocks, "bw": -(-cw // 8), "bh": -(-ch // 8), "h": samp[i][0], "v": samp[i][1]})
    dc_codes = [_codes(DC_LUMA), _codes(DC_CHROMA)]
    ac_codes = [_codes(AC_LUMA), _codes(AC_CHROMA)]
    tsel = [0, 1, 1][:nc]

    out = bytearray(b"\xff\xd8")
    out += _seg(0xE0, b"JFIF\0\x01\x01\0\0\x01\0\x01\0\0")
    if exif:
        out += _seg(0xE1, b"Exif\0\0" + _exif())
    out += _seg(0xDB, bytes((0,)) + bytes(qt[0][ZIGZAG[k]] for k in range(64)))
    if nc == 3:
        out += _seg(0xDB, bytes((1,)) + bytes(qt[1][ZIGZAG[k]] for k in range(64)))
    sof = bytes((8,)) + struct.pack(">HH", h, w) + bytes((nc,))
    for i in range(nc):
        sof += bytes((i + 1, (samp[i][0] << 4) | samp[i][1], qsel[i]))
    out += _seg(0xC2 if progressive else 0xC0, sof)
    out += _seg(0xC4, _dht(0, 0, DC_LUMA)) + _seg(0xC4, _dht(1, 0, AC_LUMA))
    if nc == 3:
        out += _seg(0xC4, _dht(0, 1, DC_CHROMA)) + _seg(0xC4, _dht(1, 1, AC_CHROMA))
    if restart:
        out += _seg(0xDD, struct.pack(">H", restart))

    def block_units(idxs):
        """The scan's units in order: one tuple per MCU (a list of (component, by, bx))."""
        if len(idxs) > 1:
            for my in range(mcuy):
                for mx in range(mcux):
                    unit = []
                    for i in idxs:
                        c = comps[i]
                        for v in range(c["v"]):
                            for hh in range(c["h"]):
                                unit.append((i, my * c["v"] + v, mx * c["h"] + hh))
                    yield unit
        else:
            c = comps[idxs[0]]
            for by in range(c["bh"]):
                for bx in range(c["bw"]):
                    yield [(idxs[0], by, bx)]

    def scan(idxs, ss, se, ah, al, coder):
        hdr = bytes((len(idxs),))
        for i in idxs:
            hdr += bytes((i + 1, (tsel[i] << 4) | tsel[i]))
        hdr += bytes((ss, se, (ah << 4) | al))
        data = bytearray(_seg(0xDA, hdr))
        bits = _Bits()
        pred = [0] * nc
        count = 0
        for unit in block_units(idxs):
            if restart and count and count % restart == 0:
                bits.flush()
                data += bits.out
                data += bytes((0xFF, 0xD0 + ((count // restart - 1) % 8)))
                bits = _Bits()
                pred = [0] * nc
            for (i, by, bx) in unit:
                coder(bits, i, comps[i]["blocks"][by][bx], pred)
            count += 1
        bits.flush()
        data += bits.out
        return bytes(data)

    def baseline(bits, i, blk, pred):
        d = blk[0] - pred[i]
        pred[i] = blk[0]
        s = _size(d)
        bits.put(*dc_codes[tsel[i]][s])
        bits.put(_extra(d, s), s)
        run = 0
        for k in range(1, 64):
            v = blk[k]
            if v == 0:
                run += 1
                continue
            while run > 15:
                bits.put(*ac_codes[tsel[i]][0xF0])
                run -= 16
            s = _size(v)
            bits.put(*ac_codes[tsel[i]][(run << 4) | s])
            bits.put(_extra(v, s), s)
            run = 0
        if run:
            bits.put(*ac_codes[tsel[i]][0x00])

    if not progressive:
        out += scan(list(range(nc)), 0, 63, 0, 0, baseline)
    else:
        def dc_first(bits, i, blk, pred):
            v = blk[0] >> 1
            d = v - pred[i]
            pred[i] = v
            s = _size(d)
            bits.put(*dc_codes[tsel[i]][s])
            bits.put(_extra(d, s), s)

        def dc_refine(bits, i, blk, pred):
            bits.put(blk[0] & 1, 1)

        def ac_band(ss, se):
            def coder(bits, i, blk, pred):
                run = 0
                last = max([k for k in range(ss, se + 1) if blk[k]] or [ss - 1])
                for k in range(ss, last + 1):
                    v = blk[k]
                    if v == 0:
                        run += 1
                        continue
                    while run > 15:
                        bits.put(*ac_codes[tsel[i]][0xF0])
                        run -= 16
                    s = _size(v)
                    bits.put(*ac_codes[tsel[i]][(run << 4) | s])
                    bits.put(_extra(v, s), s)
                    run = 0
                if last < se:
                    bits.put(*ac_codes[tsel[i]][0x00])
            return coder

        out += scan(list(range(nc)), 0, 0, 0, 1, dc_first)
        for i in range(nc):
            out += scan([i], 1, 5, 0, 0, ac_band(1, 5))
            out += scan([i], 6, 63, 0, 0, ac_band(6, 63))
        out += scan(list(range(nc)), 0, 0, 1, 0, dc_refine)
    out += b"\xff\xd9"
    return bytes(out)


def segments(raw):
    """(marker, start, end) of each segment before the first SOS, start at the 0xFF, end after the payload."""
    out, i = [], 2
    while i + 4 <= len(raw) and raw[i] == 0xFF:
        m = raw[i + 1]
        n = struct.unpack(">H", raw[i + 2:i + 4])[0]
        out.append((m, i, i + 2 + n))
        if m == 0xDA:
            break
        i += 2 + n
    return out


def truncated(raw):
    """Cut off inside the scan data (a bit more than half way through the entropy-coded part)."""
    first = [e for (m, s, e) in segments(raw) if m == 0xDA][0]
    return raw[:first + (len(raw) - first) // 2]


def _patch_sof(raw, fn):
    for (m, s, e) in segments(raw):
        if m in (0xC0, 0xC2):
            return raw[:s] + fn(m, raw[s:e]) + raw[e:]
    raise AssertionError("no SOF")


def arithmetic(raw):
    """The same file with an arithmetic-coded SOF (SOF9 for sequential, SOF10 for progressive)."""
    return _patch_sof(raw, lambda m, seg: b"\xff" + bytes((0xC9 if m == 0xC0 else 0xCA,)) + seg[2:])


def twelve_bit(raw):
    """Sample precision 12 in the SOF header."""
    return _patch_sof(raw, lambda m, seg: seg[:4] + b"\x0c" + seg[5:])


def cmyk(raw):
    """A four-component SOF (and SOS), as a CMYK / Adobe file declares."""
    def fn(m, seg):
        pay = seg[4:]
        h, w = pay[1:3], pay[3:5]
        comps = b"".join(bytes((i + 1, 0x11, 0)) for i in range(4))
        body = b"\x08" + h + w + b"\x04" + comps
        return seg[:2] + struct.pack(">H", len(body) + 2) + body
    raw = _patch_sof(raw, fn)
    out = bytearray(raw)
    for (m, s, e) in segments(bytes(out)):
        if m == 0xDA:
            hdr = b"\x04" + b"".join(bytes((i + 1, 0)) for i in range(4)) + b"\x00\x3f\x00"
            return bytes(out[:s]) + _seg(0xDA, hdr) + bytes(out[e:])
    return bytes(out)
