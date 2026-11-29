"""`core_select.py --check` exits 1 when tests/core_manifest.txt is not what --write gives, and 0 when it is (row 1771).

--check has no manifest path argument: it reads ROOT/tests/core_manifest.txt and calls build() (which reads the git history). The test points
core_select.ROOT at a temp folder and replaces build() with fixed rows, so no history is needed.
Run: python3 dev/run_tests.py test_core_select_check"""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import core_select as cs


class Check(unittest.TestCase):
    def run_check(self, written):
        rows = [cs.Row("basic", "test_a.A.test_one", "-"), cs.Row("fix", "test_b.B.test_two", "abc123def")]
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "tests").mkdir()
            (Path(tmp) / "tests" / "core_manifest.txt").write_text(written(rows), encoding="utf-8")
            with mock.patch.object(cs, "ROOT", Path(tmp)), mock.patch.object(cs, "build", return_value=([], rows)), \
                    contextlib.redirect_stdout(io.StringIO()):
                return cs.main(["--check"])

    def test_check_exits_1_on_drift_and_0_when_equal(self):
        self.assertEqual(self.run_check(cs.render), 0)
        self.assertEqual(self.run_check(lambda rows: cs.render(rows[:1])), 1)      # an id is missing
        self.assertEqual(self.run_check(lambda rows: cs.render(rows) + "basic\ttest_c.C.test_new\t-\n"), 1)      # an id was added by hand
