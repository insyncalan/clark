"""Row 1263, builds 1 and 2: one Numbers card for three or four numbers (mock-up mockups/1263-numbers-template, approved 18-11-2026).

Stored data and the reader first: a section of the old type figures3 or figures4 (body {"v":1,"figures":[...]}, no count) is read by the one
card as before (no migration); a new body may carry "count": 3 or 4, written only when the person changes it. Word and Excel draw neither type.
Build 2: the Classic Edit controls (count 3 | 4, the Typed | Live switch per number) and the layout at 1400 and 900, light and dark. Fictional data only.

Run: python3 dev/run_tests.py test_numbers_1263
"""
import json
import time
import unittest

from _demo import USER
from _tpl_figures import bare_page, live, typed
from clark import docx_build, page, section_bodies, store as store_module, theme
from clark.section_kinds import base, figures3, figures4
import _testpage as testpage
from _real_server import real_server
from test_report_editor import Base, tearDownModule  # noqa: F401
from test_server import Running, chrome, wait
import test_reportheadline_export_1261 as ex


class Rules:
    plain = visible = staticmethod(lambda t: t)


def body(*slots, **more):
    return {"v": 1, **more, "figures": list(slots)}


FOUR = [typed(label=f"L{i}", value=str(i)) for i in range(4)]


class Stored(unittest.TestCase):
    def val(self, cdp, sid, expr):
        got = cdp.js(f"(function(){{ try {{ return JSON.stringify({expr}); }} catch (e) {{ return 'ERROR ' + e.message; }} }})()", sid)
        self.assertIsNotNone(got, expr)
        self.assertFalse(got.startswith("ERROR"), f"{expr}: {got}")
        return json.loads(got)

    def test_count_is_stored_only_when_changed_and_checker_accepts_three_or_four(self):
        # The checker: no count stays no count; 3 and 4 are kept and set the limit; anything else is refused without quoting it.
        for mod, n in ((figures4, 4), (figures3, 3)):
            got = mod.check(body(*FOUR[:n]), Rules)
            self.assertEqual(got, {"v": 1, "figures": FOUR[:n]})
            self.assertNotIn("count", got)
        for mod in (figures4, figures3):
            self.assertEqual(mod.check(body(*FOUR, count=4), Rules)["count"], 4)
            self.assertEqual(mod.check(body(*FOUR[:3], count=3), Rules), {"v": 1, "count": 3, "figures": FOUR[:3]})
            with self.assertRaises(base.Bad):
                mod.check(body(*FOUR, count=3), Rules)
        for bad in (2, 5, 0, -3, "3", 3.0, True, None, [3], {"n": 3}):
            with self.subTest(bad=bad), self.assertRaises(base.Bad) as got:
                figures4.check(body(typed(), count=bad), Rules)
            self.assertEqual(str(got.exception), figures4.BAD_SHAPE)
        with self.assertRaises(base.Bad):
            figures4.check(body(typed(), colour="red"), Rules)
        # The published entry carries the count only when the body has one.
        ctx = base.Context({}, "2030-01-15")
        for type_, n in (("figures4", 4), ("figures3", 3)):
            self.assertEqual(set(section_bodies.published(type_, body(*FOUR[:n]), ctx)), {"figures"})
        got = section_bodies.published("figures4", body(*FOUR[:3], count=3), ctx)
        self.assertEqual((got["count"], len(got["figures"])), (3, 3))
        self.assertIsNone(section_bodies.published("figures4", body(count=3), ctx))
        # The reader (figures.js): the body's own count, else the places of its type; the body saved carries a count only when one is given.
        server = Running(page_html=bare_page)
        self.addCleanup(server.close)
        with chrome() as cdp:
            tid = next(t["targetId"] for t in cdp.call("Target.getTargets")["targetInfos"] if t["type"] == "page")
            sid = cdp.call("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
            cdp.call("Page.navigate", {"url": f"http://127.0.0.1:{server.port}/"}, sid)
            self.assertTrue(wait(lambda: cdp.js("!!(window.F && window.F.figures)", sid)), "the test bundle ran")
            cases = [("figures4", json.dumps(body()), 4), ("figures3", json.dumps(body()), 3), ("figures4", "", 4), ("figures3", "", 3),
                     ("figures4", json.dumps(body(count=3)), 3), ("figures3", json.dumps(body(count=4)), 4),
                     ("figures4", json.dumps(body(count=5)), 4), ("figures3", json.dumps(body(count="4")), 3), ("figures4", "{", 4)]
            for type_, b, want in cases:
                with self.subTest(type=type_, body=b):
                    self.assertEqual(self.val(cdp, sid, f"F.figures.countOf({json.dumps({'body': b})}, {json.dumps(type_)})"), want)
            self.assertEqual(self.val(cdp, sid, "F.figures.countOf({figures: [], count: 3}, 'figures4')"), 3)
            self.assertEqual(self.val(cdp, sid, "F.figures.countOf({figures: []}, 'figures3')"), 3)
            self.assertEqual(self.val(cdp, sid, "F.figures.countOf({figures: [], count: 9}, 'figures4')"), 4)
            self.assertEqual(json.loads(self.val(cdp, sid, "F.figures.bodyOf([{mode:'live',metric:'risks'}], 3)")), {"v": 1, "count": 3, "figures": [live("risks")]})
            self.assertEqual(json.loads(self.val(cdp, sid, "F.figures.bodyOf([{mode:'live',metric:'risks'}])")), {"v": 1, "figures": [live("risks")]})
            empty = "{mode:'typed',label:'',value:'',detail:'',asof:''}"
            self.assertEqual(json.loads(self.val(cdp, sid, f"F.figures.bodyOf([{empty}], 3, 'figures4')")), {"v": 1, "count": 3, "figures": []})
            self.assertEqual(self.val(cdp, sid, f"F.figures.bodyOf([{empty}], 4, 'figures4')"), "")
            self.assertEqual(self.val(cdp, sid, f"F.figures.bodyOf([{empty}], 3, 'figures3')"), "")

    def test_word_and_excel_do_not_draw_either_type_and_a_count_changes_nothing_there(self):
        """Fact (read, then pinned): docx_build.sections() draws only the types in TITLES and the workbook has no sheet for these two."""
        self.assertNotIn("figures4", docx_build.TITLES)
        self.assertNotIn("figures3", docx_build.TITLES)
        plain = ex.select()
        with_numbers = ex.select()
        for entry in ({"id": "n1", "type": "figures4", "title": "Numbers", "figures": [], "count": 3},
                      {"id": "n2", "type": "figures3", "title": "Numbers", "figures": []}):
            with_numbers["sections"] = list(with_numbers["sections"]) + [entry]
        self.assertEqual(ex.doc_xml(docx_build.build(plain)), ex.doc_xml(docx_build.build(with_numbers)))
        self.assertEqual(ex.sheet(plain).sheetnames, ex.sheet(with_numbers).sheetnames)


class Classic(Base):
    """The View and the Edit of the one card, in the Classic theme."""

    def setUp(self):
        super().setUp()
        self.demo.plant_builtin_sections()
        self.s.close()
        css = theme.css("prototype-2.0")
        self.s = real_server(self.store.path, self.store.data_for, page_html=lambda: page.layer_theme(testpage.html(), css), seam=self.seam)
        self.addCleanup(self.s.close)

    def add(self, type_, value, order=990, beside=0):
        more = {"beside": beside}
        with self.store.step("dashboard", USER) as st:
            ref = st.create("report_sections", {"project": "ABC", "type": type_, "title": "Fictional numbers", "sort_order": order, **more})
            if value is not None:
                st.update("report_sections", ref, {"body": store_module.check_section_body(type_, json.dumps(value))})
        return ref

    def stored(self, ref):
        raw = self.store.read("report_sections", ref=ref)["body"]
        return json.loads(raw) if raw else raw

    def sec(self, ref, rest=""):
        return f"[data-id={json.dumps(ref)}] {rest}".strip()

    def test_an_old_figures3_and_an_old_figures4_section_draw_three_and_four_across_and_are_not_rewritten(self):
        three, four = self.add("figures3", body(*FOUR[:3]), 990), self.add("figures4", body(*FOUR), 991)
        was = (self.stored(three), self.stored(four))
        for width in (1400, 900):
            with self.subTest(width=width), chrome() as cdp:
                p = self.visit(cdp)
                cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 1100, "deviceScaleFactor": 1, "mobile": False}, p.sid)
                p.until(f"!!document.querySelector('{self.sec(four, '.tpl-figs')}')", "drawn")
                for ref, n in ((three, 3), (four, 4)):
                    self.assertEqual(p.js(f"document.querySelectorAll('{self.sec(ref, '[data-fig=figure]')}').length"), n)
                    self.assertEqual(p.js(f"document.querySelector('{self.sec(ref, '.tpl-figs')}').className"), f"tpl-figs n{n}")
                    if width == 1400:
                        cols = p.js(f"getComputedStyle(document.querySelector('{self.sec(ref, '.tpl-figs')}')).gridTemplateColumns.split(' ').length")
                        self.assertEqual(cols, n, f"{n} across at {width}")
        self.assertEqual((self.stored(three), self.stored(four)), was, "opening and drawing did not write")
        self.assertEqual((self.store.read("report_sections", ref=three)["type"], self.store.read("report_sections", ref=four)["type"]), ("figures3", "figures4"))

    # ---- build 2: the Classic Edit controls and the layout ----

    WHERE = ((1400, "light"), (1400, "dark"), (900, "light"), (900, "dark"))

    def shape(self, cdp, width, theme):
        p = self.visit(cdp)
        cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 1100, "deviceScaleFactor": 1, "mobile": False}, p.sid)
        p.js(f"document.documentElement.dataset.theme = '{theme}'")
        return p

    def edit_of(self, p, ref):
        p.edit()
        p.until(f"!!document.querySelector('{self.sec(ref, '[data-slot]')}')", "Edit drew the places")

    def cols(self, p, sel):
        return p.js(f"getComputedStyle(document.querySelector('{sel}')).gridTemplateColumns.split(' ').length")

    def test_the_count_and_source_switches_are_the_mock_ups_size_in_light_and_dark_at_1400_and_900(self):
        ref = self.add("figures4", body(*FOUR))
        for width, theme in self.WHERE:
            with self.subTest(width=width, theme=theme), chrome() as cdp:
                p = self.shape(cdp, width, theme)
                self.edit_of(p, ref)
                sec = self.sec(ref)
                groups = {"count": f"{sec} [aria-label='How many numbers']", "source": f"{sec} [data-slot='0'] .num-source"}
                for name, group in groups.items():
                    got = p.js("[...document.querySelectorAll(%s)].map(b => { const c = getComputedStyle(b), r = b.getBoundingClientRect(); return [b.textContent, b.getAttribute('aria-pressed'), r.height, r.width, c.fontSize, c.fontWeight, c.borderRadius, c.borderTopWidth]; })"
                               % json.dumps(group + " button"))
                    want = ["3", "4"] if name == "count" else ["Typed", "Live"]
                    self.assertEqual([g[0] for g in got], want, f"{name}: 2 buttons at {width} {theme}")
                    self.assertEqual([g[1] for g in got], ["false", "true"] if name == "count" else ["true", "false"], f"{name}: the pressed one (default 4, typed)")
                    for g in got:
                        self.assertEqual(g[2], 32, f"{name} {g[0]}: 32px high")
                        self.assertGreaterEqual(g[3], 40, f"{name} {g[0]}: at least 40px wide")
                        self.assertEqual(g[4], "14px", f"{name} {g[0]}: 14px text")
                    pressed = [g[5] for g in got if g[1] == "true"]
                    self.assertEqual(pressed, ["600"], f"{name}: the pressed one has weight 600")
                    self.assertNotIn("600", [g[5] for g in got if g[1] == "false"], f"{name}: the other is lighter")
                    box = p.js(f"(function(){{ const c = getComputedStyle(document.querySelector({json.dumps(group)})); return [c.borderRadius, c.borderTopWidth]; }})()")
                    self.assertEqual(box, ["8px", "1px"], f"{name}: 8px corners, 1px border")
                self.assertEqual(p.js(f"document.querySelectorAll('{sec} .num-source').length"), 4, "one switch per number")

    def test_a_new_numbers_section_with_a_count_of_three_draws_three_wider_columns(self):
        three = self.add("figures4", body(*FOUR[:3], count=3), 990)
        four = self.add("figures4", body(*FOUR), 991)
        for width in (1400,):
            with chrome() as cdp:
                p = self.visit(cdp)
                cdp.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": 1100, "deviceScaleFactor": 1, "mobile": False}, p.sid)
                p.until(f"!!document.querySelector('{self.sec(four, '.tpl-figs')}')", "drawn")
                self.assertEqual(p.js(f"document.querySelector('{self.sec(three, '.tpl-figs')}').className"), "tpl-figs n3")
                self.assertEqual(self.cols(p, self.sec(three, ".tpl-figs")), 3)
                self.assertEqual(p.js(f"document.querySelectorAll('{self.sec(three, '[data-fig=figure]')}').length"), 3)
                wide = p.js(f"document.querySelector('{self.sec(three, '[data-fig=figure]')}').getBoundingClientRect().width")
                narrow = p.js(f"document.querySelector('{self.sec(four, '[data-fig=figure]')}').getBoundingClientRect().width")
                self.assertGreater(wide, narrow + 40, "three numbers are wider columns than four at the same width")
                p.edit()
                p.until(f"!!document.querySelector('{self.sec(three, '[data-slot]')}')", "Edit")
                self.assertEqual(p.js(f"document.querySelectorAll('{self.sec(three, '[data-slot]')}').length"), 3, "Edit follows the count")
                self.assertEqual(self.cols(p, self.sec(three, ".tpl-slots")), 3)
                buttons = self.sec(three, '[aria-label="How many numbers"] button')
                self.assertEqual(p.js(f"[...document.querySelectorAll('{buttons}')].map(b => b.getAttribute('aria-pressed'))"), ["true", "false"])

    def test_each_number_has_a_typed_live_switch_then_its_fields(self):
        ref = self.add("figures4", body(*FOUR[:3], count=3), 990)
        old = self.add("figures4", body(*FOUR), 991)
        with chrome() as cdp:
            p = self.visit(cdp)
            self.edit_of(p, ref)
            slot = self.sec(ref, '[data-slot="0"]')
            order = p.js(f"[...document.querySelector({json.dumps(slot)}).children].map(e => e.tagName + (e.classList.contains('num-source') ? '.source' : ''))")
            self.assertEqual(order[:3], ["LEGEND", "SPAN.source", "LABEL"], "the legend, the switch, then the fields")
            self.assertEqual(p.js(f"document.querySelector('{slot} legend').textContent"), "Number 1")
            self.assertEqual(p.js(f"document.querySelectorAll('{slot} label').length"), 4, "typed: label, number, note, as of")
            # The known bug: saving a body that holds a count kept the places of its type and dropped the count. It stays.
            p.js(f"document.querySelector('{slot} .num-source button:last-child').click()")
            p.until(f"!document.querySelector('{slot} [aria-label=\"Number 1 label\"]')", "a live number shows no typed fields")
            self.assertEqual(p.js(f"document.querySelectorAll('{slot} label').length"), 1, "live: the figure choice only")
            self.assertEqual(p.js(f"document.querySelector('{slot} [aria-label=\"Number 1 live figure\"]').value"), "overdue")
            self.assertIn("Worked out from the project each time.", p.js(f"document.querySelector('{slot}').textContent"))
            p.saved()
            got = self.stored(ref)
            self.assertEqual((got["count"], got["figures"][0], len(got["figures"])), (3, live("overdue"), 3), "the stored count 3 is kept")
            p.js(f"document.querySelector('{slot} .num-source button:first-child').click()")
            p.until(f"!!document.querySelector('{slot} [aria-label=\"Number 1 label\"]')", "back to typed")
            p.clear_toast()
            self.assertEqual(self.stored(ref)["count"], 3)
            # An older body (no count) saved again stays without one.
            oslot = self.sec(old, '[data-slot="3"]')
            p.until(f"!!document.querySelector('{oslot}')", "the older section")
            p.js(f"document.querySelector('{oslot} .num-source button:last-child').click()")
            p.until(f"!document.querySelector('{oslot} [aria-label=\"Number 4 label\"]')", "live")
            p.until("!!document.querySelector('[data-undo]')", "saved")
            self.assertNotIn("count", self.stored(old))
            # The count control writes the count only when the person changes it.
            how_many = '[aria-label="How many numbers"]'
            last_btn = self.sec(old, how_many + ' button:last-child')
            p.js(f"document.querySelector('{last_btn}').click()")
            time.sleep(0.5)
            self.assertNotIn("count", self.stored(old), "pressing the count already shown writes nothing")
            first_btn = self.sec(old, how_many + ' button:first-child')
            p.js(f"document.querySelector('{first_btn}').click()")
            p.until(f"document.querySelectorAll('{self.sec(old, '[data-slot]')}').length === 3", "three numbers")
            self.assertEqual(self.stored(old)["count"], 3)
            self.assertEqual(len(self.stored(old)["figures"]), 3)

    def test_nothing_overflows_at_900_with_four_numbers_in_edit(self):
        ref = self.add("figures4", body(typed(label="A long label for number one", value="62%", detail="A long note that wraps over lines", asof="2030-01-10"), live("overdue"), *FOUR[2:]))
        for width, theme in ((900, "light"), (900, "dark")):
            with self.subTest(theme=theme), chrome() as cdp:
                p = self.shape(cdp, width, theme)
                self.edit_of(p, ref)
                self.assertEqual(self.cols(p, self.sec(ref, ".tpl-slots")), 4)
                self.assertEqual(p.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0, "0px of sideways scroll")
                self.assertEqual(p.js(f"(function(){{ const e = document.querySelector('{self.sec(ref, '.tpl-slots')}'); return e.scrollWidth - e.clientWidth; }})()"), 0)
                self.assertEqual(p.js(f"[...document.querySelectorAll('{self.sec(ref, '.tpl-slot')}')].filter(e => e.scrollWidth > e.clientWidth).length"), 0)

    def test_a_number_already_live_keeps_live_enabled(self):
        ref = self.add("figures4", body(live("overdue"), typed(), typed(label="L2", value="2")), 990)
        with self.store.step("dashboard", USER) as st:
            for r in self.store.read("report_sections", "ABC"):
                if r["type"] in ("actions", "raid", "decisions"):
                    st.update("report_sections", r["id"], {"hidden": 1})
        with chrome() as cdp:
            p = self.visit(cdp)
            self.edit_of(p, ref)
            def live_btn(i):
                sel = self.sec(ref, '[data-slot="%d"] .num-source button:last-child' % i)
                return p.js(f"(function(){{ const b = document.querySelector('{sel}'); return [b.textContent, b.disabled, b.getAttribute('aria-pressed')]; }})()")

            self.assertEqual(live_btn(0), ["Live", False, "true"], "already live: Live stays enabled")
            self.assertEqual(live_btn(1), ["Live", True, "false"], "not live and none offered: Live is disabled")
            self.assertEqual(live_btn(3), ["Live", True, "false"])
            slot1 = '[data-slot="1"] .num-source button'
            typed_sel = self.sec(ref, slot1 + ':first-child')
            typed_btn = p.js(f"document.querySelector('{typed_sel}').disabled")
            self.assertFalse(typed_btn, "Typed is always enabled")
        # With the three sections back, a number that is not live may be made live.
        with self.store.step("dashboard", USER) as st:
            for r in self.store.read("report_sections", "ABC"):
                if r["type"] in ("actions", "raid", "decisions"):
                    st.update("report_sections", r["id"], {"hidden": 0})
        with chrome() as cdp:
            p = self.visit(cdp)
            self.edit_of(p, ref)
            live_sel = self.sec(ref, slot1 + ':last-child')
            self.assertFalse(p.js(f"document.querySelector('{live_sel}').disabled"))

    def test_count_columns_at_half_width_and_at_900(self):
        left = self.add("figures4", body(*FOUR), 990, beside=1)      # set beside the next one: the pair shares a row
        right = self.add("figures3", body(*FOUR[:3]), 991)
        for width, theme in self.WHERE:
            with self.subTest(width=width, theme=theme), chrome() as cdp:
                p = self.shape(cdp, width, theme)
                p.until(f"!!document.querySelector('{self.sec(right, '.tpl-figs')}')", "drawn")
                half = width == 1400
                self.assertEqual(p.js(f"document.querySelector('{self.sec(left)}').classList.contains('slot-left')"), True, "the pair keeps its halves")
                want_four, want_three = (2, 1) if half else (4, 3)
                self.assertEqual((self.cols(p, self.sec(left, ".tpl-figs")), self.cols(p, self.sec(right, ".tpl-figs"))), (want_four, want_three), f"View at {width}")
                self.edit_of(p, left)
                self.assertEqual((self.cols(p, self.sec(left, ".tpl-slots")), self.cols(p, self.sec(right, ".tpl-slots"))), (want_four, want_three), f"Edit at {width}")
                if not half:
                    self.assertEqual(self.cols(p, ".secs"), 1, "at 900 the report is one column")
                self.assertEqual(p.js("document.documentElement.scrollWidth - document.documentElement.clientWidth"), 0)
