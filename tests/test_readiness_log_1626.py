"""Row 1626 (AP12): the log says why a check failed as a FIXED reason code, at the Normal level and at the Debug level, and a reason
that is not one of the codes (anything a person or a command could put there) is still only a length.

Run: python3 dev/run_tests.py test_readiness_log_1626
"""
import logging
import shutil
import tempfile
import unittest
from pathlib import Path

from _paths import SRC  # noqa: F401
from clark import log as clog

SIX = ("dangling_link", "not_native", "flags_missing", "signed_out", "api_key", "slow")
HOSTILE = "ZEBRA-4471 /Users/someone/.claude/secret.json hunter2 Bearer abcdef0123456789abcdef"


class Log(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="clark-1626-log-"))
        self.addCleanup(shutil.rmtree, self.dir, True)
        (self.dir / "data").mkdir()
        self.log = clog.Log(self.dir / "logs", data=self.dir / "data")
        self.logger = logging.getLogger("clark.ai_connect")
        self.handler = clog.Bridge(self.log)
        self.logger.addHandler(self.handler)
        prior = self.logger.level
        self.logger.setLevel(logging.DEBUG)
        self.addCleanup(self.logger.removeHandler, self.handler)
        self.addCleanup(self.logger.setLevel, prior)

    def lines(self):
        out = []
        for p in sorted((self.dir / "logs").glob("clark-*.log")):
            out += p.read_text(encoding="utf-8").splitlines()
        return out

    def test_the_reason_is_a_fixed_code_at_both_levels(self):
        for code in SIX:
            self.assertIn(code, clog.REASON_CODES)
        for level in (clog.NORMAL, clog.DEBUG):
            self.log.set_level(level)
            before = len(self.lines())
            for code in SIX:
                self.logger.info("ai: %s checked, %s", "claude", code)           # a normal line (a check's result)
                self.logger.warning("ai: %s refused, %s", "claude", code)        # a warning is always written
                self.logger.debug("ai: connect failed, reason %s", code)         # a debug line: written only at Debug
                self.log.info("ai", "checked", reason=code)                      # the log's own detail form
            new = self.lines()[before:]
            for code in SIX:
                self.assertTrue(any(x.endswith(f"checked, {code}") for x in new), (level, code))
                self.assertTrue(any(f"reason={code}" in x for x in new), (level, code))
                self.assertTrue(any(x.endswith(f"refused, {code}") for x in new), (level, code))
            self.assertEqual(any("connect failed, reason slow" in x for x in new), level == clog.DEBUG, level)
            for x in new:
                self.assertNotRegex(x, r"reason <text|checked, <text|reason=<text", x)
        # no user data: text that is not a code, whatever it holds, is its length only
        self.log.set_level(clog.DEBUG)
        before = len(self.lines())
        self.logger.info("ai: %s checked, %s", "claude", HOSTILE)
        self.logger.debug("ai: connect failed, reason %s", "slow " + HOSTILE)
        self.log.info("ai", "checked", reason=HOSTILE)
        self.log.info("ai", "checked", reason="Slow")                            # a code is exact: another spelling is text
        new = "\n".join(self.lines()[before:])
        for never in ("ZEBRA", "hunter2", "Bearer", "/Users", "secret.json", "abcdef0123"):
            self.assertNotIn(never, new)
        self.assertEqual(new.count("characters>"), 5, new)


if __name__ == "__main__":
    unittest.main()
