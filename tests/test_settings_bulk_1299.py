"""Row 1736 AP1 (sub b of the Epic 1706): the bulk actions bar on the Projects overview, Classic only, at 1400 and 900 px, light and dark.
Run: python3 dev/run_tests.py test_settings_bulk_1299
Part 1 loads the real page against a real server over a demo database with three projects: ticking rows shows "<n> selected", Review days and Apply, Use defaults,
Copy settings from <code> and Copy, Clear, and one Undo for the whole change; each change is checked in the database. Part 2 runs the page's own rules
(src/clark/page/src/edit/projectsBulk.js, bundled by the pinned esbuild) in Chrome with a fake API for Asking on and off and the read folders, which have no route in the demo server.
Chrome is required: this test fails, never skips, without it."""
import json
import sqlite3
import unittest

from _paths import SRC

from clark import page, theme
import _testpage as testpage
from test_projects_overview_ui_1299 import Base, Rig, calm, address
from test_server import chrome
from test_work_items import bundled

LOGIC = SRC / "clark" / "page" / "src" / "edit" / "projectsBulk.js"
WIDTHS = (1400, 900)
COPY_COLUMNS = ("brand", "review_days", "read folders")


def table(db):
    """The projects as they are in the database now, read on a connection of the caller's own thread."""
    con = sqlite3.connect(db)
    try:
        return con.execute("SELECT code, name, brand, review_after_days FROM projects ORDER BY code").fetchall()
    finally:
        con.close()


class Live:
    """The overview's read, from the demo database as it is now."""

    def __init__(self, db):
        self.db = db

    def read(self):
        rows = []
        for code, name, brand, days in table(self.db):
            rows.append({"code": code, "name": name, "asking": False, "brand": brand, "brand_override": brand != "generic", "folders": 0, "review_days": days,
                         "review_override": days != 14, "client_folder": "Clients/" + code, "last_backup_days": 0, "attention": []})
        return 200, {"ok": True, "projects": rows, "attention_count": 0, "default_brand": "generic", "default_review_days": 14}


class Bulk(Base):
    def setUp(self):
        css = theme.css("prototype-2.0")
        self.rig = Rig(self, saved=True, page_html=lambda: page.layer_theme(testpage.html(), css))
        con = self.rig.store.con
        cols = [r[1] for r in con.execute("PRAGMA table_info(projects)") if r[1] not in ("code", "name")]
        for code, name, days, brand in (("ABC", "Second Programme", 30, "acme"), ("CDE", "Third Programme", 7, "generic")):
            con.execute(f"INSERT INTO projects (code, name, {', '.join(cols)}) SELECT ?, ?, {', '.join(cols)} FROM projects WHERE code = 'PUB'", (code, name))
            con.execute("UPDATE projects SET review_after_days = ?, brand = ? WHERE code = ?", (days, brand, code))
        con.commit()
        self.rig.httpd.projects = lambda archived=False: [{"code": c, "name": n, "open": 0} for c, n, _, _ in table(self.rig.db)]
        self.rig.httpd.projects_overview = Live(self.rig.db)

    def stored(self):
        return {c: (b, d) for c, _, b, d in table(self.rig.db)}

    def open_overview(self, p, w, mode):
        p.width(w)
        calm(p, mode)
        p.js(f"location.hash = '{address('projects')}'")
        p.until("!!document.querySelector('#projects-overview .ov-table tbody tr:nth-child(3)')", "the overview drew three rows")

    def tick(self, p, *codes):
        for c in codes:
            p.js(f"document.querySelector('tr[data-ov-project={c}] input[data-ov-select]').click()")

    def said(self, p):
        return p.js("(document.querySelector('.toast') || {}).innerText || ''")

    def test_bulk_bar_apply_copy_and_one_undo(self):
        """AP1: the bar's words, Apply of Review days, Use defaults, Copy of settings from a project (brand and review days here), Clear, and one Undo for the whole change,
        at 1400 and 900, light and dark; Asking on/off and the read folders in part 2."""
        start = self.stored()
        self.assertEqual(start, {"ABC": ("acme", 30), "CDE": ("generic", 7), "PUB": ("generic", 14)})
        for w in WIDTHS:
            for mode in ("light", "dark"):
                with self.subTest(width=w, mode=mode), chrome() as cdp:
                    p = self.page(cdp)
                    self.open_overview(p, w, mode)
                    self.assertFalse(p.js("!!document.querySelector('#ov-bulk')"), "nothing ticked: no bar")
                    self.tick(p, "ABC", "CDE")
                    p.until("!!document.querySelector('#ov-bulk')", "the bar drew")
                    self.assertEqual(p.js("document.querySelector('#ov-bulk [data-bulk=count]').textContent"), "2 selected")
                    self.assertEqual(p.js("[...document.querySelectorAll('#ov-bulk [data-bulk-days] option')].map(o => o.textContent)"), ["7", "14", "30", "60"])
                    self.assertEqual(p.js("[...document.querySelectorAll('#ov-bulk button')].map(b => b.textContent)"),
                                     ["Asking on", "Asking off", "Apply", "Use defaults", "Copy", "Clear"])
                    self.assertEqual(p.js("document.querySelector('#ov-bulk [data-bulk-copy-from]').getAttribute('aria-label')"), "Copy settings from")
                    self.assertEqual(p.js("document.querySelector('#ov-bulk [data-bulk=asking-hint]').textContent"), "Asking is one switch for all projects on this computer.")
                    # Apply Review days 60
                    p.js("(() => { const s = document.querySelector('#ov-bulk [data-bulk-days]'); s.value = '60'; s.dispatchEvent(new Event('change', {bubbles: true})); })()")
                    p.js("document.querySelector('#ov-bulk [data-bulk=apply]').click()")
                    p.until("document.querySelector('.toast') && document.querySelector('.toast').innerText.includes('Changed 2 projects.')", "Changed 2 projects.")
                    self.assertEqual(self.stored(), {"ABC": ("acme", 60), "CDE": ("generic", 60), "PUB": ("generic", 14)})
                    p.js("document.querySelector('.toast button').click()")      # one Undo
                    p.until("document.querySelector('.toast') && document.querySelector('.toast').innerText.includes('Undone.')", "Undone.")
                    self.assertEqual(self.stored(), start, "one Undo put both back")
                    # Use defaults: Review days 14 and the clark default brand
                    p.until("!!document.querySelector('#ov-bulk')", "the bar stays after an Undo")
                    p.js("document.querySelector('#ov-bulk [data-bulk=defaults]').click()")
                    p.until("document.querySelector('.toast') && document.querySelector('.toast').innerText.includes('Changed 2 projects.')", "defaults applied")
                    self.assertEqual(self.stored(), {"ABC": ("generic", 14), "CDE": ("generic", 14), "PUB": ("generic", 14)})
                    p.js("document.querySelector('.toast button').click()")
                    p.until("document.querySelector('.toast').innerText.includes('Undone.')", "Undone.")
                    self.assertEqual(self.stored(), start, "Undo of the defaults")
                    # Copy settings from PUB (review 14, brand generic) onto ABC and CDE
                    p.js("(() => { const s = document.querySelector('#ov-bulk [data-bulk-copy-from]'); s.value = 'PUB'; s.dispatchEvent(new Event('change', {bubbles: true})); })()")
                    p.until("!document.querySelector('#ov-bulk [data-bulk=copy]').disabled", "Copy is on once a project is chosen")
                    p.js("document.querySelector('#ov-bulk [data-bulk=copy]').click()")
                    p.until("document.querySelector('.toast') && document.querySelector('.toast').innerText.includes('Changed 2 projects.')", "copied")
                    self.assertEqual(self.stored(), {"ABC": ("generic", 14), "CDE": ("generic", 14), "PUB": ("generic", 14)})
                    p.js("document.querySelector('.toast button').click()")
                    p.until("document.querySelector('.toast').innerText.includes('Undone.')", "Undone.")
                    self.assertEqual(self.stored(), start, "Undo of the copy")
                    # Clear
                    p.js("document.querySelector('#ov-bulk [data-bulk=clear]').click()")
                    p.until("!document.querySelector('#ov-bulk')", "Clear drops the bar")
                    self.assertEqual(p.js("document.querySelectorAll('input[data-ov-select]:checked').length"), 0)
                    self.assertEqual(self.stored(), start)

    def test_bulk_bar_apply_copy_and_one_undo_rules(self):
        """Part 2 of AP1: the page's rules with a fake API: Asking on/off, Asking is one step that counts no project, Copy moves brand, review days and read folders and leaves Asking alone, one Undo takes back every step."""
        script = (bundled(LOGIC, "PB") + ";\n(async () => {" + """
          const log = [], rows = [
            { code: "SRC", asking: true, brand: "generic", review_days: 30, folders: 2 },
            { code: "AAA", asking: false, brand: "acme", review_days: 14, folders: 0 },
            { code: "BBB", asking: false, brand: "generic", review_days: 30, folders: 1 }];
          const have = { SRC: ["/a", "/b"], AAA: [], BBB: ["/a"] };
          const api = {
            change: async (code, f) => { log.push(["change", code, f]); return { step: log.length }; },
            setAsking: async (on) => { log.push(["asking", on]); return { step: log.length }; },
            foldersOf: async (code) => have[code],
            addFolder: async (code, path) => { log.push(["folder", code, path]); return { step: log.length }; },
            undo: async (s) => { log.push(["undo", s.kind, s.code || ""]); },
          };
          const on = await PB.runBulk(api, { kind: "asking", on: true }, rows, ["AAA", "BBB"]);
          const copy = await PB.runBulk(api, { kind: "copy", from: "SRC" }, rows, ["AAA", "BBB"]);
          await PB.undoBulk(api, copy.steps);
          const off = await PB.runBulk(api, { kind: "asking", on: false }, rows, ["SRC"]);
          const askLog = log.filter((e) => e[0] === "asking").length;
          const copyOnly = await PB.runBulk(api, { kind: "copy", from: "SRC" }, [{ ...rows[0] }, { ...rows[1], brand: "generic", review_days: 30 }], ["AAA"]);
          const none = await PB.runBulk(api, { kind: "days", days: 30 }, rows, ["BBB"]);
          return JSON.stringify({ on: [on.changed, on.steps.length], copy: [copy.changed, copy.steps.length], none: [none.changed, none.steps.length],
            all: [on.all, copy.all, off.all, off.changed, askLog], copyOnly: [copyOnly.changed, copyOnly.all, copyOnly.steps.length],
            askWords: [PB.WORDS.asking_all, PB.WORDS.asking_hint],
            words: [PB.changedWords(1), PB.changedWords(2), PB.selectedWords(3)], log });
        })()""")
        with chrome() as cdp:
            from test_work_items import page_target
            sid = page_target(cdp)
            res = cdp.call("Runtime.evaluate", {"expression": script, "returnByValue": True, "awaitPromise": True}, sid)
            self.assertNotIn("exceptionDetails", res, res)
            out = json.loads(res["result"]["value"])
        self.assertEqual(out["words"], ["Changed 1 project.", "Changed 2 projects.", "3 selected"])
        self.assertEqual(out["on"], [0, 1], "Asking on: one step for the computer, no per-project count")
        self.assertEqual(out["all"][:4], [True, False, True, 0], "only the Asking button answers 'all'; Copy never does; Asking counts no project")
        self.assertEqual(out["askWords"], ["Changed for all projects.", "Asking is one switch for all projects on this computer."])
        self.assertNotIn(out["askWords"][0], out["words"], "the Asking toast is not 'Changed 2 projects.'")
        self.assertEqual(out["all"][4], 2, "setAsking ran for the two Asking buttons only (not for Copy from SRC whose Asking differs)")
        self.assertEqual(out["copyOnly"][1:], [False, out["copyOnly"][2]], "Copy: no 'all'")
        log = out["log"]
        self.assertIn(["change", "AAA", {"brand": "generic", "review_after_days": 30}], log, "brand and review days copied to AAA in one change")
        self.assertIn(["folder", "BBB", "/b"], log, "BBB had /a already: only /b is added")
        self.assertIn(["folder", "AAA", "/a"], log)
        self.assertIn(["folder", "AAA", "/b"], log)
        self.assertEqual(out["copy"][0], 2, "two projects changed")
        self.assertEqual(sum(1 for e in log if e[0] == "undo"), out["copy"][1], "one Undo takes back every step")
        self.assertEqual(out["none"], [0, 0], "BBB already has 30: nothing changed, no step")


if __name__ == "__main__":
    unittest.main()
