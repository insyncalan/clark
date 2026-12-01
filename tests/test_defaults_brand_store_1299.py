"""Row 1299 AP22: the Brand default is stored as a brand id in install_defaults (ruling 21-11 H4, note 21-11 04:27): 1 new column, 1 schema version
bump (39 to 40), 2 named reads, a new project starts with it, and the frozen DDL still matches schema.sql.
Run: python3 dev/run_tests.py test_defaults_brand_store_1299
Fictional data only."""
import re
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from _paths import SRC
from clark import store as store_module
from clark.store import open_store


class BrandDefault(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="clark-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_brand_default_column_and_new_project_start(self):
        self.assertEqual(store_module.SCHEMA_VERSION, 40, "one schema version bump, 39 to 40")
        s = open_store(self.dir / "clark.db", onedrive_roots=[])
        try:
            cols = [r[1] for r in s.con.execute("PRAGMA table_info(install_defaults)")]
            self.assertIn("brand", cols, "install_defaults has the brand id column")
            self.assertEqual(s.con.execute("SELECT brand FROM install_defaults WHERE id = 1").fetchone()[0], "generic")
            with s.step("dashboard", "Fictional Person", place="menu") as st:
                st.update("install_defaults", "1", {"brand": "fictional-brand"})
            self.assertEqual(s.read("install_defaults", ref="1")["brand"], "fictional-brand")
            self.assertTrue(hasattr(store_module, "brand_default"), "named read 1: store.brand_default")
            self.assertTrue(hasattr(store_module, "brand_default_label"), "named read 2: store.brand_default_label ('generic' shows as 'clark default')")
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


if __name__ == "__main__":
    unittest.main()
