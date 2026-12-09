"""Row 1626, AP12: the log says why a readiness check did not pass. The reason is a fixed code that holds no user data, at the Normal level and at the
Debug level (the log bridge shows any text argument as a length only, so the code is in the fixed message itself). Fake commands only; no Chrome, no network.
The Diagnostics report is covered by tests/test_readiness_diagnostics_1626.py; the card in Chrome stays NOT CHECKED.

Run: python3 dev/run_tests.py test_readiness_log_1626"""
import json
import re
import unittest
from unittest import mock

from _paths import SRC  # noqa: F401
import test_ai_connect_log as tl
import test_ask_claude as tac
from clark import ai_codex, ai_connect as ac, ai_providers, log as clog

CODES = ("dangling_link", "not_native", "flags_missing", "signed_out", "api_key", "slow")
PRIVATE = ("/Users/someone/.local/bin/claude", "someone@example.com", "hunter2", "Bearer abcdef0123456789")


class Log(tl.Base):
    def service(self):
        return ac.AiConnect(self.data, ai_providers.ClaudeSubscription(self.provider), ai_providers.ChatGPTSubscription(
            ai_codex.CodexCommand(places=("/nowhere/codex",), walled=False, roots=(str(self.d),))))

    def said(self):
        return [x.split("ai: ", 1)[1] for x in self.cap.lines() if "ai:" in x]

    def test_the_reason_is_a_fixed_code_at_both_levels(self):
        for level in (clog.NORMAL, clog.DEBUG):
            self.cap.log.set_level(level)
            before = len(self.said())
            for code in CODES:
                ac.log_reason("claude", code)
            lines = self.said()[before:]
            self.assertEqual(len(lines), len(CODES), (level, lines))
            for code, line in zip(CODES, lines):
                self.assertRegex(line, r"^<text, 6 characters> checked, " + re.escape(ac.REASON_ALIASES.get(code, code)) + "$")
            for text in PRIVATE:
                ac.log_reason("claude", text)                     # anything that is not a code is written as 'other', never as itself
            self.assertEqual(set(self.said()[before + len(CODES):]), {"<text, 6 characters> checked, other"})
        self.assertTrue(set(CODES) <= set(ac.REASON_CODES) | set(ac.REASON_ALIASES.values()))
        # a check that really fails: an expired sign-in, and a slow command
        svc = self.service()
        self.put("reply", json.dumps({"type": "result", "subtype": "success", "is_error": True, "result": "OAuth token has expired " + " ".join(PRIVATE)}))
        self.assertEqual(svc.verify({"provider": "claude"})[1]["code"], "expired")
        self.assertTrue(self.said()[-1].endswith("checked, expired"), self.said()[-1])
        self.mode("slow")
        with mock.patch.object(ac, "VERIFY_LIMIT", 0.5):
            self.assertEqual(svc.verify({"provider": "claude"})[1]["code"], "slow")
        self.assertTrue(self.said()[-1].endswith("checked, slow"), self.said()[-1])
        # a place passed over is named by its code at Debug
        ac.log_passed_over("claude", "dangling_link")
        self.assertTrue(self.said()[-1].endswith("passed over a place, dangling_link"), self.said()[-1])
        everything = "\n".join(self.cap.lines())
        for never in PRIVATE + ("/Users", "OAuth", "expired " + PRIVATE[2]):
            self.assertNotIn(never, everything)

    def test_the_passed_over_loop_logs_at_debug_through_a_real_run(self):
        broken = self.d / "broken"
        broken.symlink_to(self.d / "gone")                          # place 1: a dangling link; place 2: the good command
        svc = ac.AiConnect(self.data, ai_providers.ClaudeSubscription(self.make(places=(str(broken), str(self.cmd)))), ai_providers.ChatGPTSubscription(
            ai_codex.CodexCommand(places=("/nowhere/codex",), walled=False, roots=(str(self.d),))))
        self.cap.log.set_level(clog.DEBUG)
        before = len(self.said())
        self.assertEqual(svc.verify({"provider": "claude"})[0], 200)
        lines = [x for x in self.said()[before:] if "passed over" in x]
        self.assertEqual(lines, ["<text, 6 characters> passed over a place, dangling_link"], self.said())
        self.cap.log.set_level(clog.NORMAL)
        before = len(self.said())
        self.assertEqual(svc.verify({"provider": "claude"})[0], 200)
        self.assertEqual([x for x in self.said()[before:] if "passed over" in x], [], "Normal level does not write it")

    def test_every_passed_over_code_is_named_at_debug(self):
        self.cap.log.set_level(clog.DEBUG)
        for code, shown in (("not_native", "not_native"), ("flags_missing", "flags_missing"), ("dangling_link", "dangling_link"), ("no_such_code", "other")):
            before = len(self.said())
            ac.log_passed_over("claude", code)
            lines = self.said()[before:]
            self.assertEqual(len(lines), 1, (code, lines))
            self.assertTrue(lines[0].endswith("passed over a place, " + shown), lines)

    def test_every_reason_code_logs_a_line_at_normal(self):
        self.cap.log.set_level(clog.NORMAL)
        for code in ac.REASON_CODES:
            before = len(self.said())
            ac.log_reason("claude", code)
            lines = self.said()[before:]
            self.assertEqual(len(lines), 1, (code, lines))
            self.assertTrue(lines[0].endswith("checked, " + code), lines)

    def test_api_key_and_signed_out_through_the_real_alias_path(self):
        self.cap.log.set_level(clog.NORMAL)
        for auth, code, logged in ((json.dumps({"loggedIn": True, "authMethod": "api_key"}), "wrong_kind", "api_key"),
                                   (json.dumps({"loggedIn": False, "authMethod": "none"}), "not_signed_in", "signed_out")):
            self.put("auth", auth)
            status, body = self.service().verify({"provider": "claude"})
            self.assertEqual((status, body["code"]), (409, code))
            self.assertTrue(self.said()[-1].endswith("checked, " + logged), (code, self.said()[-1]))


if __name__ == "__main__":
    unittest.main()
