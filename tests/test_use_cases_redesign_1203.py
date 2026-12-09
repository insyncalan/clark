"""Row 1203 slices 1 and 2 (AP1, AP2, AP3, AP6, AP7; AP4, AP5, AP11): the Use cases page tile, columns and controls, as the approved mock-up draws them. Classic only (Cards is frozen).

Run: python3 dev/run_tests.py test_use_cases_redesign_1203
Chrome required (fails, never skips). 1400 and 900 px, light mode. Every check is a computed style, a measured position or the page's own text in Chrome.
  AP1  the ungrouped list is on ONE tile: 14px corner radius, 1px solid #D9E0EF, holding the column header row and every row.
  AP2  the Commitment column is on to start and drawn at 1400 and 900, between Status and Next steps; the grey line under the title does not repeat it.
  AP3  no commitment reads an em dash in the cell and as the group's head (not "None").
  AP6  the column heads are small capitals: uppercase, letter-spacing .08em, 14px, padding 18px 16px; the words are unchanged in the markup.
  AP7  the first column is the title and a plain-text id line (no box); the next steps are plain words with no dark circle.
  AP4  Group by and Sort by are icon-only buttons, 34x32, title and aria-label "Group by" / "Sort by", at the right end of the filter line.
  AP5  the Add use case button is a child of the heading row, on the h1's line at its right, not in the tab line.
  AP8  one milestone per use case at 1400, the first one named, no "+N" count; the data keeps all of them (the title lists every name).
  AP11 the saved-view tab menu has Save as new, Rename view, Move view, Duplicate view, Delete view; Save as new adds a view like + New view.
  AP10 no row button, right click gives Archive and Delete (also pinned by tests/test_record_delete_1148.py).
"""
import json
import unittest

from _demo import USER
from _real_server import real_server
import _testpage as testpage
from clark import page
from test_server import chrome
from test_use_cases_redesign_1325 import Redesign, Base, theme, reload_to_new_page

TILE = """(() => {
  const q = (s, r) => (r || document).querySelector(s), qa = (s, r) => [...(r || document).querySelectorAll(s)];
  const tiles = qa('#usecases .ucl-wrap > .wgroup'), t = tiles[0], cs = t && getComputedStyle(t);
  return { n: tiles.length, border: t && [cs.borderTopWidth, cs.borderTopStyle, cs.borderTopColor, cs.borderRightWidth, cs.borderBottomWidth, cs.borderLeftWidth],
    radius: t && [cs.borderTopLeftRadius, cs.borderTopRightRadius, cs.borderBottomRightRadius, cs.borderBottomLeftRadius],
    heads: t ? qa('thead tr.colh', t).length : 0, rows: t ? qa('tbody tr[data-uc]', t).length : 0, all: qa('#usecases tbody tr[data-uc]').length }; })()"""

COLS = """(() => {
  const q = (s, r) => (r || document).querySelector(s);
  const left = (e) => (e ? Math.round(e.getBoundingClientRect().left) : null), w = (e) => (e ? e.getBoundingClientRect().width : 0);
  const h = (k) => q('#usecases thead th.c-' + k), c = (k) => q('#usecases tbody tr[data-uc] td.c-' + k);
  const o = { ms: w(h('ms')) };
  for (const k of ['status', 'cm', 'steps']) o[k] = [left(h(k)), w(h(k)), left(c(k))];
  o.cmText = (c('cm') || {}).textContent;
  o.grey = (q('#usecases tbody tr[data-uc] .meta2') || {}).textContent;
  o.noScroll = document.documentElement.scrollWidth <= innerWidth;
  const tile = q('#usecases .ucl-wrap > .wgroup'), cell = c('cm');
  o.inTile = !!(tile && cell) && tile.scrollWidth <= tile.clientWidth && cell.getBoundingClientRect().right <= tile.getBoundingClientRect().right + 0.5;
  return o; })()"""

NONE = """(() => {
  const rows = [...document.querySelectorAll('#usecases tbody tr[data-uc]')];
  return { cells: rows.map((r) => { const c = r.querySelector('td.c-cm'); return c ? c.textContent.trim() : null; }),
    heads: [...document.querySelectorAll('#usecases .grp-b .gl')].map((e) => e.textContent.trim()) }; })()"""

HEADS = """(() => [...document.querySelectorAll('#usecases thead tr.colh th')].filter((t) => t.textContent.trim()).map((t) => { const s = getComputedStyle(t);
  return [t.textContent.trim(), s.textTransform, s.letterSpacing, s.fontSize, s.paddingTop, s.paddingRight, s.paddingBottom, s.paddingLeft]; }))()"""

FIRST = """(() => {
  const q = (s, r) => (r || document).querySelector(s), qa = (s, r) => [...(r || document).querySelectorAll(s)], cs = (e) => getComputedStyle(e);
  return qa('#usecases tbody tr[data-uc]').map((r) => {
    const ref = q('.ucl-ref', r), st = q('td.c-steps', r), kids = st ? qa('*', st) : [];
    const solid = kids.filter((e) => { const b = cs(e).backgroundColor; return b !== 'rgba(0, 0, 0, 0)' && b !== 'transparent' && e.getBoundingClientRect().width > 1; });
    return { line: (q('.meta2', r) || {}).textContent, ref: ref && [cs(ref).borderTopWidth, cs(ref).borderTopStyle, cs(ref).paddingTop, cs(ref).paddingRight, cs(ref).backgroundColor],
      steps: st && st.textContent.trim(), circle: qa('.ucn-b', st || r).length, solid: solid.length, prg: q('.prg', r) ? cs(q('.prg', r)).display : null }; }); })()"""


HEADGAP = """(() => { const hs = [...document.querySelectorAll('#usecases thead tr.colh th:not(.c-eye)')].filter((t) => t.textContent.trim() && t.getBoundingClientRect().width > 0);
  const box = (t) => { const r = document.createRange(); r.selectNodeContents(t); const b = r.getBoundingClientRect(), c = t.getBoundingClientRect(), s = getComputedStyle(t);
    return { name: t.textContent.trim(), txLeft: b.left, txRight: b.right, thRight: c.right, padR: parseFloat(s.paddingRight), over: t.scrollWidth - t.clientWidth }; };
  return hs.map(box); })()"""

TITLEWRAP = """(() => [...document.querySelectorAll('#usecases tbody tr[data-uc] .uctitle')].map((b) => {
  const n = b.firstChild, tops = [], broken = [], text = n.textContent; let start = 0;
  const topOf = (i) => { const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 1); const q = r.getClientRects(); return q.length ? Math.round(q[0].top) : null; };
  for (let i = 0; i <= text.length; i++) {
    if (i === text.length || text[i] === ' ') {
      const t = []; for (let j = start; j < i; j++) { const v = topOf(j); if (v !== null) t.push(v); }
      if (t.length && Math.max(...t) - Math.min(...t) > 2) broken.push(text.slice(start, i));
      start = i + 1; }
    if (i < text.length && text[i] !== ' ') { const v = topOf(i); if (v !== null && !tops.some((x) => Math.abs(x - v) <= 2)) tops.push(v); } }
  return { name: text, lines: tops.length, broken }; }))()"""

GAP_WHY = "the head texts of %s and %s are at least 8px apart (no overlap)"


def head_gap_problems(boxes):
    """row 1203 AP6/AP2 (by-eye 09-12): the problems with the heads' boxes: a text that ends less than 8px from its own cell's right edge (the divider), or two neighbours less than 8px apart"""
    out = []
    for b in boxes:
        if b["txRight"] > b["thRight"] - 8 + 0.5 or b["over"] > 0:
            out.append("%s runs past its cell" % b["name"])
    for a, b in zip(boxes, boxes[1:]):
        if b["txLeft"] - a["txRight"] < 8:
            out.append(GAP_WHY % (a["name"], b["name"]))
    return out


CTRL = """(() => {
  const q = (s) => document.querySelector(s), r = (e) => (e ? e.getBoundingClientRect() : null);
  const one = (id) => { const b = q('#usecases #' + id); if (!b) return null; const x = r(b); return { w: x.width, h: x.height, title: b.getAttribute('title'), aria: b.getAttribute('aria-label'), text: b.textContent.trim(), svg: b.querySelectorAll('svg').length, left: x.left, right: x.right }; };
  const line = r(q('#usecases .fline-tail')) || r(q('#usecases [data-fline]'));
  return { group: one('ucl-group'), sort: one('ucl-sort'), lineRight: line && line.right, noScroll: document.documentElement.scrollWidth <= innerWidth }; })()"""

HEADROW = """(() => {
  const q = (s) => document.querySelector(s), r = (e) => (e ? e.getBoundingClientRect() : null), cs = (e) => getComputedStyle(e);
  const a = q('#usecases #ucAddPage'), h = q('#usecases h1'), head = q('#usecases .head'), tabs = q('#usecases .fvrow');
  const x = r(a), y = r(h), z = r(head), t = r(tabs);
  return { inHead: !!(head && a && head.contains(a)), inTabs: !!(tabs && a && tabs.contains(a)), dy: x && y ? Math.abs((x.top + x.height / 2) - (y.top + y.height / 2)) : null,
    gapRight: x && z ? z.right - x.right : null, afterTitle: x && y ? x.left >= y.right : null, aboveTabs: x && t ? x.bottom <= t.top + 0.5 : null,
    border: a ? cs(a).borderTopStyle : null, h: x ? x.height : null, noScroll: document.documentElement.scrollWidth <= innerWidth }; })()"""

TABMENU = """(() => { const b = document.querySelector('#usecases #ucl-viewTabMenu'); if (b) b.click(); return !!b; })()"""
TABITEMS = """[...document.querySelectorAll('#ucl-viewTabMenuList [role=menuitem]')].map((b) => b.textContent.trim())"""
TABNAMES = """[...document.querySelectorAll('#usecases .vtabs .vtab')].map((t) => t.textContent.trim())"""


COUNT_ROWS = "document.querySelectorAll('#usecases tbody tr[data-uc]').length"


class Slice:
    def test_a_row_has_no_more_button_and_right_click_has_archive_and_delete(self):
        for w in self.widths():
            with self.subTest(width=w), chrome() as cdp:
                p = self.open_page(cdp, w)
                self.assertGreater(p.js(COUNT_ROWS), 0, "the list has rows")
                self.assertEqual(p.js("document.querySelectorAll('#usecases tbody tr[data-uc] .ucl-more, #usecases tbody tr[data-uc] [aria-label*=\"More\"]').length"), 0, "no more button on any row")
                p.js("document.querySelector('#usecases tbody tr[data-uc] .ucl-go').dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true, clientX: 300, clientY: 300}))")
                p.until("!!document.querySelector('#ucl-ctx [data-kind=archive]')", "the row's right-click menu opened")
                self.assertEqual(p.js("[...document.querySelectorAll('#ucl-ctx [role=menuitem]')].map((b) => b.textContent.trim())"), ["Archive", "Delete"])

    def test_the_peek_head_shows_three_chips(self):
        """AP9 (PM ruling 08-12): a use case's 'peek' is its own page; the head of that page (UseCaseDetail, .ucd-head) shows Status, Commitment and On the dashboard.
        The use case opened has the commitment 'Committed' (setUp), so the Commitment chip must read that word, not the Edit placeholder 'Set commitment'."""
        for w in self.widths():
            with self.subTest(width=w), chrome() as cdp:
                p = self.open_page(cdp, w)
                p.js("document.querySelector('#usecases tbody tr[data-uc=\"%s\"] .ucl-go').click()" % self.uc1)
                p.until("!!document.querySelector('[data-ucd] [data-word]')", "the use case's own page drew its head")
                got = p.js("""(() => { const d = document.querySelector('[data-ucd]'), q = (s) => d.querySelector(s), r = (e) => e && e.getBoundingClientRect();
                    const head = q('.ucd-head'), hb = r(head), inHead = (e) => !!e && !!head && head.contains(e) && r(e).width > 0 && hb.top - 1 <= r(e).top && r(e).bottom <= hb.bottom + 1;
                    const st = q('.ucd-head [data-word]'), mn = q('.ucd-head [data-uc-commit]'), cc = q('.ucd-head .cchip'), ey = q('.ucd-head .ucd-eye[data-eye]');
                    return { head: !!head, status: st && st.textContent.trim(), statusVis: inHead(st), commitVis: inHead(cc), commitText: cc && cc.textContent.trim(),
                             commitMenu: mn && mn.textContent.trim(), commitSet: !!(cc && cc.classList.contains('cc-set')),
                             eye: ey && ey.textContent.trim(), eyeVis: inHead(ey) }; })()""")
                self.assertTrue(got["head"], ("the head element .ucd-head", got))
                self.assertTrue(got["status"] and got["statusVis"], ("Status chip inside the head", got))
                self.assertEqual(got["commitText"], "Committed", ("Commitment chip reads the commitment word, not the placeholder 'Set commitment'", got))
                self.assertFalse(got["commitSet"], got)
                self.assertTrue(got["commitVis"], ("Commitment chip inside the head", got))
                self.assertIn(got["eye"], ("On the dashboard", "Not on the dashboard"), got)
                self.assertTrue(got["eyeVis"], ("On the dashboard chip inside the head", got))

    def test_the_ungrouped_list_is_on_a_tile(self):
        for w in self.widths():
            with self.subTest(width=w), chrome() as cdp:
                p = self.open_page(cdp, w)
                g = p.js(TILE)
                self.assertEqual(g["n"], 1, "the ungrouped list is one tile")
                self.assertEqual(g["border"], ["1px", "solid", "rgb(217, 224, 239)", "1px", "1px", "1px"], "1px solid #D9E0EF on all four sides")
                self.assertEqual(g["radius"], ["14px"] * 4, "14px corners")
                self.assertEqual((g["heads"], g["rows"]), (1, g["all"]), "the column header row and every row are inside the tile (hostile: not a tile around the header alone)")

    def test_the_commitment_column_is_drawn_at_900(self):
        for w in self.widths():
            with self.subTest(width=w), chrome() as cdp:
                p = self.open_page(cdp, w)
                g = p.js(COLS)
                self.assertGreater(g["cm"][1], 1, "the Commitment column is drawn, on to start, at %d" % w)
                self.assertEqual(g["cm"][0], g["cm"][2], "its cell sits under its header")
                self.assertTrue(g["status"][0] < g["cm"][0] < g["steps"][0], "between Status and Next steps")
                self.assertEqual(g["cmText"], "Committed")
                self.assertEqual(g["grey"], "UC 1.1", "the grey line under the title does not repeat the commitment, at both widths")
                self.assertTrue(g["noScroll"])
                self.assertTrue(g["inTile"], "the Commitment cell's right edge is inside the tile and the tile does not scroll sideways, at %d" % w)
                self.assertEqual(head_gap_problems(p.js(HEADGAP)), [], "no head touches its neighbour or the divider, at %d (by-eye 09-12: COMMITMENT ran into NEXT STEPS)" % w)
                if w == 900:
                    self.assertLess(g["ms"], 1, "hostile: only Commitment comes back at 900, Milestone stays hidden")

    def test_no_commitment_shows_a_dash_in_the_cell_and_the_group_head(self):
        for w in self.widths():
            with self.subTest(width=w), chrome() as cdp:
                p = self.open_page(cdp, w)
                g = p.js(NONE)
                self.assertEqual(g["cells"][:2], ["Committed", "—"], "the cell of a use case with no commitment reads a dash")
                p.js("localStorage.setItem('clark.ucPage', JSON.stringify({ABC: {line: '', tab: 'all', group: 'commitment', sort: 'ref'}}))")
                reload_to_new_page(p.js, "document.querySelectorAll('#usecases .grp-b').length > 0", "grouped by Commitment")
                heads = p.js(NONE)["heads"]
                self.assertIn("—", heads, "the group of the use cases with no commitment is headed by a dash")
                self.assertNotIn("None", heads, "and not by the word None")

    def test_column_heads_are_small_capitals(self):
        for w in self.widths():
            with self.subTest(width=w), chrome() as cdp:
                p = self.open_page(cdp, w)
                heads = p.js(HEADS)
                words = [h[0] for h in heads]
                for want in ("Use case", "Where it stands", "Status", "Commitment", "Next steps"):
                    self.assertIn(want, words, "the words stay as written in the markup (the capitals are CSS)")
                for h in heads:   # hostile: every head, not only the first
                    self.assertEqual(h[1:], ["uppercase", "1.12px", "14px", "18px", "16px", "18px", "16px"], h[0] + ": uppercase, .08em spacing, 14px, padding 18px 16px")
                self.assertEqual(head_gap_problems(p.js(HEADGAP)), [], "the heads do not touch each other or run past their cell, at %d" % w)
                p.js("localStorage.setItem('clark.ucPage', JSON.stringify({ABC: {line: '', tab: 'all', group: 'commitment', sort: 'ref'}}))")
                reload_to_new_page(p.js, "document.querySelectorAll('#usecases .grp-b').length > 0", "grouped by Commitment")
                gh = p.js(HEADS)
                self.assertEqual(len(gh), len(heads), "the grouped list draws the same column heads")
                for h in gh:   # hostile: the grouped header too
                    self.assertEqual(h[1:], ["uppercase", "1.12px", "14px", "18px", "16px", "18px", "16px"], "grouped " + h[0] + ": small capitals")

    def test_a_use_case_name_wraps_at_spaces_never_inside_a_word(self):
        for w in self.widths():
            with self.subTest(width=w), chrome() as cdp:
                p = self.open_page(cdp, w)
                rows = p.js(TITLEWRAP)
                names = [r["name"] for r in rows]
                for want in ("Invoice matching", "Payment runs", "Supplier portal", "Month end close"):
                    self.assertIn(want, names)
                for r in rows:
                    self.assertEqual(r["broken"], [], "%s: no word is cut in two lines, at %d" % (r["name"], w))
                    self.assertLessEqual(r["lines"], 2, "%s: at most 2 lines, at %d" % (r["name"], w))

    def test_the_first_column_and_next_steps_are_plain_text(self):
        for w in self.widths():
            with self.subTest(width=w), chrome() as cdp:
                p = self.open_page(cdp, w)
                rows = p.js(FIRST)
                self.assertEqual(rows[0]["line"], "UC 1.1", "the id line under the title")
                for r in rows:
                    if r["ref"]:
                        self.assertEqual((r["ref"][0], r["ref"][2], r["ref"][3], r["ref"][4]), ("0px", "0px", "0px", "rgba(0, 0, 0, 0)"), "no boxed UC id: no border, no padding, no fill")
                    self.assertEqual(r["solid"], 0, "no dark circle or filled badge in the next steps (the digit is plain text, as in the rule at rules.css:242)")
                    self.assertEqual(r["prg"], "none", "no progress bar")
                self.assertEqual(rows[0]["steps"], "1 next step")
                self.assertEqual(rows[1]["steps"], "3 next steps")

    def test_group_by_and_sort_by_are_icon_only_34x32(self):
        for w in self.widths():
            with self.subTest(width=w), chrome() as cdp:
                p = self.open_page(cdp, w)
                c = p.js(CTRL)
                for k, word in (("group", "Group by"), ("sort", "Sort by")):
                    b = c[k]
                    self.assertIsNotNone(b, word + " button drawn")
                    self.assertEqual((round(b["w"]), round(b["h"])), (34, 32), word + " is 34x32")
                    self.assertEqual((b["title"], b["aria"]), (word, word), word + ": title and aria-label are the plain words")
                    self.assertEqual((b["text"], b["svg"]), ("", 1), word + ": no text, one icon")
                    self.assertLessEqual(b["right"], c["lineRight"] + 0.5, word + " is inside the filter line, at its right end")
                self.assertLess(c["group"]["left"], c["sort"]["left"], "Group by then Sort by")
                self.assertTrue(c["noScroll"], "no sideways scroll")

    def test_the_add_button_is_in_the_heading_row(self):
        for w in self.widths():
            with self.subTest(width=w), chrome() as cdp:
                p = self.open_page(cdp, w)
                a = p.js(HEADROW)
                self.assertTrue(a["inHead"], "the Add use case button is a child of the heading row")
                self.assertFalse(a["inTabs"], "and not in the tab line")
                self.assertLessEqual(a["dy"], 2, "on the h1's line")
                self.assertTrue(a["afterTitle"], "after the title")
                self.assertTrue(a["aboveTabs"], "above the tab line")
                self.assertLessEqual(a["gapRight"], 2, "at the heading's right end")
                self.assertEqual((a["border"], round(a["h"])), ("dashed", 28), "it keeps its look")
                self.assertTrue(a["noScroll"], "no sideways scroll")

    def test_the_view_tab_menu_has_the_five_actions(self):
        for w in self.widths():
            with self.subTest(width=w), chrome() as cdp:
                p = self.open_page(cdp, w)
                before = p.js(TABNAMES)
                self.assertTrue(p.js(TABMENU), "the open tab has its menu button")
                p.until("!!document.querySelector('#ucl-viewTabMenuList')", "the tab menu opened")
                self.assertEqual(p.js(TABITEMS), ["Save as new", "Rename view", "Move view", "Duplicate view", "Delete view"])
                self.assertTrue(p.js("document.querySelector('#ucl-viewTabMenuList [data-kind=delete]').classList.contains('danger')"), "Delete is in the warning colour")
                p.js("document.querySelector('#ucl-viewTabMenuList [data-kind=new]').click()")
                p.until(f"{TABNAMES}.length === {len(before) + 1}", "Save as new added a view")
                self.assertTrue(p.js("document.documentElement.scrollWidth <= innerWidth"), "no sideways scroll")


MSCELL = """((id) => { const r = document.querySelector('#usecases tbody tr[data-uc="' + id + '"]'), c = r && r.querySelector('td.c-ms'), l = c && c.querySelector('.mslab');
  return { text: c && c.textContent.trim(), title: l && l.getAttribute('title') }; })"""


class Milestone:
    def test_one_milestone_is_shown_and_the_data_keeps_all(self):
        from clark import store as sm
        with self.store.step("dashboard", USER) as st:
            for name in ("Supplier pilot", "Supplier audit"):
                sm.link_use_case_milestone(st, self.uc1, st.create("milestones", {"project": "ABC", "name": name, "baseline_date": "2030-07-01", "source": "demo"}))
        self.s.close()
        html = testpage.html()
        if self.css:
            html = page.layer_theme(html, self.css)
        self.s = real_server(self.store.path, self.store.data_for, page_html=lambda: html, seam=self.seam)
        self.addCleanup(self.s.close)
        with chrome() as cdp:
            p = self.open_page(cdp, 1400)
            g = p.js(MSCELL + "(%s)" % json.dumps(self.uc1))
            names = (g["title"] or "").split(", ")
            self.assertGreaterEqual(len(names), 3, "the data keeps every linked milestone: the title lists all of them")
            self.assertEqual(g["text"], names[0], "the cell shows the first milestone name only, no +N count")


class Classic(Milestone, Slice, Redesign, Base):
    css = theme.css("prototype-2.0")
    # the inherited 1325 tests run in their own file; only this file's checks run here
    test_r1_the_page_is_one_flat_table_like_work_items = test_r1_the_look_is_the_work_items_look_measured_on_both_pages = None
    test_r2_a_row_hidden_from_the_client_is_greyed_whole_and_still_visible = test_r3_the_column_chooser = None
    test_r3_commitment_replaces_the_commitment_text_in_the_grey_line = test_r4_grouped_list_keeps_its_headings_and_the_new_columns = None


if __name__ == "__main__":
    unittest.main()
