"""Row 1735 AP6 (from row 1299 AP22): the brand default store. install_defaults gains a brand column through a guarded step (version 40);
a new project starts with that brand; "generic" is the clark default. Fictional data only.

Run: python3 dev/run_tests.py test_defaults_brand_store_1299
"""
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from _paths import SRC  # noqa: F401
from clark import store as store_module
from clark.store import open_store
from test_store_migration import version
from test_store_use_case_done_migration import make_at

STEP = 40


class BrandDefaultStore(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="clark-test-"))
        self.addCleanup(shutil.rmtree, self.dir, True)

    def test_brand_default_column_and_new_project_start(self):
        self.assertEqual(store_module.SCHEMA_VERSION, STEP)
        self.assertIn((STEP, store_module.migrate_install_defaults_brand), store_module.MIGRATIONS)
        self.assertEqual(store_module.INSTALL_DEFAULTS_BRAND_STEP, STEP)
        # a new file: the column is there and holds generic
        path = self.dir / "new.db"
        s = open_store(path, onedrive_roots=[])
        try:
            self.assertEqual([tuple(r) for r in s.con.execute("SELECT brand FROM install_defaults")], [("generic",)])
            self.assertEqual(s.default_brand(), "generic")
            with s.step("dashboard", "Fictional Person", place="menu") as st:
                st.create("projects", {"code": "AAA", "name": "Alpha", "health": "On track"})
            self.assertEqual(s.read("projects", ref="AAA")["brand"], "generic", "no default set: the project starts as clark default")
            with s.step("dashboard", "Fictional Person", place="menu") as st:
                st.update("install_defaults", "1", {"brand": "acme"})
            self.assertEqual(s.default_brand(), "acme")
            with s.step("dashboard", "Fictional Person", place="menu") as st:
                st.create("projects", {"code": "BBB", "name": "Beta", "health": "On track"})
                st.create("projects", {"code": "CCC", "name": "Gamma", "health": "On track", "brand": "other"})
            self.assertEqual(s.read("projects", ref="BBB")["brand"], "acme", "a new project starts with the brand default")
            self.assertEqual(s.read("projects", ref="CCC")["brand"], "other", "a brand the caller names is kept")
            self.assertEqual(s.read("projects", ref="AAA")["brand"], "generic", "an existing project is not changed")
            with self.assertRaises(sqlite3.IntegrityError):
                s.con.execute("UPDATE install_defaults SET brand = ''")
        finally:
            s.close()
        # a file made before the step gets the column at generic, nothing else changes
        old = make_at(self.dir, STEP - 1)
        con = sqlite3.connect(str(old))
        con.execute("ALTER TABLE install_defaults DROP COLUMN brand")      # the table as a file made by the version 30 statement before this row holds it
        con.commit()
        self.assertNotIn("brand", [r[1] for r in con.execute("PRAGMA table_info(install_defaults)")])
        con.close()
        s = open_store(old, onedrive_roots=[])
        try:
            self.assertEqual(version(old), str(STEP))
            self.assertEqual([tuple(r) for r in s.con.execute("SELECT id, review_days, brand FROM install_defaults")], [(1, 14, "generic")])
            self.assertEqual(s.con.execute("SELECT count(*) FROM applies").fetchone()[0], 0, "a migration is not a step: no Undo")
        finally:
            s.close()
        # a second run keeps a changed brand
        con = sqlite3.connect(str(path))
        con.row_factory = sqlite3.Row
        con.execute("UPDATE install_defaults SET brand = 'acme'")
        store_module.migrate_install_defaults_brand(con)
        con.commit()
        self.assertEqual([tuple(r) for r in con.execute("SELECT brand FROM install_defaults")], [("acme",)])
        con.close()


if __name__ == "__main__":
    unittest.main()
