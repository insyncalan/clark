"""#1453 part 1: the old file of a changed, removed, reset or renamed slash command is kept in `ask-commands/.history` (ask_commands.py). No browser.

Run: python3 dev/run_tests.py test_ask_commands_history_1453
"""
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _paths import ROOT  # noqa: F401  (puts src/ on the path)
from clark import ask_commands as ac
from clark.ask_commands_service import AskCommandsService

GOOD = {"name": "check", "menu": "Check it", "text": "Look at {item}", "scope": "item", "result": "answer"}
BI = ("history", "new", "who")
STAMP = re.compile(r"^check-\d{8}-\d{6}(-\d+)?\.json$")


def version(n):
    return {**GOOD, "text": "Version %d" % n}


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.hist = self.root / "ask-commands" / ".history"

    def files(self, sub="", sub_hist=None):
        return ac.AskCommands(self.root, BI, sub)

    def old_texts(self, folder):
        return sorted(json.loads(p.read_text(encoding="utf-8"))["text"] for p in folder.glob("*.json"))

    def test_a_change_moves_the_old_file_to_the_history_folder(self):
        for sub, folder in (("ABC", self.hist / "ABC"), ("", self.hist)):
            s = self.files(sub)
            with mock.patch("time.time", return_value=1795000000):
                s.write(version(1))
                s.write(version(2))
                s.write(version(3))
            names = sorted(p.name for p in folder.glob("*.json"))
            self.assertEqual(len(names), 2, (sub, names))
            self.assertTrue(all(STAMP.match(n) for n in names), names)
            self.assertEqual(sum(1 for n in names if re.search(r"-\d{6}-\d+\.json$", n)), 1, names)   # same second: a suffix
            self.assertEqual(self.old_texts(folder), ["Version 1", "Version 2"])
            live = json.loads((s.folder / "check.json").read_text(encoding="utf-8"))
            self.assertEqual(live["text"], "Version 3")

    def test_only_the_last_10_versions_of_a_command_are_kept(self):
        s = self.files("ABC")
        other = self.files("XYZ")
        s.write({**GOOD, "name": "foo"})
        other.write(version(0))
        s.write({**GOOD, "name": "foo-20261130-101010"})
        other.write(version(1))
        clock = [1795000000]
        with mock.patch("time.time", side_effect=lambda: clock[0]):
            s.write(version(0))
            for i in range(1, 12):
                clock[0] += 1
                s.write(version(i))
            s.write({**GOOD, "name": "foo", "text": "changed"})
            s.write({**GOOD, "name": "foo-20261130-101010", "text": "changed"})
        folder = self.hist / "ABC"
        mine = [p for p in folder.glob("*.json") if STAMP.match(p.name)]
        self.assertEqual(len(mine), 10)
        self.assertEqual(self.old_texts_of(mine), sorted("Version %d" % i for i in range(1, 11)))
        self.assertEqual(len([p for p in folder.glob("foo-*.json") if re.fullmatch(r"foo-\d{8}-\d{6}(-\d+)?\.json", p.name)]), 1)
        self.assertEqual(len([p for p in folder.glob("foo-20261130-101010-*.json")]), 1)
        self.assertEqual(len(list((self.hist / "XYZ").glob("*.json"))), 1)

    def old_texts_of(self, paths):
        return sorted(json.loads(p.read_text(encoding="utf-8"))["text"] for p in paths)

    def test_history_files_are_not_listed_as_commands(self):
        s = self.files("ABC")
        s.write(version(1))
        s.write(version(2))
        self.files("").write(version(1))
        self.files("").write(version(2))
        self.assertTrue(any((self.hist / "ABC").glob("*.json")))
        self.assertEqual(s.read(), ([version(2)], []))
        self.assertEqual(self.files("").read(), ([version(2)], []))
        svc = AskCommandsService(self.root)
        status, body = svc.read("ABC")
        self.assertEqual(status, 200)
        self.assertEqual(body["project"], [version(2)])
        self.assertEqual(body["all"], [version(2)])
        self.assertEqual(body["damaged"], {"all": [], "project": []})

    def test_the_history_folder_is_inside_the_data_folder(self):
        self.files("ABC").write(version(1))
        self.files("ABC").write(version(2))
        self.files("").write(version(1))
        self.files("").write(version(2))
        found = [p for p in self.root.rglob("*") if ".history" in p.parts]
        self.assertTrue(any(p.is_file() for p in found))
        for p in found:
            self.assertTrue(str(p).startswith(str(self.root / "ask-commands") + "/"), p)
        self.assertEqual([p for p in self.root.rglob("*.json") if p.is_file() and ".history" in p.parts and not str(p).startswith(str(self.root / "ask-commands" / ".history"))], [])

    def test_a_history_name_cannot_leave_the_history_folder(self):
        s = self.files("ABC")
        s.write(version(1))
        before = {p for p in self.root.rglob("*")}
        for bad in ("../x", "a/b", "..", "a.json"):
            with self.assertRaises(ac.Refused):
                s.write({**version(2), "name": bad}, was="check")
            with self.assertRaises(ac.Refused):
                s.remove(bad)
        self.assertEqual({p for p in self.root.rglob("*")}, before)
        # a project code that is a path
        deep = self.root / "a" / "b" / "c"          # ../.. from ask-commands stays inside the temp dir
        evil = ac.AskCommands(deep, BI, "../..")
        evil.folder.mkdir(parents=True, exist_ok=True)
        (evil.folder / "check.json").write_text(json.dumps(version(1)), encoding="utf-8")
        with self.assertRaises(ac.Refused):
            evil.write(version(2))
        self.assertEqual([p for p in self.root.rglob("*") if ".history" in p.parts and p.is_file()], [])
        self.assertEqual(json.loads((deep.parent / "check.json").read_text(encoding="utf-8"))["text"], "Version 1")   # untouched
        # a history folder that is a link to somewhere else
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        link = self.root / "ask-commands" / ".history"
        link.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ac.Refused):
            s.write(version(3))
        self.assertEqual(list(outside.rglob("*")), [])
        self.assertEqual(json.loads((s.folder / "check.json").read_text(encoding="utf-8"))["text"], "Version 1")

    def test_remove_reset_and_rename_move_the_old_file_to_the_history(self):
        s = self.files("")
        s.write(version(1))
        s.remove("check")
        self.assertFalse((s.folder / "check.json").exists())
        self.assertEqual(self.old_texts(self.hist), ["Version 1"])
        # reset of a built-in
        mine = {**GOOD, "name": "who", "replaces": "who", "text": "Mine"}
        s.write(mine)
        s.reset("who")
        self.assertFalse((s.folder / "who.json").exists())
        self.assertIn("Mine", self.old_texts(self.hist))
        # rename
        s.write({**GOOD, "name": "old-name", "text": "Before rename"})
        s.write({**GOOD, "name": "new-name", "text": "Before rename"}, was="old-name")
        self.assertFalse((s.folder / "old-name.json").exists())
        olds = [p for p in self.hist.glob("old-name-*.json")]
        self.assertEqual(len(olds), 1)
        self.assertEqual(json.loads(olds[0].read_text(encoding="utf-8"))["name"], "old-name")

    def test_a_rename_that_cannot_keep_the_old_file_changes_nothing(self):
        s = self.files("")
        s.write({**GOOD, "name": "old-name"})
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        (self.root / "ask-commands" / ".history").symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ac.Refused):
            s.write({**GOOD, "name": "new-name"}, was="old-name")
        self.assertTrue((s.folder / "old-name.json").is_file())
        self.assertFalse((s.folder / "new-name.json").exists())
        self.assertEqual(list(outside.rglob("*")), [])
        self.assertEqual(s.read(), ([{**GOOD, "name": "old-name"}], []))

    def test_a_failed_save_keeps_all_10_versions(self):
        s = self.files("ABC")
        clock = [1795000000]
        with mock.patch("time.time", side_effect=lambda: clock[0]):
            for i in range(11):
                clock[0] += 1
                s.write(version(i))
            before = self.old_texts(self.hist / "ABC")
            self.assertEqual(len(before), 10)
            clock[0] += 1
            with mock.patch("os.replace", side_effect=OSError("no")):
                with self.assertRaises(ac.Refused):
                    s.write(version(99))
        self.assertEqual(self.old_texts(self.hist / "ABC"), before)
        self.assertEqual(json.loads((s.folder / "check.json").read_text(encoding="utf-8"))["text"], "Version 10")

    def test_the_copy_fallback_goes_through_a_part_file_that_is_never_a_version(self):
        s = self.files("")
        s.write(version(1))
        (self.root / "ask-commands" / ".history").mkdir(exist_ok=True)
        stray = self.root / "ask-commands" / ".history" / "check-20200101-000000.json.part"
        stray.write_text("{}", encoding="utf-8")
        real = ac.os.link

        def link(a, b, *k, **kw):
            if str(a).endswith(".part"):
                return real(a, b, *k, **kw)
            raise OSError("no links")
        with mock.patch("os.link", side_effect=link):
            s.write(version(2))
        names = sorted(p.name for p in self.hist.iterdir())
        self.assertEqual([n for n in names if n.endswith(".part")], [stray.name])
        self.assertEqual(len([n for n in names if STAMP.match(n)]), 1)
        self.assertEqual(self.old_texts(self.hist), ["Version 1"])
        self.assertEqual(s.read(), ([version(2)], []))

    def test_a_rename_onto_a_damaged_file_loses_no_bytes(self):
        s = self.files("")
        s.write({**GOOD, "name": "old-name"})
        damaged = b"{not json at all"
        (s.folder / "new-name.json").write_bytes(damaged)
        real = Path.unlink

        def unlink(self_, *a, **kw):
            if self_.name == "old-name.json" and ".history" not in self_.parts:
                raise OSError("no")
            return real(self_, *a, **kw)
        with mock.patch.object(Path, "unlink", autospec=True, side_effect=unlink):
            with self.assertRaises(ac.Refused):
                s.write({**GOOD, "name": "new-name"}, was="old-name")
        self.assertEqual((s.folder / "new-name.json").read_bytes(), damaged)
        self.assertEqual(json.loads((s.folder / "old-name.json").read_text(encoding="utf-8"))["name"], "old-name")

    def test_a_remove_that_cannot_unlink_leaves_no_history_entry(self):
        s = self.files("")
        s.write(version(1))
        real = Path.unlink

        def unlink(self_, *a, **kw):
            if self_.name == "check.json" and ".history" not in self_.parts:
                raise OSError("no")
            return real(self_, *a, **kw)
        with mock.patch.object(Path, "unlink", autospec=True, side_effect=unlink):
            with self.assertRaises(ac.Refused):
                s.remove("check")
        self.assertTrue((s.folder / "check.json").is_file())
        self.assertFalse(self.hist.exists())


if __name__ == "__main__":
    unittest.main()
