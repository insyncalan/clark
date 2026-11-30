"""Row 1764 (step 1 of 1535): one list of every preference clark keeps, and a scan that fails when a key is not in it.

Run: python3 tests/test_preferences_1535.py
The scan reads the page's source (src/clark/page/src) for browser storage keys and the Python (src/clark) for data-folder files and
settings.json keys, and compares them with clark.preferences.ENTRIES. A key that is in neither the list nor NOT_PREFERENCES fails.
"""
import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "dev" / "tools"))

import build_page  # noqa: E402
import esbuild  # noqa: E402
from clark import preference_file, preferences  # noqa: E402

PAGE = ROOT / "src" / "clark" / "page" / "src"
PYTHON = ROOT / "src" / "clark"
DOC = ROOT / "dev" / "preferences-registry.md"

# Every key of audit tables 1, 2 and 3 in ticket 1535 (read 29-11-2026), by the name the registry gives it.
AUDIT_DB = ["clark.db/app_settings", "clark.db/projects", "clark.db/report_sections", "clark.db/glance_tiles",
            "clark.db/report_hidden", "clark.db/source_folders", "clark.db/saved_views"]
AUDIT_FILES = ["settings.json", "ask_folders_all.json", "ask-commands/", "clark-brand.json", "brand-last.json", "brand-backups/",
               "excel-export-state.json"]
AUDIT_BROWSER = ["clark.appearance", "clark.density", "clark.motion", "clark.single-keys", "clark.welcome", "clark.lastProject",
                 "clark.peekWidth", "clark.askWidth", "clark.work.v1", "clark.cols.show.<table>.<project>", "clark.fviews",
                 "clark.forder", "clark.fcore", "clark.tlZoom.<place>", "clark.tlScale.<place>", "clark.msv.<place>",
                 "clark.msDet.<place>", "clark.msAll.<place>", "clark.msp.view", "clark.ucAll", "clark.recentTemplates",
                 "clark.dragHintSeen", "clark.import.sheets", "clark.askChats.<project>", "clark.reader.name", "clark.reader.look"]

# The settings.json keys named in the audit (profile, backups, ask clark).
AUDIT_SETTINGS_KEYS = ["backups_kept", "backup_copy_folder", "profile_name", "profile_email", "profile_alias", "ai_model",
                       "ai_claude_off", "ai_chatgpt_on", "ai_accepted"]

QUOTED = re.compile(r"""["'`](clark[.-][A-Za-z0-9_.\-]*(?:\$\{[^}]*\}[A-Za-z0-9_.\-]*)*)["'`]""")
WRAPPED = re.compile(r"""\b(?:recall|remember|forget)\(\s*(["'`][^"'`]*["'`]|[A-Za-z_]\w*)""")
LITERAL = re.compile(r"""`([^`]*)`|"([^"]*)"|'([^']*)'""")
STORE_WORDS = re.compile(r"Storage|getItem|setItem|removeItem|KEY|CARRIED|STORE")
FILE_NAME = re.compile(r"[A-Za-z0-9_.\-]+\.json")
SETTING_KEY = re.compile(r"[a-z]+(?:_[a-z]+)*")


def _clean(text):
    """A key as the registry spells it: `${anything}` becomes <x>, and a name that ends in a dot gets <x> (a prefix)."""
    text = re.sub(r"\$\{[^}]*\}", "<x>", text)
    return text + "<x>" if text.endswith(".") else text


def page_keys(source, rel):
    """Every browser storage key `source` (the text of a page source file) names: 'clark.' and 'clark-' text, and the first
    argument of recall, remember and forget (logic/remember.js adds 'clark.') in a file that imports it."""
    if rel.endswith("remember.js"):
        return set()
    found = set()
    for line in source.splitlines():
        for m in QUOTED.finditer(line):
            if m.group(1).startswith("clark.") or STORE_WORDS.search(line):      # "clark-..." alone is also an element id
                found.add(_clean(m.group(1)))
    if "remember.js" not in source:
        return found
    for m in WRAPPED.finditer(source):
        arg = m.group(1)
        if arg[0] in "\"'`":
            found.add("clark." + _clean(arg[1:-1]))
            continue
        for line in source.splitlines():
            if re.search(r"\b(?:const|let)\s+" + arg + r"\s*=", line):
                lit = LITERAL.search(line.split("=", 1)[1])
                if lit:
                    found.add("clark." + _clean(next(g for g in lit.groups() if g is not None)))
    return found


def python_keys(source, rel):
    """Data-folder files ('x.json' text) and, in settings.py, the settings.json keys (module-level UPPER = "snake_case")."""
    tree = ast.parse(source)
    found = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and FILE_NAME.fullmatch(n.value)}
    if Path(rel).name == "settings.py":
        for node in tree.body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                    and node.targets[0].id.isupper() and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
                    and SETTING_KEY.fullmatch(node.value.value)):
                found.add("settings.json:" + node.value.value)
    return found


def _shape(key):
    return re.sub(r"<[^>]*>", "<>", key)


def unregistered(found):
    """What `found` holds that is neither a registered preference nor listed as not a preference."""
    known = {_shape(k) for k in preferences.keys()} | {_shape(k) for k in preferences.NOT_PREFERENCES}
    return sorted(k for k in found if _shape(k) not in known)


def scan_tree():
    found = set()
    for path in sorted(PAGE.rglob("*")):
        if path.suffix in (".js", ".jsx") and "node_modules" not in path.parts:
            found |= page_keys(path.read_text(encoding="utf-8"), path.as_posix())
    for path in sorted(PYTHON.rglob("*.py")):
        found |= python_keys(path.read_text(encoding="utf-8"), path.as_posix())
    return found


class Registry(unittest.TestCase):
    def test_registry_holds_every_audit_key(self):
        have = {_shape(k) for k in preferences.keys()}
        want = AUDIT_DB + AUDIT_FILES + AUDIT_BROWSER + ["settings.json:" + k for k in AUDIT_SETTINGS_KEYS]
        self.assertEqual([k for k in want if _shape(k) not in have], [])
        self.assertEqual(len(AUDIT_DB), 7)
        self.assertEqual(len(AUDIT_FILES), 7)

    def test_unregistered_key_fails_build(self):
        self.assertEqual(unregistered(page_keys('localStorage.setItem("clark.brandNewThing", "1");', "x.js")), ["clark.brandNewThing"])
        self.assertEqual(unregistered(page_keys('import { remember } from "./remember.js";\nremember("brandNewOne", 1);', "x.js")),
                         ["clark.brandNewOne"])
        self.assertEqual(unregistered(page_keys('const KEY = "clark.peekWidth"; localStorage.getItem(KEY);', "x.js")), [])
        self.assertEqual(unregistered(page_keys('import { recall } from "./remember.js";\nconst keyOf = (t) => `cols.${t}`;\nrecall(keyOf(t), 1);', "x.js")),
                         [])

    def test_unregistered_python_setting_fails_build(self):
        self.assertEqual(unregistered(python_keys('NEW = "brand_new.json"\n', "x.py")), ["brand_new.json"])
        self.assertEqual(unregistered(python_keys('NEW_SETTING = "brand_new_setting"\n', "settings.py")), ["settings.json:brand_new_setting"])
        self.assertEqual(unregistered(python_keys('NEW_SETTING = "brand_new_setting"\n', "other.py")), [])
        self.assertEqual(unregistered(python_keys('FILE = "settings.json"\nBACKUPS_KEPT = "backups_kept"\n', "settings.py")), [])

    def test_registry_entries_state_scope(self):
        self.assertEqual(set(preferences.SCOPES), {"per project", "app", "this browser"})
        self.assertEqual([e.key for e in preferences.ENTRIES if e.scope not in preferences.SCOPES], [])
        self.assertEqual({e.scope for e in preferences.ENTRIES}, set(preferences.SCOPES))

    def test_registry_entries_state_all_fields(self):
        for e in preferences.ENTRIES:
            for name in ("key", "place", "scope", "default", "shape", "version", "migration"):
                value = getattr(e, name)
                self.assertTrue(isinstance(value, str) and value.strip(), f"{e.key}: {name} is empty")

    def test_registry_has_no_duplicate_key(self):
        keys = [e.key for e in preferences.ENTRIES]
        self.assertEqual(sorted(k for k in set(keys) if keys.count(k) > 1), [])
        shapes = [_shape(k) for k in keys]
        self.assertEqual(sorted(k for k in set(shapes) if shapes.count(k) > 1), [])
        self.assertEqual(sorted(set(preferences.NOT_PREFERENCES) & set(keys)), [])

    def test_registry_document_matches_code(self):
        self.assertEqual(DOC.read_text(encoding="utf-8"), preferences.document())

    def test_reader_keys_registered_this_browser(self):
        for key in ("clark.reader.name", "clark.reader.look"):
            self.assertEqual([e.scope for e in preferences.ENTRIES if e.key == key], ["this browser"])

    def test_scan_clean_on_current_tree(self):
        found = scan_tree()
        self.assertGreater(len(found), 40)
        self.assertEqual(unregistered(found), [])


ENTRY = ROOT / "tests" / "fixtures" / "prefs_node.js"
_BUNDLE = {}
# A browser store that holds `store` (a dict) in node, and prints what it holds afterwards with the probe's result.
PRELUDE = """
const __m = %s; globalThis.window = { localStorage: { getItem: (k) => (k in __m ? __m[k] : null), setItem: (k, v) => { __m[k] = String(v); },
  removeItem: (k) => { delete __m[k]; } } };
"""


def run_node(store, probe):
    """Run `probe` (JS using Q.board, Q.cols, Q.client, Q.remember) against a store; gives (result, store afterwards)."""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("no node")
    with tempfile.TemporaryDirectory() as tmp:
        if "code" not in _BUNDLE:
            out = Path(tmp) / "p.js"
            done = esbuild.run(["--bundle", "--format=iife", "--global-name=Q", "--target=es2020", "--charset=utf8", "--tsconfig-raw={}",
                                *build_page.preact_flags(), f"--alias:@src={ROOT / 'src' / 'clark' / 'page' / 'src'}", str(ENTRY), f"--outfile={out}"],
                               cwd=tmp, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr
            _BUNDLE["code"] = out.read_text(encoding="utf-8")
        script = Path(tmp) / "probe.js"
        script.write_text(PRELUDE % json.dumps(store) + _BUNDLE["code"] + ";\nconst __r = (" + probe + ");\nconsole.log(JSON.stringify([__r, __m]));", encoding="utf-8")
        done = subprocess.run([node, str(script)], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        result, after = json.loads(done.stdout)
        return result, after



class Guards1535(unittest.TestCase):
    """Step 2 guards: today's readers and writers keep a value of the current version, so no stored value is lost by the step-2 change."""

    def test_current_version_choice_is_recalled(self):
        text = json.dumps({"v": 1, "type": "all", "mode": "open", "filters": {}, "not": {}, "group": "owner"})
        r, after = run_node({"clark.work.P1": text}, 'Q.client.recall(Q.client.load("P1"), [], "2026-01-01") !== null')
        self.assertTrue(r)
        self.assertEqual(after["clark.work.P1"], text)

    def test_save_same_version_overwrites(self):
        old = json.dumps({"v": 1, "group": "status"})
        r, after = run_node({"clark.work.P1": old}, 'Q.client.save("P1", Q.client.remember({type: "all", mode: "open", filters: {}, not: {}}, "owner"))')
        self.assertEqual(json.loads(after["clark.work.P1"])["group"], "owner")

    def test_board_known_state_round_trips(self):
        stored = {"clark.work.v1": json.dumps({"P1": {"view": "board", "group": "owner", "order": {"owner": ["a", "b"]}, "widths": {"owner": {"a": 300}}}, "P2": {"view": "table"}})}
        r, after = run_node(stored, 'Q.board.writeState("P1", { lane: null }).state')
        self.assertEqual((r["view"], r["group"], r["order"], r["widths"]), ("board", "owner", {"owner": ["a", "b"]}, {"owner": {"a": 300}}))
        work = json.loads(after["clark.work.v1"])
        self.assertEqual(work["P2"], {"view": "table"})          # another project is untouched
        self.assertEqual(work["P1"]["order"], {"owner": ["a", "b"]})

    def test_known_column_choice_round_trips(self):
        stored = {"clark.cols.show.work.P1": json.dumps(["item", "status", "owner"])}
        r, after = run_node(stored, 'Q.cols.writeChoice("work", "P1", Q.cols.readChoice("work", "P1"))')
        self.assertEqual(json.loads(after["clark.cols.show.work.P1"]), ["status", "item", "owner"])

    def test_standard_choice_is_still_taken_away(self):
        stored = {"clark.cols.show.work.P1": json.dumps(["item", "status", "owner"])}
        _, after = run_node(stored, 'Q.cols.writeChoice("work", "P1", Q.cols.standardIds("work"))')
        self.assertNotIn("clark.cols.show.work.P1", after)

    def test_remember_forget_touch_only_their_key(self):
        stored = {"clark.peekWidth": "480", "clark.other": "1"}
        _, after = run_node(stored, 'Q.remember.remember("x", 1), Q.remember.forget("x")')
        self.assertEqual(after, stored)

    def test_unreadable_text_gives_defaults(self):
        r, _ = run_node({"clark.work.P1": "{nope", "clark.work.v1": "[1"}, '[Q.client.recall(Q.client.load("P1"), [], "2026-01-01"), Q.board.readState("P1").group]')
        self.assertEqual(r, [None, "workstream"])


class Migration1535(unittest.TestCase):
    def test_old_version_value_migrated(self):
        """AP4: a published page's choice from an older version is carried forward by its step, not dropped; a newer one is left alone."""
        probe = """(() => {
          const steps = { 0: (o) => ({ ...o, group: o.oldGroup }) };
          const got = Q.client.migrate({ v: 0, oldGroup: "owner", type: "all" }, 1, steps);
          const none = Q.client.migrate({ v: 0, group: "owner" }, 1, {});
          const future = Q.client.migrate({ v: 9 }, 1, steps);
          const twice = Q.client.migrate({ v: 0, a: 1 }, 2, { 0: (o) => ({ ...o, b: 2 }), 1: (o) => ({ ...o, c: o.b + 1 }) });
          return { got, none, future, twice };
        })()"""
        r, _ = run_node({}, probe)
        self.assertEqual(r["got"], {"v": 1, "oldGroup": "owner", "group": "owner", "type": "all"})
        self.assertEqual(r["none"], {"v": 1, "group": "owner"})      # no step: carried as it is, nothing dropped
        self.assertIsNone(r["future"])
        self.assertEqual(r["twice"], {"v": 2, "a": 1, "b": 2, "c": 3})

    def test_old_version_text_is_recalled_not_dropped(self):
        """AP4: the page's recall reads a stored choice of an older version (v 0) instead of giving nothing."""
        text = json.dumps({"v": 0, "type": "all", "mode": "open", "filters": {}, "not": {}, "group": "owner"})
        r, after = run_node({"clark.work.P1": text}, 'Q.client.recall(Q.client.load("P1"), [], "2026-01-01")')
        self.assertIsNotNone(r)
        self.assertEqual(r["group"], "owner")
        self.assertEqual(after["clark.work.P1"], text)           # reading changes nothing
        r, _ = run_node({"clark.work.P1": json.dumps({"v": 9, "group": "owner"})}, 'Q.client.recall(Q.client.load("P1"), [], "2026-01-01")')
        self.assertIsNone(r)                                     # a newer version is not ours to read

    def test_newer_version_is_not_overwritten_by_save(self):
        """AP4: after a roll back, the page does not overwrite what a newer release kept."""
        newer = json.dumps({"v": 7, "keep": "me"})
        r, after = run_node({"clark.work.P1": newer}, 'Q.client.save("P1", Q.client.remember({type: "all", mode: "open", filters: {}, not: {}}, "workstream"))')
        self.assertEqual(after["clark.work.P1"], newer)
        r, after = run_node({"clark.work.P1": json.dumps({"v": 1})}, 'Q.client.save("P1", Q.client.remember({type: "all", mode: "open", filters: {}, not: {}}, "workstream"))')
        self.assertEqual(json.loads(after["clark.work.P1"])["v"], 1)
        self.assertIn("group", json.loads(after["clark.work.P1"]))

    def test_unknown_key_survives(self):
        """AP5: an unknown or retired key and an unknown field survive every write the page makes."""
        stored = {"clark.future.thing": "x", "clark.work.v1": json.dumps({"P1": {"view": "board", "later": {"a": 1}, "order": {"retiredGroup": ["a", "b"]}, "widths": {}}, "OLD": {"view": "table"}})}
        probe = """(() => {
          Q.remember.remember("peekless", 1); Q.remember.forget("peekless");
          Q.board.writeState("P1", { group: "owner" });
          Q.cols.writeChoice("work", "P1", ["item", "status", "owner"]);
          return Q.board.readState("P1").group;
        })()"""
        r, after = run_node(stored, probe)
        self.assertEqual(r, "owner")
        self.assertEqual(after["clark.future.thing"], "x")
        work = json.loads(after["clark.work.v1"])
        self.assertEqual(work["OLD"], {"view": "table"})
        self.assertEqual(work["P1"]["later"], {"a": 1})
        self.assertEqual(work["P1"]["order"]["retiredGroup"], ["a", "b"])
        self.assertEqual(work["P1"]["group"], "owner")
        self.assertEqual(work["P1"]["view"], "board")

    def test_unknown_column_id_survives(self):
        """AP6: an unknown column id stays in the kept choice (hidden, not drawn) when the person changes columns."""
        stored = {"clark.cols.show.work.P1": json.dumps(["item", "status", "retired_col", "owner"])}
        probe = """(() => {
          const before = Q.cols.readChoice("work", "P1");
          Q.cols.writeChoice("work", "P1", Q.cols.toggled("work", before, "due"));
          return { before, after: Q.cols.readChoice("work", "P1") };
        })()"""
        r, after = run_node(stored, probe)
        self.assertNotIn("retired_col", r["before"])
        self.assertNotIn("retired_col", r["after"])
        self.assertIn("due", r["after"])
        self.assertIn("retired_col", json.loads(after["clark.cols.show.work.P1"]))
        # picking the standard set again keeps the unknown id too (the key is not taken away)
        probe2 = 'Q.cols.writeChoice("work", "P1", Q.cols.standardIds("work"))'
        _, after2 = run_node(stored, probe2)
        self.assertIn("retired_col", json.loads(after2["clark.cols.show.work.P1"]))

    def test_changed_default_keeps_set_value(self):
        """AP7: when a release changes a default (the standard columns, the board's group), what a person set is read back unchanged."""
        stored = {"clark.cols.show.work.P1": json.dumps(["item", "status", "owner"]),
                  "clark.work.v1": json.dumps({"P1": {"view": "board", "group": "owner"}})}
        probe = """(() => {
          Q.cols.TABLE_COLUMNS.work.find((c) => c.id === "labels").standard = true;      // a release makes Labels standard
          Q.board.DEFAULT_STATE.group = "status"; Q.board.DEFAULT_STATE.view = "board";  // and changes the board's defaults
          return { cols: Q.cols.readChoice("work", "P1"), st: Q.board.readState("P1"), other: Q.cols.readChoice("work", "P2") };
        })()"""
        r, after = run_node(stored, probe)
        self.assertEqual(r["cols"], ["status", "item", "owner"])
        self.assertEqual((r["st"]["view"], r["st"]["group"]), ("board", "owner"))
        self.assertIn("labels", r["other"])                 # a person who never set it gets the new default
        self.assertEqual(after, stored)                     # reading changes nothing



# ===== Step 3 (row 1769): the choices kept in the data folder too (preferences.json, /api/preferences, stores/prefsSync.js) =====
SYNC_ENTRY = ROOT / "tests" / "fixtures" / "prefs_sync_node.js"
_SYNC = {}
STORE_JS = """
const mk = (init) => { const m = { ...init }; return { m, get length() { return Object.keys(m).length; }, key: (i) => Object.keys(m)[i] ?? null,
  getItem: (k) => (k in m ? m[k] : null), setItem: (k, v) => { m[k] = String(v); }, removeItem: (k) => { delete m[k]; } }; };
const blocked = () => { const f = () => { throw new Error("blocked"); }; return { get length() { f(); }, key: f, getItem: f, setItem: f, removeItem: f }; };
"""
# A page in node: two Storage objects of one class (the browser's local and session stores), a document with the page's data blocks, fetch and timers recorded.
PAGE_JS = """
const __m = %s; const __s = {}; const __calls = []; const __timers = [];
class Storage { constructor(m) { this.m = m; } getItem(k) { return k in this.m ? this.m[k] : null; } setItem(k, v) { this.m[k] = String(v); } removeItem(k) { delete this.m[k]; }
  get length() { return Object.keys(this.m).length; } key(i) { return Object.keys(this.m)[i] ?? null; } }
const __ls = new Storage(__m); const __ss = new Storage(__s);
const __blocks = { "clark-prefs": JSON.stringify(%s), "clark-boot": JSON.stringify({ token: "test-run-value" }) };
globalThis.document = { readyState: "complete", getElementById: (id) => (id in __blocks ? { textContent: __blocks[id] } : null), addEventListener() {} };
globalThis.window = { document, Storage, localStorage: __ls, setTimeout: (f) => { __timers.push(f); return 1; }, addEventListener() {},
  fetch: async (u, o) => { __calls.push(JSON.parse(o.body)); return { ok: true }; } };
const __tick = () => new Promise((r) => setTimeout(r, 20));
const __fire = async () => { __timers.splice(0).forEach((f) => f()); await __tick(); };
"""


def sync_run(prelude, probe):
    """Bundle the page's sync (and remember.js) once, run `prelude` + the bundle + `probe` (an expression, or a promise) in node; the probe's value."""
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("no node")
    with tempfile.TemporaryDirectory() as tmp:
        if "code" not in _SYNC:
            out = Path(tmp) / "s.js"
            done = esbuild.run(["--bundle", "--format=iife", "--global-name=Q", "--target=es2020", "--charset=utf8", "--tsconfig-raw={}",
                                *build_page.preact_flags(), f"--alias:@src={PAGE}", str(SYNC_ENTRY), f"--outfile={out}"],
                               cwd=tmp, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr
            _SYNC["code"] = out.read_text(encoding="utf-8")
        script = Path(tmp) / "probe.js"
        script.write_text(prelude + _SYNC["code"] + ";\nPromise.resolve(" + probe + ").then((r) => console.log(JSON.stringify(r)));", encoding="utf-8")
        done = subprocess.run([node, str(script)], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)


def iife(body):
    return "(() => {" + STORE_JS + body + "})()"


def probe_in(body):
    """A probe that has the store helpers (mk, blocked) in front of `body` (statements ending in `return ...`)."""
    return sync_run("", iife(body))


CHOICES = {"clark.peekWidth": "512", "clark.askWidth": "640", "clark.work.v1": json.dumps({"P1": {"view": "board"}, "P2": {"view": "table"}}),
           "clark.cols.show.work.P1": json.dumps(["item", "owner"]), "clark.cols.show.work.P2": json.dumps(["item", "due"]),
           "clark.fviews": json.dumps({"P1": [{"id": "v1", "name": "Mine"}]}), "clark.askChats.P1": json.dumps([{"id": 1, "q": "Hello"}])}


class Folder1769(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    @property
    def prefs(self):
        return preference_file.Preferences(self.dir)       # the seam is stateless: it reads and writes the folder's file each time

    def disk(self):
        f = self.dir / "preferences.json"
        return f.read_bytes() if f.exists() else None

    def page_values(self):
        """The values a page is given, read from the real page route of a server on a port of its own: (port, the data block's object)."""
        import http.client
        from clark import server as sv
        httpd = sv.LocalServer((sv.HOST, 0), preferences=self.prefs)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (httpd.shutdown(), httpd.server_close()))
        conn = http.client.HTTPConnection(sv.HOST, httpd.server_port, timeout=10)
        try:
            conn.request("GET", "/", headers={"Host": f"127.0.0.1:{httpd.server_port}"})
            html = conn.getresponse().read().decode("utf-8")
        finally:
            conn.close()
        m = re.search(r'<script type="application/json" id="clark-prefs">(.*?)</script>', html)
        return httpd.server_port, (json.loads(m.group(1)) if m else None), html


class Step3Preferences1535(Folder1769):
    """Row 1769, the ten cases of step 3: a data guard each time a value could be lost."""

    def test_new_port_browser_profile_keeps_choices(self):
        """AP1: the choices of each project are in the data folder; a new port, a new browser and a new profile each start with an empty store and are given all of them (3 changes, same values)."""
        self.assertEqual(self.prefs.save({"set": CHOICES})[0], 200)
        seen = []
        for change in ("port", "browser", "profile"):
            port, doc, _ = self.page_values()                      # a server on a port of its own, the same data folder
            got = probe_in("const s = mk({}); Q.sync.hydrate(s, %s); return s.m;" % json.dumps(doc["values"]))      # an empty store: the new browser or profile
            seen.append((port, got))
            self.assertEqual(got, CHOICES, change)
        self.assertEqual(len({p for p, _ in seen}), 3)
        self.assertEqual(json.loads(seen[0][1]["clark.work.v1"])["P2"], {"view": "table"})       # each project keeps its own, by key
        self.assertEqual(self.prefs.path, self.dir / "preferences.json")              # the file is the data folder plus its name: no port, no host in it

    def test_blocked_store_draws_defaults(self):
        """AP2: with a blocked store nothing throws: nothing is hydrated, held or offered; the page's own reads give the fallback and its writes say they were not kept (0 errors)."""
        r = probe_in("""const s = blocked();
          return [Q.sync.hydrate(s, {"clark.peekWidth": "9"}), Q.sync.held(s), Q.sync.importBodies(s, {imported: false, limit: 100000})];""")
        self.assertEqual(r, [0, {}, []])
        prelude = "globalThis.window = { localStorage: { getItem() { throw new Error('x'); }, setItem() { throw new Error('x'); }, removeItem() { throw new Error('x'); } } };"
        self.assertEqual(sync_run(prelude, "[Q.remember.recall('peekWidth', 5), Q.remember.remember('peekWidth', 1), Q.remember.forget('peekWidth')]"), [5, False, False])
        # the page's start with a store whose very getter throws: the sync installs nothing and the page still loads (no throw, nothing sent)
        start = PAGE_JS % ("{}", json.dumps({"imported": False, "values": {"clark.peekWidth": "300"}})) + \
            "Object.defineProperty(globalThis.window, 'localStorage', { get() { throw new Error('blocked'); } });"
        self.assertEqual(sync_run(start, "__tick().then(() => __calls.length)"), 0)

    def test_import_once_is_idempotent(self):
        """AP3: the browser's old values go into the folder once; a second run (2 runs) changes 1 thing, then nothing."""
        old = {"clark.peekWidth": "480", "clark.fviews": "[1]"}
        before, after = probe_in("const s = mk(%s); return [Q.sync.importBodies(s, {imported: false, limit: 100000}), Q.sync.importBodies(s, {imported: true, limit: 100000})];" % json.dumps(old))
        self.assertEqual(before, [{"import": old}])
        self.assertEqual(after, [])                              # the folder has taken them: the page offers nothing
        self.assertEqual(self.prefs.save(before[0])[1]["values"], old)
        first = self.disk()
        self.assertEqual(self.prefs.save({"import": {"clark.peekWidth": "999"}})[1]["values"], old)      # a second offer changes nothing
        self.assertEqual(self.disk(), first)
        self.assertEqual(self.prefs.get()[1]["imported"], True)

    def test_import_never_overwrites_a_kept_value(self):
        """AP4: a value already in the folder wins over the browser's on the import (0 kept values replaced); a value the folder does not have is taken."""
        self.prefs.save({"set": {"clark.peekWidth": "300"}})
        got = self.prefs.save({"import": {"clark.peekWidth": "999", "clark.askWidth": "640"}})[1]["values"]
        self.assertEqual(got, {"clark.peekWidth": "300", "clark.askWidth": "640"})
        self.assertEqual(json.loads(self.disk())["values"]["clark.peekWidth"], "300")

    def test_a_file_that_cannot_be_read_is_never_replaced(self):
        """AP5: a preferences.json that is not JSON, not an object or not text is the same bytes after an import, a change, a removal and a reset (0 bytes changed)."""
        for bad in (b"{not json", b"[1, 2]", b"\xff\xfe\x00bad", b""):
            (self.dir / "preferences.json").write_bytes(bad)
            for req in ({"import": {"clark.peekWidth": "9"}}, {"set": {"clark.peekWidth": "9"}}, {"remove": ["clark.peekWidth"]}, {"reset": True}):
                status, _ = self.prefs.save(req)
                self.assertEqual(status, 400, (bad, req))
                self.assertEqual(self.disk(), bad, (bad, req))
            self.assertEqual(self.prefs.values()["values"], {})           # reading it for the page gives nothing and writes nothing
            self.assertEqual(self.disk(), bad)

    def test_a_big_import_is_cut_into_requests(self):
        """AP6: an import larger than the route's limit is sent as several requests, each within the limit; the first is the one-time import and no key is lost."""
        from clark import server as sv
        self.assertIn("/api/preferences", sv.ROUTE_BODY_LIMITS)            # the route's own limit mechanism
        stored = {f"clark.k{i}": "x" * 400 for i in range(40)}             # about 17 KB held, against a limit of 4000
        bodies = probe_in("const s = mk(%s); return Q.sync.importBodies(s, {imported: false, limit: 4000});" % json.dumps(stored))
        self.assertGreater(len(bodies), 1)
        self.assertEqual(list(bodies[0]), ["import"])
        self.assertTrue(all(list(b) == ["set"] for b in bodies[1:]))
        for b in bodies:
            self.assertLessEqual(len(json.dumps(b, separators=(",", ":")).encode()), 4000)
        for b in bodies:
            self.prefs.save(b)
        self.assertEqual(self.prefs.get()[1]["values"], stored)            # 0 keys lost
        self.assertEqual(sv.ROUTE_BODY_LIMITS["/api/preferences"], sv.BODY_LIMIT)

    def test_server_takes_the_data_folder_from_the_profile_seam(self):
        """The launcher gives no line for it: a server given the profile seam keeps the preferences in the same data folder; with neither it keeps none."""
        from clark import profile_settings, server as sv
        for given, want in ((profile_settings.Profile(self.dir), self.dir), (None, None)):
            httpd = sv.LocalServer((sv.HOST, 0), profile=given)
            self.addCleanup(httpd.server_close)
            self.assertEqual(None if httpd.preferences is None else httpd.preferences.data_dir, want)

    def test_one_value_over_the_limit_stays_in_the_browser_and_is_not_sent(self):
        """Ruling 06:28 29-11: a single value too big for one request stays in the browser byte for byte, is never sent or written to the file, and the other values are kept (0 errors)."""
        big = "B" * 6000 + "\u00e9\u4e2d"                               # alone larger than the limit of 2000 bytes
        small = {f"clark.k{i}": "y" * 300 for i in range(8)}
        stored = {**small, "clark.big": big}
        start = PAGE_JS % (json.dumps(stored), json.dumps({"imported": False, "values": {}, "limit": 2000}))
        probe = """(async () => {
          const errors = []; process.on("unhandledRejection", (e) => errors.push(String(e)));
          await __tick(); await __fire();
          return { calls: __calls, store: __m, errors };
        })()"""
        r = sync_run(start, probe)
        self.assertEqual(r["errors"], [])                                       # (d) nothing reaches the page
        self.assertEqual(r["store"]["clark.big"], big)                          # (a) still in the browser, byte for byte
        self.assertEqual(r["store"], stored)                                    # and nothing else removed
        self.assertTrue(r["calls"])
        for body in r["calls"]:
            self.assertNotIn("clark.big", json.dumps(body))                     # (b) in no request
            self.assertLessEqual(len(json.dumps(body, separators=(",", ":")).encode()), 2000)
            self.prefs.save(body)
        self.assertNotIn(b"clark.big", self.disk())                             # (b) not in the file
        self.assertEqual(self.prefs.get()[1]["values"], small)                  # (c) every other value kept

    def test_backup_and_restore_keep_preferences(self):
        """AP7: a backup puts preferences.json in the backups folder and in the copy folder (same bytes as the data folder's); a restore brings it back."""
        from test_store_migration import make_v1
        from clark import backup, settings
        db = make_v1(self.dir)
        copy_to = Path(tempfile.mkdtemp(prefix="clark-test-copy-"))
        self.addCleanup(shutil.rmtree, copy_to, True)
        (self.dir / settings.FILE).write_text(json.dumps({"backup_copy_folder": str(copy_to)}), encoding="utf-8")
        self.prefs.save({"set": CHOICES})
        made = backup.make(db, self.dir / "backups", [], tag="daily")
        for _ in range(100):
            if (copy_to / "preferences.json").exists():
                break
            time.sleep(0.05)
        for place in (self.dir / "backups", copy_to):
            self.assertEqual((place / "preferences.json").read_bytes(), self.disk(), place)
        (self.dir / "preferences.json").unlink()                 # the data folder lost it
        backup.restore_path(db, Path(made).name, self.dir / "backups", [])
        self.assertEqual(self.disk(), (self.dir / "backups" / "preferences.json").read_bytes())
        self.assertEqual(json.loads(self.disk())["values"], CHOICES)

    def test_restore_never_replaces_a_newer_file(self):
        """AP8: a restore leaves a preferences.json that is in the data folder alone (0 newer choices replaced)."""
        from test_store_migration import make_v1
        from clark import backup
        db = make_v1(self.dir)
        self.prefs.save({"set": CHOICES})
        made = backup.make(db, self.dir / "backups", [], tag="daily")
        self.prefs.save({"set": {"clark.peekWidth": "700"}})      # a newer choice, made after the backup
        newer = self.disk()
        self.assertNotEqual(newer, (self.dir / "backups" / "preferences.json").read_bytes())
        backup.restore_path(db, Path(made).name, self.dir / "backups", [])
        self.assertEqual(self.disk(), newer)
        (self.dir / "preferences.json").write_bytes(b"{not json")    # and an unreadable one is not replaced either
        backup.restore_path(db, Path(made).name, self.dir / "backups", [])
        self.assertEqual(self.disk(), b"{not json")

    def test_a_second_storage_object_is_never_synced(self):
        """AP9: a set or remove on another Storage object (the tab's session store) is not sent to the folder (0 keys of it); the real store still is."""
        start = PAGE_JS % ("{}", json.dumps({"imported": True, "values": {}, "limit": 100000}))
        probe = """(async () => {
          await __tick();
          __ss.setItem("clark.s", "1"); __ss.removeItem("clark.t");
          const queued = __timers.length; await __fire();
          const afterSession = JSON.parse(JSON.stringify(__calls));
          __ls.setItem("clark.x", "1"); await __fire();
          return { queued, afterSession, later: __calls.slice(afterSession.length) };
        })()"""
        r = sync_run(start, probe)
        self.assertEqual(r["queued"], 0)
        self.assertEqual(r["afterSession"], [])
        self.assertEqual(r["later"], [{"set": {"clark.x": "1"}}])

    def test_no_preference_content_leaves(self):
        """AP10: no value is logged, put in a backup's name or sent anywhere but this page; only the live page is given them, and a reader's keys never go (0 values in output)."""
        import logging
        sentinel = "SENTINEL-WIDTH-7731"
        records = []
        handler = logging.Handler()
        handler.emit = lambda r: records.append(r.getMessage())
        root = logging.getLogger()
        old = root.level
        root.addHandler(handler)
        root.setLevel(1)
        try:
            self.prefs.save({"set": {"clark.askWidth": sentinel}})
            self.prefs.get()
            self.prefs.save({"import": {"clark.peekWidth": sentinel}})
            from test_store_migration import make_v1
            from clark import backup
            backup.make(make_v1(self.dir), self.dir / "backups", [], tag="daily")
        finally:
            root.removeHandler(handler)
            root.setLevel(old)
        self.assertEqual([m for m in records if sentinel in m], [])
        src = ROOT / "src" / "clark"
        users = sorted(p.name for p in src.glob("*.py") if re.search(r"\bpreference_file\b", p.read_text(encoding="utf-8")))
        self.assertEqual(sorted(set(users) - {"backup.py", "preference_file.py", "preferences.py", "profile_settings.py", "server.py"}), [])      # not the publishers, the exports or the log
        imports = sorted(p.name for p in PAGE.rglob("*.js*") if "prefsSync" in p.read_text(encoding="utf-8") and p.name != "prefsSync.js")
        self.assertEqual(imports, ["main.jsx"])          # the live page only; a published page never loads it
        _, doc, html = self.page_values()
        self.assertIn(sentinel, json.dumps(doc))           # the live page is given its own values
        self.assertEqual(self.prefs.save({"set": {"clark.reader.name": "Reader One", "clark.x y": "no"}})[1]["values"], {"clark.askWidth": sentinel, "clark.peekWidth": sentinel})
        start = PAGE_JS % ("{}", json.dumps({"imported": True, "values": {}, "limit": 100000}))
        got = sync_run(start, "(async () => { await __tick(); __ls.setItem('clark.reader.name', 'Reader One'); await __fire(); return __calls; })()")
        self.assertEqual(got, [])                          # a reader key is never queued



if __name__ == "__main__":
    unittest.main()
