"""CI: the parts of the core manifest gate that test_workflow.py::Manifest does not cover (row 1771): it also runs in the merge queue, the
reason is written down, and the "Tests passed" script requires it exactly on those two events (the script is run for real).

Why (the owner, 29-11): a pull request that adds test ids without regenerating tests/core_manifest.txt only showed red late (test_core_manifest).
The `manifest` job makes it red on the pull request itself. Reads .github/workflows/tests.yml as text, runs the gate script for real.
Run: python3 dev/run_tests.py test_tests_workflow_manifest_gate"""
import os
import re
import subprocess
import unittest

from _paths import ROOT

RAW = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
CODE = "\n".join(re.sub(r"\s+#\s.*$", "", ln) for ln in RAW.splitlines() if not ln.lstrip().startswith("#"))


def job(name):
    m = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  [\w-]+:\n|\Z)", CODE, re.M | re.S)
    return m.group(1) if m else ""


class ManifestGate(unittest.TestCase):
    def test_the_manifest_job_runs_on_pull_requests_and_the_merge_queue_only(self):
        self.assertEqual(re.findall(r"^    if: (.*)$", job("manifest"), re.M),
                         ["${{ github.event_name == 'pull_request' || github.event_name == 'merge_group' }}"])

    def test_the_reason_is_written_in_a_comment(self):
        m = re.search(r"^  manifest:\n((?:    #.*\n)+)", RAW, re.M)
        self.assertTrue(m, "the manifest job has no comment under its name")
        self.assertIn("core_manifest", m.group(1))

    def gate(self, event, manifest):
        passed = job("passed")
        body = passed[passed.index("run: |\n") + len("run: |\n"):]
        script = "\n".join(ln[10:] if ln.startswith(" " * 10) else ln for ln in body.splitlines())
        ran = "success" if event == "pull_request" else "skipped"
        env = {"PATH": os.environ["PATH"], "PLAN": "success", "TESTS": "success", "PY39": "success", "MACOS": "skipped", "SMOKE": "success",
               "WANT_SMOKE": "1", "ADVISORY": "", "CUT": "", "WANT_PY39": "1", "WANT_MACOS": "", "EVENT": event,
               "NAMED": ran, "COMPILE39": ran, "MANIFEST": manifest}
        return subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True, timeout=60).returncode == 0

    def test_a_red_or_missing_manifest_check_fails_the_gate_on_a_pull_request_and_in_the_queue(self):
        for event in ("pull_request", "merge_group"):
            self.assertTrue(self.gate(event, "success"), event)
            for result in ("failure", "cancelled", "skipped"):
                self.assertFalse(self.gate(event, result), f"{event} {result}")

    def test_other_events_do_not_run_it_and_the_gate_requires_it_skipped(self):
        for event in ("workflow_dispatch", "schedule"):
            self.assertTrue(self.gate(event, "skipped"), event)
            self.assertFalse(self.gate(event, "success"), event)


if __name__ == "__main__":
    unittest.main()
