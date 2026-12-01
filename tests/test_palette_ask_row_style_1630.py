"""Row 1630: the ask clark row in the quick bar results has its own style in Classic (a wash, a left edge and an AI badge with a spark icon).

Run: python3 dev/run_tests.py test_palette_ask_row_style_1630
Chrome on the real page with the real Classic theme layered in (as the product ships it) at 1400 and 900 px, light and dark, over fictional data. Colours are
read from the browser (computed style, tokens resolved), never typed in; the ratios are computed from them. Classic: the row text is "Ask clark about <query>",
the kind is an AI badge, no hint line, the send key stays at the right. Cards (no Classic layer): the row, its kind label and its old text are as before.
The two widths are also checked BY EYE against the approved row 1630 mock-up (option A). Chrome is required: it fails, never skips, without it (set CLARK_CHROME).
"""
import re
import tempfile
import unittest

import _paths  # noqa: F401 (puts src/ on the path)
from clark import page, theme
from test_ask_panel import Stub
from test_dark_contrast import ratio
from test_palette import Base, CTRL, DATA, LIST
from test_server import Running, chrome, wait

TEXT, UI = 4.5, 3.0
WIDTHS = (1400, 900)
SCHEMES = ("light", "dark")

# the computed colours of what the style touches, and the tokens it must be made of (var() resolved by the browser)
PROBE = """(() => {
  const tok = (v) => { const i = document.createElement('i'); i.style.color = v; document.body.appendChild(i); const c = getComputedStyle(i).color; i.remove(); return c; };
  const ask = document.querySelector('#pal-ask-row'), ord = [...document.querySelectorAll('#palette .pal-row')].find((e) => e.id !== 'pal-ask-row' && !e.classList.contains('on'));
  const cs = (e) => getComputedStyle(e);
  const badge = ask && ask.querySelector('.pal-kind .ai-badge');
  return {
    tint: tok('var(--brand-blue-tint)'), strong: tok('var(--brand-blue-strong)'), blueText: tok('var(--status-blue-text)'), ink: tok('var(--brand-ink)'),
    askBg: ask && cs(ask).backgroundColor, askShadow: ask && cs(ask).boxShadow, askOutline: ask && cs(ask).outlineColor, askOutlineW: ask && cs(ask).outlineWidth,
    askOutlineStyle: ask && cs(ask).outlineStyle, askOn: ask && ask.classList.contains('on'),
    label: ask && cs(ask.querySelector('.pal-label')).color, labelW: ask && cs(ask.querySelector('.pal-label')).fontWeight,
    ordBg: ord && cs(ord).backgroundColor, ordShadow: ord && cs(ord).boxShadow, ordOn: ord && ord.classList.contains('on'),
    badge: badge && { color: cs(badge).color, border: cs(badge).borderTopColor, borderW: cs(badge).borderTopWidth, borderStyle: cs(badge).borderTopStyle, radius: cs(badge).borderTopLeftRadius,
                      text: badge.textContent, svg: !!badge.querySelector('svg'), svgFill: badge.querySelector('svg') && cs(badge.querySelector('svg')).fill },
    ordBadge: !!document.querySelector('#palette .pal-row:not(#pal-ask-row) .ai-badge'),
    kids: ask ? [...ask.children].map((c) => c.className.split(' ')[0]) : null,
    more: ask && ask.querySelector('.pal-more') && ask.querySelector('.pal-more').textContent,
    hint: !!document.querySelector('#palette .pal-hint'),
    kind: ask && ask.querySelector('.pal-kind').textContent, dataKind: ask && ask.dataset.kind, labelText: ask && ask.querySelector('.pal-label').textContent,
  };
})()"""
GEOMETRY = """(() => { const a = document.querySelector('#pal-ask-row'), r = a.getBoundingClientRect(), m = a.querySelector('.pal-more').getBoundingClientRect(), l = a.querySelector('.pal-label').getBoundingClientRect();
  const o = [...document.querySelectorAll('#palette .pal-row')].find((e) => e.id !== 'pal-ask-row' && !e.classList.contains('on')); const oh = o ? o.getBoundingClientRect().height : 0;
  return { right: r.right, moreRight: m.right, moreLeft: m.left, labelRight: l.right, height: r.height, ordHeight: oh, top: r.top, moreTop: m.top, labelTop: l.top }; })()"""


def rgb(c):
    """'rgb(r, g, b)' or 'rgba(r, g, b, a)' (the computed form) -> '#RRGGBB'."""
    n = [int(float(x)) for x in re.findall(r"[\d.]+", c)[:3]]
    return "#%02X%02X%02X" % tuple(n)


def edge_colour(shadow):
    """The colour of the first inset shadow ('rgb(...) 3px 0px 0px 0px inset' as the browser writes it) and its offset."""
    m = re.match(r"(rgba?\([^)]*\))\s+(-?[\d.]+)px\s+(-?[\d.]+)px\s+(-?[\d.]+)px\s+(-?[\d.]+)px\s+inset", shadow or "")
    return (m.group(1), float(m.group(2)), float(m.group(3)), float(m.group(4)), float(m.group(5))) if m else None


class Look(Base):
    classic = True

    def setUp(self):
        super().setUp()
        self.stub = Stub()
        if self.classic:
            self.s.close()
            css = theme.css("prototype-2.0")
            self.s = Running(data_for=lambda code, archived=None: DATA.get(code), page_html=lambda: page.layer_theme(page.page_html(tempfile.mkdtemp()), css), projects=lambda archived=False: LIST)
            self.addCleanup(self.s.close)
        self.s.httpd.ask = self.stub

    def asks(self):
        return [c for c in self.stub.calls if c[0] == "ask"]

    def open_at(self, p, width, scheme, query):
        p.width(width)
        p.js("document.documentElement.dataset.theme = %r" % scheme)
        p.show()
        p.find(query)
        p.until("!!document.querySelector('#pal-ask-row')", "the ask row is drawn")
        return p.js(PROBE)


class Classic(Look):
    def test_ask_row_has_its_own_style_at_1400_and_900(self):
        for scheme in SCHEMES:
            for width in WIDTHS:
                with self.subTest(scheme=scheme, width=width), chrome() as cdp:
                    p = self.visit(cdp)
                    got = self.open_at(p, width, scheme, "work")
                    where = f"{scheme} {width}"
                    self.assertFalse(got["askOn"], "an ordinary row is the selected one here, not the ask row")
                    self.assertEqual(got["askBg"], got["tint"], f"{where}: the wash is --brand-blue-tint")
                    self.assertNotEqual(got["askBg"], got["ordBg"], f"{where}: an ordinary row has no wash")
                    edge = edge_colour(got["askShadow"])
                    self.assertIsNotNone(edge, f"{where}: a left edge is drawn: {got['askShadow']}")
                    self.assertEqual(edge[0].replace("rgba", "rgb"), got["strong"].replace("rgba", "rgb"), f"{where}: the edge is --brand-blue-strong")
                    self.assertEqual(edge[1:], (3.0, 0.0, 0.0, 0.0), f"{where}: 3px at the left, none elsewhere")
                    self.assertEqual(edge_colour(got["ordShadow"]), None, f"{where}: an ordinary row has no edge")
                    b = got["badge"]
                    self.assertIsNotNone(b, f"{where}: the kind is an AI badge")
                    self.assertEqual(b["text"], "AI")
                    self.assertTrue(b["svg"], "with the spark icon")
                    self.assertEqual(b["color"], got["blueText"], f"{where}: badge text is --status-blue-text")
                    self.assertEqual(b["border"], got["blueText"], f"{where}: badge border is --status-blue-text")
                    self.assertEqual((b["borderW"], b["borderStyle"]), ("1px", "solid"), "an outlined pill")
                    self.assertGreaterEqual(float(b["radius"][:-2]), 9, "a pill (round ends)")
                    self.assertEqual(b["svgFill"], got["blueText"], f"{where}: the spark is drawn in the badge colour")
                    self.assertEqual(got["labelW"], "500", f"{where}: the label weight is 500")
                    self.assertFalse(got["ordBadge"], "ordinary rows keep their plain kind word")

    def test_ask_row_same_style_first_and_last(self):
        seen = {}
        for place, query in (("last", "work"), ("first", "what is work?")):
            with chrome() as cdp:
                p = self.visit(cdp)
                got = self.open_at(p, 1400, "light", query)
                rows = p.js("[...document.querySelectorAll('#palette .pal-row')].map((e) => e.id)")
                self.assertEqual(rows.index("pal-ask-row"), len(rows) - 1 if place == "last" else 0, place)
                seen[place] = got
        a, b = seen["first"], seen["last"]
        for key in ("askShadow", "label", "labelW"):
            self.assertEqual(a[key], b[key], key)
        self.assertEqual(a["askBg"], a["tint"], "first: the wash")
        self.assertEqual(b["askBg"], b["tint"], "last: the wash")
        self.assertEqual(a["badge"], b["badge"], "the same badge first and last")
        self.assertEqual(a["badge"]["text"], "AI")
        self.assertIsNotNone(edge_colour(a["askShadow"]))

    def test_ask_row_text_order_and_keys(self):
        with chrome() as cdp:
            p = self.visit(cdp)
            p.show()
            p.find("pilot")
            rows = p.rows(True)
            self.assertEqual([rows[-1][0], rows[-1][1]], ["ask clark", "Ask clark about pilot"], "last for a plain word")
            self.assertEqual(rows[0][0], "Milestone")
            p.find("what is late?")
            self.assertEqual(p.rows(True)[0][:2], ["ask clark", "Ask clark about what is late?"], "first for a question")
            long = "when is the pilot going live and who signs it off " * 3
            p.find(long)
            label = p.rows(True)[0][1]
            shown = long.strip()[:59].rstrip()
            self.assertEqual(label, f"Ask clark about {shown}…", "cut at 60 characters, as before")
            p.find("a" * 60)
            self.assertEqual(p.rows(True)[-1][1], "Ask clark about " + "a" * 60, "60 are shown whole")
            p.find("zzqx")
            p.key("Enter", 0, "Enter", 13)
            p.until("!document.querySelector('#palette')", "Enter closed the bar")
            p.until("!!document.querySelector('#ask-box') && document.querySelector('#ask-box').value === 'zzqx'", "Enter opens the panel with the words")
            self.assertEqual(self.asks(), [], "Enter alone sends nothing")
            p.show()
            p.find("when is the pilot live?")
            p.key("Enter", CTRL, "Enter", 13)
            self.assertTrue(wait(lambda: self.asks(), 15), "Ctrl+Enter asks at once")
            self.assertEqual(self.asks()[0][1]["question"], "when is the pilot live?")
            p.show()
            p.find("second")
            p.key("Enter", 4, "Enter", 13)
            self.assertTrue(wait(lambda: len(self.asks()) == 2, 20), "Cmd+Enter asks too")

    def test_ask_row_has_no_hint_line(self):
        for width in WIDTHS:
            with self.subTest(width=width), chrome() as cdp:
                p = self.visit(cdp)
                p.js("Object.defineProperty(navigator, 'userAgentData', {value: undefined, configurable: true}); Object.defineProperty(navigator, 'platform', {value: 'Linux x86_64', configurable: true});")
                got = self.open_at(p, width, "light", "work")
                self.assertFalse(got["hint"], "no hint element in the bar")
                self.assertEqual(got["kids"], ["pal-kind", "pal-label", "pal-more"], "the row is its kind, its label and its send key, nothing else")
                self.assertEqual(got["more"], "Ctrl+Enter", "the send key stays")
                g = p.js(GEOMETRY)
                self.assertLessEqual(g["right"] - g["moreRight"], 16, "the send key is at the right end of the row")
                self.assertGreaterEqual(g["moreLeft"], g["labelRight"], "after the label, not under it")
                self.assertLess(abs(g["moreTop"] - g["labelTop"]), 8, "on the label's line, not below it")
                self.assertLess(g["height"], g["ordHeight"] + 12, "one line high, as an ordinary row")

    def test_ask_row_contrast(self):
        for scheme in SCHEMES:
            for width in WIDTHS:
                with self.subTest(scheme=scheme, width=width), chrome() as cdp:
                    p = self.visit(cdp)
                    got = self.open_at(p, width, scheme, "work")
                    wash = rgb(got["askBg"])
                    self.assertEqual(got["askBg"], got["tint"])
                    text = ratio(rgb(got["label"]), wash)
                    badge = ratio(rgb(got["badge"]["color"]), wash)
                    border = ratio(rgb(got["badge"]["border"]), wash)
                    spark = ratio(rgb(got["badge"]["svgFill"]), wash)
                    edge = ratio(rgb(edge_colour(got["askShadow"])[0]), wash)
                    key = p.js("getComputedStyle(document.querySelector('#pal-ask-row .pal-more')).color")
                    keyr = ratio(rgb(key), wash)
                    print(f"1630 {scheme} {width}: label {text:.2f} badge {badge:.2f} border {border:.2f} spark {spark:.2f} edge {edge:.2f} key {keyr:.2f}")
                    self.assertGreaterEqual(text, TEXT, "the row text")
                    self.assertGreaterEqual(keyr, TEXT, "the send key text")
                    self.assertGreaterEqual(badge, TEXT, "the badge letters")
                    for name, r in (("badge border", border), ("spark", spark), ("left edge", edge)):
                        self.assertGreaterEqual(r, UI, name)

    def test_ask_row_selected_outline(self):
        for scheme in SCHEMES:
            for width in WIDTHS:
                with self.subTest(scheme=scheme, width=width), chrome() as cdp:
                    p = self.visit(cdp)
                    got = self.open_at(p, width, scheme, "zzqx")
                    self.assertTrue(got["askOn"], "the only result is the selected one")
                    self.assertEqual(got["askBg"], got["tint"], "the selected ask row keeps the wash")
                    self.assertEqual(got["askOutline"], got["strong"], f"{scheme} {width}: the outline is --brand-blue-strong")
                    self.assertEqual((got["askOutlineW"], got["askOutlineStyle"]), ("2px", "solid"))
                    r = ratio(rgb(got["askOutline"]), rgb(got["askBg"]))
                    print(f"1630 {scheme} {width}: selected outline {r:.2f}")
                    self.assertGreaterEqual(r, UI)


class Cards(Look):
    classic = False

    def test_ask_row_cards_theme_unchanged(self):
        for scheme in SCHEMES:
            for width in WIDTHS:
                with self.subTest(scheme=scheme, width=width), chrome() as cdp:
                    p = self.visit(cdp)
                    got = self.open_at(p, width, scheme, "work")
                    self.assertEqual(got["labelText"], "Ask “work” in ask clark", "the old text")
                    self.assertEqual(got["kind"], "ask clark", "the plain kind label")
                    self.assertEqual(got["dataKind"], "ask clark")
                    self.assertIsNone(got["badge"], "no badge")
                    self.assertEqual(got["kids"], ["pal-kind", "pal-label"], "the row draws no send key and no hint, as before row 1350")
                    self.assertEqual(got["askBg"], got["ordBg"], "the ordinary pal-row background")
                    self.assertIsNone(edge_colour(got["askShadow"]), "no left edge")
                    self.assertEqual(got["labelW"], "400", "the ordinary label weight")
                    p.find("zzqx")
                    on = p.js("(function(){var e=document.querySelector('#pal-ask-row'), c=getComputedStyle(e); return [e.classList.contains('on'), c.backgroundColor, c.outlineColor];})()")
                    self.assertTrue(on[0])
                    self.assertNotEqual(on[1], got["tint"], "selected, it still has the ordinary selected look, not the wash")


if __name__ == "__main__":
    unittest.main()
