"""Row 1535 step 4: the upgrade test and the release gate. A previous release's data, every preference away from its default, holds the same
values after an upgrade, a migration, a restart, a restore from a backup, and an update with a roll back; dev/RELEASING.md names the test as a
gate line; the Tests workflow runs it on a release branch."""
import json
import re
import shutil
import tempfile
import time
from pathlib import Path

from _paths import ROOT
import test_preferences_1535 as base
from clark import preferences

RELEASING = ROOT / "dev" / "RELEASING.md"
GATE_ID = "tests/test_preferences_upgrade_1535.py::test_every_preference_survives_each_path"
# What the PREVIOUS release held, written out by hand (not made by the code under test), every value away from its default.
# The browser held the `clark.` choices; the data folder held the files; the database held the rest.
PREV_BROWSER = {
    "clark.appearance": "dark", "clark.density": "compact", "clark.motion": "off", "clark.single-keys": "off", "clark.welcome": "done",
    "clark.lastProject": "ABC", "clark.peekWidth": "512", "clark.peek.details": "closed", "clark.askWidth": "640", "clark.helpTab": "shortcuts",
    "clark.notices-read": '["n1","n2"]', "clark.work.v1": '{"ABC":{"view":"board","group":"owner","collapsed":["done"]}}',
    "clark.cols.show.work.ABC": '["item","owner","due"]', "clark.cols.work": '{"item":240,"owner":120}', "clark.order.work": '["owner","item"]',
    "clark.fviews": '{"ABC":[{"id":"v1","name":"Mine"}]}', "clark.forder": '{"ABC":["v1","all"]}', "clark.fcore": '{"ABC":{"all":{"name":"Everything"}}}',
    "clark.tlZoom.ABC": "2", "clark.tlScale.ABC": "week", "clark.msv.ABC": "cal", "clark.msv.calv.ABC": "week", "clark.msDet.ABC": "closed",
    "clark.msAll.ABC": "true", "clark.msp.view": "move", "clark.ucAll": "true", "clark.ucPage": '{"ABC":{"page":2}}',
    "clark.recentTemplates": '["t1","t2"]', "clark.assignRecent.ABC": '["Sam","Alex"]', "clark.dragHintSeen": "true",
    "clark.import.sheets": '["Sheet2"]', "clark.askChats.ABC": '[{"id":1,"q":"Hello"}]', "clark.askChatsKeep": "50",
    "clark.work.ABC": '{"v":1,"group":"owner"}',
}
PREV_FILES = {
    "settings.json": json.dumps({"backups_kept": 30, "profile_name": "Sam Example", "profile_email": "sam@example.org", "profile_alias": "Sam",
                                 "notices_path": "/example/notices.json", "backup_copy_folder": "{COPY}", "ai_model": "model-two",
                                 "ai_claude_off": True, "ai_chatgpt_on": True, "ask_size_value": 100000, "ai_accepted": ["model-two"], "ai_claude_place": "~/.local/bin/claude", "ai_ready_passed": True}, indent=2) + "\n",
    "ask_folders_all.json": '["/example/shared/one", "/example/shared/two"]\n',
    "ask-commands/summary.json": '{"name": "summary", "text": "Summarise this week."}\n',
    "clark-brand.json": '{"id": "acme", "name": "Acme"}\n',
    "excel-export-state.json": '{"last": "2026-11-01", "rows": 12}\n',
    "brand-last.json": '{"brand": "acme", "undo": "2026-11-02"}\n',
    "brand-backups/acme/clark-brand.json": '{"id": "acme", "name": "Acme before"}\n',
    "diagnostics.json": '{"level": "debug", "since": "2026-11-03"}\n',
}
PREV_DB = """
UPDATE app_settings SET ask_enabled = 0, theme = 'cards', ask_instructions = 'Keep answers short.', ask_files = 0, ask_new_projects = 0;
UPDATE install_defaults SET review_days = 30, gantt_editor = 1, gantt_client = 1, gantt_name = 'Plan';
UPDATE connector_switches SET is_on = 1;
INSERT INTO projects (code, name) VALUES ('ABC', 'Example Programme');
UPDATE projects SET layout = 'spine', brand = 'acme', client_name = 'Example Client', review_after_days = 30, show_gantt_editor = 1,
  show_gantt_client = 1, gantt_tab_name = 'Plan', gantt_title = 'Our plan', gantt_hidden_columns = 'show,note', gantt_default_rows = 20,
  ask_instructions = 'Be brief.', ask_files_off = 1, ask_off = 1, column_orders = '{"work":["owner","item"]}', show_board_client = 1;
INSERT INTO report_sections (project, id, type, title, body, beside, hidden, sort_order) VALUES ('ABC', 's1', 'text', 'Notes', 'Hello', 1, 1, 7);
INSERT INTO glance_tiles (project, tile, hidden, outline, sort_order) VALUES ('ABC', 'risks', 1, 'R', 3);
INSERT INTO report_hidden (project, item_id) VALUES ('ABC', 'ABC-A-001');
INSERT INTO source_folders (project, path, sort_order, excluded, accepted) VALUES ('ABC', '/example/source', 4, '["old"]', 1);
INSERT INTO saved_views (project, name, spec, sort_order) VALUES ('ABC', 'Mine', '{"type":"all"}', 2);
INSERT INTO project_connectors (project_id, connector, off) VALUES ('ABC', 'mail', 0);
"""
DB_SNAPSHOT = {
    "app_settings": "SELECT ask_enabled, theme, ask_instructions, ask_files, ask_new_projects FROM app_settings",
    "install_defaults": "SELECT review_days, gantt_editor, gantt_client, gantt_name FROM install_defaults",
    "connector_switches": "SELECT connector, is_on FROM connector_switches ORDER BY connector",
    "projects": "SELECT layout, brand, client_name, review_after_days, show_gantt_editor, show_gantt_client, gantt_tab_name, gantt_title, "
                "gantt_hidden_columns, gantt_default_rows, ask_instructions, ask_files_off, ask_off, column_orders, show_board_client FROM projects",
    "report_sections": "SELECT project, id, type, title, body, beside, hidden, sort_order FROM report_sections",
    "glance_tiles": "SELECT project, tile, hidden, outline, sort_order FROM glance_tiles",
    "report_hidden": "SELECT project, item_id FROM report_hidden",
    "source_folders": "SELECT project, path, sort_order, excluded, accepted FROM source_folders",
    "saved_views": "SELECT project, name, spec, sort_order FROM saved_views",
    "project_connectors": "SELECT project_id, connector, off FROM project_connectors",
}
# the registry (preferences.ENTRIES) key -> the fixture name of its table
NOT_IN_FILE = {"clark.reader.name", "clark.reader.look", "clark.fline"}      # a reader's own browser, and the session-only line: never kept in the data folder
DB_PREFIX = "clark.db/"


def key_pattern(key):
    """A registry key as a pattern: a name in angle brackets stands for any value."""
    return re.compile("".join(".+" if part.startswith("<") else re.escape(part) for part in re.split(r"(<[^>]*>)", key)))


class UpgradeKeepsPreferences1535(base.Folder1769):
    """AP1 to AP3: a previous release's data, every preference away from its default, is the same after five paths."""

    def setUp(self):
        super().setUp()
        self.copy = Path(tempfile.mkdtemp(prefix="clark-test-copy-"))
        self.addCleanup(shutil.rmtree, self.copy, True)
        self.db = self.dir / "clark.db"

    def previous(self):
        """The previous release's data folder: its files and its database (made by the schema, then given the values; version 38, one behind)."""
        from clark.store import open_store, connect
        for rel, text in PREV_FILES.items():
            (self.dir / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.dir / rel).write_text(text.replace("{COPY}", str(self.copy)), encoding="utf-8")
        open_store(self.db, []).close()
        con = connect(self.db, existing=True)
        try:
            con.executescript(PREV_DB)
            con.execute("UPDATE meta SET v = '38' WHERE k = 'schema_version'")
            con.commit()
        finally:
            con.close()

    def files_now(self):
        return {str(p.relative_to(self.dir)): p.read_bytes() for p in sorted(self.dir.rglob("*"))
                if p.is_file() and p.relative_to(self.dir).parts[0] not in ("backups",) and p.name != "preferences.json" and not p.name.startswith("clark.db")}

    def db_now(self):
        import sqlite3
        con = sqlite3.connect(str(self.db))
        try:
            return {name: con.execute(q).fetchall() for name, q in DB_SNAPSHOT.items()}
        finally:
            con.close()

    def everything(self):
        return {"files": self.files_now(), "db": self.db_now(), "browser": self.prefs.get()[1]["values"]}

    def test_fixture_holds_every_registry_preference_away_from_default(self):
        """The fixture names each registry preference, and each value differs from what a new data folder holds."""
        for p in preferences.ENTRIES:
            if p.key in NOT_IN_FILE or p.key == "preferences.json":      # the last is the file the others are kept in
                continue
            if p.place.startswith(preferences._LS):
                self.assertTrue([k for k in PREV_BROWSER if key_pattern(p.key).fullmatch(k)], p.key)
            elif p.key.startswith("settings.json:"):
                self.assertIn(p.key.split(":", 1)[1], json.loads(PREV_FILES["settings.json"]), p.key)
            elif p.place.startswith(preferences._FILE):
                self.assertTrue([f for f in PREV_FILES if f.startswith(p.key.rstrip("/"))], p.key)
            else:
                self.assertTrue(p.key.startswith(DB_PREFIX) and p.key[len(DB_PREFIX):] in DB_SNAPSHOT, p.key)
        fresh = Path(tempfile.mkdtemp(prefix="clark-test-fresh-"))
        self.addCleanup(shutil.rmtree, fresh, True)
        from clark.store import open_store, connect
        import sqlite3
        open_store(fresh / "clark.db", []).close()
        con = connect(fresh / "clark.db", existing=True)
        con.execute("INSERT INTO projects (code, name) VALUES ('ABC', 'Example Programme')")
        con.commit()
        con.close()
        con = sqlite3.connect(str(fresh / "clark.db"))
        try:
            for name, q in DB_SNAPSHOT.items():
                self.assertNotEqual(con.execute(q).fetchall(), self.db_snapshot_fixture()[name], name)
        finally:
            con.close()
        self.assertEqual(self.prefs.get()[1]["values"], {})           # a new folder holds none of the browser keys

    def db_snapshot_fixture(self):
        """What the database fixture reads as, taken from a database of its own."""
        other = Path(tempfile.mkdtemp(prefix="clark-test-fixture-"))
        self.addCleanup(shutil.rmtree, other, True)
        from clark.store import open_store, connect
        import sqlite3
        open_store(other / "clark.db", []).close()
        con = connect(other / "clark.db", existing=True)
        con.executescript(PREV_DB)
        con.commit()
        con.close()
        con = sqlite3.connect(str(other / "clark.db"))
        try:
            return {name: con.execute(q).fetchall() for name, q in DB_SNAPSHOT.items()}
        finally:
            con.close()

    def start(self):
        """The previous release's folder, upgraded once; gives what every path must keep."""
        from clark import store
        self.previous()
        # path 1, upgrade: this release opens the previous folder and takes the browser's values once (the import, POST /api/preferences)
        store.open_store(self.db, []).close()
        self.assertEqual(self.prefs.save({"import": PREV_BROWSER})[0], 200)
        want = self.everything()
        self.assertEqual(want["browser"], PREV_BROWSER)
        self.assertEqual(want["db"], self.db_snapshot_fixture())
        self.assertEqual(want["files"]["settings.json"].decode().replace(str(self.copy), "{COPY}"), PREV_FILES["settings.json"])
        self.assertEqual({k for k in want["files"]} - {"settings.json"}, set(PREV_FILES) - {"settings.json"})
        for rel, text in PREV_FILES.items():
            self.assertEqual(want["files"][rel].decode().replace(str(self.copy), "{COPY}"), text, rel)
        return want

    def path_migration(self, want):
        """Path 2."""
        import sqlite3
        from clark import backup, store
        # path 2, migration: a database one schema version behind is brought up by open_store; the file's older shape (no `imported`, an unknown field) is carried
        con = sqlite3.connect(str(self.db))
        con.execute("UPDATE meta SET v = '30' WHERE k = 'schema_version'")
        con.commit()
        con.close()
        store.open_store(self.db, []).close()
        self.assertEqual(self.db_now(), want["db"])
        (self.dir / "preferences.json").write_text(json.dumps({"version": 1, "future": {"a": 1}, "values": PREV_BROWSER}), encoding="utf-8")
        self.assertEqual(self.prefs.save({"set": {"clark.peekWidth": "512"}})[0], 200)
        self.assertEqual(json.loads(self.disk())["future"], {"a": 1})
        self.assertEqual(self.everything()["browser"], want["browser"])

    def path_restart(self, want):
        """Path 3."""
        import sqlite3
        from clark import backup, store
        # path 3, restart: new objects over the same folder, and the page the real server gives as it opens
        store.open_store(self.db, []).close()
        self.assertEqual(self.everything(), want)
        _, block, _ = self.page_values()
        self.assertEqual(block["values"], PREV_BROWSER)

    def path_restore(self, want):
        """Path 4."""
        import sqlite3
        from clark import backup, store
        # path 4, restore from a backup: the data folder loses its preferences and its database, the backup puts both back
        made = backup.make(self.db, self.dir / "backups", [], tag="daily")
        for _ in range(100):
            if (self.copy / "preferences.json").exists():
                break
            time.sleep(0.05)
        (self.dir / "preferences.json").unlink()
        con = sqlite3.connect(str(self.db))
        con.executescript("DELETE FROM report_sections; DELETE FROM saved_views; UPDATE app_settings SET theme = 'classic', ask_enabled = 1;")
        con.commit()
        con.close()
        backup.restore_path(self.db, Path(made).name, self.dir / "backups", [])
        store.open_store(self.db, []).close()
        self.assertEqual(self.everything(), want)

    def path_update_and_roll_back(self, want):
        """Path 5."""
        import sqlite3
        from clark import backup, store
        # path 5, update and roll back: a newer release rewrites the file (version 2, a key of its own); this release then neither reads it as its own
        # nor replaces it, and the newer database is refused untouched; back on this release's own data every value is the same
        newer = {"version": 2, "imported": True, "values": {**PREV_BROWSER, "clark.newer.choice": "x"}}
        (self.dir / "preferences.json").write_text(json.dumps(newer, indent=1), encoding="utf-8")
        held = self.disk()
        self.assertEqual(self.prefs.save({"set": {"clark.peekWidth": "999"}})[0], 400)
        self.assertEqual(self.disk(), held)
        self.assertEqual(self.prefs.get()[1]["values"], {})
        con = sqlite3.connect(str(self.db))
        con.execute("UPDATE meta SET v = '999' WHERE k = 'schema_version'")
        con.commit()
        con.close()
        with self.assertRaises(store.Invalid):
            store.open_store(self.db, [])
        self.assertEqual(self.db_now(), want["db"])
        con = sqlite3.connect(str(self.db))
        con.execute("UPDATE meta SET v = ? WHERE k = 'schema_version'", (str(store.SCHEMA_VERSION),))
        con.commit()
        con.close()
        (self.dir / "preferences.json").write_text(json.dumps({**newer, "version": 1}), encoding="utf-8")     # rolled back: the file is this release's own again
        got = self.everything()
        self.assertEqual({k: v for k, v in got["browser"].items() if k in PREV_BROWSER}, PREV_BROWSER)
        self.assertEqual((got["files"], got["db"]), (want["files"], want["db"]))

    def test_value_kept_through_upgrade(self):
        """Test case 1: the previous release's folder, upgraded, holds every registry preference unchanged."""
        self.start()

    def test_value_kept_through_migration(self):
        """Test case 2: the same through a migration."""
        self.path_migration(self.start())

    def test_value_kept_through_restart(self):
        """Test case 3: the same through a restart."""
        self.path_restart(self.start())

    def test_value_kept_through_restore(self):
        """Test case 4: the same through a restore from a backup."""
        self.path_restore(self.start())

    def test_value_kept_through_update_and_roll_back(self):
        """Test case 5: the same through an update and a roll back."""
        self.path_update_and_roll_back(self.start())

    def test_every_preference_survives_each_path(self):
        """AP1: the umbrella: all five paths one after the other on one folder (0 changed values)."""
        want = self.start()
        for path in (self.path_migration, self.path_restart, self.path_restore, self.path_update_and_roll_back):
            path(want)


    def test_releasing_md_names_the_upgrade_test(self):
        """AP3: dev/RELEASING.md carries 1 gate line that names the upgrade test, as a numbered step before the tag, and the test it names is in this file."""
        text = RELEASING.read_text(encoding="utf-8")
        lines = [ln for ln in text.splitlines() if "test_every_preference_survives_each_path" in ln]
        self.assertEqual(len(lines), 1)
        self.assertEqual(GATE_ID in lines[0], True)
        self.assertRegex(lines[0], r"^\d+[a-z]?\. \*\*")
        self.assertLess(int(re.match(r"(\d+)", lines[0]).group(1)), 4)          # before the tag, so a failure stops the release before it is cut
        path, name = re.search(r"(tests/test_preferences_upgrade_1535\.py)::(test_\w+)", lines[0]).groups()
        self.assertIn(f"def {name}(self)", (ROOT / path).read_text(encoding="utf-8"))
