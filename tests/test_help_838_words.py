"""Row 838, Help PR 1 (words only): the Help lines on the Theme card, the update how-to, the Settings pages, the ask clark commands,
the single-key switch, the profile circle menu and the published-file filters say what the Classic page does.

Run: python3 dev/run_tests.py test_help_838_words
Quick tier: reads files, starts no browser. The words are the ones the delivery lead approved (30-11 11:02); the code facts are read from the page's
own source in the same test, so a command or a menu entry that moves makes it fail.
"""
import re
import unittest

from _paths import ROOT

import _help_shown

PAGE = ROOT / "src" / "clark" / "page" / "src"
RAW = _help_shown.RAW


def strings(node, path=""):
    """Every string in the Help source, with the place it sits at."""
    if isinstance(node, str):
        yield path, node
    elif isinstance(node, list):
        for i, x in enumerate(node):
            yield from strings(x, f"{path}[{i}]")
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from strings(v, f"{path}.{k}")


ALL = list(strings(RAW))
TEXTS = [t for _, t in ALL]


def entry(kind, entry_id):
    for x in RAW[kind]["tasks" if kind == "howto" else "sections"]:
        if x["id"] == entry_id:
            return x
    raise AssertionError(f"Help has no {kind} entry {entry_id!r}")


def text_of(node):
    return " ".join(t for _, t in strings(node))


def source(name):
    found = [p for p in PAGE.rglob(name) if p.is_file()]
    assert len(found) == 1, f"{name}: {len(found)} files on the page"
    return found[0].read_text(encoding="utf-8")


APPROVED_THEME = "There is one look, Classic, and the card says so."
CLASSIC_PAGES = ["Profile", "Look", "Projects overview", "Defaults", "Backups", "Reports and pages", "Brand and publishing", "People", "ask clark", "Data",
                 "Version and updates", "Logs and diagnostics"]
CLASSIC_GROUPS = ["You", "All projects", "Project settings", "Help and about"]
OLD_PLACE_NAMES = ["Appearance", "Folder", "Export and import", "Claude and AI"]
COMMANDS_LINE = ("In the ask box, type **/** first to see the commands: **/check** (Check this report), **/summary** (Summarise this week into a draft), "
                 "**/overdue** (What is overdue?), **/risks** (Which risks are red), **/milestones** (The next milestone), "
                 "**/usecases** (Which use cases need attention), **/history** (Earlier chats) and **/new** (Start a new chat).")
SIZE_LINE = "One question can be 4,000 characters at most."
MENU_LINE = "Preview the page in a new tab, Export to Excel, Publish…, Published reports (when there are any), Settings and Help. At the top right."
FILTERS = ["Workstream", "Status", "Due", "Owner", "Priority", "Use case", "Milestone"]


class HelpWords(unittest.TestCase):
    def test_help_theme_update_and_settings_pages_match_the_code(self):
        # the code: Classic is the one theme, and Settings has these groups and pages
        self.assertIn("The only theme clark has.", source("ThemeSettings.jsx"))
        views = source("Views.jsx")
        classic = views[views.index("const GROUPS_CLASSIC"):views.index("const OLD_SLUGS")]
        self.assertEqual(re.findall(r'\["([^"]+)", \[\["', classic), CLASSIC_GROUPS)
        self.assertEqual(re.findall(r'\["[a-z]+", "([^"]+)", \[', classic), CLASSIC_PAGES)

        # Theme card: Classic is the one look, and the old promise is gone everywhere
        card = text_of(entry("reference", "settings"))
        self.assertIn(APPROVED_THEME, card, "the Theme card does not say that clark has one look, Classic")
        self.assertEqual([p for p, t in ALL if "next time the page loads" in t], [], "a Help line still says 'next time the page loads'")

        # Settings pages: the intro line names the 4 groups and the 11 Classic pages, and none of the old place names
        intro = entry("reference", "settings")["b"][0][1]
        self.assertTrue(intro.startswith("Settings shows one page at a time."), intro)
        for name in CLASSIC_GROUPS + CLASSIC_PAGES:
            self.assertIn(name, intro, f"the Settings line does not name {name!r}")
        for name in OLD_PLACE_NAMES:
            self.assertNotIn(name, intro, f"the Settings line names {name!r}, which is not a Classic page")
        # the where-lines of the entries use the Classic page names
        wrong = [(p, t) for p, t in ALL if p.endswith(".w") and re.search(r"Settings › (Personal|Publishing|AI|Appearance|Folder|Claude and AI|Export and import)\b|Settings › Projects(?! overview)", t)]
        self.assertEqual(wrong, [], "a where-line names a Settings page Classic does not have")

        # the update how-to and reference name the buttons the page has
        update = text_of(entry("howto", "update-clark"))
        for button in ["Check now", "Download", "Install and restart", "Choose zip…"]:
            self.assertIn(f"**{button}**", update, f"the update how-to does not name {button!r}")
        for name in OLD_PLACE_NAMES:
            self.assertNotIn(name, update)
        updating = text_of(entry("reference", "updating-clark"))
        for button in ["Check now", "Choose zip…"]:
            self.assertIn(f"**{button}**", updating)
        update_js = source("update.js")
        for button in ["Check now", "Download", "Install and restart", "Choose zip"]:
            self.assertIn(button, update_js, f"update.js has no {button!r}")

    def test_help_ask_keys_menu_and_filter_lines_match_the_code(self):
        # slash commands: the order in the code, then the approved line and the size line
        names = re.findall(r'\{ name: "(\w+)"', source("askSlash.js"))
        self.assertEqual(names, ["check", "summary", "overdue", "risks", "milestones", "usecases", "history", "new"])
        self.assertEqual(re.findall(r"\*\*/(\w+)\*\*", COMMANDS_LINE), names)
        words = source("askWords.js")
        for hint in ["Check this report", "Summarise this week into a draft", "What is overdue?", "Which risks are red", "The next milestone",
                     "Which use cases need attention", "Earlier chats", "Start a new chat"]:
            self.assertIn(f'"{hint}"', words, f"askWords.js has no hint {hint!r}")
        ask = entry("reference", "ask-clark")
        ask_items = [t for _, t in strings(ask)]
        self.assertIn(COMMANDS_LINE, ask_items, "the ask clark page does not have the approved commands line")
        self.assertIn(SIZE_LINE, ask_items, "the ask clark page does not have the 4,000 line")
        self.assertIn("MAX_QUESTION = 4000", (ROOT / "src" / "clark" / "ask.py").read_text(encoding="utf-8"))
        self.assertEqual([t for t in TEXTS if "/check" in t and t != COMMANDS_LINE], [], "/check is on another line")

        # the single-key switch: its name and place are Single-key slash commands, Settings › Look
        personal = source("Personal.jsx")
        self.assertIn('aria-label="Single-key slash commands"', personal)
        classic = source("Views.jsx")
        self.assertIn('["appearance", "Look", ["Personal", "ThemeSettings"]]', classic)
        key_lines = [(p, t) for p, t in ALL if "Single-key slash commands are off in" in t or "letter keys are turned off in" in t]
        self.assertGreaterEqual(len(key_lines), 4, "fewer key lines than before")
        for path, line in key_lines:
            self.assertIn("Settings › Look", line, f"{path} does not send the reader to Settings › Look")
            self.assertNotIn("Settings › Personal", line, f"{path} still says Settings › Personal")
        self.assertEqual([p for p, t in ALL if "Single-key shortcuts" in t], [])

        # the profile circle menu: the Classic order is Preview, Export to Excel, Publish…
        menu = source("ProfileMenu.jsx")
        self.assertIn("classic ? [pre, exc, pub]", menu)
        circle = [t for t in TEXTS if t.endswith("At the top right.") and "Export to Excel" in t]
        self.assertEqual(circle, [MENU_LINE], "the profile circle line is not the approved one")
        self.assertLess(MENU_LINE.index("Preview"), MENU_LINE.index("Export to Excel"))
        self.assertLess(MENU_LINE.index("Export to Excel"), MENU_LINE.index("Publish…"))
        self.assertNotIn("Export to Word", MENU_LINE)
        self.assertNotIn("Appearance", MENU_LINE)

        # the published file's filters: the 7 names, not Client or Freshness
        row = [t for t in TEXTS if "A published file has no filter line." in t]
        self.assertEqual(len(row), 1)
        listed = re.search(r"\*\*Filter by\*\* row with ([^.]+)\.", row[0]).group(1)
        self.assertEqual(re.split(r", | and ", listed), FILTERS)
        self.assertEqual([t for t in TEXTS if "Client or Freshness" in t], [])


if __name__ == "__main__":
    unittest.main()
