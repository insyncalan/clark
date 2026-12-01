"""Row 1610 AP1: the text of a report section is read for the ask code (ask_data.section_passages), read only, with the work-item limits
and the same secret screen. Only a section whose body is the editor's own text (type text) is read; a hidden one is read for the owner;
a JSON-body kind is left for a later row. Fictional data only; nothing here calls a model.

Run: python3 dev/run_tests.py test_ask_section_text_1610
"""
import sqlite3
import unittest

from _demo import USER, DemoStore
from _paths import SRC  # noqa: F401
from clark import ask, ask_data, ask_service

KEY = "sk-" + "Ab3dE6gH9jK2mN5pQ8sT"          # built here so the file holds no key-shaped text
NEEDS = '{"v":1,"rows":[{"what":"Sign the form","kind":"decision"}]}'


class Base(unittest.TestCase):
    def setUp(self):
        self.demo = DemoStore()
        self.addCleanup(self.demo.close)

    def section(self, project="ABC", **values):
        base = {"project": project, "type": "text", "title": "Notes", "body": "<p>Hello there</p>", "sort_order": 5}
        with self.demo.store.step("dashboard", USER) as st:
            return st.create("report_sections", {**base, **values})

    def read(self, ids, code="ABC"):
        store = self.demo.store
        return ask_data.section_passages(store, code, ids)

    def mark(self):
        con = sqlite3.connect(f"file:{self.demo.store.path}?mode=ro", uri=True)
        try:
            tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            return tuple((t, con.execute(f"SELECT count(*) FROM {t}").fetchone()[0]) for t in sorted(tables)) + (con.execute("PRAGMA data_version").fetchone()[0],)
        finally:
            con.close()


class Read(Base):
    def test_a_sections_text_is_read_with_the_work_item_limits_and_the_store_is_unchanged(self):
        one = self.section(title="Plan", body="<p>Move the servers.</p><p>Test the backup.</p>")
        self.section(title="Other", body="<p>Not picked.</p>")
        before = self.mark()
        got = self.read([one, "ABC-S-999", "XYZ-S-001"])      # an ID that is not this project's sections reads nothing
        text = "\n".join(p.text for p in got.passages)
        self.assertIn("Plan", text)
        self.assertIn("Move the servers.", text)
        self.assertIn("Test the backup.", text)
        self.assertNotIn("Not picked.", text, "only the picked section is read")
        self.assertNotIn("Another project", text)
        self.assertNotIn("<p>", text, "the markup is reduced to words")
        self.assertEqual((got.secret, got.left_out, got.cut), (0, 0, 0))
        self.assertEqual(self.mark(), before, "nothing is written by a read")
        # the limits: a line over MAX_PASSAGE is cut at it; at most MAX_PASSAGES passages; at most the project's share of the budget
        long_one = self.section(title="Long", body="<p>" + "word " * 2000 + "</p>")
        got = self.read([long_one])
        self.assertTrue(all(len(line) <= ask.MAX_PASSAGE for p in got.passages for line in p.text.split("\n")))
        self.assertEqual(got.cut, 1, "the cut line is counted")
        # the store allows 100 sections per report, so MAX_PASSAGES + 10 sections cannot be made: 70 sections of 30 paragraphs each give far more than MAX_PASSAGES passages
        many = [self.section(title=f"S{i}", body="".join(f"<p>line {i}.{k} " + "word " * 180 + "</p>" for k in range(30))) for i in range(70)]
        got = self.read(many)
        self.assertLessEqual(len(got.passages), ask.MAX_PASSAGES)
        self.assertGreater(got.left_out, 0, "what did not fit is counted")
        self.assertLessEqual(sum(len(p.text) for p in got.passages), ask_service.PROJECT_SHARE)

    def test_a_json_body_kind_is_not_read(self):
        needs = self.section(type="needs", title="Needs from you", body=NEEDS)
        text = self.section(title="Plain", body="<p>Plain words</p>")
        got = self.read([needs, text])
        joined = "\n".join(p.text for p in got.passages)
        self.assertIn("Plain words", joined)
        self.assertNotIn("Sign the form", joined)
        self.assertNotIn("Needs from you", joined)
        self.assertEqual(self.read([needs]).passages, ())

    def test_a_hidden_section_is_read_for_the_owner(self):
        hidden = self.section(title="Private note", body="<p>Kept off the report.</p>", hidden=1)
        got = self.read([hidden])
        self.assertIn("Kept off the report.", "\n".join(p.text for p in got.passages))


class Screen(Base):
    def test_a_secret_in_a_section_is_left_out_and_counted(self):
        good = self.section(title="Fine", body="<p>Nothing secret here</p>")
        body = self.section(title="Body", body="<p>The key is " + KEY + " today</p><p>A clean line</p>")
        title = self.section(title="Key " + KEY, body="<p>Harmless words</p>")
        got = self.read([good, body, title])
        text = "\n".join(p.text for p in got.passages)
        self.assertNotIn(KEY, text)
        self.assertIn("Nothing secret here", text)
        self.assertIn("A clean line", text)
        self.assertNotIn("Harmless words", text, "a section whose title looks like a key is left out whole")
        self.assertEqual(got.secret, 2, "one line and one title, counted")


if __name__ == "__main__":
    unittest.main()
