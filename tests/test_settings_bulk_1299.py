"""Row 1299 AP16: the bulk bar of the Projects overview, in a real browser at 1400 and 900 px (Classic). Run: python3 dev/run_tests.py test_settings_bulk_1299
Asserted: ticking rows shows the bar with "<n> selected", "Asking on", "Asking off", the Review days choices 7, 14, 30, 60 with "Apply", "Use defaults", "Copy settings from
<code>" with "Copy", and "Clear"; Apply on 2 ticked projects writes both, says "Changed 2 project(s).", shows one "Undo" and the store holds ONE new step; the one Undo puts both
back; Copy from a project moves the Review days value to the ticked projects (again one step, one Undo); "Tick rows to change several at once." is back in the intro line.
The values are read from the real store through the real overview read, so the bar must write through the server.
Open choices (the body does not fix them): the tick is an input[type=checkbox] in each row (td of tr[data-ov-project]); the Review days choice is a <select>; the Copy source is a
<select>; the buttons are found by their ruled words. NOT pinned here: Asking on/off effect (asking is one switch for this computer today, projects_overview.py), Brand and Read
folders moved by Copy (4 values per the body; this test pins Review days only), 900 pixel sizes (AP31).
Chrome is required: these tests fail, never skip, without it."""
import sqlite3
import unittest

from clark import page, projects_overview, theme
import _testpage as testpage
from test_publish_dialog import Base
from test_publish_route import Rig
from test_server import chrome
from test_settings_bar import calm
from test_settings_head import address

WIDTHS = (1400, 900)
TICK = "Tick rows to change several at once."
INTRO = "Every project at a glance. Click a value to open that setting for the project. Grey is the default, amber is an override or something to fix."


class Bulk(Base):
    def setUp(self):
        css = theme.css("prototype-2.0")
        self.rig = Rig(self, saved=self.saved, page_html=lambda: page.layer_theme(testpage.html(), css))
        con = self.rig.store.con
        con.execute("UPDATE projects SET review_after_days = 60 WHERE code = 'PUB'")
        con.execute("INSERT INTO projects (code, name, review_after_days) VALUES ('ABC', 'Second Programme', 14)")
        con.execute("INSERT INTO projects (code, name, review_after_days) VALUES ('DEF', 'Third Programme', 21)")
        con.commit()
        self.rig.httpd.projects = lambda archived=False: [{"code": c, "name": n} for c, n in (("PUB", "Harbour Bridge Programme"), ("ABC", "Second Programme"), ("DEF", "Third Programme"))]
        self.rig.httpd.projects_overview = projects_overview.ProjectsOverview(self.rig.db, [])

    def days(self):
        con = sqlite3.connect(str(self.rig.db))
        try:
            return dict(con.execute("SELECT code, review_after_days FROM projects"))
        finally:
            con.close()

    def steps(self):
        con = sqlite3.connect(str(self.rig.db))
        try:
            return con.execute("SELECT count(*) FROM applies").fetchone()[0]
        finally:
            con.close()

    def open_overview(self, p, w):
        p.width(w)
        calm(p, "light")
        p.js(f"location.hash = '{address('projects')}'")
        p.until("!!document.querySelector('#projects-overview .ov-table')", "the overview drew")

    def tick(self, p, *codes):
        for c in codes:
            p.js(f"document.querySelector('tr[data-ov-project={c}] input[type=checkbox]').click()")

    def press(self, p, word):
        p.js("(w => [...document.querySelectorAll('#projects-overview button')].find(b => b.textContent.trim() === w).click())(%r)" % word)

    def bar_text(self, p):
        return p.js("(document.querySelector('#projects-overview .ov-bar') || {textContent: ''}).textContent")

    def test_bulk_bar_apply_copy_and_one_undo(self):
        for w in WIDTHS:
            with self.subTest(width=w), chrome() as cdp:
                p = self.page(cdp)
                self.open_overview(p, w)
                self.assertIn(TICK, p.js("document.querySelector('#projects-overview > p.muted').textContent"), "the sentence returns with this slice")
                self.assertEqual(p.js("document.querySelector('#projects-overview > p.muted').textContent.trim()"), INTRO + " " + TICK)
                self.assertFalse(p.js("!!document.querySelector('#projects-overview .ov-bar')"), "no bar until a row is ticked")
                self.tick(p, "ABC", "DEF")
                p.until("!!document.querySelector('#projects-overview .ov-bar')", "the bar drew")
                text = self.bar_text(p)
                for word in ("2 selected", "Asking on", "Asking off", "Apply", "Use defaults", "Copy settings from", "Copy", "Clear"):
                    self.assertIn(word, text)
                self.assertEqual(p.js("[...document.querySelectorAll('#projects-overview .ov-bar select')].map(s => [...s.options].map(o => o.textContent.trim()))[0]"),
                                 ["7", "14", "30", "60"], "the Review days choices")
                self.assertTrue(p.js("document.documentElement.scrollWidth <= window.innerWidth"), "no sideways scroll with the bar")
                before, steps = self.days(), self.steps()
                # Apply: Review days 30 to the 2 ticked projects, in one step
                p.js("(() => { const s = document.querySelector('#projects-overview .ov-bar select'); s.value = [...s.options].find(o => o.textContent.trim() === '30').value; s.dispatchEvent(new Event('change', {bubbles: true})); })()")
                self.press(p, "Apply")
                p.until("document.querySelector('#projects-overview').textContent.includes('Changed 2 project(s).')", "the result line")
                self.assertEqual(self.days(), {**before, "ABC": 30, "DEF": 30}, "both ticked projects written, PUB untouched")
                self.assertEqual(self.steps(), steps + 1, "the whole change is one step")
                self.assertEqual(p.js("[...document.querySelectorAll('#projects-overview button')].filter(b => b.textContent.trim() === 'Undo').length"), 1, "one Undo")
                self.press(p, "Undo")
                p.until("!document.querySelector('#projects-overview').textContent.includes('Changed 2 project(s).')", "the line went")
                self.assertEqual(self.days(), before, "one Undo puts both back")
                # Copy: PUB's Review days (60) to the 2 ticked projects, in one step
                self.tick(p, "ABC", "DEF")
                p.until("!!document.querySelector('#projects-overview .ov-bar')", "the bar drew again")
                p.js("(() => { const s = [...document.querySelectorAll('#projects-overview .ov-bar select')].find(s => [...s.options].some(o => o.textContent.includes('PUB'))); s.value = [...s.options].find(o => o.textContent.includes('PUB')).value; s.dispatchEvent(new Event('change', {bubbles: true})); })()")
                steps = self.steps()
                self.press(p, "Copy")
                p.until("document.querySelector('#projects-overview').textContent.includes('Changed 2 project(s).')", "the copy result line")
                self.assertEqual(self.days(), {**before, "ABC": 60, "DEF": 60}, "Review days copied from PUB")
                self.assertEqual(self.steps(), steps + 1, "the copy is one step")
                self.press(p, "Undo")
                p.until("!document.querySelector('#projects-overview').textContent.includes('Changed 2 project(s).')", "the line went")
                self.assertEqual(self.days(), before, "one Undo puts the copy back")


if __name__ == "__main__":
    unittest.main()
