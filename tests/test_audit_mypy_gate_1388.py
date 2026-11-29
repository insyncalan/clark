"""Row 1388 (delta 1784): the mypy step of .github/workflows/audit.yml is a gate; pip-audit, bandit and ruff stay report only.
Run: python3 dev/run_tests.py test_audit_mypy_gate_1388
Read as text like tests/test_audit_workflow_1382.py. test_one_new_type_error_exits_non_zero runs mypy for real and is skipped where mypy is not installed
(the audit job installs the pinned mypy; here NOT CHECKED when it is missing)."""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _paths import ROOT
from test_audit_workflow_1382 import WORKFLOW, code


def mypy_available():
    return subprocess.run([sys.executable, "-m", "mypy", "--version"], capture_output=True).returncode == 0


class Gate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = code(WORKFLOW.read_text(encoding="utf-8"))
        steps = re.split(r"^      - ", cls.text, flags=re.M)
        cls.mypy_step = next((s for s in steps if re.search(r"^\s*(run: )?mypy src/clark", s, re.M)), "")

    def test_the_mypy_step_can_fail_the_run(self):
        self.assertTrue(self.mypy_step, "no step runs mypy src/clark")
        line = next(ln for ln in self.mypy_step.splitlines() if "mypy src/clark" in ln)
        self.assertEqual(line.strip(), "run: mypy src/clark --ignore-missing-imports > audit-out/mypy.txt 2>&1")
        for swallow in ("|| true", "|| :", "--exit-zero", "; true"):
            self.assertNotIn(swallow, self.mypy_step)
        self.assertEqual(len(re.findall(r"^\s+mypy src/clark|run: mypy src/clark", self.text, re.M)), 1)

    def test_the_mypy_step_is_not_under_continue_on_error(self):
        self.assertNotIn("continue-on-error", self.text)      # not on the step and not on the job (a job-level one hides the failure)
        self.assertEqual(re.findall(r"^\s+if: ", self.mypy_step, re.M), [])      # and the step is not skipped by a condition

    def test_the_other_three_audits_stay_report_only(self):
        for tool, cmd in (("pip-audit", "pip-audit -r requirements-audit.txt"), ("bandit", "bandit -r src/clark"), ("ruff", "ruff check src/clark")):
            line = next((ln for ln in self.text.splitlines() if ln.strip().startswith(cmd)), None)
            self.assertIsNotNone(line, tool)
            self.assertTrue(line.rstrip().endswith("|| true") or "--exit-zero" in line, tool)

    def test_the_summary_still_lists_mypy(self):
        self.assertRegex(self.text, r"for f in pip-audit bandit ruff mypy; do")
        summary = next(s for s in re.split(r"^      - ", self.text, flags=re.M) if "GITHUB_STEP_SUMMARY" in s)
        self.assertIn("if: ${{ !cancelled() }}", summary)      # a failed mypy step still gets its summary and its artifact
        upload = next(s for s in re.split(r"^      - ", self.text, flags=re.M) if "upload-artifact@" in s)
        self.assertIn("!cancelled()", upload)

    def test_one_new_type_error_exits_non_zero(self):
        if not mypy_available():
            self.skipTest("mypy is not installed here: NOT CHECKED")
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "one_bad.py"
            bad.write_text("x: int = 'not an int'\n", encoding="utf-8")
            good = Path(tmp) / "one_good.py"
            good.write_text("x: int = 1\n", encoding="utf-8")
            run = lambda f: subprocess.run([sys.executable, "-m", "mypy", str(f), "--ignore-missing-imports"], capture_output=True, text=True, cwd=tmp)
            self.assertEqual(run(good).returncode, 0)
            self.assertNotEqual(run(bad).returncode, 0)


if __name__ == "__main__":
    unittest.main()
