"""Row 1388 (delta 1784): `mypy src/clark --ignore-missing-imports` reports no error (the pinned mypy of audit.yml).
Run: python3 dev/run_tests.py test_mypy_clean_1388
Skipped where mypy is not installed (NOT CHECKED there); the audit workflow's mypy gate is the check that always runs it."""
import re
import subprocess
import sys
import unittest

from _paths import ROOT


def mypy():
    return subprocess.run([sys.executable, "-m", "mypy", "src/clark", "--ignore-missing-imports"], capture_output=True, text=True, cwd=ROOT, timeout=600)


class Clean(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if subprocess.run([sys.executable, "-m", "mypy", "--version"], capture_output=True).returncode != 0:
            raise unittest.SkipTest("mypy is not installed here: NOT CHECKED")
        cls.out = mypy()

    def test_mypy_reports_no_error(self):
        self.assertIn("Success: no issues found", self.out.stdout, self.out.stdout[-2000:])

    def test_mypy_exits_zero(self):
        self.assertEqual(self.out.returncode, 0, self.out.stdout[-2000:])

    def test_every_type_ignore_has_a_reason(self):
        bad = []
        for path in sorted((ROOT / "src" / "clark").rglob("*.py")):
            for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                m = re.search(r"#\s*type:\s*ignore(\[[^\]]*\])?(.*)$", line)
                if m and not re.search(r"\w{3,}", m.group(2)):
                    bad.append(f"{path.relative_to(ROOT)}:{n}")
        self.assertEqual(bad, [], "a `# type: ignore` with no reason after it")


if __name__ == "__main__":
    unittest.main()
