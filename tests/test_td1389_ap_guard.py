"""TD 1389 AP1-2: behaviour guards written BEFORE the refactor of AiService.suggest (ai_service.py) and reach.readable_files (reach.py).
They pin what each branch returns today, so a refactor that keeps them green changes no behaviour. Fictional data; fake provider and a stub service.
Run: python3 dev/run_tests.py test_td1389_ap_guard"""
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from _paths import SRC  # noqa: F401

from clark import ai_menu, ai_service, ask, reach
from clark import platform as pl
from test_ai_route import Fake

BODY = {"option": "rewrite", "place": "client_message", "text": "We will send the plan on Friday and confirm the date with you."}


def said(text):
    return "<<<SUGGESTION\n" + BODY["text"] + (" " + text if text else "") + "\nSUGGESTION>>>"


class Stub:
    """The ask service as AiService uses it: a provider and the switch (`on` is read at each call; a list is read one value per call)."""

    def __init__(self, provider, on=True):
        self.provider, self.on = provider, on

    def enabled(self):
        return self.on.pop(0) if isinstance(self.on, list) else self.on


class Suggest(unittest.TestCase):
    def setUp(self):
        self.p = Fake()
        self.p.reply = said("Thank you.")
        self.svc = Stub(self.p)
        self.ai = ai_service.AiService(self.svc, None)

    def run_it(self, body=None, **more):
        return self.ai.suggest(dict(BODY, **more) if body is None else body)

    def assertFail(self, got, status, code, message=None):
        self.assertEqual(got, (status, {"ok": False, "code": code, "message": message or ai_service.MESSAGES[code]}))

    def assertFree(self):
        self.assertFalse(self.ai.run_lock.locked())

    def test_a_body_of_the_wrong_shape_is_a_bad_request_and_nothing_is_sent(self):
        for body in (None, [], "x", {}, {"option": "rewrite", "place": "notes"}, dict(BODY, extra="x"), dict(BODY, text=5),
                     dict(BODY, place="nowhere"), dict(BODY, project=""), dict(BODY, instruction=None)):
            self.assertFail(self.ai.suggest(body), 400, "bad_request")
        self.assertEqual(self.p.requests, [])

    def test_a_secret_in_the_text_or_the_instruction_is_refused_before_the_provider(self):
        key = "pass" + "word: " + "hunter2" * 2          # built in parts so the scan does not see a secret
        for body in (dict(BODY, text=key), dict(BODY, instruction=key, option="custom")):
            self.assertFail(self.ai.suggest(body), 400, "secret")
        self.assertEqual(self.p.requests, [])

    def test_a_project_is_refused_with_no_store_and_with_a_store_that_does_not_know_it(self):
        self.assertFail(self.run_it(project="PUB"), 400, "bad_request")
        with mock.patch.object(ai_menu, "known_for", return_value=None) as known:
            self.ai.store = object()
            self.assertFail(self.run_it(project="PUB"), 400, "bad_request")
            known.assert_called_once_with(self.ai.store, "PUB")
        self.assertEqual(self.p.requests, [])

    def test_a_project_the_store_knows_reaches_the_reply_check_as_known(self):
        known = ai_menu.Known(codes=["PUB"], ids=["PUB-A-001"], people=["Site manager"])
        with mock.patch.object(ai_menu, "known_for", return_value=known), \
                mock.patch.object(ai_menu, "check_reply", wraps=ai_menu.check_reply) as check:
            self.ai.store = object()
            self.assertTrue(self.run_it(project="PUB")[1]["ok"])
        self.assertIs(check.call_args[0][5], known)

    def test_off_not_signed_in_and_busy_are_409_in_that_order(self):
        self.svc.on = False
        self.assertFail(self.run_it(), 409, "off")
        self.svc.on = True
        self.p.connected = False
        self.assertFail(self.run_it(), 409, "not_signed_in")
        self.p.connected = True
        self.ai.run_lock.acquire()
        self.assertFail(self.run_it(), 409, "busy")
        self.ai.run_lock.release()
        self.assertEqual(self.p.requests, [])

    def test_a_request_the_menu_refuses_is_400_refused_with_its_own_words(self):
        status, got = self.run_it(option="nope")
        self.assertEqual((status, got["ok"], got["code"]), (400, False, "refused"))
        self.assertTrue(got["message"])
        self.assertFree()
        self.assertEqual(self.p.requests, [])

    def test_the_switch_turned_off_just_before_the_run_is_409_off_and_the_lock_is_free(self):
        self.svc.on = [True, False]          # state() sees it on, the second look sees it off
        self.assertFail(self.run_it(), 409, "off")
        self.assertFree()
        self.assertEqual(self.p.requests, [])

    def test_a_good_reply_is_html_notes_and_changes_and_the_lock_is_free(self):
        status, got = self.run_it()
        self.assertEqual((status, got["ok"], sorted(got)), (200, True, ["changes", "html", "notes", "ok"]))
        self.assertIn("Thank you.", got["html"])
        self.assertEqual({c["op"] for c in got["changes"]} - {"same", "del", "add"}, set())
        self.assertEqual([c["text"].strip() for c in got["changes"] if c["op"] == "add"], ["Thank you."])
        self.assertEqual(len(self.p.requests), 1)
        self.assertFree()

    def test_the_stop_flag_of_an_earlier_run_is_cleared_as_a_new_run_starts(self):
        self.ai.stopped.set()
        self.assertTrue(self.run_it()[1]["ok"])
        self.assertFalse(self.ai.stopped.is_set())

    def test_a_provider_fault_is_the_plain_failed_line(self):
        with mock.patch.object(self.p, "ask", side_effect=RuntimeError("/Users/x/key")):
            got = self.run_it()
        self.assertFail(got, 200, "failed", ai_service.MESSAGES["failed"])
        self.assertNotIn("/Users", str(got))
        self.assertFree()

    def test_a_reply_that_holds_the_canary_is_dropped_as_held(self):
        with mock.patch.object(ask, "leaks", return_value=True):
            self.assertFail(self.run_it(), 200, "held")
        self.assertFree()

    def test_a_stop_during_the_run_is_stopped(self):
        def ask_then_stop(request):
            self.ai.stopped.set()
            return said("Thank you.")
        with mock.patch.object(self.p, "ask", side_effect=ask_then_stop):
            self.assertFail(self.run_it(), 200, "stopped")
        self.assertFree()

    def test_a_provider_failure_line_is_shown_with_its_code_only_when_it_is_a_known_line(self):
        for line, code in ai_service.PROVIDER_LINES.items():
            with mock.patch.object(self.p, "ask", return_value=ask.Failure(line)):
                self.assertEqual(self.run_it(), (200, {"ok": False, "code": code, "message": line}), line)
        with mock.patch.object(self.p, "ask", return_value=ask.Failure("some /path fault")):
            self.assertFail(self.run_it(), 200, "failed")
        self.assertFree()

    def test_a_reply_that_is_not_text_is_failed(self):
        for reply in (None, 5, ["x"]):
            with mock.patch.object(self.p, "ask", return_value=reply):
                self.assertFail(self.run_it(), 200, "failed")

    def test_a_reply_the_check_refuses_is_failed_with_the_checks_message(self):
        self.p.reply = said("See https://example.com now.")
        status, got = self.run_it()
        checked = ai_menu.check_reply(self.p.reply, BODY["text"], "rewrite", "client_message", (), None)
        self.assertFalse(checked["ok"])
        self.assertEqual((status, got), (200, {"ok": False, "code": "failed", "message": checked["message"]}))

    def test_text_that_cannot_be_turned_into_html_is_the_fixed_failed_line(self):
        with mock.patch.object(ai_menu, "to_html", side_effect=ValueError("x")):
            self.assertFail(self.run_it(), 200, "failed", "The suggestion couldn't be used. Try again.")
        self.assertFree()


def touch(path, data=b"x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class Readable(unittest.TestCase):
    """readable_files on one tree that meets every branch: noise, a left-out folder, a link, a secret, a hard link, a never place, the caps."""

    def setUp(self):
        patch = mock.patch.object(pl, "system", return_value=pl.MAC)
        patch.start()
        self.addCleanup(patch.stop)
        self.t = Path(os.path.realpath(tempfile.mkdtemp(prefix="clark-test-")))
        self.addCleanup(shutil.rmtree, self.t, True)
        self.home, self.src = self.t / "home", self.t / "home" / "Projects" / "work"
        self.data = self.home / "Library" / "Application Support" / "clark"
        self.data.mkdir(parents=True)
        for rel in ("a.txt", "sub/b.md", "sub/deeper/c.docx", "skipme/d.txt", "skipme/e/f.txt", "keep/g.txt"):
            touch(self.src / rel)
        touch(self.src / ".env")
        touch(self.src / "sub" / ".aws" / "credentials")
        touch(self.src / ".DS_Store")
        touch(self.src / ".Trash" / "old.txt")
        os.symlink(self.src / "a.txt", self.src / "link.txt")
        os.symlink(self.src / "sub", self.src / "linkdir")
        os.link(self.src / "a.txt", self.src / "second-name.txt")
        self.folders = [str(self.src)]

    def listing(self, folders=None, leave_out=None):
        reasons = {}
        files, skipped, stopped = reach.readable_files(self.folders if folders is None else folders, str(self.data), reasons,
                                                       home_dir=self.home, leave_out=leave_out)
        return [str(f.relative_to(self.src)) for f in files], skipped, stopped, reasons

    def test_the_whole_tree(self):
        files, skipped, stopped, reasons = self.listing()
        self.assertEqual(files, ["keep/g.txt", "skipme/d.txt", "skipme/e/f.txt", "sub/b.md", "sub/deeper/c.docx"])
        self.assertEqual((skipped, stopped), (6, False))
        self.assertEqual(reasons, {reach.SECRET: 2, reach.LINK: 1, reach.LINKED: 3})      # .env and .aws; linkdir; a.txt, second-name.txt, link.txt
        self.assertEqual(self.listing(), (files, skipped, stopped, reasons))      # a second look gives the same

    def test_what_the_person_left_out_is_never_entered_listed_or_counted(self):
        base = self.listing()
        cut = {str(self.src): lambda names: names[:1] == ("skipme",)}
        files, skipped, stopped, reasons = self.listing(leave_out=cut)
        self.assertEqual(files, ["keep/g.txt", "sub/b.md", "sub/deeper/c.docx"])
        self.assertEqual((skipped, stopped, reasons), (base[1], False, base[3]))
        deep = {str(self.src): lambda names: names == ("sub", "deeper")}
        self.assertEqual(self.listing(leave_out=deep)[0], ["keep/g.txt", "skipme/d.txt", "skipme/e/f.txt", "sub/b.md"])
        self.assertEqual(self.listing(leave_out={str(self.t / "elsewhere"): lambda names: True})[:3], base[:3])      # a folder not saved is ignored
        self.assertEqual(self.listing(leave_out={"a\0b": lambda names: True})[:3], base[:3])

    def test_a_saved_folder_inside_a_never_place_is_skipped_once_and_not_looked_into(self):
        files, skipped, stopped, reasons = self.listing([str(self.data)])
        self.assertEqual((files, skipped, stopped), ([], 1, False))
        self.assertEqual(sum(reasons.values()), 1)

    def test_each_cap_stops_the_listing_and_counts_once_with_its_reason(self):
        for name, value, why in (("MAX_FILES", 2, reach.TOO_MANY), ("MAX_ENTRIES", 4, reach.TOO_MANY_ENTRIES)):
            with mock.patch.object(reach, name, value):
                files, skipped, stopped, reasons = self.listing()
            self.assertTrue(stopped, name)
            self.assertEqual(reasons.get(why), 1, name)
            self.assertLessEqual(len(files), 4, name)
        with mock.patch.object(reach, "MAX_TOTAL_BYTES", 2):
            files, skipped, stopped, reasons = self.listing()
        self.assertEqual((len(files), stopped, reasons.get(reach.TOO_BIG)), (2, True, 1))
        with mock.patch.object(reach, "MAX_DEPTH", 1):
            files, skipped, stopped, reasons = self.listing()
        self.assertEqual((stopped, reasons.get(reach.TOO_DEEP)), (True, 2))
        self.assertNotIn("sub/deeper/c.docx", files)
        ticks = iter(range(0, 10 ** 6, 100))
        with mock.patch.object(reach, "CLOCK", lambda: next(ticks)):
            files, skipped, stopped, reasons = self.listing()
        self.assertEqual((stopped, reasons.get(reach.TOO_SLOW)), (True, 1))

    def test_a_file_that_goes_before_it_is_measured_is_counted_as_not_there(self):
        real = os.lstat
        gone = str(self.src / "keep" / "g.txt")

        def lstat(p, *a, **k):
            if str(p) == gone:
                raise FileNotFoundError(p)
            return real(p, *a, **k)
        with mock.patch.object(reach.os, "lstat", lstat):
            files, skipped, stopped, reasons = self.listing()
        self.assertNotIn("keep/g.txt", files)
        self.assertEqual(reasons.get(reach.NOT_THERE), 1)

    def test_a_folder_that_cannot_be_opened_is_counted(self):
        def walk(root, followlinks=False, onerror=None):
            onerror(OSError("no"))
            return iter(())
        with mock.patch.object(reach.os, "walk", walk):
            files, skipped, stopped, reasons = self.listing()
        self.assertEqual((files, skipped, stopped, reasons), ([], 1, False, {"a folder couldn't be opened": 1}))

    def test_the_same_file_in_two_saved_folders_is_listed_once(self):
        files, *_ = self.listing([str(self.src), str(self.src / "sub")])
        self.assertEqual(files.count("sub/b.md"), 1)

    def test_a_link_by_two_names_and_noise_are_not_listed(self):
        files, *_ = self.listing()
        for name in ("a.txt", "second-name.txt", "link.txt", ".DS_Store", ".Trash/old.txt", ".env"):
            self.assertNotIn(name, files)


if __name__ == "__main__":
    unittest.main()
