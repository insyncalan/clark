"""Row 1626, the fix offered (AP8 to AP11): a broken shortcut with a working Claude elsewhere needs no action (the optional removal asks first and touches only that link);
each other failure shows its own words and one action, never a raw error; a chosen Claude is kept as a place pattern with no version folder and holds after an upgrade;
no action needs an administrator's password, installs without a click or loosens a safety rule. Fake providers; the real search over real files made as Mac programs
(the version and help runs are a fake `run`, so no file is executed).

Run: python3 dev/run_tests.py test_fix_offered_1626
"""
import os
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _paths import SRC  # noqa: F401
import test_ask_claude as base
from test_ai_connect_verify_1492 import Probe

from clark import ai_connect, ask, ask_claude as ac, fix_offered, readiness, settings

HOME = "/Users/zq9"
EXT = HOME + "/.vscode/extensions/anthropic.claude-code-{v}-darwin-arm64/resources/native-binary/claude"
LINK = HOME + "/.local/bin/claude"
BAD_WORDS = re.compile(r"sudo|password|administrator|Traceback|Errno|Exception|zq9", re.I)


class Fix(base.NativeProgram):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(fix_offered, "HOME", HOME)
        patch.start()
        self.addCleanup(patch.stop)

    def test_every_failure_gives_its_reason_and_one_action(self):
        label = "Claude"
        gone = [(LINK, "dangling_link")]
        # a broken shortcut with a working Claude elsewhere: no action; the optional removal is named and asks first
        ok = fix_offered.offer(label, "claude", None, EXT.format(v="2.1.325"), gone, ())
        self.assertEqual(ok["case"], "shortcut_ok")
        self.assertEqual(ok["reason"], "The Claude shortcut at ~/.local/bin/claude points to a folder that has gone. clark found a working Claude in VS Code (version 2.1.325) and is using it.")
        self.assertEqual(ok["action"], None)
        self.assertEqual((ok["optional"]["kind"], ok["optional"]["label"], ok["optional"]["asks"]), ("remove_link", "Remove the broken shortcut", True))
        # the 5 other cases, each its own words and 1 action
        cases = {
            "shortcut_broken": (fix_offered.offer(label, "claude", "not_installed", None, gone, ("~/.local/bin/claude",)), "copy"),
            "not_installed": (fix_offered.offer(label, "claude", "not_installed", None, [], ("~/.local/bin/claude", "/opt/homebrew/bin/claude")), "copy"),
            "too_old": (fix_offered.offer(label, "claude", "not_ready", None, [(HOME + "/.local/bin/claude", "flags_missing")], (), missing_flag="--safe-mode"), "copy"),
            "signed_out": (fix_offered.offer(label, "claude", "expired", EXT.format(v="2.1.325"), [], ()), "check_again"),
            "request_failed": (fix_offered.offer(label, "claude", "no_network", EXT.format(v="2.1.325"), [], ()), "check_again"),
        }
        seen = set()
        for case, (got, kind) in cases.items():
            self.assertEqual(got["case"], case)
            self.assertEqual(got["action"]["kind"], kind, case)
            self.assertIsNone(got["optional"] if case != "shortcut_broken" else None)
            self.assertNotRegex(got["reason"] + got["action"]["label"] + got["action"].get("text", ""), BAD_WORDS, case)
            seen.add(got["reason"])
        self.assertEqual(len(seen), 5, "5 different sets of words")
        self.assertIn("Install it with:", cases["shortcut_broken"][0]["reason"])
        self.assertIn("https://claude.com/claude-code", cases["shortcut_broken"][0]["action"]["text"])
        self.assertIn("~/.local/bin/claude", cases["not_installed"][0]["reason"])
        self.assertIn("/opt/homebrew/bin/claude", cases["not_installed"][0]["reason"])
        self.assertEqual(cases["too_old"][0]["reason"], "Bring Claude up to date: claude update. This version of Claude does not have the flag --safe-mode that clark needs.")
        self.assertNotIn("ran out on", cases["signed_out"][0]["reason"])      # no date without a source (ruling 03:10)
        self.assertIn("(offline)", cases["request_failed"][0]["reason"])
        for code, klass in (("no_network", "offline"), ("slow", "slow"), ("limit", "refused"), ("no_answer", "refused")):
            self.assertEqual(fix_offered.offer(label, "claude", code, None, [], ())["class"], klass)
        for code in ("not_signed_in", "wrong_kind", "expired"):
            self.assertEqual(fix_offered.offer(label, "claude", code, None, [], ())["case"], "signed_out", code)
        # the card a failed check leaves carries the offer, with no raw error
        connect = ai_connect.AiConnect(Path(tempfile.mkdtemp()), Probe("claude", failed="no_login", why="x"), Probe("chatgpt"))
        self.addCleanup(shutil.rmtree, connect.data_dir, True)
        connect.verify({"provider": "claude"})
        fix = connect.splash.view()["card"]["fix"]
        self.assertEqual((fix["case"], fix["action"]["kind"]), ("signed_out", "check_again"))
        self.assertNotRegex(repr(fix), BAD_WORDS)
        # the optional removal asks first and touches only that link
        link = self.d / "sh" / "claude"
        link.parent.mkdir()
        link.symlink_to(self.d / "gone")
        other = self.d / "sh" / "other"
        other.write_text("keep", encoding="utf-8")
        places = (str(link),)
        self.assertEqual(fix_offered.remove_broken(str(link), places, confirmed=False)[0], "asks")
        self.assertTrue(link.is_symlink(), "0 deletes without a click")
        good = self.program(folder=self.d / "good")
        self.assertEqual(fix_offered.remove_broken(str(good), (str(good),), confirmed=True)[0], "refused", "a working file is never touched")
        self.assertEqual(fix_offered.remove_broken(str(other), places, confirmed=True)[0], "refused", "a path that is not a listed shortcut is never touched")
        self.assertTrue(good.exists() and other.read_text(encoding="utf-8") == "keep")
        self.assertEqual(fix_offered.remove_broken(str(link), places, confirmed=True)[0], "removed")
        self.assertFalse(link.is_symlink() or link.exists())
        self.assertEqual(sorted(p.name for p in link.parent.iterdir()), ["other"], "0 files touched but the link")

    def test_a_chosen_claude_is_kept_across_an_upgrade_and_no_action_needs_admin(self):
        pattern = fix_offered.place_pattern(EXT.format(v="2.1.325"), HOME)
        self.assertEqual(pattern, "~/.vscode/extensions/anthropic.claude-code-*-darwin-arm64/resources/native-binary/claude")
        self.assertNotRegex(pattern, r"\d+\.\d+\.\d+", "0 version folders in the stored value")
        self.assertEqual(fix_offered.place_pattern("/opt/homebrew/bin/claude", HOME), "/opt/homebrew/bin/claude")
        # two Claudes found: each is listed with its version, and the choice is stored as the pattern
        self.program(folder=self.d / "ext-2.1.325")
        self.program(folder=self.d / "brew")
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        places = (str(self.d / "ext-*" / "claude"), str(self.d / "brew" / "claude"))
        command = ac.ClaudeCommand(places=places, roots=(str(self.d),))
        claude = Probe("claude")
        claude.command = command
        connect = ai_connect.AiConnect(d, claude, Probe("chatgpt"))
        listed = connect.ready()[1]["places"]
        self.assertEqual(len(listed), 2, "several Claudes: a picker lists each with its version")
        chosen = listed[0]["pattern"]
        self.assertNotRegex(chosen, r"\d+\.\d+\.\d+")
        status, body = connect.place({"provider": "claude", "action": "choose", "pattern": chosen})
        self.assertEqual(status, 200, body)
        self.assertEqual(settings.ai_read(d)["claude_place"], chosen)
        self.assertEqual(command.places[0], chosen, "the chosen place is tried first")
        # a simulated upgrade: a new clark reads the file, and the extension folder has a new version
        claude2 = Probe("claude")
        claude2.command = ac.ClaudeCommand(places=places, roots=(str(self.d),))
        ai_connect.AiConnect(d, claude2, Probe("chatgpt"))
        self.assertEqual(claude2.command.places[0], chosen, "kept across an upgrade")
        (self.d / "ext-2.1.325" / "claude").unlink()
        new = self.program(folder=self.d / "ext-2.1.326")
        self.assertEqual(ac.find_command((chosen,), roots=(str(self.d),)), (new, None), "the pattern finds the new version folder")
        # a pattern that was not one of the found ones is refused: no safety rule is loosened by a choice
        for bad in ("/tmp/evil/*/claude", "~/../../x/claude", 5, "", "~/.vscode/extensions/*/claude"):
            self.assertEqual(connect.place({"provider": "claude", "action": "choose", "pattern": bad})[0], 400, repr(bad))
        self.assertEqual(settings.ai_read(d)["claude_place"], chosen)
        # 0 actions need a password, an install without a click, or a looser rule
        every = [fix_offered.offer("Claude", "claude", c, None, p, ("~/.local/bin/claude",)) for c in (None, "not_installed", "not_signed_in", "wrong_kind", "expired", "no_network", "slow", "limit", "no_answer", "not_ready")
                 for p in ([], [(LINK, "dangling_link")], [(LINK, "flags_missing")], [(LINK, "not_native")])]
        for got in every:
            for part in (got["action"], got["optional"]):
                if part:
                    self.assertIn(part["kind"], ("remove_link", "copy", "check_again"), "no kind installs or changes a rule")
                    self.assertNotRegex(" ".join(str(v) for v in part.values()), BAD_WORDS)
            self.assertNotRegex(got["reason"], BAD_WORDS)


for _name in dir(base.NativeProgram):            # the inherited rule tests belong to test_ask_claude; only the two of this row run here
    if _name.startswith("test_") and _name not in ("test_every_failure_gives_its_reason_and_one_action", "test_a_chosen_claude_is_kept_across_an_upgrade_and_no_action_needs_admin"):
        setattr(Fix, _name, None)


if __name__ == "__main__":
    unittest.main()


class Wired(base.Fake):
    """The words that reach the person come from the real check: the flag that is missing is named (the result of the check is passed to offer)."""
    native = True

    def test_a_command_without_a_needed_flag_names_that_flag_in_the_offer(self):
        self.put("help", "\n".join(f"  {f} <x>   something" for f in (*ac.NEEDED_FLAGS, ac.MODEL_FLAG) if f != "--safe-mode"))
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        claude = Probe("claude", failed="unreadable", why="x")
        claude.command = self.make()
        connect = ai_connect.AiConnect(d, claude, Probe("chatgpt"))
        connect.verify({"provider": "claude"})
        fix = connect.splash.view()["card"]["fix"]
        self.assertEqual(fix["case"], "too_old")
        self.assertIn("--safe-mode", fix["reason"], "the flag the command lacks is named")
        self.assertEqual(fix["action"]["text"], "claude update")
