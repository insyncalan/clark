"""Row 1626, AP12 second half: the Diagnostics report (Copy diagnostics) holds the last readiness check, one line per provider in provider order, the reason
only as a fixed code. Fake commands only; no Chrome, no network. The Settings card in Chrome: NOT CHECKED here.

Run: python3 dev/run_tests.py test_readiness_diagnostics_1626"""
import json
import unittest

from _paths import SRC  # noqa: F401
import test_readiness_log_1626 as base
from clark import diagnostics, log_routes

PRIVATE = base.PRIVATE


class Diag(base.Log):
    def logs(self, svc):
        return log_routes.Logs(self.cap.log, counts=lambda: {}, readiness=svc.readiness_codes)

    def test_the_report_has_the_last_check_as_fixed_codes_only(self):
        svc = self.service()
        self.put("reply", json.dumps({"type": "result", "subtype": "success", "is_error": True, "result": "OAuth token has expired " + " ".join(PRIVATE)}))
        self.assertEqual(svc.verify({"provider": "claude"})[1]["code"], "expired")
        svc.verify({"provider": "chatgpt"})
        status, body = self.logs(svc).diagnostics()
        self.assertEqual(status, 200)
        report = body["report"]
        head, _, rest = report.partition("Ask readiness, last check\n")
        got = rest.split("\n\n", 1)[0].split("\n")
        self.assertEqual(got[0], "  claude: expired")
        self.assertRegex(got[1], r"^  chatgpt: [a-z_]+$")
        self.assertEqual(len(got), 2, got)
        for never in PRIVATE + ("/Users", "OAuth", "/nowhere/codex"):
            self.assertNotIn(never, report)

    def test_no_check_yet_shows_no_section(self):
        svc = self.service()
        self.assertNotIn("Ask readiness", self.logs(svc).diagnostics()[1]["report"])
        self.assertNotIn("Ask readiness", log_routes.Logs(self.cap.log, counts=lambda: {}).diagnostics()[1]["report"])

    def test_only_fixed_codes_and_known_providers_get_in(self):
        self.assertEqual(diagnostics.ready_lines([("claude", "expired"), ("chatgpt", "/Users/someone/x"), ("evil@example.com", "slow"), ("claude", None), "bad"]),
                         ["  claude: expired", "  chatgpt: other", "  claude: other"])
        self.assertEqual(diagnostics.ready_lines(None), [])


if __name__ == "__main__":
    unittest.main()
