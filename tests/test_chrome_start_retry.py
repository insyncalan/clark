"""A Chrome that closes its pipe before it answers its first call is started again (tests/test_server.py chrome(), first_answer()).
No browser: start_chrome is replaced by a fake that answers on a pipe or closes it. Fictional data only.

Run: python3 dev/run_tests.py test_chrome_start_retry
"""
import json
import os
import threading
import unittest
from unittest import mock

from _paths import ROOT  # noqa: F401
import test_server as ts


def answering(to_r, from_w_dup):
    """Reads the calls from the test and answers each one with an empty result (what a live Chrome does for Browser.getVersion)."""
    def run():
        buf = b""
        while True:
            chunk = os.read(to_r, 1 << 16)
            if not chunk:
                break
            buf += chunk
            while b"\0" in buf:
                raw, buf = buf.split(b"\0", 1)
                os.write(from_w_dup, json.dumps({"id": json.loads(raw)["id"], "result": {}}).encode() + b"\0")
        os.close(from_w_dup)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


class Starts(unittest.TestCase):
    def setUp(self):
        self.held = []
        self.addCleanup(lambda: [os.close(fd) for fd in self.held])

    def fake(self, plan):
        """plan: for each start 'dies' (the pipe is closed at once) or 'works'. Returns (start_chrome stand-in, list of the starts made)."""
        made = []

        def start(cmd, to_r, from_w):
            kind = plan[len(made)]
            made.append(kind)
            if kind == "works":
                answering(os.dup(to_r), os.dup(from_w))
            elif kind == "dies":
                self.held.append(os.dup(to_r))        # Chrome read the call and then closed its end: the test's read sees the end of the pipe
            elif kind == "gone":
                pass                                  # Chrome was already gone: the test's write meets a closed pipe
            return mock.Mock(args=["fake-chrome"], poll=lambda: None)
        return start, made

    def run_chrome(self, plan):
        start, made = self.fake(plan)
        with mock.patch.object(ts, "start_chrome", start), mock.patch.object(ts, "chrome_command", lambda c, p: [c, p]), \
                mock.patch.object(ts, "stop_chrome", lambda p: None), mock.patch.object(ts, "remove_profile", lambda p: None):
            with ts.chrome() as cdp:
                self.got = cdp.call("Browser.getVersion")
        return made

    def test_a_chrome_that_works_is_started_once(self):
        self.assertEqual(self.run_chrome(["works"]), ["works"])
        self.assertEqual(self.got, {})

    def test_a_chrome_that_closes_its_pipe_at_the_first_call_is_started_again(self):
        self.assertEqual(self.run_chrome(["dies", "works"]), ["dies", "works"])

    def test_a_chrome_that_was_already_gone_is_started_again(self):
        self.assertEqual(self.run_chrome(["gone", "works"]), ["gone", "works"])

    def test_two_dead_starts_then_a_good_one_is_still_used(self):
        self.assertEqual(self.run_chrome(["dies", "dies", "works"]), ["dies", "dies", "works"])

    def test_a_chrome_that_never_starts_fails_with_its_own_message_after_the_last_start(self):
        start, made = self.fake(["dies"] * ts.CHROME_START_TRIES)
        with mock.patch.object(ts, "start_chrome", start), mock.patch.object(ts, "chrome_command", lambda c, p: [c, p]), \
                mock.patch.object(ts, "stop_chrome", lambda p: None), mock.patch.object(ts, "remove_profile", lambda p: None):
            with self.assertRaises(RuntimeError) as cm:
                with ts.chrome() as cdp:
                    cdp.call("Target.getTargets")
        self.assertIn("Chrome closed the pipe", str(cm.exception))
        self.assertEqual(len(made), ts.CHROME_START_TRIES)

    def test_another_error_is_not_started_again(self):
        r, w = os.pipe()
        sink_r, sink_w = os.pipe()
        for fd in (r, w, sink_r, sink_w):
            self.addCleanup(os.close, fd)
        os.write(w, json.dumps({"id": 1, "error": {"code": -1, "message": "bad"}}).encode() + b"\0")
        with self.assertRaises(RuntimeError) as cm:
            ts.first_answer(ts._Pipe(sink_w, r))
        self.assertNotIn("closed the pipe", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
