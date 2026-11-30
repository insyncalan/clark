"""Row 1451: the server-side JPEG decoder (src/clark/section_kinds/jpegread/__init__.py), standard library only.

Run: python3 dev/run_tests.py test_jpeg_read_1451
The pictures come from tests/jpeg_fixtures.py, a small encoder written for the tests. Checked: baseline, progressive, grey, 2x2 subsampled and
restart-interval files decode to the right size and close to the source picture; the unreadable ones (cut off, arithmetic coded, 12 bit, four
components, not a JPEG, empty) raise JpegError and nothing else; the pixel limit is enforced; strip_camera removes the camera and GPS
strings, leaves the pixels and the scan data untouched, and refuses garbage with JpegError.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

import jpeg_fixtures as F  # noqa: E402

from clark.section_kinds.jpegread import JpegError, read_jpeg, strip_camera  # noqa: E402

W, H = 37, 29
MAE_MAX = 6.0          # mean absolute error against the source picture (quality 90 on a smooth gradient)
CLOSE_MAX = 2.0        # progressive against baseline: the same coefficients, so only rounding differs
PIC = F.gradient(W, H)


def pixels(result, w, h):
    """The decoder's result as (w, h, list of h rows of w*3 RGB bytes), whatever shape it returns (object, dict or tuple)."""
    if isinstance(result, dict):
        gw, gh, data = result["width"], result["height"], result.get("rows", result.get("pixels"))
    elif hasattr(result, "width"):
        gw, gh = result.width, result.height
        data = getattr(result, "rows", None)
        if data is None:
            data = result.pixels
    else:
        gw, gh, data = result[0], result[1], result[-1]   # (w, h, 3, rows) as imagecap._read_png gives
    if isinstance(data, (bytes, bytearray)):
        data = [bytes(data[y * gw * 3:(y + 1) * gw * 3]) for y in range(gh)]
    else:
        data = [bytes(r) if isinstance(r, (bytes, bytearray)) else bytes(v for px in r for v in (px if hasattr(px, "__len__") else (px,))) for r in data]
    return gw, gh, data


def mae(a, b):
    tot = n = 0
    for ra, rb in zip(a, b):
        for x, y in zip(ra, rb):
            tot += abs(x - y)
            n += 1
    return tot / n


class Decode(unittest.TestCase):
    def check(self, raw, w=W, h=H, pic=PIC, limit=MAE_MAX):
        gw, gh, rows = pixels(read_jpeg(raw), w, h)
        self.assertEqual((gw, gh), (w, h))
        self.assertEqual(len(rows), h)
        self.assertTrue(all(len(r) == 3 * w for r in rows))
        self.assertLess(mae(rows, pic), limit)
        return rows

    def test_baseline(self):
        self.check(F.encode(PIC, W, H))

    def test_baseline_size_is_not_a_multiple_of_8(self):
        for w, h in ((1, 1), (8, 8), (9, 17), (50, 3)):
            self.check(F.encode(F.gradient(w, h), w, h), w, h, F.gradient(w, h), 12.0)

    def test_progressive_and_close_to_baseline(self):
        base = self.check(F.encode(PIC, W, H))
        prog = self.check(F.encode(PIC, W, H, progressive=True))
        self.assertLess(mae(base, prog), CLOSE_MAX)

    def test_progressive_subsampled(self):
        self.check(F.encode(PIC, W, H, progressive=True, subsample=(2, 2)), limit=10.0)

    def test_grey(self):
        gw, gh, rows = pixels(read_jpeg(F.encode(PIC, W, H, grey=True)), W, H)
        self.assertEqual((gw, gh), (W, H))
        for r in rows:
            for x in range(W):
                self.assertLess(max(r[3 * x:3 * x + 3]) - min(r[3 * x:3 * x + 3]), 3)   # grey: R, G and B alike
        luma = [bytes(int(0.299 * r[3 * x] + 0.587 * r[3 * x + 1] + 0.114 * r[3 * x + 2]) for x in range(W)) for r in PIC]
        got = [bytes(r[3 * x] for x in range(W)) for r in rows]
        self.assertLess(mae(got, luma), MAE_MAX)

    def test_subsampled_2x2(self):
        self.check(F.encode(PIC, W, H, subsample=(2, 2)), limit=10.0)

    def test_restart_interval(self):
        plain = pixels(read_jpeg(F.encode(PIC, W, H)), W, H)[2]
        for restart in (1, 2, 5):
            rows = self.check(F.encode(PIC, W, H, restart=restart))
            self.assertEqual(rows, plain)

    def test_restart_interval_progressive_and_subsampled(self):
        self.check(F.encode(PIC, W, H, progressive=True, subsample=(2, 2), restart=3), limit=10.0)

    def test_exif_file_decodes(self):
        self.check(F.encode(PIC, W, H, exif=True))


class Unreadable(unittest.TestCase):
    def refused(self, raw):
        with self.assertRaises(JpegError):
            read_jpeg(raw)

    def test_truncated(self):
        self.refused(F.truncated(F.encode(PIC, W, H)))
        self.refused(F.truncated(F.encode(PIC, W, H, progressive=True)))

    def test_arithmetic_coded(self):
        self.refused(F.arithmetic(F.encode(PIC, W, H)))
        self.refused(F.arithmetic(F.encode(PIC, W, H, progressive=True)))

    def test_twelve_bit(self):
        self.refused(F.twelve_bit(F.encode(PIC, W, H)))

    def test_four_components(self):
        self.refused(F.cmyk(F.encode(PIC, W, H)))

    def test_not_a_jpeg(self):
        self.refused(b"\x89PNG\r\n\x1a\n" + b"\0" * 64)
        self.refused(b"hello, this is text")
        self.refused(b"\xff\xd8")           # a start marker and nothing else
        self.refused(b"\xff\xd8\xff\xd9")   # no frame

    def test_empty(self):
        self.refused(b"")

    def test_junk_in_the_scan_raises_only_jpeg_error(self):
        raw = F.encode(PIC, W, H)
        start = [e for (m, s, e) in F.segments(raw) if m == 0xDA][0]
        for seed in range(20):
            data = bytearray(raw)
            for k in range(start + seed, len(data) - 2, 7):
                data[k] = (data[k] * 31 + seed) & 0xFF
            try:
                read_jpeg(bytes(data))
            except JpegError:
                pass

    def test_a_file_with_hundreds_of_tiny_scans_is_refused_fast(self):
        """a small progressive file can hold hundreds of thousands of 13-byte scans and keep the server busy for minutes; the number of scans is capped."""
        import time
        raw = F.encode(PIC, W, H, progressive=True)
        at = raw.rfind(b"\xff\xda")
        many = raw[:-2] + raw[at:-2] * 200 + b"\xff\xd9"
        t = time.time()
        with self.assertRaises(JpegError) as e:
            read_jpeg(many, 10**7)
        self.assertLess(time.time() - t, 1.0)
        self.assertIn("scans", str(e.exception))
        read_jpeg(raw, 10**7)                                                       # the normal file still reads

    def test_a_9_megapixel_header_is_refused_before_any_picture_is_allocated(self):
        from test_imagecap_full_server import sized_jpeg
        import base64
        raw = base64.b64decode(sized_jpeg(1600, 5626).split(",", 1)[1])      # 9.0 MP, a header only
        with self.assertRaises(JpegError):
            read_jpeg(raw, 8_000_000)

    def test_pixels_max(self):
        raw = F.encode(PIC, W, H)
        read_jpeg(raw, pixels_max=W * H)        # exactly the limit is fine
        with self.assertRaises(JpegError):
            read_jpeg(raw, pixels_max=W * H - 1)
        with self.assertRaises(JpegError):
            read_jpeg(F.encode(PIC, W, H, progressive=True), pixels_max=10)


class Strip(unittest.TestCase):
    def test_marker_strings_are_in_the_fixture(self):
        raw = F.encode(PIC, W, H, exif=True)
        self.assertIn(F.GPS_MARK, raw)
        self.assertIn(F.MAKE_MARK, raw)
        self.assertNotIn(F.GPS_MARK, F.encode(PIC, W, H))

    def scan_part(self, raw):
        return raw[[s for (m, s, e) in F.segments(raw) if m == 0xDA][0]:]

    def check(self, **kw):
        raw = F.encode(PIC, W, H, exif=True, **kw)
        out = strip_camera(raw)
        self.assertIsInstance(out, bytes)
        self.assertNotIn(F.GPS_MARK, out)
        self.assertNotIn(F.MAKE_MARK, out)
        self.assertNotIn(b"Exif", out)
        self.assertEqual(pixels(read_jpeg(out), W, H), pixels(read_jpeg(raw), W, H))
        self.assertEqual(self.scan_part(out), self.scan_part(raw))     # the scan data byte for byte
        self.assertEqual(out[:2], b"\xff\xd8")
        self.assertEqual(out[-2:], b"\xff\xd9")
        self.assertLess(len(out), len(raw))
        return out

    def test_baseline(self):
        self.check()

    def test_progressive(self):
        self.check(progressive=True)

    def test_restart_and_subsampled(self):
        self.check(restart=2, subsample=(2, 2))

    def test_grey(self):
        self.check(grey=True)

    def test_without_exif_still_a_valid_jpeg(self):
        raw = F.encode(PIC, W, H)
        out = strip_camera(raw)
        self.assertEqual(pixels(read_jpeg(out), W, H), pixels(read_jpeg(raw), W, H))

    def test_garbage(self):
        for bad in (b"", b"not a jpeg", b"\x89PNG\r\n\x1a\n" + b"\0" * 32, b"\xff\xd8", F.truncated(F.encode(PIC, W, H, exif=True))):
            with self.assertRaises(JpegError):
                strip_camera(bad)


if __name__ == "__main__":
    unittest.main()
