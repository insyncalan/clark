"""Row 1626, piece 1 (the search; the report, the splash, the strip and the card are not built here): the search for Claude: a broken or unsafe entry is passed over with a fixed reason code, never run, and the next
place is tried; a checked file is remembered once; a command found through PATH only is reported and not run.
Every entry here is a real file made as a Mac program, checked by the real native rule; the version and help runs are a fake `run`, so no file is executed."""
import os
from unittest import mock

from _paths import SRC  # noqa: F401

from clark import ask_claude as ac
import test_ask_claude as base

VERSION_OK = b"2.1.312 (Claude Code)\n"


class Search(base.NativeProgram):
    def setUp(self):
        super().setUp()
        self.runs = []                      # every command line the search ran, in order
        self.outputs = {}                   # path -> (version run, help run), each (status, out)
        patch = mock.patch.object(ac, "run", side_effect=self.fake_run)
        patch.start()
        self.addCleanup(patch.stop)

    def fake_run(self, args, data, env, limit, max_out, stop=None):
        self.runs.append(list(args))
        version, help_run = self.outputs[args[0]]
        status, out = version if args[1] == "--version" else help_run
        return status, out, None

    def mac(self, name, version=("ok", VERSION_OK), help_text=None, **kw):
        path = self.program(folder=self.d / name, **kw)
        self.outputs[str(path)] = (version, ("ok", (base.HELP if help_text is None else help_text).encode()))
        return path

    def runs_of(self, path):
        return [r for r in self.runs if r[0] == str(path)]

    def test_the_search_passes_over_a_broken_link_and_finds_a_moved_folder(self):
        good = self.mac("good")
        broken = self.d / "broken"
        broken.symlink_to(self.d / "gone")
        places = (str(broken), str(good))
        self.assertEqual(ac.find_command(places, roots=(str(self.d),)), (good, None))
        self.assertEqual([(p, c) for p, r, c in ac.candidates(places, (str(self.d),)) if r is None], [(str(broken), "dangling_link")])
        provider = self.make(places=places)                       # the whole search, not only the listing
        self.assertEqual(provider.command(), (good, None))
        self.assertEqual(provider.passed_over, [(str(broken), "dangling_link")])
        self.assertIsNone(provider.failed)
        # the extension folder moves: 2.1.323 removed, 2.1.325 present, the next search answers 2.1.325, never the removed one
        pattern = str(self.d / "ext-*" / "claude")
        old = self.mac("ext-2.1.323")
        provider = self.make(places=(pattern,))
        self.assertEqual(provider.command(), (old, None))
        old.unlink()
        new = self.mac("ext-2.1.325")
        self.assertEqual(provider.command(), (new, None))
        self.assertEqual(ac.PLACES.count("~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude"), 1)
        self.assertEqual(len(ac.PLACES), 7)

    def test_all_broken_links_are_logged_as_unreadable_the_code_the_log_already_knows(self):
        broken = self.d / "broken"
        broken.symlink_to(self.d / "gone")
        provider = self.make(places=(str(broken),))
        self.assertEqual(provider.command()[0], None)
        self.assertEqual(provider.passed_over, [(str(broken), "dangling_link")], "the report still says dangling_link")
        self.assertEqual(provider.failed, "unreadable", "the log has no dangling_link line; the old code is kept")
        self.assertEqual(self.runs, [])

    def test_a_failed_stat_after_a_good_resolve_is_unreadable_not_a_dangling_link(self):
        ghost = self.d / "ghost" / "claude"                     # resolves in the search, then stat() fails (the file went in between)
        good = self.mac("good")

        def found(places, roots, passed, skip):
            return (good if ghost in skip else ghost), None, None
        with mock.patch.object(ac, "find_checked", side_effect=found):
            provider = self.make(places=(str(ghost), str(good)))
            self.assertEqual(provider.command(), (good, None))
        self.assertEqual(provider.passed_over, [(str(ghost), "unreadable")])

    def test_unsafe_entries_are_passed_over_with_their_reason_and_never_run(self):
        good = self.mac("good")
        script = self.mac("script", head=b"#!/bin/sh\n")              # a script: not a Mac program
        writable = self.mac("writable", mode=0o777)                  # writable by others
        stranger = self.mac("stranger")                              # a file another user owns
        real_stat = os.stat

        def stat_of_a_stranger(p, *a, **k):
            st = real_stat(p, *a, **k)
            if str(p) == str(stranger):
                return os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink, os.getuid() + 1, st.st_gid, st.st_size,
                                       st.st_atime, st.st_mtime, st.st_ctime))
            return st
        with mock.patch.object(os, "stat", side_effect=stat_of_a_stranger):
            for bad, code in ((script, "not_mac"), (writable, "owner"), (stranger, "owner")):
                provider = self.make(places=(str(bad), str(good)))
                self.assertEqual(provider.command(), (good, None), bad.parent.name)
                self.assertEqual(provider.passed_over, [(str(bad), code)], bad.parent.name)
            self.assertEqual(ac.native_reason(stranger, (str(self.d),)), "owner", "the stranger is refused for its owner and nothing else")
            self.assertEqual(ac.native_reason(writable, (str(self.d),)), "owner")
        for bad in (script, writable, stranger):
            self.assertEqual(self.runs_of(bad), [], "0 runs of a refused entry")

    def test_a_version_or_flag_failure_is_passed_over_and_asks_no_question(self):
        good = self.mac("good")
        bad_version = self.mac("badversion", version=("ok", b"not a version\n"))
        no_flag = self.mac("noflag", help_text=base.HELP.replace("--tools", "--other"))
        for bad, code in ((bad_version, "version"), (no_flag, "flags_missing")):
            provider = self.make(places=(str(bad), str(good)))
            self.assertEqual(provider.command(), (good, None))
            self.assertEqual(provider.passed_over, [(str(bad), code)])
        self.assertFalse(any("--print" in r for r in self.runs), "0 questions sent")
        provider = self.make(places=(str(bad_version), str(no_flag)))      # all bad: every reason is reported, the answer is a refusal
        self.assertEqual(provider.command(), (None, ac.CANT_USE))
        self.assertEqual([c for _p, c in provider.passed_over], ["version", "flags_missing"])

    def test_a_command_found_through_path_only_is_reported_and_never_run(self):
        on_path = self.mac("onpath")
        provider = self.make(places=(str(self.d / "none"),))
        with mock.patch.object(ac.shutil, "which", return_value=str(on_path)) as which:
            path, why = provider.command()
        self.assertEqual((path, why, provider.path_only), (None, ac.NOT_ELSEWHERE, True))
        self.assertEqual(which.call_count, 1, "the PATH is looked up once per search")
        self.assertEqual(self.runs, [], "0 runs")

    def test_every_checked_file_is_remembered_so_a_broken_first_entry_is_not_checked_again(self):
        bad = self.mac("bad", version=("ok", b"not a version\n"))
        good = self.mac("good")
        provider = self.make(places=(str(bad), str(good)))
        results = []
        for _ in range(3):
            results.append((provider.command(), provider.passed_over, provider.failed, provider.flag_code))
        self.assertEqual(results[0], ((good, None), [(str(bad), "version")], None, results[0][3]))
        self.assertEqual(results[1], results[0], "the first call and a repeat give the same answer, reason code and flag code")
        self.assertEqual(results[2], results[0])
        self.assertEqual(len(self.runs_of(bad)), 1, "the broken entry's version was asked once, not once per call")
        self.assertEqual(len(self.runs_of(good)), 2, "the good one's version and help, once")

    def test_a_bad_then_good_pair_do_not_evict_each_other_and_a_flag_failure_keeps_its_code(self):
        no_flag = self.mac("noflag", help_text=base.HELP.replace("--tools", "--other"))
        good = self.mac("good")
        provider = self.make(places=(str(good), str(no_flag)))
        provider.command()
        provider.places = (str(no_flag), str(good))
        first = (provider.command(), provider.passed_over)
        again = (provider.command(), provider.passed_over)
        self.assertEqual(first, ((good, None), [(str(no_flag), "flags_missing")]))
        self.assertEqual(again, first)
        self.assertEqual(len(self.runs), 4, "version and help of each file, once")

    def test_a_changed_file_drops_only_its_own_old_memory(self):
        a = self.mac("a")
        b = self.mac("b")
        provider = self.make(places=(str(a), str(b)))
        provider.command()
        provider.places = (str(b),)
        provider.command()
        before = len(self.runs)
        a.write_bytes(a.read_bytes() + b"\x01")                         # size changes: another key for the same path
        provider.places = (str(a),)
        self.assertEqual(provider.command(), (a, None))
        self.assertEqual(len(self.runs), before + 2, "the changed file is checked again")
        self.assertEqual(sorted(k[0] for k in provider.checked), sorted([str(a), str(b)]), "one entry per file; the changed file's old one is gone")
        provider.places = (str(b),)
        provider.command()
        self.assertEqual(len(self.runs), before + 2, "the other file's memory stayed")

    def test_a_later_slow_entry_is_reported_as_slow_and_is_not_remembered(self):
        bad = self.mac("bad", version=("ok", b"not a version\n"))
        slow = self.mac("slow", version=("slow", b""))
        provider = self.make(places=(str(bad), str(slow)))
        self.assertEqual(provider.command(), (None, ac.CANT_USE))
        self.assertEqual(provider.failed, "slow")
        self.assertEqual(provider.passed_over, [(str(bad), "version"), (str(slow), "slow")])
        self.assertEqual([k[0] for k in provider.checked], [str(bad)], "a check that ran out of time is not remembered")
        provider.command()
        self.assertEqual(len(self.runs_of(slow)), 2, "the slow one is checked again on the next call")
        self.assertEqual(len(self.runs_of(bad)), 1)
