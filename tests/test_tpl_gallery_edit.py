"""Row 1233 slice 2 (AP1 to AP6, AP11): the Image gallery's Edit page (Classic), in a real browser on a bare page, at 1400 and 900 px. The Edit part and
its CSS (shell.css, edit.css and the Classic rules.css, rules-2.css) are bundled with a stand-in for clark's routes that keeps the section in memory and
logs every call (tests/fixtures/gallery_edit_demo.jsx). What clark's server does with an image is test_gallery_v2_server.py.

Run: python3 dev/run_tests.py test_tpl_gallery_edit
Needs Chrome (the #33 harness): fails, never skips, without it. Fictional data only.
"""
import contextlib
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

from _paths import ROOT, SRC
from test_server import Running, chrome, wait
from clark.section_kinds import gallery

PAGE = SRC / "clark" / "page"
DEMO = ROOT / "tests" / "fixtures" / "gallery_edit_demo.jsx"
WORDS_JS = PAGE / "src" / "logic" / "galleryWords.js"
_HTML = {}
ID = "ABC-S-1"

EMPTY = "Choose images, or drop them here (up to six)"
ADD = "Add an image"
FULL = "A gallery holds up to six images. Remove one to add another."
BIG = "That file is too big. Choose one under 10 MB."
COUNT = "{n} of 6 images. Each is made smaller to keep the file light (up to 1,600 px wide). The published page carries only the part you see in each tile."

HELPERS = """
window.png = (w, h, name) => new Promise(r => { const c = document.createElement('canvas'); c.width = w; c.height = h; const g = c.getContext('2d');
  g.fillStyle = 'rgb(40,160,60)'; g.fillRect(0, 0, w, h); c.toBlob(b => r(new File([b], name || 'fictional.png', { type: 'image/png' })), 'image/png'); });
window.give = async (files) => { const dt = new DataTransfer(); files.forEach(f => dt.items.add(f));
  const i = document.querySelector('input[type=file]'); i.files = dt.files; i.dispatchEvent(new Event('change', { bubbles: true })); return true; };
window.add = async (n, w, h) => { const files = []; for (let k = 0; k < n; k++) files.push(await window.png(w || 200, h || 150, 'f' + k + '.png')); return window.give(files); };
window.mixed = async () => window.give([new File([new Uint8Array(10 * 1024 * 1024 + 1)], 'huge.png', { type: 'image/png' }), await window.png(200, 150, 'ok.png')]);
window.big = () => window.give([new File([new Uint8Array(10 * 1024 * 1024 + 1)], 'huge.png', { type: 'image/png' })]);
window.cs = (sel, props) => { const e = document.querySelector(sel); const k = getComputedStyle(e); return props.map(p => k[p]); };
"""

PIC = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="


def contrast(a, b):
    """WCAG 2.x contrast ratio of two 'rgb(r, g, b)' colours."""
    def lum(c):
        ch = [int(x) / 255 for x in re.findall(r"\d+", c)[:3]]
        ch = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in ch]
        return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def many(n, extra=None):
    return json.dumps({"v": 2, "pictures": {str(i): PIC for i in range(1, n + 1)}, **(extra or {})})


def page_html():
    if "html" not in _HTML:
        sys.path.insert(0, str(ROOT / "dev" / "tools"))
        import build_page
        import esbuild
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "t.js"
            done = esbuild.run(["--bundle", "--format=iife", "--target=es2020", "--charset=utf8", "--tsconfig-raw={}",
                                *build_page.preact_flags(), f"--alias:@src={PAGE / 'src'}", str(DEMO), f"--outfile={out}"],
                               cwd=tmp, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr
            script = out.read_text(encoding="utf-8").replace("</script", "<\\/script")
        THEME = ROOT / "src" / "clark" / "themes" / "prototype-2.0"
        css = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "src" / "clark" / "brand" / "tokens.css", PAGE / "shell.css", PAGE / "src" / "edit" / "edit.css", THEME / "rules.css", THEME / "rules-1b.css", THEME / "rules-2.css") if p.is_file())
        _HTML["html"] = ('<!doctype html>\n<html lang="en-GB"><head><meta charset="utf-8"><title>t</title>'
                         f'<style id="theme">{css}</style></head>\n<body><script id="clark-boot" type="application/json">{{"token":"t"}}</script>'
                         f'<div id="root"></div>\n<script>{script}</script>\n</body></html>\n')
    return _HTML["html"]


class Page(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stack = contextlib.ExitStack()
        cls.server = Running(page_html=page_html)
        cls.stack.callback(cls.server.close)
        cls.cdp = cls.stack.enter_context(chrome())
        tid = next(t["targetId"] for t in cls.cdp.call("Target.getTargets")["targetInfos"] if t["type"] == "page")
        cls.sid = cls.cdp.call("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
        cls.cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{cls.server.port}/"}, cls.sid)
        assert wait(lambda: cls.cdp.js("!!window.F", cls.sid)), "the test bundle ran"
        cls.cdp.js(HELPERS, cls.sid)

    @classmethod
    def tearDownClass(cls):
        cls.stack.close()

    def val(self, expr, promise=False):
        if promise:
            self.cdp.js(f"window.__got = undefined; Promise.resolve({expr}).then(v => window.__got = JSON.stringify(v === undefined ? null : v), e => window.__got = 'ERROR ' + e.message)", self.sid)
            self.assertTrue(wait(lambda: self.cdp.js("window.__got !== undefined", self.sid), 20), expr)
            got = self.cdp.js("window.__got", self.sid)
        else:
            got = self.cdp.js(f"(function(){{ try {{ return JSON.stringify({expr}); }} catch (e) {{ return 'ERROR ' + e.message; }} }})()", self.sid)
        self.assertFalse(str(got).startswith("ERROR"), f"{expr}: {got}")
        return json.loads(got) if got and got != "undefined" else None

    def until(self, expr, what, seconds=15):
        self.assertTrue(wait(lambda: self.cdp.js(f"!!({expr})", self.sid), seconds), what)

    def mount(self, body="", page=1400, slot=""):
        self.cdp.call("Emulation.setDeviceMetricsOverride", {"width": page, "height": 1400, "deviceScaleFactor": 1, "mobile": False}, self.sid)
        self.val(f"F.mount({{id: {json.dumps(ID)}, body: {json.dumps(body)}}}, {min(page - 100, 1300)}, {json.dumps(slot)})")
        self.until("document.querySelector('#root').children.length", "drawn")

    def body(self):
        return self.val(f"F.body({json.dumps(ID)})")

    def text(self, sel):
        return self.val(f"document.querySelector({json.dumps(sel)}).textContent")

    def count(self, sel):
        return self.val(f"document.querySelectorAll({json.dumps(sel)}).length")

    def style(self, sel, *props):
        return self.val(f"cs({json.dumps(sel)}, {json.dumps(list(props))})")

    def widths(self, sel):
        return self.val(f"[...document.querySelectorAll({json.dumps(sel)})].map(e => Math.round(e.getBoundingClientRect().width * 10) / 10)")

    def tops(self, sel):
        return self.val(f"[...document.querySelectorAll({json.dumps(sel)})].map(e => Math.round(e.getBoundingClientRect().top))")

    def dark(self, on=True):
        self.cdp.js(f"document.documentElement.setAttribute('data-theme', {json.dumps('dark' if on else 'light')})", self.sid)
        self.cdp.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": "dark" if on else "light"}]}, self.sid)

    def token(self, name):
        """The colour a token resolves to on the page now (so dark values come from the page's own tokens)."""
        return self.val(f"(function(){{ const e = document.createElement('i'); e.style.color = 'var({name})'; document.body.appendChild(e); const c = getComputedStyle(e).color; e.remove(); return c; }})()")

    def calls(self):
        return self.val("F.server.calls")

    def toast_text(self):
        return self.val("(F.toast() || {}).text")


WIDTHS = ((1400, 3), (900, 2))       # page width, tiles across (the sheet goes to two across at 900)


class Grid(Page):          # AP1, AP2
    def test_gallery_edit_grid(self):
        for page, across in WIDTHS:
            with self.subTest(page):
                self.mount(many(6), page)
                self.assertEqual(self.count(".tpl-gal-tile"), 6)
                self.assertEqual(self.style(".tpl-gal-tiles", "display", "columnGap", "rowGap"), ["grid", "12px", "12px"])
                cols = self.style(".tpl-gal-tiles", "gridTemplateColumns")[0].split()
                self.assertEqual(len(cols), across, cols)
                px = [float(c[:-2]) for c in cols]
                self.assertLess(max(px) - min(px), 0.6, "the columns are equal (minmax(0, 1fr))")
                top = self.tops(".tpl-gal-tile")
                self.assertEqual(top[:across], [top[0]] * across)
                self.assertGreater(top[across], top[0], "the next one is on the next row")
                w = self.widths(".tpl-gal-tile")
                self.assertAlmostEqual(w[0], w[1], delta=0.6)

    def test_columns_two_gives_two_across_and_a_half_width_section_is_two_across(self):
        for what, body, page, slot in (("columns 2 at full width", many(6, {"columns": 2}), 1400, ""), ("half width", many(6), 1400, "left"),
                                       ("900 px", many(6), 900, ""), ("one version 1 body at 1400 is three", json.dumps({"v": 1, "pictures": {"1": PIC, "2": PIC, "3": PIC}}), 1400, "")):
            with self.subTest(what):
                self.mount(body, page, slot)
                want = 3 if what.startswith("one") else 2
                tops = self.tops(".tpl-gal-tile")
                self.assertEqual(len([t for t in tops if t == tops[0]]), want, tops)
                self.assertFalse(self.val("document.documentElement.scrollWidth > document.documentElement.clientWidth"), "no sideways scroll")

    def test_the_shape_for_all_sets_the_frame_ratio(self):
        for page, shape, ratio, cls in ((p, *r) for p, _ in WIDTHS for r in (("square", 1, "s11"), ("16:9", 16 / 9, "s169"), ("4:3", 4 / 3, None))):
            with self.subTest(f"{shape} at {page}"):
                self.mount(many(3, {"shape": shape}), page)
                if cls:
                    self.assertTrue(self.val(f"document.querySelector('.tpl-gal-tiles').classList.contains({json.dumps(cls)})"), "the shape class is applied")
                else:
                    self.assertFalse(self.val("/\\bs(11|169|whole)\\b/.test(document.querySelector('.tpl-gal-tiles').className)"), "4:3 is the default: no shape class")
                w, h = self.val("(function(){const r = document.querySelector('.tpl-gal-frame').getBoundingClientRect(); return [r.width, r.height];})()")
                self.assertAlmostEqual(w / h, ratio, delta=0.03)


class Parts(Page):         # AP3, AP4, AP5, AP6, AP11
    def test_tile_radius_12_border_2_and_selected_is_accent(self):
        for page in (1400, 900):
            self.mount(many(3), page)
            self.assertEqual(self.style(".tpl-gal-tile:nth-child(1)", "borderTopLeftRadius", "borderTopWidth", "borderTopStyle", "borderTopColor"),
                             ["12px", "2px", "solid", "rgb(91, 71, 216)"], "the first is selected")
            self.assertEqual(self.style(".tpl-gal-tile:nth-child(2)", "borderTopWidth", "borderTopColor"), ["2px", "rgba(0, 0, 0, 0)"])
            self.val("document.querySelector('.tpl-gal-tile:nth-child(2)').click()")
            self.until("document.querySelector('.tpl-gal-tile:nth-child(2).sel')", "a click selects")
            self.assertEqual(self.style(".tpl-gal-tile:nth-child(2)", "borderTopColor"), ["rgb(91, 71, 216)"])
            self.assertEqual(self.style(".tpl-gal-tile:nth-child(1)", "borderTopColor"), ["rgba(0, 0, 0, 0)"])

    def test_tiles_are_reached_by_tab_and_enter_or_space_selects(self):
        self.mount(many(3))
        self.assertEqual(self.val("[...document.querySelectorAll('.tpl-gal-tile')].map(e => e.tabIndex)"), [0, 0, 0])
        for key in ("Enter", " "):
            self.val("document.querySelector('.tpl-gal-tile:nth-child(1)').click()")
            self.val(f"document.querySelector('.tpl-gal-tile:nth-child(3)').dispatchEvent(new KeyboardEvent('keydown', {{key: {json.dumps(key)}, bubbles: true}}))")
            self.until("document.querySelector('.tpl-gal-tile:nth-child(3).sel')", f"{key!r} selects")

    def test_frame_radius_9_cover_and_background(self):
        for page in (1400, 900):
            self.mount(many(2), page)
            self.assertEqual(self.style(".tpl-gal-frame", "borderTopLeftRadius", "overflow", "backgroundColor"), ["9px", "hidden", "rgb(230, 235, 246)"])   # --grey-100 (the mock-up draws #E8EDF8, a hex the Classic guards refuse)
            self.assertEqual(self.style(".tpl-gal-frame img", "objectFit"), ["cover"])

    def test_add_tile_is_dashed_with_min_height_120(self):
        for page, _ in WIDTHS:
            with self.subTest(page):
                self.add_tile_at(page)

    def add_tile_at(self, page):
        self.mount(many(3), page)
        self.assertEqual(self.text(".tpl-gal-add"), "+" + ADD)
        self.assertEqual(self.val("document.querySelector('.tpl-gal-add').getAttribute('aria-label')"), ADD)
        self.assertEqual(self.style(".tpl-gal-add", "borderTopStyle", "borderTopWidth", "borderTopColor", "borderTopLeftRadius"), ["dashed", "2px", "rgb(196, 206, 227)", "12px"])   # --grey-300 (the mock-up draws #b8c1dc: no hex in the Classic block)
        self.assertGreaterEqual(self.val("document.querySelector('.tpl-gal-add').getBoundingClientRect().height"), 120)
        self.assertEqual(self.style(".tpl-gal-add b", "fontSize")[0], "26px")
        self.assertEqual(self.style(".tpl-gal-add span", "fontSize")[0], "13px")
        self.mount(many(6), page)
        self.assertEqual(self.count(".tpl-gal-add"), 0)

    def test_add_tile_plus_is_bold_and_hover_turns_border_and_text_to_the_accent(self):
        """AP5 (regression pin: the code was already built): the "+" is bold; hovering the add tile turns its border and text accent."""
        for page, _ in WIDTHS:
            for dark in (False, True):
                with self.subTest(f"{page} dark={dark}"):
                    self.dark(dark)
                    self.mount(many(3), page)
                    self.assertEqual(self.style(".tpl-gal-add b", "fontWeight"), ["700"])
                    before = self.style(".tpl-gal-add", "borderTopColor", "color")
                    r = self.val("(function(){ const r = document.querySelector('.tpl-gal-add').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")
                    self.cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": r[0], "y": r[1], "button": "none", "buttons": 0}, self.sid)
                    accent = self.val("getComputedStyle(document.documentElement).getPropertyValue('--brand-blue')")
                    self.until("document.querySelector('.tpl-gal-add').matches(':hover')", "the pointer is over the add tile")
                    after = self.style(".tpl-gal-add", "borderTopColor", "color")
                    self.assertNotEqual(after, before, "hover changes border and text")
                    self.assertEqual(after[0], after[1], "border and text share one colour")
                    self.assertEqual(self.val(f"(function(){{ const e = document.createElement('i'); e.style.color = {json.dumps(accent.strip())}; document.body.append(e); const c = getComputedStyle(e).color; e.remove(); return c; }})()"), after[0], "and it is the accent")
                    self.cdp.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": 2, "y": 2, "button": "none", "buttons": 0}, self.sid)
            self.dark(False)

    def test_empty_area_has_min_height_200_and_its_words(self):
        for page in (1400, 900):
            self.mount("", page)
            self.assertEqual(self.count(".tpl-gal-tile"), 0)
            self.assertEqual(self.text(".tpl-gal-empty span"), EMPTY)
            self.assertEqual(self.style(".tpl-gal-empty", "borderTopStyle", "borderTopWidth", "borderTopColor", "borderTopLeftRadius"), ["dashed", "2px", "rgb(196, 206, 227)", "12px"])
            self.assertGreaterEqual(self.val("document.querySelector('.tpl-gal-empty').getBoundingClientRect().height"), 200)
            w = self.val("[document.querySelector('.tpl-gal-empty').getBoundingClientRect().width, document.querySelector('#root').getBoundingClientRect().width]")
            self.assertAlmostEqual(w[0], w[1], delta=2, msg="full width")
            self.assertEqual(self.style(".tpl-gal-empty b", "fontSize")[0], "28px")
            self.assertEqual(self.style(".tpl-gal-empty span", "fontSize")[0], self.style(".tpl-gal-empty", "fontSize")[0], "the words keep the inherited size")

    def test_caption_under_the_frame_13px_muted(self):
        for page in (1400, 900):
            self.mount(many(2, {"items": {"1": {"caption": "Fictional site visit"}}}), page)
            self.assertEqual(self.count(".tpl-gal-tcap"), 1, "only an image with a caption has one")
            self.assertEqual(self.text(".tpl-gal-tcap"), "Fictional site visit")
            self.assertGreaterEqual(self.val("document.querySelector('.tpl-gal-tcap').getBoundingClientRect().top"), self.val("document.querySelector('.tpl-gal-frame').getBoundingClientRect().bottom"), "the caption sits under the frame")
            self.assertEqual(self.style(".tpl-gal-tcap", "fontSize", "color", "marginTop", "marginRight", "marginBottom", "marginLeft", "textAlign"),
                             ["13px", "rgb(71, 85, 119)", "8px", "2px", "0px", "2px", "start"])

    def test_a_tile_without_a_description_has_the_red_mark_20px_8_from_the_top_38_from_the_right_at_both_widths(self):
        """AP9 (Edit only): a 20 x 20 red circle, white "!" 12px bold, title "No description yet"; a tile with a description has none."""
        for page in (1400, 900):
            self.mount(many(2, {"items": {"1": {"alt": "Fictional description"}}}), page)
            self.assertEqual(self.count(".tpl-gal-tile:nth-child(1) .tpl-gal-nodesc"), 0, "described: no mark")
            self.assertEqual(self.count(".tpl-gal-tile:nth-child(2) .tpl-gal-nodesc"), 1, "undescribed: one mark")
            sel = ".tpl-gal-tile:nth-child(2) .tpl-gal-nodesc"
            self.assertEqual(self.val(f"document.querySelector('{sel}').title"), "No description yet")
            self.assertEqual(self.val(f"document.querySelector('{sel}').textContent"), "!")
            self.assertEqual(self.style(sel, "width", "height", "borderTopLeftRadius", "color", "fontSize", "fontWeight"),
                             ["20px", "20px", "50%", "rgb(255, 255, 255)", "12px", "700"])   # light: white "!"
            wants = []
            for dark in (False, True):          # the red is the page's own token in each theme (no colour typed here)
                self.dark(dark)
                want = self.token("--tone-red-text")
                self.assertEqual(self.style(sel, "backgroundColor"), [want], f"the mark is --tone-red-text, dark={dark}")
                wants.append(want)
                bang = self.style(sel, "color")[0]
                if not dark:
                    self.assertEqual(bang, "rgb(255, 255, 255)", "light: white '!'")
                else:
                    self.assertEqual(bang, self.token("--bg"), "dark: the '!' is the page background (dark), not white")
                    self.assertNotEqual(bang, "rgb(255, 255, 255)")
                    self.assertGreaterEqual(contrast(bang, want), 4.5, f"dark '!' {bang} on {want} is 12px bold: needs 4.5:1")
                    self.assertNotIn(self.style(sel, "display")[0], ("none", "contents"), "the mark is displayed in dark")
                    self.assertEqual(self.style(sel, "visibility"), ["visible"], "the mark is visible in dark")
                    box = self.val(f"(function(){{const r = document.querySelector('{sel}').getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)];}})()")
                    self.assertEqual(box, [20, 20], "the mark has its 20 x 20 box in dark")
            self.cdp.js("document.documentElement.setAttribute('data-theme', 'auto')", self.sid)      # auto + prefers dark: the same dark '!'
            self.cdp.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": "dark"}]}, self.sid)
            self.assertEqual(self.style(sel, "color"), [self.token("--bg")], "auto in a dark OS: dark '!'")
            self.assertGreaterEqual(contrast(self.style(sel, "color")[0], self.style(sel, "backgroundColor")[0]), 4.5, "auto dark contrast")
            self.dark(False)
            self.assertNotEqual(wants[0], wants[1], "the token has its own dark value")
            d = self.val(f"(function(){{const m = document.querySelector('{sel}').getBoundingClientRect(), t = document.querySelector('.tpl-gal-tile:nth-child(2)').getBoundingClientRect(); return [m.top - t.top - 2, t.right - 2 - m.right];}})()")
            self.assertEqual([round(x) for x in d], [8, 38], "8px from the top, 38px from the right (inside the 2px border)")
            self.val("document.querySelector('.tpl-gal-tile:nth-child(2)').click()")
            self.until("document.querySelector('.tpl-gal-tile:nth-child(2).sel')", "selected")
            self.assertEqual(self.count(sel), 1, "the mark stays on the selected tile")


class Dark(Page):          # the key colours again in the dark theme, read from the page's own tokens
    def tearDown(self):
        self.dark(False)

    def test_dark_selected_border_dashed_add_tile_and_caption_use_the_dark_tokens(self):
        for page, _ in WIDTHS:
            with self.subTest(page):
                self.dark(False)
                self.mount(many(3, {"items": {"1": {"caption": "Fictional"}}}), page)
                light = (self.token("--brand-blue"), self.token("--grey-300"), self.token("--text-muted"))
                self.dark()
                dk = (self.token("--brand-blue"), self.token("--grey-300"), self.token("--text-muted"))
                self.assertNotEqual(light[1:], dk[1:], "the page has dark values for these tokens")
                self.assertEqual(self.style(".tpl-gal-tile:nth-child(1)", "borderTopColor"), [dk[0]])
                self.assertEqual(self.style(".tpl-gal-tile:nth-child(2)", "borderTopColor"), ["rgba(0, 0, 0, 0)"])
                self.assertEqual(self.style(".tpl-gal-add", "borderTopStyle", "borderTopColor"), ["dashed", dk[1]])
                self.assertEqual(self.style(".tpl-gal-tcap", "color"), [dk[2]])
                self.assertEqual(self.style(".tpl-gal-add", "color"), [dk[2]])


class Adding(Page):        # the file picker, the drop, the refusals
    def test_the_picker_takes_several_files_each_one_call_to_the_next_free_slot(self):
        self.mount("")
        self.assertTrue(self.val("document.querySelector('input[type=file]').multiple"))
        self.val("add(3)", True)
        self.until("F.server.calls.length >= 3", "three images sent")
        self.assertEqual([c["slot"] for c in self.calls()], ["1", "2", "3"])
        self.until("document.querySelectorAll('.tpl-gal-tile').length === 3", "three tiles")
        self.assertEqual(sorted(self.body()["pictures"]), ["1", "2", "3"])

    def test_the_seventh_is_refused_in_words_and_some_of_several_are_added(self):
        self.mount(many(6))
        self.val("add(1)", True)
        self.until("F.toast()", "said")
        self.assertEqual(self.toast_text(), FULL)
        self.assertEqual(self.calls(), [])
        self.mount(many(4))
        self.val("add(5)", True)
        self.until("F.server.calls.length >= 2", "two fit")
        self.until("(F.toast() || {}).text && F.toast().text.startsWith('Added')", "said what was added")
        self.assertEqual(self.toast_text(), "Added 2 of the 5 files. A gallery holds up to six images.")
        self.assertEqual(len(self.calls()), 2)
        self.mount(many(5))
        self.assertIsNone(self.toast_text(), "mounting clears the last toast")
        self.val("add(3)", True)
        self.until("(F.toast() || {}).text && F.toast().text.startsWith('Added')", "said")
        self.assertEqual(self.toast_text(), "Added 1 of the 3 files. A gallery holds up to six images.", "the gallery is now full")
        self.mount(many(2))
        self.val("mixed()", True)
        self.until("(F.toast() || {}).text && F.toast().text.indexOf('Added') >= 0", "said")
        self.assertEqual(self.toast_text(), BIG + " Added 1 of the 2 files.", "not full: no second sentence; the refused file's reason stays in the one toast")

    def test_a_file_over_10_mb_is_refused_with_the_ruled_words(self):
        self.mount("")
        self.val("big()", True)
        self.until("F.toast()", "said")
        self.assertEqual(self.toast_text(), BIG)
        self.assertEqual(self.calls(), [])

    def test_open_and_publish_do_not_rewrite_a_v1_body_and_adding_keeps_it_v1(self):
        v1 = json.dumps({"v": 1, "items": {"1": {"caption": "Fictional", "alt": "A room"}}, "pictures": {"1": PIC}})
        self.mount(v1)
        self.assertEqual(self.count(".tpl-gal-tile"), 1)
        self.assertEqual(self.calls(), [], "opening sends nothing")
        self.assertEqual(self.body(), json.loads(v1))
        self.val("add(1)", True)
        self.until("document.querySelectorAll('.tpl-gal-tile').length === 2", "added")
        calls = self.calls()
        self.assertEqual([(c["path"], c["slot"]) for c in calls], [("/api/section-image", "2")], "one image call to slot 2 and nothing else (no body write that could set a version)")
        self.assertGreater(calls[0]["bytes"], 0)
        self.assertEqual(self.body()["v"], 1, "the stand-in keeps the version itself: this only shows it was not changed")
        got = gallery.published(gallery.check(json.loads(v1), None), None)       # publishing a version 1 body: as 1.0.7 did
        self.assertEqual(gallery.check(json.loads(v1), None)["v"], 1)
        self.assertNotIn("columns", got["content"])
        self.mount(many(1))
        self.val("add(1)", True)
        self.until("document.querySelectorAll('.tpl-gal-tile').length === 2", "added")
        self.assertEqual([(c["path"], c["slot"]) for c in self.calls()], [("/api/section-image", "2")])
        self.assertEqual(self.body()["v"], 2)


class Words(Page):         # the fields and the count line
    def test_count_note_has_no_300_dpi_and_the_fields_words(self):
        self.mount(many(3))
        kids = self.val("[...document.querySelector('.tpl-gal-edit').children].map(e => e.className || e.tagName)")
        self.assertLess(kids.index("tpl-gal-fields"), self.val("[...document.querySelector('.tpl-gal-edit').children].findIndex(e => e.hasAttribute('data-count'))"))
        labels = self.val("[...document.querySelectorAll('.tpl-gal-fields label, .tpl-gal-fields .tpl-pic-lbl')].map(e => e.textContent)")
        self.assertEqual(labels, ["Selected image 1: describe it for people who cannot see it", "Caption optional"])
        self.assertEqual(self.text("[data-alt-note]"), "No description yet.")
        line = self.text("[data-count]")
        self.assertEqual(line, COUNT.format(n=3))
        self.assertNotIn("300", line, "the line has no 300")
        self.mount(many(1))
        self.assertTrue(self.text("[data-count]").startswith("1 of 6 images."))

    def test_the_words_file_has_no_300_and_the_numbers_come_from_the_constants(self):
        text = WORDS_JS.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"\b300\b", "no 300 dpi anywhere in the gallery words")
        for name, number in (("PICTURE_MAX", gallery.PICTURE_MAX), ("ORIGINAL_MAX", gallery.ORIGINAL_MAX), ("WIDTH_MAX", gallery.WIDTH_MAX), ("V1_MOST", gallery.V1_PICTURE_MAX)):
            got = re.search(rf"export const {name} = ([^;]+);", text).group(1).split("//")[0].strip()
            self.assertEqual(eval(got), number, name)       # noqa: S307 (a product of the file's own integers)
        server = (SRC / "clark" / "server.py").read_text(encoding="utf-8")
        self.assertRegex(server, r"IMAGE_FILE_MB = 10\b")
        self.assertEqual(gallery.FRAMED_MAX, 512 * 1024)
        self.assertEqual(gallery.PICTURE_MAX, 10 * 1024 * 1024)
        self.assertEqual(gallery.ORIGINAL_MAX, 1024 * 1024)

    def test_the_gallery_code_says_no_300_dpi(self):
        self.assertNotIn("300 dpi", (SRC / "clark" / "section_kinds" / "gallery.py").read_text(encoding="utf-8"))


class ApprovedWords(Page):     # every approved string of the Edit page, character for character (NEW-WORDS :1484, :1595-1596, :1900, :1979-1980, :1996-2000, :2142)
    def test_a_partial_add_says_added_n_of_the_files_with_the_count_from_the_real_numbers(self):
        self.mount(many(4))
        self.val("add(5)", True)
        self.until("(F.toast() || {}).text && F.toast().text.startsWith('Added')", "said")
        self.assertEqual(self.toast_text(), "Added 2 of the 5 files. A gallery holds up to six images.")
        self.mount(many(5))
        self.val("add(5)", True)
        self.until("(F.toast() || {}).text && F.toast().text.startsWith('Added')", "said")
        self.assertEqual(self.toast_text(), "Added 1 of the 5 files. A gallery holds up to six images.", "full after one: the second sentence")

    def test_the_field_words_name_the_selected_image_by_its_number(self):
        self.mount(many(3))
        self.assertEqual(self.val("document.querySelector('.tpl-gal-fields label').textContent"), "Selected image 1: describe it for people who cannot see it")
        self.assertEqual(self.text(".tpl-gal-fields label .quiet"), "for people who cannot see it")
        self.val("document.querySelectorAll('.tpl-gal-tile')[2].click()")
        self.until("document.querySelector('.tpl-gal-fields label').textContent.startsWith('Selected image 3: describe it')", "image 3 selected")
        self.assertEqual(self.val("document.querySelector('.tpl-gal-fields label').textContent"), "Selected image 3: describe it for people who cannot see it")
        self.assertEqual(self.val("[...document.querySelectorAll('.tpl-gal-tile')].map(e => e.getAttribute('aria-label'))"), ["Image 1", "Image 2", "Image 3"])
        self.assertEqual(self.text(".tpl-gal-fields label[for$='caption-3'] .quiet, .tpl-gal-fields .tpl-pic-lbl .quiet"), "optional")
        caption = self.val("[...document.querySelectorAll('.tpl-gal-fields label, .tpl-gal-fields .tpl-pic-lbl')].map(e => e.textContent)")
        self.assertEqual(caption[1], "Caption optional")
        self.assertEqual(self.text("[data-alt-note]"), "No description yet.")

    def test_image_added_is_said_after_one_image_is_added(self):
        self.mount("")
        self.val("add(1)", True)
        self.until("F.server.calls.length >= 1", "sent")
        self.until("(F.toast() || {}).text === 'Image added.'", "said")
        self.assertEqual(self.toast_text(), "Image added.")

    def test_making_the_image_ready_shows_in_the_empty_area_while_the_image_is_made(self):
        self.mount("")
        self.cdp.js("window.__seen = []; new MutationObserver(() => { const s = document.querySelector('.tpl-gal-empty span'); if (s) window.__seen.push(s.textContent); }).observe(document.getElementById('root'), {subtree: true, childList: true, characterData: true});", self.sid)
        self.val("add(1)", True)
        self.until("F.server.calls.length >= 1", "sent")
        self.assertIn("Making the image ready\u2026", self.cdp.js("window.__seen", self.sid))

    def test_description_saved_is_said_after_a_description_is_typed(self):
        self.mount(many(2))
        self.val("(function(){ const i = document.querySelector('.tpl-gal-fields input[type=text]'); i.focus(); i.value = 'A fictional room'; i.blur(); return 1; })()")
        self.until("(F.toast() || {}).text === 'Description saved.'", "said")
        self.assertEqual(self.toast_text(), "Description saved.")
        self.assertEqual(self.body()["items"]["1"]["alt"], "A fictional room")


NAVY_75 = "rgba(6, 47, 58, 0.75)"
NAVY_78 = "rgba(6, 47, 58, 0.78)"
DESCRIBED = {"items": {"1": {"caption": "Fictional one", "alt": "First"}, "2": {"caption": "Fictional two", "alt": "Second"}, "3": {"caption": "Fictional three", "alt": "Third"}}}


class Tools(Page):         # AP7, AP8, AP10, AP12, AP15 (the moves, the bins, the focus dot, the toolbar, the toast with Undo)
    _down = False

    def tearDown(self):
        self.dark(False)
        self._down = False
        self.mouse("mouseMoved", 2, 2)

    def mouse(self, kind, x, y):
        self.cdp.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left" if self._down or kind == "mouseReleased" else "none",
                                                   "buttons": 1 if self._down else 0, "clickCount": 0 if kind == "mouseMoved" else 1}, self.sid)

    def centre(self, sel):
        return self.val(f"(function(){{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; }})()")

    def size(self, sel):
        return self.val(f"(function(){{ const r = document.querySelector({json.dumps(sel)}).getBoundingClientRect(); return [Math.round(r.width), Math.round(r.height)]; }})()")

    def inset(self, inner, outer):
        """[top, left, right] of `inner` inside `outer`'s 2px border, rounded."""
        got = self.val(f"(function(){{ const a = document.querySelector({json.dumps(inner)}).getBoundingClientRect(), b = document.querySelector({json.dumps(outer)}).getBoundingClientRect(); return [a.top - b.top - 2, a.left - b.left - 2, b.right - 2 - a.right]; }})()")
        return [round(x) for x in got]

    def drag(self, src, dst):
        self.mouse("mouseMoved", *self.centre(src))
        self._down = True
        self.mouse("mousePressed", *self.centre(src))
        x0, y0 = self.centre(src)
        x1, y1 = self.centre(dst)
        for k in range(1, 5):
            self.mouse("mouseMoved", x0 + (x1 - x0) * k / 4, y0 + (y1 - y0) * k / 4)
        self.mouse("mouseReleased", x1, y1)
        self._down = False

    def shown(self, sel):
        return self.val(f"getComputedStyle(document.querySelector({json.dumps(sel)})).visibility") == "visible"

    def toast_now(self):
        return self.val("F.toast()")

    def test_a_dragged_tile_is_30_percent_opaque_and_full_again_after_the_drop(self):
        """AP3 (regression pin: the code was already built): while a tile is dragged its source stays at opacity .3."""
        for page in (1400, 900):
            with self.subTest(page):
                self.mount(many(3, DESCRIBED), page)
                self.assertEqual(self.style(".tpl-gal-tile:nth-child(1)", "opacity"), ["1"])
                src, dst = ".tpl-gal-tile:nth-child(1) .tpl-gal-move", ".tpl-gal-tile:nth-child(3) .tpl-gal-frame"
                self.mouse("mouseMoved", *self.centre(src))
                self._down = True
                self.mouse("mousePressed", *self.centre(src))
                x0, y0 = self.centre(src)
                x1, y1 = self.centre(dst)
                for k in range(1, 3):
                    self.mouse("mouseMoved", x0 + (x1 - x0) * k / 4, y0 + (y1 - y0) * k / 4)
                self.until("document.querySelector('.tpl-gal-tile:nth-child(1)').classList.contains('dragging')", "the source tile is marked as dragged")
                self.assertEqual(self.style(".tpl-gal-tile:nth-child(1)", "opacity"), ["0.3"])
                self.assertEqual(self.style(".tpl-gal-tile:nth-child(2)", "opacity"), ["1"], "the others stay solid")
                self.mouse("mouseMoved", x1, y1)
                self.mouse("mouseReleased", x1, y1)
                self._down = False
                self.until("document.querySelectorAll('.tpl-gal-tile.dragging').length === 0", "the drop ends the drag")
                self.assertEqual(self.val("[...document.querySelectorAll('.tpl-gal-tile')].map(e => getComputedStyle(e).opacity).join()"), "1,1,1")

    def test_move_dots_24_by_24_on_hover_or_selected_only_and_a_drag_is_one_undo_step(self):
        for page in (1400, 900):
            for dark in (False, True):
                with self.subTest(f"{page} dark={dark}"):
                    self.dark(dark)
                    self.mount(many(3, DESCRIBED), page)
                    self.mouse("mouseMoved", 2, 2)
                    for n in (1, 2, 3):
                        dots = f".tpl-gal-tile:nth-child({n}) .tpl-gal-move"
                        self.assertEqual(self.count(dots), 1)
                        self.assertEqual(self.size(dots), [24, 24])
                        self.assertEqual(self.style(dots, "borderTopLeftRadius", "color", "fontSize", "backgroundColor"), ["6px", "rgb(255, 255, 255)", "13px", NAVY_75])
                        self.assertEqual(self.val(f"document.querySelector({json.dumps(dots)}).title"), "Drag to move")
                        self.assertEqual(self.val(f"document.querySelector({json.dumps(dots)}).getAttribute('aria-label')"), f"Move image {n}")
                        self.assertEqual(self.inset(dots, f".tpl-gal-tile:nth-child({n})")[:2], [6, 6], "6px from the top and left")
                    self.assertTrue(self.shown(".tpl-gal-tile:nth-child(1) .tpl-gal-move"), "the selected tile shows its dots")
                    self.assertFalse(self.shown(".tpl-gal-tile:nth-child(2) .tpl-gal-move"), "a tile not hovered and not selected hides them")
                    self.mouse("mouseMoved", *self.centre(".tpl-gal-tile:nth-child(2) .tpl-gal-frame"))
                    self.until("getComputedStyle(document.querySelector('.tpl-gal-tile:nth-child(2) .tpl-gal-move')).visibility === 'visible'", "hover shows the dots")
                    self.assertFalse(self.shown(".tpl-gal-tile:nth-child(3) .tpl-gal-move"))
                    self.mouse("mouseMoved", 2, 2)
                    # a drag: image 1 to the third place; its caption and description go with it, in one step
                    self.mount(many(3, DESCRIBED), page)
                    self.drag(".tpl-gal-tile:nth-child(1) .tpl-gal-move", ".tpl-gal-tile:nth-child(3) .tpl-gal-frame")
                    self.until("F.server.calls.length >= 1", "the move was sent")
                    self.until("[...document.querySelectorAll('.tpl-gal-tile')].map(e => e.dataset.slot).join() === '2,3,1'", "the tiles are in the new order")
                    self.assertEqual(len(self.calls()), 1, "one step")
                    self.assertIn(self.calls()[0]["path"], ("/api/change", "/api/section-body"))
                    sent = self.body()
                    self.assertEqual(sent["v"], 2)
                    self.assertEqual(sent["order"][:3], ["2", "3", "1"])
                    self.assertEqual(self.val("[...document.querySelectorAll('.tpl-gal-tcap')].map(e => e.textContent)"), ["Fictional two", "Fictional three", "Fictional one"], "the captions went with their images")
                    self.assertEqual(sent["items"], DESCRIBED["items"], "the words stay with their slot")
                    self.assertEqual(self.toast_text(), "Image moved.")
                    self.assertTrue(self.toast_now()["undo"], "one Undo")

    def test_the_bin_on_an_image_removes_it_in_one_undo_step(self):
        for page in (1400, 900):
            for dark in (False, True):
                with self.subTest(f"{page} dark={dark}"):
                    self.dark(dark)
                    self.mount(many(3, DESCRIBED), page)
                    self.mouse("mouseMoved", 2, 2)
                    for n in (1, 2, 3):
                        bin_ = f".tpl-gal-tile:nth-child({n}) .tpl-gal-bin"
                        self.assertEqual(self.count(bin_), 1)
                        self.assertEqual(self.size(bin_), [26, 26])
                        self.assertEqual(self.style(bin_, "borderTopLeftRadius", "backgroundColor"), ["7px", NAVY_78])
                        self.assertEqual(self.val(f"document.querySelector({json.dumps(bin_)}).title"), "Remove this image")
                        self.assertEqual(self.val(f"document.querySelector({json.dumps(bin_)}).getAttribute('aria-label')"), f"Remove image {n}")
                        top, _, right = self.inset(bin_, f".tpl-gal-tile:nth-child({n})")
                        self.assertEqual([top, right], [6, 6], "6px from the top and right")
                    self.assertTrue(self.shown(".tpl-gal-tile:nth-child(1) .tpl-gal-bin"))
                    self.assertFalse(self.shown(".tpl-gal-tile:nth-child(2) .tpl-gal-bin"))
                    self.mouse("mouseMoved", *self.centre(".tpl-gal-tile:nth-child(2) .tpl-gal-frame"))
                    self.until("getComputedStyle(document.querySelector('.tpl-gal-tile:nth-child(2) .tpl-gal-bin')).visibility === 'visible'", "hover shows the bin")
                    self.mouse("mouseMoved", *self.centre(".tpl-gal-tile:nth-child(2) .tpl-gal-bin"))
                    self.until("getComputedStyle(document.querySelector('.tpl-gal-tile:nth-child(2) .tpl-gal-bin')).backgroundColor === 'rgb(190, 58, 43)'", "the bin goes red under the pointer")
                    self.val("document.querySelector('.tpl-gal-tile:nth-child(2) .tpl-gal-bin').click()")
                    self.until("document.querySelectorAll('.tpl-gal-tile').length === 2", "the image is gone")
                    self.assertEqual([(c["path"], c["slot"], c["bytes"]) for c in self.calls()], [("/api/section-image", "2", 0)], "one step: the image taken out of its slot")
                    self.assertEqual(self.val("[...document.querySelectorAll('.tpl-gal-tile')].map(e => e.dataset.slot)"), ["1", "3"])
                    self.assertEqual(self.toast_text(), "Image removed.")
                    self.assertTrue(self.toast_now()["undo"], "the toast offers Undo")

    def test_undo_after_a_move_puts_the_image_back_in_its_slot(self):
        self.mount(many(3, DESCRIBED), 1400)
        order = "[...document.querySelectorAll('.tpl-gal-tile')].map(e => e.dataset.slot).join()"
        caps = "[...document.querySelectorAll('.tpl-gal-tcap')].map(e => e.textContent)"
        self.assertEqual(self.val(order), "1,2,3")
        was, saved = self.val(caps), self.body()
        self.drag(".tpl-gal-tile:nth-child(1) .tpl-gal-move", ".tpl-gal-tile:nth-child(3) .tpl-gal-frame")
        self.until(f"{order} === '2,3,1'", "the tiles are in the new order")
        self.assertTrue(self.toast_now()["undo"])
        self.val("F.undo()")
        self.until(f"{order} === '1,2,3'", "Undo put the first image back in its slot")
        self.assertEqual(self.val(caps), was, "the captions are back with their images")
        self.assertEqual(self.body(), saved, "the saved section is as it was before the move")
        self.assertEqual(self.calls()[-1]["path"], "/api/undo")

    def test_undo_after_a_remove_brings_the_image_back_with_its_description(self):
        self.mount(many(3, DESCRIBED), 1400)
        tiles = "[...document.querySelectorAll('.tpl-gal-tile')].map(e => e.dataset.slot).join()"
        was = self.body()
        self.val("document.querySelector('.tpl-gal-tile:nth-child(2) .tpl-gal-bin').click()")
        self.until("document.querySelectorAll('.tpl-gal-tile').length === 2", "the image is gone")
        self.assertTrue(self.toast_now()["undo"])
        self.val("F.undo()")
        self.until(f"{tiles} === '1,2,3'", "Undo brought the image back into its slot")
        self.assertEqual(self.body(), was, "the picture and its description are as they were")
        self.assertEqual(self.body()["items"], DESCRIBED["items"])
        self.assertEqual(self.calls()[-1]["path"], "/api/undo")

    def test_toolbar_bin_and_delete_key_remove_the_image_and_delete_in_a_box_does_nothing(self):
        press = "new KeyboardEvent('keydown', {key: 'Delete', bubbles: true, cancelable: true})"
        for page in (1400, 900):
            with self.subTest(page):
                self.mount(many(3, DESCRIBED), page)
                self.val("document.querySelector('.tpl-gal-tile:nth-child(2)').click()")
                self.until("document.querySelector('.tpl-gal-tile:nth-child(2).sel')", "selected")
                self.val("document.querySelector('.tpl-gal-bar [data-act=remove]').click()")
                self.until("document.querySelectorAll('.tpl-gal-tile').length === 2", "the toolbar bin removed it")
                self.assertEqual([(c["path"], c["slot"]) for c in self.calls()], [("/api/section-image", "2")])
                self.assertTrue(self.toast_now()["undo"])
                # the Delete key: the selected image, with the focus on its tile
                self.mount(many(3, DESCRIBED), page)
                self.val("document.querySelector('.tpl-gal-tile:nth-child(3)').click()")
                self.until("document.querySelector('.tpl-gal-tile:nth-child(3).sel')", "selected")
                self.val(f"(function(){{ const t = document.querySelector('.tpl-gal-tile:nth-child(3)'); t.focus(); t.dispatchEvent({press}); return 1; }})()")
                self.until("document.querySelectorAll('.tpl-gal-tile').length === 2", "Delete removed the selected image")
                self.assertEqual([(c["path"], c["slot"]) for c in self.calls()], [("/api/section-image", "3")])
                # typing in a box: nothing
                self.mount(many(3, DESCRIBED), page)
                self.val("document.querySelector('.tpl-gal-fields .rt-view').click()")
                self.until("document.querySelector('.tpl-gal-fields [contenteditable=true]')", "the caption box is an editor")
                self.val(f"(function(){{ const e = document.querySelector('.tpl-gal-fields [contenteditable=true]'); e.focus(); e.dispatchEvent({press}); return 1; }})()")
                self.val(f"(function(){{ const i = document.querySelector('.tpl-gal-fields input[type=text]'); i.focus(); i.dispatchEvent({press}); return 1; }})()")
                self.cdp.js("new Promise(r => setTimeout(r, 400))", self.sid)
                self.assertEqual(self.count(".tpl-gal-tile"), 3)
                self.assertEqual(self.calls(), [], "Delete in a box sends nothing")

    def test_the_selected_tile_shows_its_own_focus_dot_and_a_shape_change_keeps_it(self):
        for page in (1400, 900):
            for dark in (False, True):
                with self.subTest(f"{page} dark={dark}"):
                    self.dark(dark)
                    self.mount(many(3, {"items": {"2": {"fx": 200, "fy": 800}}}), page)
                    dot = "[data-focus-dot]"
                    self.assertEqual(self.count(dot), 1, "one dot, on the selected tile only")
                    self.assertEqual(self.count(".tpl-gal-tile.sel [data-focus-dot]"), 1)
                    self.assertEqual(self.size(dot), [28, 28])
                    self.assertEqual(self.style(dot, "borderTopLeftRadius")[0], "50%")

                    def at(n):
                        return self.val(f"(function(){{ const f = document.querySelector('.tpl-gal-tile:nth-child({n}) .tpl-gal-frame').getBoundingClientRect(), d = document.querySelector('[data-focus-dot]').getBoundingClientRect(); return [Math.round(((d.left + d.width / 2 - f.left) / f.width) * 1000), Math.round(((d.top + d.height / 2 - f.top) / f.height) * 1000)]; }})()")
                    for got, want in zip(at(1), (500, 500)):
                        self.assertAlmostEqual(got, want, delta=3)
                    self.val("document.querySelector('.tpl-gal-tile:nth-child(2)').click()")
                    self.until("document.querySelector('.tpl-gal-tile:nth-child(2) [data-focus-dot]')", "the dot moved to the selected tile")
                    self.assertEqual(self.count(dot), 1)
                    for got, want in zip(at(2), (200, 800)):
                        self.assertAlmostEqual(got, want, delta=3)
                    # its own: a key on image 2's dot changes image 2 only
                    self.val("(function(){ const d = document.querySelector('[data-focus-dot]'); d.focus(); d.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', bubbles: true, cancelable: true})); return 1; })()")
                    self.until("F.server.calls.length >= 1", "the focus was saved")
                    sent = self.body()
                    self.assertEqual(sent["items"]["2"], {"fx": 250, "fy": 800})
                    self.assertNotIn("1", sent["items"], "image 1 keeps its own (default) point")
                    self.assertEqual(sent["v"], 2)
                    self.assertEqual(len(self.calls()), 1, "one step")
                    # a change of shape keeps each image's point
                    self.val("document.querySelector('.tpl-gal-bar [data-act=shape-square]').click()")
                    self.until("F.body('ABC-S-1').shape === 'square'", "the shape was saved")
                    self.assertEqual(self.body()["items"]["2"], {"fx": 250, "fy": 800}, "the shape change kept the focus point")
                    self.until("document.querySelector('.tpl-gal-tiles.s11')", "drawn square")
                    for got, want in zip(at(2), (250, 800)):
                        self.assertAlmostEqual(got, want, delta=3)

    def test_toolbar_groups_and_icon_names(self):
        groups = [["Columns", [["cols-2", "Two across"], ["cols-3", "Three across"]]],
                  ["Shape of every image", [["shape-4:3", "All 4:3"], ["shape-square", "All square"], ["shape-16:9", "All 16:9"], ["shape-whole", "Whole images"]]],
                  ["Selected image", [["crop", "Crop"], ["reset", "Reset"], ["replace", "Replace the selected image"], ["remove", "Remove the selected image"]]]]
        icons = {"cols-2": "two", "cols-3": "three", "shape-4:3": "4:3", "shape-square": "square", "shape-16:9": "16:9", "shape-whole": "whole", "crop": "crop", "reset": "reset", "replace": "replace", "remove": "remove"}
        for page in (1400, 900):
            for dark in (False, True):
                with self.subTest(f"{page} dark={dark}"):
                    self.dark(dark)
                    self.mount(many(3), page)
                    self.assertEqual(self.val("document.querySelector('.tpl-gal-bar').getAttribute('role')"), "toolbar")
                    got = self.val("[...document.querySelectorAll('.tpl-gal-bar [role=group]')].map(g => [g.getAttribute('aria-label'), [...g.querySelectorAll('button')].map(b => [b.dataset.act, b.getAttribute('aria-label'), b.querySelector('svg').dataset.icon])])")
                    self.assertEqual([[g, [[a, n] for a, n, _ in bs]] for g, bs in got], groups)
                    for _, bs in got:
                        for act, name, icon in bs:
                            self.assertEqual(icon, icons[act], f"{name}: the icon name")
                    self.assertEqual(self.val("[...document.querySelectorAll('.tpl-gal-bar > button')].map(b => [b.dataset.act, b.getAttribute('aria-label'), b.querySelector('svg').dataset.icon])"), [["add-bar", ADD, "add"]], "the plus, after the groups")
                    self.assertEqual(self.val("document.querySelector('.tpl-gal-bar').lastElementChild.dataset.act"), "add-bar", "at the right")
                    self.assertEqual(self.val("[...document.querySelectorAll('.tpl-gal-bar button')].every(b => { const r = b.getBoundingClientRect(); return Math.round(r.width) === 32 && Math.round(r.height) === 30; })"), True, "32 x 30 buttons")
                    self.assertEqual(self.val("[...document.querySelectorAll('.tpl-gal-bar [data-act^=cols], .tpl-gal-bar [data-act^=shape]')].filter(b => b.getAttribute('aria-pressed') === 'true').map(b => b.dataset.act)"), ["cols-3", "shape-4:3"], "the defaults are pressed")
                    self.assertFalse(self.val("document.documentElement.scrollWidth > document.documentElement.clientWidth"), "no sideways scroll")
            self.dark(False)
            self.mount(many(6), page)
            self.assertEqual(self.count(".tpl-gal-bar [data-act=add-bar]"), 0, "the plus is gone at six")
            self.mount(many(3), page)
            self.val("document.querySelector('.tpl-gal-bar [data-act=cols-2]').click()")
            self.until("F.body('ABC-S-1').columns === 2", "two across was saved")
            self.until("document.querySelector('.tpl-gal-tiles.c2')", "drawn two across")
            self.val("document.querySelector('.tpl-gal-bar [data-act=\"shape-16:9\"]').click()")
            self.until("F.body('ABC-S-1').shape === '16:9'", "the shape was saved")

    def test_toast_5_seconds_with_undo(self):
        for page in (1400, 900):
            with self.subTest(page):
                self.mount(many(3, DESCRIBED), page)
                self.drag(".tpl-gal-tile:nth-child(1) .tpl-gal-move", ".tpl-gal-tile:nth-child(2) .tpl-gal-frame")
                self.until("(F.toast() || {}).text === 'Image moved.'", "a move says so")
                self.assertEqual(self.toast_now()["kind"], "done")
                self.assertTrue(self.toast_now()["undo"], "the move offers Undo")
                self.mount(many(2), page)
                self.val("add(1)", True)
                self.until("(F.toast() || {}).text === 'Image added.'", "an add says so")
                self.assertTrue(self.toast_now()["undo"], "the add offers Undo")
                self.mount(many(3), page)
                self.val("document.querySelector('.tpl-gal-tile:nth-child(2) .tpl-gal-bin').click()")
                self.until("(F.toast() || {}).text === 'Image removed.'", "a remove says so")
                t0 = self.cdp.js("performance.now()", self.sid)
                self.assertTrue(self.toast_now()["undo"], "the remove offers Undo")
                self.cdp.js("new Promise(r => setTimeout(r, 3500))", self.sid)
                self.assertIsNotNone(self.toast_text(), "still there at 3.5 s")
                self.until("F.toast() === null", "it goes", 8)
                took = (self.cdp.js("performance.now()", self.sid) - t0) / 1000
                self.assertGreater(took, 4.5)
                self.assertLess(took, 5.6)


if __name__ == "__main__":
    unittest.main()
