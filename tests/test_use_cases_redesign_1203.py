"""Row 1203 slice 1 (AP1, AP2, AP3, AP6, AP7): the Use cases page tile and columns, as the approved mock-up draws them. Classic only (Cards is frozen).

Run: python3 dev/run_tests.py test_use_cases_redesign_1203
Chrome required (fails, never skips). 1400 and 900 px, light mode. Every check is a computed style, a measured position or the page's own text in Chrome.
  AP1  the ungrouped list is on ONE tile: 14px corner radius, 1px solid #D9E0EF, holding the column header row and every row.
  AP2  the Commitment column is on to start and drawn at 1400 and 900, between Status and Next steps; the grey line under the title does not repeat it.
  AP3  no commitment reads an em dash in the cell and as the group's head (not "None").
  AP6  the column heads are small capitals: uppercase, letter-spacing .08em, 14px, padding 18px 16px; the words are unchanged in the markup.
  AP7  the first column is the title and a plain-text id line (no box); the next steps are plain words with no dark circle.
"""
import unittest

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


class Slice:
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
                p.js("localStorage.setItem('clark.ucPage', JSON.stringify({ABC: {line: '', tab: 'all', group: 'commitment', sort: 'ref'}}))")
                reload_to_new_page(p.js, "document.querySelectorAll('#usecases .grp-b').length > 0", "grouped by Commitment")
                gh = p.js(HEADS)
                self.assertEqual(len(gh), len(heads), "the grouped list draws the same column heads")
                for h in gh:   # hostile: the grouped header too
                    self.assertEqual(h[1:], ["uppercase", "1.12px", "14px", "18px", "16px", "18px", "16px"], "grouped " + h[0] + ": small capitals")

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


class Classic(Slice, Redesign, Base):
    css = theme.css("prototype-2.0")
    # the inherited 1325 tests run in their own file; only this file's checks run here
    test_r1_the_page_is_one_flat_table_like_work_items = test_r1_the_look_is_the_work_items_look_measured_on_both_pages = None
    test_r2_a_row_hidden_from_the_client_is_greyed_whole_and_still_visible = test_r3_the_column_chooser = None
    test_r3_commitment_replaces_the_commitment_text_in_the_grey_line = test_r4_grouped_list_keeps_its_headings_and_the_new_columns = None


if __name__ == "__main__":
    unittest.main()
