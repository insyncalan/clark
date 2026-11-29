"""Shrink batch 1: the core manifest (tests/core_manifest.txt) and the tool that builds it (dev/tools/core_select.py).

The core set is at most 10,000 TEST ids (never more), chosen around each feature area: the basic path, the edge cases next to
it, the break cases (hostile, refuse, malformed) and the test that pins each defect fix. Nothing is deleted: the nightly and the
release cut keep running every test. Quick tier: starts no browser.
"""
import re
import sys
import tempfile
import unittest
from pathlib import Path

from _paths import ROOT

sys.path.insert(0, str(ROOT / "dev" / "tools"))
import core_select as cs  # noqa: E402

MANIFEST = ROOT / "tests" / "core_manifest.txt"


def lines():
    return [ln for ln in MANIFEST.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]


def tiny(files):
    """A tests/ folder of {name: source} in a temp dir; returns (Path, cleanup)."""
    d = tempfile.TemporaryDirectory()
    for name, src in files.items():
        (Path(d.name) / name).write_text(src, encoding="utf-8")
    return d


def src(*names, body="self.assertEqual(K, K)"):
    out = ["import unittest", "class T(unittest.TestCase):"]
    for k, n in enumerate(names):
        out += [f"    def {n}(self):", f"        {body.replace('K', str(k + 1))}"]
    return "\n".join(out) + "\n"


class TheManifest(unittest.TestCase):
    def test_it_holds_at_most_ten_thousand_test_ids(self):
        self.assertLessEqual(len(lines()), cs.CAP)
        self.assertEqual(cs.CAP, 10000)

    def test_each_line_is_tier_id_ref_and_ids_are_unique(self):
        seen = set()
        for ln in lines():
            parts = ln.split("\t")
            self.assertEqual(len(parts), 3, ln)
            self.assertIn(parts[0], cs.TIERS, ln)
            self.assertRegex(parts[1], r"^test_\w+(\.\w+)+$", ln)
            self.assertTrue(parts[2], ln)
            self.assertNotIn(parts[1], seen, ln)
            seen.add(parts[1])

    def test_every_id_is_a_test_that_exists_today(self):
        have = {t.id for t in cs.all_tests(ROOT / "tests")}
        gone = [ln.split("\t")[1] for ln in lines() if ln.split("\t")[1] not in have]
        self.assertEqual(gone, [])

    def test_the_whole_tree_readers_are_pinned_in_full(self):
        have = cs.all_tests(ROOT / "tests")
        files = cs.pin_files(ROOT / "tests")
        pinned = {t.id for t in have if t.file in files}
        self.assertIn("test_no_real_names", {t.file for t in have if t.id in pinned})
        got = {ln.split("\t")[1] for ln in lines() if ln.split("\t")[0] == "pin"}
        self.assertEqual(pinned, got)

    def test_every_feature_area_has_a_test_in_core(self):
        areas = {t.area for t in cs.all_tests(ROOT / "tests")}
        got = {ln.split("\t")[1].split(".")[0][5:].split("_")[0] for ln in lines()}
        self.assertEqual(sorted(areas - got), [])

    def test_the_manifest_is_what_the_tool_would_write_from_its_own_lines(self):
        text = MANIFEST.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# "), "the header names the tool and the cap")
        self.assertIn("core_select.py", text.splitlines()[0] + text.splitlines()[1])


class TheSelection(unittest.TestCase):
    def pick(self, files, fixes=None, cap=100, per_area=2):
        d = tiny(files)
        self.addCleanup(d.cleanup)
        tests = cs.all_tests(Path(d.name))
        return cs.select(tests, fixes or {}, cap=cap, per_area=per_area, pins=cs.pin_files(Path(d.name)))

    def test_ids_are_module_class_test_in_file_and_line_order(self):
        got = self.pick({"test_alpha.py": src("test_a", "test_b")})
        self.assertEqual([r.id for r in got], ["test_alpha.T.test_a", "test_alpha.T.test_b"])

    def test_the_basic_path_is_a_few_tests_per_area_and_the_rest_is_left_out(self):
        got = self.pick({"test_alpha.py": src("test_a", "test_b", "test_c", "test_d")}, per_area=2)
        self.assertEqual([(r.tier, r.id) for r in got], [("basic", "test_alpha.T.test_a"), ("basic", "test_alpha.T.test_b")])

    def test_break_and_edge_cases_are_kept_by_name(self):
        got = self.pick({"test_alpha.py": src("test_a", "test_b", "test_c", "test_hostile_input_is_refused", "test_empty_name")}, per_area=1)
        self.assertEqual({r.id: r.tier for r in got}, {
            "test_alpha.T.test_a": "basic", "test_alpha.T.test_hostile_input_is_refused": "break", "test_alpha.T.test_empty_name": "edge"})

    def test_a_defect_fix_pin_is_kept_with_its_commit(self):
        got = self.pick({"test_alpha.py": src("test_a", "test_b", "test_c")}, fixes={"test_alpha.T.test_c": "abc1234"}, per_area=1)
        self.assertIn(("fix", "test_alpha.T.test_c", "abc1234"), [(r.tier, r.id, r.ref) for r in got])

    def test_a_copy_of_the_same_assertion_in_the_same_area_is_dropped(self):
        a = "import unittest\nclass T(unittest.TestCase):\n    def test_hostile_one(self):\n        self.assertEqual(2, 2)\n"
        b = a.replace("hostile_one", "hostile_two")
        got = self.pick({"test_alpha.py": a, "test_alpha_more.py": b})
        self.assertEqual([r.id for r in got], ["test_alpha.T.test_hostile_one"])

    def test_a_ticket_copy_is_not_the_basic_path_while_the_feature_file_has_tests(self):
        got = self.pick({"test_alpha.py": src("test_a"), "test_alpha_row_1234.py": src("test_t", body="self.assertEqual(3, 3)")}, per_area=1)
        self.assertEqual([r.id for r in got], ["test_alpha.T.test_a"])

    def test_an_area_with_only_ticket_files_still_gets_its_basic_tests(self):
        got = self.pick({"test_zeta_row_1234.py": src("test_t")}, per_area=1)
        self.assertEqual([r.id for r in got], ["test_zeta_row_1234.T.test_t"])

    def test_the_pinned_files_are_kept_whole_even_when_they_look_like_duplicates(self):
        same = src("test_x", "test_y")
        got = self.pick({"test_alpha.py": same, "test_no_real_names.py": same}, per_area=0)
        self.assertEqual(sorted(r.id for r in got), ["test_no_real_names.T.test_x", "test_no_real_names.T.test_y"])
        self.assertEqual({r.tier for r in got}, {"pin"})

    def test_over_the_cap_the_edge_cases_go_first_then_the_break_cases_and_pins_and_fixes_stay(self):
        names = [f"test_edge_{i}" for i in range(5)] + [f"test_refuse_{i}" for i in range(5)]
        files = {f"test_a{i}.py": src(*[f"{n}" for n in names], body="self.assertEqual(K, K)") for i in range(1)}
        got = self.pick(files, fixes={"test_a0.T.test_edge_0": "f00"}, cap=6, per_area=0)
        self.assertEqual(len(got), 6)
        self.assertIn("test_a0.T.test_edge_0", [r.id for r in got])
        self.assertEqual(sum(1 for r in got if r.tier == "break"), 5)

    def test_a_pin_and_fix_set_that_cannot_fit_is_an_error_not_a_silent_cut(self):
        with self.assertRaises(cs.TooMany):
            self.pick({"test_no_real_names.py": src("test_a", "test_b", "test_c")}, cap=2)

    def test_nothing_is_left_out_that_the_cap_allows(self):
        got = self.pick({"test_alpha.py": src("test_a", "test_hostile_x", "test_empty_y")}, cap=100, per_area=0)
        self.assertEqual(len(got), 2)


class TheTable(unittest.TestCase):
    def test_it_has_one_row_per_area_and_says_none_where_a_kind_is_missing(self):
        d = tiny({"test_alpha.py": src("test_a", "test_hostile_x"), "test_beta.py": src("test_b")})
        self.addCleanup(d.cleanup)
        tests = cs.all_tests(Path(d.name))
        rows = cs.select(tests, {}, cap=100, per_area=1)
        table = cs.area_table(tests, rows)
        body = [ln for ln in table.splitlines() if ln.startswith("| alpha") or ln.startswith("| beta")]
        self.assertEqual(len(body), 2)
        self.assertRegex(body[0], r"\| alpha \| 1 \| none \| 1 \| none \|")
        self.assertRegex(body[1], r"\| beta \| 1 \| none \| none \| none \|")


class TheClassesAreTestCases(unittest.TestCase):
    """A manifest id must name a TestCase: a mixin that the real test classes borrow its methods from is not one (it is not run
    by the loader: TypeError)."""

    def pick(self, source):
        d = tiny({"test_alpha.py": source})
        self.addCleanup(d.cleanup)
        return [t.id for t in cs.all_tests(Path(d.name))]

    def test_a_mixin_without_a_testcase_base_is_left_out(self):
        got = self.pick("import unittest\nclass Cases:\n    def test_m(self): pass\nclass Real(unittest.TestCase):\n    def test_r(self): pass\n")
        self.assertEqual(got, ["test_alpha.Real.test_r"])

    def test_a_class_with_a_testcase_in_its_bases_or_through_one_in_the_file_stays(self):
        got = self.pick("import unittest\nfrom unittest import TestCase\nclass A(TestCase):\n    def test_a(self): pass\n"
                        "class B(A):\n    def test_b(self): pass\nclass C(Mix, unittest.TestCase):\n    def test_c(self): pass\n")
        self.assertEqual(got, ["test_alpha.A.test_a", "test_alpha.B.test_b", "test_alpha.C.test_c"])

    def test_a_base_from_another_module_is_taken_as_a_testcase_and_object_is_not(self):
        got = self.pick("from base import Page\nclass A(Page):\n    def test_a(self): pass\nclass B(object):\n    def test_b(self): pass\n")
        self.assertEqual(got, ["test_alpha.A.test_a"])

    def test_the_shipped_manifest_names_no_class_without_a_testcase_base(self):
        have = {t.id for t in cs.all_tests(ROOT / "tests")}
        for mixin in ("test_word_client_held_back.Cases", "test_tpl_raid3.CheckerBase", "test_e_key_no_shift.Walk"):
            self.assertEqual([i for i in have if i.startswith(mixin + ".")], [], mixin)


class TheFocusAreas(unittest.TestCase):
    """Areas the review read as thin (updater, doctor, workflow, host, package, template, container, menus) get more: the
    broad not/no words count as break and edge there, and a wider basic path."""

    def pick(self, files, per_area=1, cap=100):
        d = tiny(files)
        self.addCleanup(d.cleanup)
        tests = cs.all_tests(Path(d.name))
        return cs.select(tests, {}, cap=cap, per_area=per_area, pins=())

    def test_the_narrow_words_find_failures_and_repeats_in_every_area(self):
        got = self.pick({"test_zeta.py": src("test_a", "test_a_failed_build_is_a_page_error", "test_a_duplicate_row_is_kept_once")}, per_area=0)
        self.assertEqual({r.id.split(".")[-1]: r.tier for r in got},
                         {"test_a_failed_build_is_a_page_error": "break", "test_a_duplicate_row_is_kept_once": "edge"})

    def test_the_broad_words_count_only_in_a_focus_area(self):
        names = ("test_a", "test_it_does_not_open", "test_no_second_copy")
        focus = self.pick({"test_doctor.py": src(*names)}, per_area=0)
        other = self.pick({"test_zeta.py": src(*names)}, per_area=0)
        self.assertEqual({r.id.split(".")[-1]: r.tier for r in focus}, {"test_it_does_not_open": "break", "test_no_second_copy": "edge"})
        self.assertEqual(other, [])

    def test_a_focus_area_keeps_a_wider_basic_path(self):
        names = [f"test_p{i}" for i in range(12)]
        self.assertEqual(len(self.pick({"test_doctor.py": src(*names)}, per_area=2)), cs.FOCUS_BASIC)
        self.assertEqual(len(self.pick({"test_zeta.py": src(*names)}, per_area=2)), 2)

    def test_the_focus_areas_are_the_ones_named_in_the_review(self):
        for area in ("update", "updater", "doctor", "workflow", "host", "package", "template", "container", "menus"):
            self.assertIn(area, cs.FOCUS)
        for area in ("mutants", "generated"):
            self.assertNotIn(area, cs.FOCUS)


class TheTableCountsByName(unittest.TestCase):
    def test_a_break_named_test_kept_as_a_fix_still_counts_in_the_break_column(self):
        d = tiny({"test_alpha.py": src("test_hostile_x")})
        self.addCleanup(d.cleanup)
        tests = cs.all_tests(Path(d.name))
        rows = cs.select(tests, {"test_alpha.T.test_hostile_x": "abc"}, cap=100, per_area=0)
        self.assertEqual([r.tier for r in rows], ["fix"])
        line = [ln for ln in cs.area_table(tests, rows).splitlines() if ln.startswith("| alpha")][0]
        self.assertRegex(line, r"\| alpha \| none \| none \| 1 \| 1 \|")


if __name__ == "__main__":
    unittest.main()
