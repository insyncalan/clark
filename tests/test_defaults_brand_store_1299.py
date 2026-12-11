"""Row 1299 AP22: the Brand default is stored as a brand id in install_defaults (ruling 21-11 H4, note 21-11 04:27): 1 new column, 1 schema version
bump (40 to 41), 2 named reads, a new project starts with it, and the frozen DDL still matches schema.sql.
Run: python3 dev/run_tests.py test_defaults_brand_store_1299
Fictional data only."""
import re
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from _paths import SRC
from test_store_migration import version
from test_store_use_case_done_migration import make_at
from clark import store as store_module
from clark.store import open_store


class BrandDefault(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="clark-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_brand_default_column_and_new_project_start(self):
        self.assertEqual(store_module.SCHEMA_VERSION, 41, "one schema version bump, 40 to 41")
        s = open_store(self.dir / "clark.db", onedrive_roots=[])
        try:
            cols = [r[1] for r in s.con.execute("PRAGMA table_info(install_defaults)")]
            self.assertIn("brand", cols, "install_defaults has the brand id column")
            self.assertEqual(s.con.execute("SELECT brand FROM install_defaults WHERE id = 1").fetchone()[0], "generic")
            with s.step("dashboard", "Fictional Person", place="menu") as st:
                st.update("install_defaults", "1", {"brand": "fictional-brand"})
            self.assertEqual(s.read("install_defaults", ref="1")["brand"], "fictional-brand")
            self.assertEqual(store_module.brand_default(s.con), "fictional-brand", "named read 1: store.brand_default returns the stored brand id")
            self.assertEqual(store_module.brand_default_label(s.con), "fictional-brand", "named read 2: a brand that is not generic shows as its id")
            with s.step("dashboard", "Fictional Person", place="menu") as st:
                st.update("install_defaults", "1", {"brand": "generic"})
            self.assertEqual(store_module.brand_default(s.con), "generic")
            self.assertEqual(store_module.brand_default_label(s.con), "clark default", "DoD22: 'generic' shows as 'clark default'")
            with s.step("dashboard", "Fictional Person", place="menu") as st:
                st.update("install_defaults", "1", {"brand": "fictional-brand"})
            with s.step("dashboard", "Fictional Person", place="menu") as st:
                st.create("projects", {"code": "ZZZ", "name": "Fictional project"})
            self.assertEqual(s.read("projects", ref="ZZZ")["brand"], "fictional-brand", "a new project starts with the default")
        finally:
            s.close()

    def test_frozen_ddl_matches_schema_sql_with_brand(self):
        text = (SRC / "clark" / "schema.sql").read_text(encoding="utf-8")
        want = re.search(r"CREATE TABLE IF NOT EXISTS install_defaults \(.*?\n\);", text, re.S).group(0)
        self.assertRegex(want, r"\bbrand\b")
        norm = lambda t: re.sub(r"\s+", " ", t.replace(";", "")).strip()
        self.assertEqual(norm(store_module.INSTALL_DEFAULTS_DDL[0]), norm(want))


class Migrating(unittest.TestCase):
    """The step 41 itself: a file one step back (version 40, install_defaults without the brand column) is brought up, once."""
    STEP = store_module.BRAND_DEFAULT_STEP

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="clark-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def back_one_step(self):
        """make_at builds from today's schema.sql with the version set back: take the brand column off to be a real version 40 file."""
        path = make_at(self.dir, self.STEP - 1)
        con = sqlite3.connect(str(path), isolation_level=None)
        try:
            con.execute("ALTER TABLE install_defaults DROP COLUMN brand")
        finally:
            con.close()
        return path

    def brand_cols(self, path):
        con = sqlite3.connect(str(path))
        try:
            return {r[1]: r for r in con.execute("PRAGMA table_info(install_defaults)")}
        finally:
            con.close()

    def test_the_step_is_number_41_with_no_gap_and_is_the_last(self):
        self.assertEqual(self.STEP, 41)
        self.assertEqual([n for n, _ in store_module.MIGRATIONS], list(range(2, store_module.SCHEMA_VERSION + 1)))
        self.assertIn((self.STEP, store_module.migrate_brand_default), store_module.MIGRATIONS)
        self.assertEqual(store_module.SCHEMA_VERSION, self.STEP)

    def test_the_one_literal_alter_has_the_same_column_text_as_the_constant(self):
        src = (SRC / "clark" / "store.py").read_text(encoding="utf-8")
        self.assertIn("ALTER TABLE install_defaults ADD COLUMN " + store_module.BRAND_DEFAULT_COLUMN + '"', src)

    def test_a_version_40_file_gets_the_brand_column_generic_and_the_new_version(self):
        path = self.back_one_step()
        self.assertNotIn("brand", self.brand_cols(path))
        open_store(path, onedrive_roots=[]).close()
        self.assertEqual(version(path), str(store_module.SCHEMA_VERSION))
        cols = self.brand_cols(path)
        self.assertIn("brand", cols)
        self.assertEqual(cols["brand"][2:5], ("TEXT", 1, "'generic'"))
        con = sqlite3.connect(str(path))
        try:
            self.assertEqual(con.execute("SELECT brand FROM install_defaults WHERE id = 1").fetchone()[0], "generic")
        finally:
            con.close()

    def test_a_second_run_changes_nothing_and_an_older_file_still_creates_a_project(self):
        path = self.back_one_step()
        open_store(path, onedrive_roots=[]).close()
        con = store_module.connect(path)
        try:
            store_module.migrate_brand_default(con)       # a second run: the column is there, nothing is added or raised
        finally:
            con.close()
        self.assertEqual(list(self.brand_cols(path)).count("brand"), 1)
        s = open_store(path, onedrive_roots=[])
        try:
            with s.step("dashboard", "Fictional Person", place="menu") as st:
                st.create("projects", {"code": "ZZY", "name": "Fictional project"})
            self.assertEqual(s.read("projects", ref="ZZY")["brand"], "generic", "a new project starts with the default, generic here")
        finally:
            s.close()


if __name__ == "__main__":
    unittest.main()
