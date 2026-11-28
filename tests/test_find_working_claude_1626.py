"""Row 1626, piece 1 (the search; the report, the splash, the strip and the card are not built here): the search for Claude: a broken or unsafe entry is passed over with a fixed reason code, never run, and the next
place is tried; nothing remembers a version folder; a command found through PATH only is reported and not run."""
import os
from pathlib import Path
from unittest import mock

from _paths import SRC  # noqa: F401

from clark import ask_claude as ac, platform
import test_ask_claude as base


class Search(base.NativeProgram):
    def make_fake(self, name, mode="ok", help_text=None):
        folder = self.d / name
        folder.mkdir()
        cmd = folder / "claude"
        cmd.write_text(base.FAKE.replace("@PYTHON@", base.sys.executable), encoding="utf-8")
        cmd.chmod(0o755)
        (folder / "mode").write_text(mode, encoding="utf-8")
        (folder / "help").write_text(base.HELP if help_text is None else help_text, encoding="utf-8")
        (folder / "auth").write_text(base.SIGNED_IN, encoding="utf-8")
        return cmd

    def calls_of(self, cmd):
        p = cmd.parent / "calls.jsonl"
        return [base.json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

    def test_the_search_passes_over_a_broken_link_and_finds_a_moved_folder(self):
        good = self.program()
        broken = self.d / "broken"
        broken.symlink_to(self.d / "gone")
        places = (str(broken), str(good))
        self.assertEqual(ac.find_command(places, roots=(str(self.d),)), (good, None))
        self.assertEqual([(p, c) for p, r, c in ac.candidates(places, (str(self.d),)) if r is None], [(str(broken), "dangling_link")])
        provider = self.make(places=places)
        # the extension folder moves: 2.1.323 removed, 2.1.325 present, the next check finds 2.1.325 and keeps no folder name
        ext = self.d / "ext"
        old = self.program(folder=ext / "anthropic.claude-code-2.1.323" / "bin")
        pattern = str(ext / "anthropic.claude-code-*" / "bin" / "claude")
        self.assertEqual(ac.find_command((pattern,), roots=(str(self.d),)), (old, None))
        old.unlink()
        new = self.program(folder=ext / "anthropic.claude-code-2.1.325" / "bin")
        self.assertEqual(ac.find_command((pattern,), roots=(str(self.d),)), (new, None))
        self.assertEqual(ac.PLACES.count("~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude"), 1)
        self.assertEqual(len(ac.PLACES), 7)
        self.assertFalse(any("2.1.323" in str(k) for k in provider.checked), "0 stored folder names")
        self.assertFalse(any("2.1.323" in str(v) for v in vars(provider).values()), "0 stored folder names")

    def test_unsafe_and_path_only_entries_are_never_run(self):
        script = self.make_fake("script")                       # a script: not a Mac program
        bad_version = self.make_fake("badversion", mode="badversion")
        no_flag = self.make_fake("noflag", help_text=base.HELP.replace("--tools", "--other"))
        writable = self.program(folder=self.d / "w", mode=0o666)
        notmac = self.program(folder=self.d / "n", head=b"#!/bin/sh\n")
        good = self.make_fake("good")
        with mock.patch.object(platform, "system", return_value=platform.MAC):
            # each unsafe entry comes first, is passed over with its reason, and a later good one is used
            for bad, code in ((script, "not_mac"), (notmac, "not_mac"), (writable, "owner")):
                provider = self.make(places=(str(bad), str(good)))
                with mock.patch.object(ac, "native_problem", side_effect=lambda r, roots, real=ac.native_problem: None if str(r) == str(good) else real(r, roots)):
                    self.assertEqual(provider.command(), (good, None))
                self.assertEqual(provider.passed_over, [(str(bad), code)])
            self.assertEqual(self.calls_of(script), [], "0 runs of a script")
            self.assertEqual(self.calls_of(notmac), [], "0 runs")
            # a version or flag failure is passed over too, and the later good one is used
            for bad, code in ((bad_version, "version"), (no_flag, "flags_missing")):
                provider = self.make(places=(str(bad), str(good)))
                with mock.patch.object(ac, "native_problem", return_value=None):
                    self.assertEqual(provider.command(), (good, None))
                self.assertEqual(provider.passed_over, [(str(bad), code)])
                self.assertFalse(any("--print" in c["args"] for c in self.calls_of(bad)), "0 questions sent")
            # all bad: every reason is reported, and the answer is still a refusal
            provider = self.make(places=(str(bad_version), str(no_flag)))
            with mock.patch.object(ac, "native_problem", return_value=None):
                path, why = provider.command()
            self.assertEqual((path, why), (None, ac.CANT_USE))
            self.assertEqual([c for _p, c in provider.passed_over], ["version", "flags_missing"])
            # a command found through PATH only is reported and never run
            path_only = self.make_fake("onpath")
            provider = self.make(places=(str(self.d / "none"),))
            with mock.patch.object(ac.shutil, "which", return_value=str(path_only)):
                path, why = provider.command()
            self.assertEqual((path, why, provider.path_only), (None, ac.NOT_ELSEWHERE, True))
            self.assertEqual(self.calls_of(path_only), [], "0 runs")
