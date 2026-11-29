"""Row 1263, build 1 of 2: one Numbers card for three or four numbers (mock-up mockups/1263-numbers-template, approved 18-11-2026).

Stored data and the reader first: a section of the old type figures3 or figures4 (body {"v":1,"figures":[...]}, no count) is read by the one
card as before (no migration); a new body may carry "count": 3 or 4, written only when the person changes it. Word and Excel draw neither type.
The Classic Edit controls and their layout are build 2. Fictional data only.

Run: python3 dev/run_tests.py test_numbers_1263
"""
import json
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
    """The View of the one card, in the Classic theme. (The Edit controls are build 2.)"""

    def setUp(self):
        super().setUp()
        self.demo.plant_builtin_sections()
        self.s.close()
        css = theme.css("prototype-2.0")
        self.s = real_server(self.store.path, self.store.data_for, page_html=lambda: page.layer_theme(testpage.html(), css), seam=self.seam)
        self.addCleanup(self.s.close)

    def add(self, type_, value, order=990):
        with self.store.step("dashboard", USER) as st:
            ref = st.create("report_sections", {"project": "ABC", "type": type_, "title": "Fictional numbers", "sort_order": order})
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
