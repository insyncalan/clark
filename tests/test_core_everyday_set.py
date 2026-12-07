"""G17 T6: the everyday test set (tests/everyday_set.txt, built by dev/tools/core_select.py --everyday, run by dev/run_tests.py --everyday).
Under 2,500 ids; pin whole, one test per fix commit, one per file, break round the areas; no edge; every id is a real test; the core manifest is untouched.
Quick tier: starts no browser."""
import sys
import tempfile
import unittest
from pathlib import Path

from _paths import ROOT

sys.path.insert(0, str(ROOT / "dev" / "tools"))
import core_select as cs  # noqa: E402

SET = ROOT / "tests" / "everyday_set.txt"


def rows(*specs):
    """core rows from (tier, 'file.Class.test', ref)"""
    return [cs.Row(t, i, r) for t, i, r in specs]


def set_lines():
    return [ln.split("\t") for ln in SET.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]


class Select(unittest.TestCase):
    def test_pin_stays_whole_one_per_fix_commit_one_basic_per_file_and_edge_is_out(self):
        core = rows(("pin", "test_p.A.test_1", "pin"), ("pin", "test_p.A.test_2", "pin"),
                    ("fix", "test_f1.A.test_a", "c1"), ("fix", "test_f1.A.test_b", "c1"), ("fix", "test_f2.A.test_c", "c2"),
                    ("basic", "test_b.A.test_x", "-"), ("basic", "test_b.A.test_y", "-"), ("basic", "test_c.A.test_z", "-"),
                    ("edge", "test_b.A.test_empty", "-"), ("break", "test_b.A.test_fails", "-"))
        got = {r.id: r.tier for r in cs.select_everyday(core, cap=100)}
        self.assertEqual(got, {"test_p.A.test_1": "pin", "test_p.A.test_2": "pin", "test_f1.A.test_a": "fix", "test_f2.A.test_c": "fix",
                               "test_b.A.test_x": "basic", "test_c.A.test_z": "basic", "test_b.A.test_fails": "break"})

    def test_break_fills_round_the_areas_up_to_the_cap(self):
        core = rows(("pin", "test_p.A.test_1", "pin"), *[("break", "test_a_x.A.test_fail_%d" % n, "-") for n in range(5)],
                    *[("break", "test_b_x.A.test_fail_%d" % n, "-") for n in range(5)])
        got = [r.id for r in cs.select_everyday(core, cap=5)]
        self.assertEqual(len(got), 5)
        self.assertEqual(sum(i.startswith("test_a_x") for i in got), 2)      # 2 and 2 beside the pin: neither area crowds the other
        self.assertEqual(sum(i.startswith("test_b_x") for i in got), 2)

    def test_pin_and_picks_over_the_cap_is_too_many_not_a_silent_cut(self):
        with self.assertRaises(cs.TooMany):
            cs.select_everyday(rows(("pin", "test_p.A.t1", "pin"), ("pin", "test_p.A.t2", "pin")), cap=1)

    def test_the_core_rows_are_not_changed(self):
        core = rows(("pin", "test_p.A.t1", "pin"), ("edge", "test_e.A.test_empty", "-"))
        before = list(core)
        cs.select_everyday(core, cap=10)
        self.assertEqual(core, before)


class TheSet(unittest.TestCase):
    def test_it_is_under_2500_and_has_no_edge_tier(self):
        lines = set_lines()
        self.assertLessEqual(len(lines), cs.EVERYDAY_CAP)
        self.assertLess(cs.EVERYDAY_CAP, 2500)
        self.assertEqual({t for t, _i, _r in lines} - {"pin", "fix", "basic", "break"}, set())

    def test_every_id_is_a_real_test_and_none_twice(self):
        ids = [i for _t, i, _r in set_lines()]
        self.assertEqual(len(ids), len(set(ids)))
        real = {t.id for t in cs.all_tests(ROOT / "tests")}
        self.assertEqual(sorted(set(ids) - real), [])      # a test removed or renamed: run core_select.py --everyday --write

    def test_every_pin_test_of_the_core_manifest_is_in_it(self):
        pins = {ln.split("\t")[1] for ln in (ROOT / "tests" / "core_manifest.txt").read_text(encoding="utf-8").splitlines() if ln.startswith("pin\t")}
        self.assertEqual(sorted(pins - {i for t, i, _r in set_lines() if t == "pin"}), [])

    def test_it_is_a_subset_of_the_core_manifest(self):
        core = {ln.split("\t")[1] for ln in (ROOT / "tests" / "core_manifest.txt").read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")}
        self.assertEqual(sorted({i for _t, i, _r in set_lines()} - core), [])


class Runner(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(ROOT / "dev"))
        import run_tests
        self.rt = run_tests

    def test_everyday_ids_reads_the_second_column_and_skips_comments(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "e.txt"
            p.write_text("# head\npin\ttest_a.A.test_1\tpin\n\nfix\ttest_b.B.test_2\tabc\n", encoding="utf-8")
            self.assertEqual(self.rt.everyday_ids(p), ["test_a.A.test_1", "test_b.B.test_2"])

    def test_a_missing_set_file_gives_no_ids_so_the_runner_says_not_run(self):
        self.assertEqual(self.rt.everyday_ids(Path("/nonexistent/everyday_set.txt")), [])

    def test_the_ids_choose_dotted_names_of_their_files(self):
        files, ids = self.rt.pick(self.rt.everyday_ids())
        self.assertGreater(len(files), 100)
        self.assertEqual(sum(len(v) for v in ids.values()), len(set_lines()))


if __name__ == "__main__":
    unittest.main()
