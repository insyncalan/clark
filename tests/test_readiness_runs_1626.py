"""Row 1626, where the readiness check runs: at first start, at every start while asking is on, after an upgrade, on Check again, in `python3 -m clark.doctor` and in the
Docker diagnose script; not when asking is off, not on the read only published page, not in a quick-look window; in Docker the Mac-only words show and 0 checks run.
One small test request per run. Fake providers, a temporary data folder; nothing real is asked."""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _paths import ROOT, SRC  # noqa: F401
from test_ai_connect_verify_1492 import Probe

from clark import ai_connect, doctor, platform, readiness

RUNS = ("first_start", "start", "upgrade", "check_again", "stopped_working", "doctor", "docker_diagnose")
NOT_RUN = ("published_page", "quick_look")


class Runs(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="clark-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.claude = Probe("claude")
        self.connect = ai_connect.AiConnect(self.d, self.claude, Probe("chatgpt"))

    def test_runs_where_it_should_and_not_where_it_should_not(self):
        self.assertEqual(ai_connect.RUNS_AT, RUNS)
        self.assertEqual(len(ai_connect.RUNS_AT), 7)
        for where in RUNS:
            self.claude.requests.clear()
            lines = self.connect.start_check(where, asking_on=True)
            self.assertEqual([line.title for line in lines], list(readiness.TITLES), where)
            self.assertEqual(len(self.claude.requests), 1, f"{where}: one test request")
        for where in NOT_RUN + ("nowhere",):
            self.claude.requests.clear()
            self.assertIsNone(self.connect.start_check(where, asking_on=True), where)
            self.assertEqual(self.claude.requests, [], where)
        for where in RUNS:
            self.assertIsNone(self.connect.start_check(where, asking_on=False), f"{where} with asking off")
        self.assertEqual(len(self.claude.requests), 0, "asking off: 0 requests")
        with mock.patch.object(platform, "container_mode", return_value=True):          # Docker: the Mac-only words, 0 checks
            before = self.claude.status_calls
            lines = self.connect.start_check("start", asking_on=True)
            self.assertEqual([(line.title, line.ok, line.text) for line in lines], [("Mac only", False, platform.needs_mac_words())])
            self.assertEqual((len(self.claude.requests), self.claude.status_calls), (0, before), "0 checks run in Docker")

    def test_the_doctor_and_the_diagnose_script_and_the_start_run_it(self):
        text = (ROOT / "docker" / "diagnose.command").read_text(encoding="utf-8")
        self.assertIn("-m clark.doctor --ask", text)
        main = (SRC / "clark" / "__main__.py").read_text(encoding="utf-8")
        self.assertIn('start_check("start"', main)
        seen, lines = [], []
        code = doctor.main(["--ask"], say=lines.append, ask_check=lambda where: seen.append(where) or "Command: OK. x")
        self.assertEqual((seen, code), (["docker_diagnose"], 0))
        self.assertEqual(lines, ["Command: OK. x"])
        seen.clear(); lines.clear()
        doctor.main([], say=lines.append, ask_check=lambda where: seen.append(where) or "Command: OK. x", on=platform.MAC, find_claude=lambda: "/x/claude", environ={})
        self.assertEqual(seen, ["doctor"])
        self.assertTrue(any("Command: OK. x" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
