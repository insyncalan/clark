"""A JPEG reader for the gallery (row 1451), standard library only, Python 3.9.

- read_jpeg(raw, pixels_max) -> (w, h, 3, rows): the picture as RGB rows (one bytes object of w*3 per row), the same shape
  imagecap._read_png gives for RGB. Grey is expanded to RGB.
- strip_camera(raw) -> bytes: the same JPEG with every APP1..APP15 segment (EXIF, XMP, GPS, ICC) and every COM segment taken
  out. The entropy-coded data is copied byte for byte.
- JpegError (a ValueError) is raised for every file this reader cannot read: not a JPEG, cut off, arithmetic coded, lossless or
  hierarchical, not 8 bit, not 1 or 3 components, bad tables, or more than pixels_max pixels. Nothing else escapes.

Read: baseline and extended sequential Huffman (SOF0, SOF1 at 8 bit) and progressive Huffman (SOF2), any sampling factors
(chroma is replicated), restart intervals, the Adobe transform flag. The cosine transform is the integer 8x8 one of the IJG
"islow" family (12 bit fixed point); colour is JFIF full range YCbCr with clamping."""
import operator
import re
import struct

__all__ = ["JpegError", "read_jpeg", "strip_camera"]


SCANS_MAX = 64      # most scans one file may have (libjpeg-style cap; a real progressive photo has about 10)


class JpegError(ValueError):
    """A file this reader cannot read."""


_ZZ = (0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
       35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55,
       62, 63)
_MARKER_IN_DATA = re.compile(rb"\xff[\x01-\xcf\xd8-\xfe]")
_RST_SPLIT = re.compile(rb"\xff[\xd0-\xd7]")
_BAD_SOF = {0xC3, 0xC5, 0xC6, 0xC7, 0xC8, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
_CAUGHT = (IndexError, KeyError, struct.error, ZeroDivisionError, ValueError, TypeError, OverflowError, MemoryError,
           RecursionError, AttributeError, UnicodeError)


def _cut():
    return JpegError("the JPEG is cut off")


# ---------------------------------------------------------------- marker walk (shared)

def _segments(raw):
    """Yield (marker, seg_start, body_start, body_end, next_pos) for each marker segment up to and including EOI. seg_start is
    the position of the 0xFF. For SOS, next_pos is the end of the entropy-coded data."""
    n = len(raw)
    if n < 4 or raw[0] != 0xFF or raw[1] != 0xD8:
        raise JpegError("not a JPEG")
    pos = 2
    while True:
        while pos < n and raw[pos] != 0xFF:
            pos += 1
        while pos < n and raw[pos] == 0xFF:
            pos += 1
        if pos >= n:
            raise _cut()
        m = raw[pos]
        seg_start = pos - 1
        pos += 1
        if m == 0x00:
            continue
        if m == 0xD9:
            yield (m, seg_start, pos, pos, pos)
            return
        if m == 0xD8 or m == 0x01 or 0xD0 <= m <= 0xD7:
            yield (m, seg_start, pos, pos, pos)
            continue
        if pos + 2 > n:
            raise _cut()
        ln = (raw[pos] << 8) | raw[pos + 1]
        if ln < 2 or pos + ln > n:
            raise _cut()
        body_start, body_end = pos + 2, pos + ln
        if m == 0xDA:
            hit = _MARKER_IN_DATA.search(raw, body_end)
            end = hit.start() if hit else n
            yield (m, seg_start, body_start, body_end, end)
            pos = end
            continue
        yield (m, seg_start, body_start, body_end, body_end)
        pos = body_end


def strip_camera(raw):
    """raw without its APP1..APP15 and COM segments (camera, GPS, ICC, XMP, comments). See the module note.
    One tiny exception: an Adobe APP14 segment whose colour flag is 0 (RGB, not YCbCr) stays; it holds no camera data and
    without it a viewer would read the colours wrongly."""
    try:
        raw = bytes(raw)
        out = [b"\xff\xd8"]
        seen_sos = seen_eoi = False
        for m, s, bs, be, nxt in _segments(raw):
            if m == 0xD8:
                continue
            if m == 0xD9:
                out.append(b"\xff\xd9")
                seen_eoi = True
                break
            if m == 0xDA:
                seen_sos = True
            drop = (0xE1 <= m <= 0xEF) or m == 0xFE
            if m == 0xEE and be - bs >= 12 and raw[bs:bs + 5] == b"Adobe" and raw[bs + 11] == 0:
                drop = False
            if m == 0xE0 and raw[bs:bs + 5] != b"JFIF\x00":
                drop = True
            if not drop:
                out.append(raw[s:nxt])
        if not seen_sos:
            raise JpegError("the JPEG has no picture data")
        if not seen_eoi:
            raise _cut()
        return b"".join(out)
    except JpegError:
        raise
    except _CAUGHT:
        raise JpegError("not a readable JPEG") from None


# ---------------------------------------------------------------- bit reader and Huffman

class _Bits:
    __slots__ = ("d", "pos", "acc", "n", "pad8")

    def __init__(self, d):
        self.d = d
        self.pos = 0
        self.acc = 0
        self.n = 0
        self.pad8 = 0

    def fill(self):
        chunk = self.d[self.pos:self.pos + 4]
        self.pos += 4
        if len(chunk) < 4:
            self.pad8 += (4 - len(chunk)) * 8
            chunk = chunk + bytes(4 - len(chunk))
        self.acc = ((self.acc & ((1 << self.n) - 1)) << 32) | int.from_bytes(chunk, "big")
        self.n += 32

    def bits(self, k):
        if k == 0:
            return 0
        if self.n < k:
            self.fill()
        self.n -= k
        if self.n < self.pad8:
            raise _cut()
        return (self.acc >> self.n) & ((1 << k) - 1)

    def huff(self, tbl):
        if self.n < 16:
            self.fill()
        v = tbl[(self.acc >> (self.n - 16)) & 0xFFFF]
        if not v:
            raise JpegError("the JPEG has a bad Huffman code")
        self.n -= v >> 8
        if self.n < self.pad8:
            raise _cut()
        return v & 255

    def extend(self, s):
        if s == 0:
            return 0
        if s > 16:
            raise JpegError("the JPEG has a bad coefficient size")
        v = self.bits(s)
        if v < (1 << (s - 1)):
            v -= (1 << s) - 1
        return v


def _huff_table(counts, symbols):
    if len(symbols) != sum(counts) or len(symbols) > 256:
        raise JpegError("the JPEG has a bad Huffman table")
    tbl = [0] * 65536
    code = 0
    k = 0
    for length in range(1, 17):
        for _ in range(counts[length - 1]):
            if code >= (1 << length):
                raise JpegError("the JPEG has a bad Huffman table")
            lo = code << (16 - length)
            hi = (code + 1) << (16 - length)
            tbl[lo:hi] = [(length << 8) | symbols[k]] * (hi - lo)
            k += 1
            code += 1
        code <<= 1
    return tbl


# ---------------------------------------------------------------- cosine transform

def _f2f(x):
    return int(x * 4096 + 0.5)


_C1 = _f2f(0.5411961)
_C2 = _f2f(-1.847759065)
_C3 = _f2f(0.765366865)
_C4 = _f2f(1.175875602)
_C5 = _f2f(0.298631336)
_C6 = _f2f(2.053119869)
_C7 = _f2f(3.072711026)
_C8 = _f2f(1.501321110)
_C9 = _f2f(-0.899976223)
_C10 = _f2f(-2.562915447)
_C11 = _f2f(-1.961570560)
_C12 = _f2f(-0.390180644)


def _idct_1d(s0, s1, s2, s3, s4, s5, s6, s7):
    p1 = (s2 + s6) * _C1
    t2 = p1 + s6 * _C2
    t3 = p1 + s2 * _C3
    t0 = (s0 + s4) << 12
    t1 = (s0 - s4) << 12
    x0 = t0 + t3
    x3 = t0 - t3
    x1 = t1 + t2
    x2 = t1 - t2
    p3 = s7 + s3
    p4 = s5 + s1
    p1 = s7 + s1
    p2 = s5 + s3
    p5 = (p3 + p4) * _C4
    t0 = s7 * _C5
    t1 = s5 * _C6
    t2 = s3 * _C7
    t3 = s1 * _C8
    p1 = p5 + p1 * _C9
    p2 = p5 + p2 * _C10
    p3 = p3 * _C11
    p4 = p4 * _C12
    t3 += p1 + p4
    t2 += p2 + p3
    t1 += p2 + p4
    t0 += p1 + p3
    return x0, x1, x2, x3, t0, t1, t2, t3


def _idct_block(c, q, plane, x0, y0):
    """Dequantise the 64 coefficients c (natural order) with q, transform, and store the 8x8 bytes at (x0, y0) of plane."""
    v = [0] * 64
    for i in range(8):
        s1 = c[i + 8]
        s2 = c[i + 16]
        s3 = c[i + 24]
        s4 = c[i + 32]
        s5 = c[i + 40]
        s6 = c[i + 48]
        s7 = c[i + 56]
        if not (s1 or s2 or s3 or s4 or s5 or s6 or s7):
            d = (c[i] * q[i]) << 2
            v[i] = v[i + 8] = v[i + 16] = v[i + 24] = v[i + 32] = v[i + 40] = v[i + 48] = v[i + 56] = d
            continue
        a0, a1, a2, a3, t0, t1, t2, t3 = _idct_1d(c[i] * q[i], s1 * q[i + 8], s2 * q[i + 16], s3 * q[i + 24],
                                                  s4 * q[i + 32], s5 * q[i + 40], s6 * q[i + 48], s7 * q[i + 56])
        a0 += 512
        a1 += 512
        a2 += 512
        a3 += 512
        v[i] = (a0 + t3) >> 10
        v[i + 56] = (a0 - t3) >> 10
        v[i + 8] = (a1 + t2) >> 10
        v[i + 48] = (a1 - t2) >> 10
        v[i + 16] = (a2 + t1) >> 10
        v[i + 40] = (a2 - t1) >> 10
        v[i + 24] = (a3 + t0) >> 10
        v[i + 32] = (a3 - t0) >> 10
    bias = 65536 + (128 << 17)
    for r in range(8):
        o = r * 8
        a0, a1, a2, a3, t0, t1, t2, t3 = _idct_1d(v[o], v[o + 1], v[o + 2], v[o + 3], v[o + 4], v[o + 5], v[o + 6], v[o + 7])
        a0 += bias
        a1 += bias
        a2 += bias
        a3 += bias
        px = ((a0 + t3) >> 17, (a1 + t2) >> 17, (a2 + t1) >> 17, (a3 + t0) >> 17,
              (a3 - t0) >> 17, (a2 - t1) >> 17, (a1 - t2) >> 17, (a0 - t3) >> 17)
        plane[y0 + r][x0:x0 + 8] = bytes([0 if p < 0 else 255 if p > 255 else p for p in px])


# ---------------------------------------------------------------- the decoder

class _Comp:
    __slots__ = ("cid", "h", "v", "tq", "bw", "bh", "blocks", "q", "dc", "ac", "pred", "plane")


class _Decoder:
    def __init__(self, raw, pixels_max):
        self.raw = raw
        self.pixels_max = pixels_max
        self.qt = {}
        self.dc_tables = {}
        self.ac_tables = {}
        self.ri = 0
        self.frame = None
        self.progressive = False
        self.adobe = None
        self.scans = 0
        self.eobrun = 0

    def sof(self, m, body):
        if self.frame is not None:
            raise JpegError("the JPEG has two frames")
        if m not in (0xC0, 0xC1, 0xC2):
            raise JpegError("this kind of JPEG (arithmetic, lossless or hierarchical) cannot be read")
        if len(body) < 6:
            raise JpegError("the JPEG has a bad frame header")
        prec, h, w, nc = struct.unpack(">BHHB", body[:6])
        if prec != 8:
            raise JpegError("only 8 bit JPEG can be read")
        if nc not in (1, 3):
            raise JpegError("only grey and colour JPEG can be read")
        if w == 0 or h == 0:
            raise JpegError("the JPEG has no size")
        if w * h > self.pixels_max:
            raise JpegError("the JPEG has too many pixels")
        if len(body) < 6 + 3 * nc:
            raise JpegError("the JPEG has a bad frame header")
        comps = []
        for i in range(nc):
            cid, hv, tq = body[6 + 3 * i:9 + 3 * i]
            ch, cv = hv >> 4, hv & 15
            if not (1 <= ch <= 4 and 1 <= cv <= 4) or tq > 3:
                raise JpegError("the JPEG has bad sampling factors")
            c = _Comp()
            c.cid, c.h, c.v, c.tq = cid, ch, cv, tq
            c.q = None
            c.dc = c.ac = 0
            c.pred = 0
            comps.append(c)
        if len({c.cid for c in comps}) != nc:
            raise JpegError("the JPEG has repeated component numbers")
        if nc == 1:
            comps[0].h = comps[0].v = 1
        hmax = max(c.h for c in comps)
        vmax = max(c.v for c in comps)
        mcux = -(-w // (8 * hmax))
        mcuy = -(-h // (8 * vmax))
        for c in comps:
            c.bw = mcux * c.h
            c.bh = mcuy * c.v
            c.blocks = [None] * (c.bw * c.bh)
        self.frame = (w, h, comps, hmax, vmax, mcux, mcuy)
        self.progressive = (m == 0xC2)

    def dqt(self, body):
        p = 0
        while p < len(body):
            pq, tq = body[p] >> 4, body[p] & 15
            p += 1
            if pq > 1 or tq > 3:
                raise JpegError("the JPEG has a bad quantisation table")
            size = 128 if pq else 64
            if p + size > len(body):
                raise JpegError("the JPEG has a bad quantisation table")
            q = [0] * 64
            for i in range(64):
                q[_ZZ[i]] = (body[p + 2 * i] << 8 | body[p + 2 * i + 1]) if pq else body[p + i]
            p += size
            self.qt[tq] = q

    def dht(self, body):
        p = 0
        while p < len(body):
            tc, th = body[p] >> 4, body[p] & 15
            if tc > 1 or th > 3 or p + 17 > len(body):
                raise JpegError("the JPEG has a bad Huffman table")
            counts = list(body[p + 1:p + 17])
            total = sum(counts)
            syms = list(body[p + 17:p + 17 + total])
            if len(syms) != total:
                raise JpegError("the JPEG has a bad Huffman table")
            p += 17 + total
            (self.ac_tables if tc else self.dc_tables)[th] = _huff_table(counts, syms)

    def sos(self, body, data):
        if self.frame is None:
            raise JpegError("the JPEG has a scan before its frame")
        comps = self.frame[2]
        if not body:
            raise JpegError("the JPEG has a bad scan header")
        ns = body[0]
        if not (1 <= ns <= len(comps)) or len(body) < 1 + 2 * ns + 3:
            raise JpegError("the JPEG has a bad scan header")
        sc = []
        for i in range(ns):
            cid, tt = body[1 + 2 * i], body[2 + 2 * i]
            comp = next((c for c in comps if c.cid == cid), None)
            if comp is None or comp in sc:
                raise JpegError("the JPEG has a bad scan header")
            comp.dc, comp.ac = tt >> 4, tt & 15
            sc.append(comp)
        ss, se, a = body[1 + 2 * ns:4 + 2 * ns]
        ah, al = a >> 4, a & 15
        if self.progressive:
            if ss > se or se > 63 or (ss == 0 and se != 0) or (ss > 0 and ns != 1) or al > 13 or (ah and ah != al + 1):
                raise JpegError("the JPEG has a bad progressive scan")
        else:
            ss, se, ah, al = 0, 63, 0, 0
        for c in sc:
            if c.q is None:
                if c.tq not in self.qt:
                    raise JpegError("the JPEG has no quantisation table")
                c.q = self.qt[c.tq]
        need_dc = (not self.progressive) or (ss == 0 and ah == 0)
        need_ac = (not self.progressive) or ss > 0
        for c in sc:
            if need_dc and c.dc not in self.dc_tables:
                raise JpegError("the JPEG has no Huffman table")
            if need_ac and c.ac not in self.ac_tables:
                raise JpegError("the JPEG has no Huffman table")
        segs = [s.replace(b"\xff\x00", b"\xff") for s in _RST_SPLIT.split(data)]
        self.decode_scan(sc, ss, se, ah, al, segs)
        self.scans += 1

    def decode_scan(self, sc, ss, se, ah, al, segs):
        w, h, comps, hmax, vmax, mcux, mcuy = self.frame
        prog = self.progressive
        ri = self.ri
        ubw = 0
        if len(sc) > 1:
            units = mcux * mcuy
        else:
            c = sc[0]
            cw = -(-w * c.h // hmax)
            ch = -(-h * c.v // vmax)
            ubw = -(-cw // 8)
            units = ubw * -(-ch // 8)
        if ri == 0:
            ri = units
        if len(segs) < -(-units // ri):
            raise _cut()
        dc_tables, ac_tables = self.dc_tables, self.ac_tables
        zz = _ZZ
        if not prog:
            def block(r, blk, c):
                s = r.huff(dc_tables[c.dc])
                c.pred += r.extend(s)
                blk[0] = c.pred
                act = ac_tables[c.ac]
                huff = r.huff
                k = 1
                while k < 64:
                    rs = huff(act)
                    s = rs & 15
                    if s == 0:
                        if rs >> 4 == 15:
                            k += 16
                            continue
                        break
                    k += rs >> 4
                    if k > 63:
                        raise JpegError("the JPEG has a bad coefficient run")
                    blk[zz[k]] = r.extend(s)
                    k += 1
        elif ss == 0 and ah == 0:
            def block(r, blk, c):
                s = r.huff(dc_tables[c.dc])
                c.pred += r.extend(s)
                blk[0] = c.pred * (1 << al)
        elif ss == 0:
            def block(r, blk, c):
                if r.bits(1):
                    blk[0] |= 1 << al
        elif ah == 0:
            def block(r, blk, c):
                if self.eobrun > 0:
                    self.eobrun -= 1
                    return
                act = ac_tables[c.ac]
                k = ss
                while k <= se:
                    rs = r.huff(act)
                    s = rs & 15
                    run = rs >> 4
                    if s == 0:
                        if run < 15:
                            self.eobrun = (1 << run) - 1
                            if run:
                                self.eobrun += r.bits(run)
                            break
                        k += 16
                        continue
                    k += run
                    if k > 63:
                        raise JpegError("the JPEG has a bad coefficient run")
                    blk[zz[k]] = r.extend(s) * (1 << al)
                    k += 1
        else:
            p1 = 1 << al
            m1 = -1 << al

            def block(r, blk, c):
                k = ss
                if self.eobrun <= 0:
                    act = ac_tables[c.ac]
                    while k <= se:
                        rs = r.huff(act)
                        s = rs & 15
                        run = rs >> 4
                        if s == 0:
                            if run < 15:
                                self.eobrun = 1 << run
                                if run:
                                    self.eobrun += r.bits(run)
                                break
                            val = 0
                        elif s == 1:
                            val = p1 if r.bits(1) else m1
                        else:
                            raise JpegError("the JPEG has a bad refinement")
                        while k <= se:
                            z = zz[k]
                            cv = blk[z]
                            if cv:
                                if r.bits(1) and not (cv & p1):
                                    blk[z] = cv + (p1 if cv > 0 else m1)
                            else:
                                if run == 0:
                                    if val:
                                        blk[z] = val
                                    k += 1
                                    break
                                run -= 1
                            k += 1
                if self.eobrun > 0:
                    while k <= se:
                        z = zz[k]
                        cv = blk[z]
                        if cv and r.bits(1) and not (cv & p1):
                            blk[z] = cv + (p1 if cv > 0 else m1)
                        k += 1
                    self.eobrun -= 1

        interleaved = len(sc) > 1
        seg_i = 0
        self.eobrun = 0
        for c in sc:
            c.pred = 0
        r = _Bits(segs[0])
        for unit in range(units):
            if unit and unit % ri == 0:
                seg_i += 1
                r = _Bits(segs[seg_i])
                self.eobrun = 0
                for c in sc:
                    c.pred = 0
            if interleaved:
                my, mx = divmod(unit, mcux)
                for c in sc:
                    for j in range(c.v):
                        base = (my * c.v + j) * c.bw + mx * c.h
                        for i in range(c.h):
                            idx = base + i
                            blk = c.blocks[idx]
                            if blk is None:
                                blk = c.blocks[idx] = [0] * 64
                            block(r, blk, c)
            else:
                c = sc[0]
                by, bx = divmod(unit, ubw)
                idx = by * c.bw + bx
                blk = c.blocks[idx]
                if blk is None:
                    blk = c.blocks[idx] = [0] * 64
                block(r, blk, c)

    def finish(self):
        if self.frame is None or self.scans == 0:
            raise JpegError("the JPEG has no picture data")
        w, h, comps, hmax, vmax, mcux, mcuy = self.frame
        zero = [0] * 64
        for c in comps:
            if c.q is None:
                raise JpegError("the JPEG has a component without data")
            plane = [bytearray(c.bw * 8) for _ in range(c.bh * 8)]
            blocks = c.blocks
            for by in range(c.bh):
                for bx in range(c.bw):
                    blk = blocks[by * c.bw + bx]
                    _idct_block(blk if blk is not None else zero, c.q, plane, bx * 8, by * 8)
            c.plane = plane
            c.blocks = None
        full = []
        for c in comps:
            xmap = [x * c.h // hmax for x in range(w)]
            if xmap == list(range(w)):
                getx = None
            elif w > 1:
                getx = operator.itemgetter(*xmap)
            else:
                getx = None
            rows = []
            last = None
            lasty = -1
            for y in range(h):
                sy = y * c.v // vmax
                if sy != lasty:
                    row = c.plane[sy]
                    last = bytes(row[:w]) if getx is None else bytes(getx(row))
                    lasty = sy
                rows.append(last)
            full.append(rows)
            c.plane = None
        rows = []
        if len(comps) == 1:
            for y in range(h):
                b = bytearray(w * 3)
                b[0::3] = b[1::3] = b[2::3] = full[0][y]
                rows.append(bytes(b))
            return w, h, 3, rows
        ycc = True
        if self.adobe is not None:
            ycc = self.adobe != 0
        elif [c.cid for c in comps] == [82, 71, 66]:
            ycc = False
        if not ycc:
            for y in range(h):
                b = bytearray(w * 3)
                b[0::3] = full[0][y]
                b[1::3] = full[1][y]
                b[2::3] = full[2][y]
                rows.append(bytes(b))
            return w, h, 3, rows
        off = 256
        clip = bytes([0] * off + list(range(256)) + [255] * (off + 256))
        rt = [round(1.402 * (v - 128)) + off for v in range(256)]
        bt = [round(1.772 * (v - 128)) + off for v in range(256)]
        gcb = [-22554 * (v - 128) for v in range(256)]
        gcr = [-46802 * (v - 128) + 32768 + (off << 16) for v in range(256)]
        for y in range(h):
            yy, cb, cr = full[0][y], full[1][y], full[2][y]
            b = bytearray(w * 3)
            b[0::3] = bytes([clip[a + rt[k]] for a, k in zip(yy, cr)])
            b[1::3] = bytes([clip[a + ((gcb[u] + gcr[k]) >> 16)] for a, u, k in zip(yy, cb, cr)])
            b[2::3] = bytes([clip[a + bt[u]] for a, u in zip(yy, cb)])
            rows.append(bytes(b))
        return w, h, 3, rows


def read_jpeg(raw, pixels_max=1 << 26):
    """(w, h, 3, rows) for a JPEG; JpegError for anything this reader cannot read. See the module note."""
    try:
        if not isinstance(raw, (bytes, bytearray, memoryview)):
            raise JpegError("not a JPEG")
        raw = bytes(raw)
        dec = _Decoder(raw, pixels_max)
        seen_eoi = False
        for m, s, bs, be, nxt in _segments(raw):
            body = raw[bs:be]
            if m == 0xD9:
                seen_eoi = True
                break
            if m in (0xC0, 0xC1, 0xC2) or m in _BAD_SOF:
                dec.sof(m, body)
            elif m == 0xDB:
                dec.dqt(body)
            elif m == 0xC4:
                dec.dht(body)
            elif m == 0xDD:
                if len(body) != 2:
                    raise JpegError("the JPEG has a bad restart interval")
                dec.ri = (body[0] << 8) | body[1]
            elif m == 0xEE and len(body) >= 12 and body[:5] == b"Adobe":
                dec.adobe = body[11]
            elif m == 0xDA:
                if dec.scans >= SCANS_MAX:          # READ 2650: tiny scans cost the server time each; real progressive photos use about 10
                    raise JpegError("the JPEG has too many scans")
                dec.sos(body, raw[be:nxt])
        if not seen_eoi:
            raise _cut()
        return dec.finish()
    except JpegError:
        raise
    except _CAUGHT:
        raise JpegError("not a readable JPEG") from None
