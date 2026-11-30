"""Row 1451 (follow-up of 1233): a JPEG for the Image gallery. Server: clark reads a JPEG (src/clark/section_kinds/jpegread/__init__.py, standard library only) and cuts it to the shape the person
chose, like a PNG; the default shape still leaves a JPEG as stored; an unreadable JPEG is refused with the existing words and nothing is stored; the stored original carries no
camera details (the server refuses them, the page strips them); the limits do not change. Page (class Page): a JPEG that already fits (1 MiB, 1,600 px) is kept as a JPEG
with its camera details dropped; a PNG and a JPEG that does not fit go the PNG way as before.

Run: python3 dev/run_tests.py test_gallery_jpeg_1451   (Page needs Chrome: fails, never skips, without it). Fictional data only.
LIMIT: the JPEGs are made by tests/jpeg_fixtures.py (a test encoder) or by Chrome's canvas, never by a camera or libjpeg.
"""
import base64
import json
import unittest

from test_tpl_gallery_edit import HELPERS, ID, Page as Base
from _pictures import data
from jpeg_fixtures import GPS_MARK, MAKE_MARK, arithmetic, cmyk, encode, gradient, truncated, twelve_bit
from test_imagecap_full_server import decode
from clark.section_kinds import jpegread as jpeg_read
from clark.section_kinds import gallery, imagecap
from clark.section_kinds.base import Bad
from clark.section_kinds.textimage import CAMERA_DETAILS

JPEG_HELPERS = """
window.jpg = (w, h, name, q) => new Promise(r => { const c = document.createElement('canvas'); c.width = w; c.height = h; const g = c.getContext('2d');
  g.fillStyle = 'rgb(200,90,40)'; g.fillRect(0, 0, w, h); c.toBlob(b => r(new File([b], name || 'photo.jpg', { type: 'image/jpeg' })), 'image/jpeg', q || 0.9); });
window.noisy = (w, h, name) => new Promise(r => { const c = document.createElement('canvas'); c.width = w; c.height = h; const g = c.getContext('2d');
  const d = g.createImageData(w, h); for (let i = 0; i < d.data.length; i++) d.data[i] = (Math.random() * 256) | 0; g.putImageData(d, 0, 0);
  c.toBlob(b => r(new File([b], name || 'noisy.jpg', { type: 'image/jpeg' })), 'image/jpeg', 1); });
window.bytesOf = async (f) => { const b = new Uint8Array(await f.arrayBuffer()); let s = ''; for (const x of b) s += String.fromCharCode(x); return btoa(s); };
window.withExif = async (f, orient, extra) => {
  const enc = (t) => Array.from(t).map(c => c.charCodeAt(0));
  const tiff = [0x4D, 0x4D, 0, 0x2A, 0, 0, 0, 8, 0, 1, 0x01, 0x12, 0, 3, 0, 0, 0, 1, 0, orient, 0, 0, 0, 0, 0, 0, 0, 0, ...enc(extra)];
  const body = [...enc('Exif'), 0, 0, ...tiff], len = body.length + 2;
  const seg = new Uint8Array([0xFF, 0xE1, len >> 8, len & 255, ...body]);
  const src = new Uint8Array(await f.arrayBuffer()), out = new Uint8Array(src.length + seg.length);
  out.set(src.subarray(0, 2), 0); out.set(seg, 2); out.set(src.subarray(2), 2 + seg.length);
  return new File([out], 'cam.jpg', { type: 'image/jpeg' });
};
window.bareBytes = async (f) => {   // the file's bytes without the APP1..APP15 and COM segments (the canvas writes an ICC profile in an APP2), base64
  const b = new Uint8Array(await f.arrayBuffer()), out = [b[0], b[1]]; let i = 2;
  while (i < b.length) { const m = b[i + 1], len = (b[i + 2] << 8) | b[i + 3];
    if (m === 0xDA) { for (let k = i; k < b.length; k++) out.push(b[k]); break; }
    if (!((m >= 0xE1 && m <= 0xEF) || m === 0xFE)) for (let k = i; k < i + 2 + len; k++) out.push(b[k]);
    i += 2 + len; }
  let s = ''; for (const x of out) s += String.fromCharCode(x); return btoa(s); };
window.decodes = async (url) => { const raw = atob(url.split(',')[1]), a = new Uint8Array(raw.length); for (let i = 0; i < raw.length; i++) a[i] = raw.charCodeAt(i);
  const b = await createImageBitmap(new Blob([a], { type: 'image/jpeg' })); return b.width + 'x' + b.height; };
window.slot = (n) => (F.body(%s).pictures || {})[n];
""" % json.dumps(ID)


def jpeg_width(url):
    """The width a baseline or progressive JPEG data address declares (its SOF marker)."""
    raw = base64.b64decode(url.split(",", 1)[1])
    i = 2
    while i + 9 < len(raw):
        m = raw[i + 1]
        if raw[i] == 0xFF and m in (0xC0, 0xC1, 0xC2):
            return int.from_bytes(raw[i + 7:i + 9], "big")
        i += 2 + int.from_bytes(raw[i + 2:i + 4], "big")
    raise AssertionError("no SOF marker")


class Page(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cdp.js(JPEG_HELPERS, cls.sid)

    def put(self, make):
        """Mount an empty gallery, give it one file made by the JS expression `make`, return what was stored in slot 1."""
        self.mount(json.dumps({"v": 2}))      # a version 2 body: an empty one is version 1 and keeps its 1.0.7 limits
        self.val(f"(async () => {{ window.__f = await {make}; return window.give([window.__f]); }})()", promise=True)
        self.until("window.slot('1')", "stored")
        return self.val("window.slot('1')")

    def test_a_photo_that_fits_stays_a_jpeg_and_a_png_is_unchanged(self):
        for page in (1400, 900):
            self.cdp.call("Emulation.setDeviceMetricsOverride", {"width": page, "height": 1400, "deviceScaleFactor": 1, "mobile": False}, self.sid)
            with self.subTest(f"a fitting JPEG at {page}"):
                got = self.put("window.jpg(800, 600, 'keep.jpg')")
                want = self.val("window.bareBytes(window.__f)", promise=True)
                self.assertEqual(got, "data:image/jpeg;base64," + want, "the original bytes (less any APPn/COM segment) are sent, not drawn again")
            with self.subTest(f"a JPEG exactly 1600 wide at {page}"):
                self.assertTrue(self.put("window.jpg(1600, 100, 'edge.jpg')").startswith("data:image/jpeg;base64,"))
            with self.subTest(f"a PNG at {page}"):
                self.assertTrue(self.put("window.png(300, 200, 'a.png')").startswith("data:image/png;base64,"))
            with self.subTest(f"a JPEG wider than 1600 at {page}"):
                got = self.put("window.jpg(2000, 1000, 'wide.jpg')")      # shrink() as today: a JPEG that does not fit is drawn again (a JPEG), at most 1,600 wide
                self.assertNotEqual(got, "data:image/jpeg;base64," + self.val("window.bytesOf(window.__f)", promise=True), "the original is not sent")
                self.assertLessEqual(jpeg_width(got), 1600)
            with self.subTest(f"a JPEG over 1 MiB at {page}"):
                got = self.put("window.noisy(1200, 1000, 'big.jpg')")
                self.assertGreater(self.val("window.__f.size"), 1024 * 1024, "the test file is over 1 MiB")
                self.assertTrue(got.startswith("data:image/"))
                self.assertLessEqual(len(got) * 3 // 4, 1024 * 1024 + 4, "never stored over 1 MiB")
                self.assertNotEqual(got, "data:image/jpeg;base64," + self.val("window.bytesOf(window.__f)", promise=True), "the original is not sent")

    def test_a_camera_photo_loses_its_exif_and_gps_before_it_is_sent(self):
        self.cdp.call("Emulation.setDeviceMetricsOverride", {"width": 1400, "height": 1400, "deviceScaleFactor": 1, "mobile": False}, self.sid)
        with self.subTest("orientation 1: the camera details are stripped, still a JPEG of the same size"):
            got = self.put("window.jpg(800, 600, 'cam.jpg').then(f => window.withExif(f, 1, 'CAMERA-MAKE-TEST GPSLatitude-TEST'))")
            self.assertTrue(got.startswith("data:image/jpeg;base64,"), "kept as a JPEG")
            raw = base64.b64decode(got.split(",", 1)[1])
            self.assertNotIn(b"CAMERA-MAKE-TEST", raw)
            self.assertNotIn(b"GPSLatitude-TEST", raw)
            self.assertNotIn(b"Exif", raw)
            self.assertEqual(jpeg_width(got), 800)
            size = self.val("window.decodes(window.slot('1'))", promise=True)
            self.assertEqual(size, "800x600")
        with self.subTest("orientation 6: not kept, drawn again with the turn"):
            got = self.put("window.jpg(800, 600, 'turn.jpg').then(f => window.withExif(f, 6, 'CAMERA-MAKE-TEST'))")
            self.assertNotEqual(got, "data:image/jpeg;base64," + self.val("window.bytesOf(window.__f)", promise=True), "the original is not sent")
            self.assertNotIn(b"CAMERA-MAKE-TEST", base64.b64decode(got.split(",", 1)[1]))
            self.assertIn(got[:15], ("data:image/jpeg", "data:image/png;"))
            width = int(self.val("window.decodes(window.slot('1'))", promise=True).split("x")[0])      # decodes as the PNG or JPEG it is
            self.assertLessEqual(width, 1600)




W, H = 64, 32


def jpg(**kw):
    return encode(gradient(W, H), W, H, **kw)


def add(body, slot, image):
    return gallery.check(gallery.with_picture(body, slot, image), None)


def sizes(body, slot="1"):
    got = decode(body["pictures"][slot])
    return got[0], got[1]


class Decode(unittest.TestCase):
    def test_a_baseline_jpeg_is_cut_to_the_shape_like_a_png(self):
        body = add({"v": 2, "shape": "square"}, "1", data(jpg(), "jpeg"))
        self.assertEqual(sizes(body), (32, 32))                                       # 64x32 cut square around the middle, as a PNG would be
        self.assertTrue(body["pictures"]["o1"].startswith("data:image/jpeg;base64,"))   # the original stays the JPEG
        wide = add({"v": 2, "shape": "16:9"}, "1", data(jpg(), "jpeg"))
        self.assertEqual(sizes(wide), (56, 32))
        # the same pixels sent as a PNG are cut to the same size
        rows = jpeg_read.read_jpeg(jpg(), 10**7)[3]
        from test_imagecap_full_server import make_png
        as_png = make_png(W, H, lambda x, y: tuple(rows[y][x * 3:x * 3 + 3]))
        like = add({"v": 2, "shape": "square"}, "1", as_png)                           # make_png gives a data address already
        self.assertEqual(sizes(like), (32, 32))
        self.assertEqual(decode(like["pictures"]["1"])[2], decode(body["pictures"]["1"])[2])      # the same cut, pixel for pixel

    def test_a_progressive_jpeg_is_cut_to_the_shape(self):
        base = add({"v": 2, "shape": "square"}, "1", data(jpg(), "jpeg"))
        prog = add({"v": 2, "shape": "square"}, "1", data(jpg(progressive=True), "jpeg"))
        self.assertEqual(sizes(prog), (32, 32))
        self.assertEqual(decode(prog["pictures"]["1"])[2], decode(base["pictures"]["1"])[2])      # progressive reads to the same pixels

    def test_the_default_shape_and_whole_leave_a_jpeg_as_stored(self):
        for body in ({"v": 2}, {"v": 2, "shape": "whole"}):
            got = add(body, "1", data(jpg(), "jpeg"))
            self.assertTrue(got["pictures"]["1"].startswith("data:image/jpeg;base64,"))
            self.assertNotIn("o1", got["pictures"])

    def test_an_unreadable_jpeg_is_refused_with_the_existing_words(self):
        for make in (truncated, arithmetic, twelve_bit, cmyk):
            with self.assertRaises(Bad, msg=make.__name__) as e:
                gallery.with_picture({"v": 2, "shape": "square"}, "1", data(make(jpg()), "jpeg"))
            self.assertEqual(str(e.exception), gallery._say_image(imagecap.NOT_A_PICTURE), make.__name__)      # the picture words of the gallery, nothing new
        stored = {"v": 2, "shape": "square"}
        with self.assertRaises(Bad):
            gallery.with_picture(stored, "1", data(arithmetic(jpg()), "jpeg"))
        self.assertEqual(stored, {"v": 2, "shape": "square"})                         # nothing stored


class Original(unittest.TestCase):
    def test_the_stored_original_has_no_exif_or_gps(self):
        raw = jpg(exif=True)
        self.assertIn(GPS_MARK, raw)
        with self.assertRaises(Bad) as e:                                             # as sent with camera details: refused (the page strips them first)
            gallery.with_picture({"v": 2, "shape": "square"}, "1", data(raw, "jpeg"))
        self.assertEqual(str(e.exception), CAMERA_DETAILS)
        body = add({"v": 2, "shape": "square"}, "1", data(jpeg_read.strip_camera(raw), "jpeg"))
        import base64
        stored = base64.b64decode(body["pictures"]["o1"].split(",", 1)[1])
        self.assertNotIn(GPS_MARK, stored)
        self.assertNotIn(MAKE_MARK, stored)
        self.assertNotIn(b"Exif", stored)


class Limits(unittest.TestCase):
    def test_a_jpeg_is_read_with_the_8_million_pixel_limit_and_a_png_keeps_40_million(self):
        """READ 2650: the reader is plain Python, so a JPEG is held to 8 MP (a PNG to 40 MP)."""
        seen = []
        real = jpeg_read.read_jpeg
        jpeg_read.read_jpeg = lambda raw, pixels_max=0: (seen.append(pixels_max), real(raw, pixels_max))[1]
        try:
            add({"v": 2, "shape": "square"}, "1", data(jpg(), "jpeg"))
        finally:
            jpeg_read.read_jpeg = real
        self.assertEqual(seen, [8_000_000])
        self.assertEqual(imagecap.PIXELS_MAX, 40_000_000)

    def test_the_limits_do_not_change(self):
        self.assertEqual((gallery.ORIGINAL_MAX, gallery.FRAMED_MAX, gallery.WIDTH_MAX, gallery.PICTURE_MAX), (1048576, 524288, 1600, 10485760))


if __name__ == "__main__":
    unittest.main()
