"""Row 1299: the Projects overview in a real browser at 1400 and 900 px, Classic only: the AP15 intro line.
Run: python3 dev/run_tests.py test_settings_overview_1299
Chrome is required: these tests fail, never skip, without it."""
import unittest

from test_server import chrome
from test_projects_overview_ui_1299 import Service, ROWS, TWO, Base, Rig, theme, page, testpage, calm, address

WIDTHS = (1400, 900)


class Intro(Base):
    def setUp(self):
        css = theme.css("prototype-2.0")
        self.rig = Rig(self, saved=self.saved, page_html=lambda: page.layer_theme(testpage.html(), css))
        self.rig.httpd.projects = lambda archived=False: TWO
        self.rig.httpd.projects_overview = Service(ROWS)

    def open_settings(self, p, w, mode="light", slug="projects"):
        p.width(w)
        calm(p, mode)
        p.js(f"location.hash = '{address(slug)}'")
        p.until("!!document.querySelector('.set-nav .set-chip[aria-current]') && !!document.querySelector('.set-cards').children.length", "Settings drew")

    def test_intro_line_without_tick_rows_sentence(self):
        """AP15 (row 1736: the bulk bar is built, so the sentence returns): the intro line is exactly the ruled sentence plus "Tick rows to change several at once." at 1400 and 900 (equality, so another appended sentence fails)."""
        want = "Every project at a glance. Click a value to open that setting for the project. Grey is the default, amber is an override or something to fix. Tick rows to change several at once."
        for w in WIDTHS:
            with self.subTest(width=w), chrome() as cdp:
                p = self.page(cdp)
                self.open_settings(p, w)
                p.until("!!document.querySelector('#projects-overview .ov-table')", "the overview drew")
                self.assertEqual(p.js("document.querySelector('#projects-overview > p.muted').textContent.trim()"), want)
                self.assertEqual(p.js("document.querySelector('#projects-overview').textContent.split('Tick rows').length - 1"), 1, "the sentence is on the page once")


    def test_bar_and_banner_fit_760px_at_both_widths(self):
        """Row 1736 AP2: at 1400 and 900, light and dark, the bulk bar and the banner (the issue line) sit inside the 760 px content width, the page never scrolls sideways and
        the bar overlaps neither the table under it nor the filters above it."""
        for w in WIDTHS:
            for mode in ("light", "dark"):
                with self.subTest(width=w, mode=mode), chrome() as cdp:
                    p = self.page(cdp)
                    self.open_settings(p, w, mode)
                    p.until("!!document.querySelector('#projects-overview .ov-table')", "the overview drew")
                    p.js("document.querySelector('tr[data-ov-project=ABC] input[data-ov-select]').click()")
                    p.until("!!document.querySelector('#ov-bulk')", "the bar drew")
                    box = p.js("""(() => { const r = (s) => { const b = document.querySelector(s).getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; };
                        return { bar: r('#ov-bulk'), banner: r('#ov-issues'), filters: r('.ov-filters'), table: r('.ov-table'), sec: r('#projects-overview'),
                                 over: document.documentElement.scrollWidth - document.documentElement.clientWidth }; })()""")
                    for name in ("bar", "banner"):
                        left, _, right, _ = box[name]
                        self.assertLessEqual(right - left, 760.5, f"{name} is at most 760 px wide: {box[name]}")
                        self.assertGreaterEqual(left, box["sec"][0] - 0.5, f"{name} starts inside the section")
                        self.assertLessEqual(right, box["sec"][2] + 0.5, f"{name} ends inside the section")
                    self.assertLessEqual(box["over"], 0, "no sideways scroll of the page")
                    self.assertLessEqual(box["filters"][3], box["bar"][1] + 0.5, "the bar is under the filters, no overlap")
                    self.assertLessEqual(box["bar"][3], box["table"][1] + 0.5, "the bar is above the table, no overlap")
                    self.assertLessEqual(box["banner"][3], box["filters"][1] + 0.5, "the banner is above the filters, no overlap")


if __name__ == "__main__":
    unittest.main()
