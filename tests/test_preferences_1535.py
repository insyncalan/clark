"""Row 1764 (step 1 of 1535): one list of every preference clark keeps, and a scan that fails when a key is not in it.

Run: python3 tests/test_preferences_1535.py
The scan reads the page's source (src/clark/page/src) for browser storage keys and the Python (src/clark) for data-folder files and
settings.json keys, and compares them with clark.preferences.ENTRIES. A key that is in neither the list nor NOT_PREFERENCES fails.
"""
import ast
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from clark import preferences  # noqa: E402

PAGE = ROOT / "src" / "clark" / "page" / "src"
PYTHON = ROOT / "src" / "clark"
DOC = ROOT / "docs" / "preferences-registry.md"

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


if __name__ == "__main__":
    unittest.main()
