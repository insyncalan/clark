"""

Run: python3 dev/run_tests.py test_page_words
The real page runs in headless Chrome against a real server whose data_for is a fake that fails on demand (a KeyError, no
answer for the project, a connection that drops), or whose token check is made to refuse (a wrong token). Each case shows the
exact plain wording and never a Python class name, "JSON", "Not allowed", "Bad request" or "report editor"; "Try again" brings
the page back when the fake does. The server's own messages are #33's file: the page must be safe whatever they say.
"""
import json
import re
import sys
import tempfile
import threading
import time
import unittest
from _editor_checks import for_project
from pathlib import Path
from unittest import mock

from _paths import SRC

from clark import page, platform as clark_platform, server as sv  # noqa: E402
from test_page import DATA, navigate  # noqa: E402
from test_server import Running, chrome, wait  # noqa: E402

READ_FAILED = "This project could not be read. Reload the page. If it happens again, restart clark."
HIT_PROBLEM = "A problem came up reading this project. Reload the page. If it happens again, restart clark."
NOT_ACCEPTED = "That was not accepted. Reload the page."
STALE = "This page is out of date because clark was restarted after you opened it. Reload the page and try again."
NOT_ANSWERING = "Nothing is running behind this page. After a while with nothing open, clark stops by itself. Start it again from clark.command."
WENT_WRONG = "Something went wrong"
# #318: a clause that starts with the product name, at the start of a string or after a full stop, colon or semicolon. A word must
# follow it: an event name like "clark:open" is not a sentence.
SENTENCE_STARTS_WITH_PRODUCT_NAME = re.compile(r"""(?:[`"'>:;]|[.!?]\s)\s*clark\s+[a-z]""", re.I)
# approved label, NEW-WORDS.md :1600 (approved 20-11); a label, not a sentence. Exempt only as a whole string literal, nothing broader.
APPROVED_LABELS = ("clark default",)


# Row 1415 AP8 (Product Manager ruling 30-11 06:48) and row 1786 (the Pictures switch exists, so the line also names PNG and JPEG): the approved Files line names the Excel types and is the ONLY text exempt
# from the file-type rule, by string equality: any changed word, and any other text with a file type, is still flagged.
APPROVED_FILES_LINE = ("Files: text, Markdown, CSV, PDF, Word, Excel (.xlsx and .xlsm), PowerPoint, PNG and JPEG (5 files of 10 MB, for that question only). "
                       "A project can turn these off for itself.")
PATH_OR_TYPE = re.compile(r"(?<![\w.])(~/|/Users/|[A-Za-z]:\\|\w+/\w+\.\w+)|\.(html|xlsx|json|db|md)\b")


def names_a_file_path_or_type(text):
    """True when shown text names a path or a file type; the whole approved Files line (string equality) is the one exemption."""
    return text != APPROVED_FILES_LINE and PATH_OR_TYPE.search(text) is not None


def is_approved_label(line, start):
    """True when the match at start is exactly an approved label as a whole string literal: quote, label, the same quote."""
    return any(line.startswith(q + label + q, start) for label in APPROVED_LABELS for q in "\"'`")


def starts_with_product_name(line):
    """True when the line has a clause that starts with the product name and is not exactly an approved label."""
    return any(not is_approved_label(line, m.start()) for m in SENTENCE_STARTS_WITH_PRODUCT_NAME.finditer(line))


NEVER = re.compile(r"\w*(Error|Exception)\b|Traceback|JSON|Not allowed|Bad request|[Rr]eport editor|\bClark\b|\bUC\b|!")
PAGE_SRC = Path(page.PAGE).parent / "src"
# item 1177: the Dashboard has no banner and no h1 any more; the open project's own name is the header's .hdr-project button
OPEN_NAME = "(document.querySelector('header .hdr-project') || {}).textContent && document.querySelector('header .hdr-project').textContent.trim()"
WAIT = 30     # seconds to poll for what the page should show: a busy machine can take far longer than a quiet one


class Fake:
    """A data_for that can be told to fail: ok, keyerror, none, drop (the connection ends without a reply), wait."""

    def __init__(self):
        self.mode = "ok"
        self.release = threading.Event()

    def __call__(self, code, archived=None):
        if self.mode == "keyerror":
            raise KeyError("secret/path/name")
        if self.mode == "none":
            return None
        if self.mode == "drop":
            raise ConnectionResetError()
        if self.mode == "wait":
            self.release.wait(WAIT)
        return DATA.get(code)


def lines(cdp, sid):
    """The visible text of the page's main area, as its non-empty lines."""
    text = cdp.js("document.querySelector('main').innerText", sid) or ""
    return [x.strip() for x in text.splitlines() if x.strip()]


# row 1280: the Settings menu headings are small capitals made by text-transform, so the page's copy of the text gives capitals; the source text stays as written.
# row 1299 1a: these tests run with the Cards look, which keeps the five groups; the Classic four-group menu is pinned by test_settings_groups_1299a and test_help_pr_a
GROUP_NAMES = ("Everyday", "Publishing", "Look and feel", "Data and safety", "Advanced")
ASK_PAGE = "Claude and AI"


def group_names_as_written(got):
    """The lines, with a group name that the page shows in capitals put back to the words as written (the group names only, matched without case)."""
    by_lower = {g.lower(): g for g in GROUP_NAMES}
    return [by_lower.get(x.lower(), x) if x.isupper() else x for x in got]


class Words(unittest.TestCase):
    def setUp(self):
        self.fake = Fake()
        self.s = Running(data_for=self.fake, page_html=lambda: page.page_html(tempfile.mkdtemp()))
        self.addCleanup(self.s.close)
        quiet = mock.patch.object(sv.LOG, "disabled", True)   # the server logs a fault on purpose
        quiet.start()
        self.addCleanup(quiet.stop)

    def visit(self, cdp, hash_="#dashboard&p=ABC"):
        return navigate(cdp, self.s.port, for_project(hash_))

    def shown(self, cdp, sid, expected):
        self.assertTrue(wait(lambda: group_names_as_written(lines(cdp, sid)) == expected, WAIT), f"wanted {expected}, the page shows {lines(cdp, sid)}")
        self.assertIsNone(NEVER.search(" ".join(lines(cdp, sid))), lines(cdp, sid))

    def recovers(self, cdp, sid):
        self.fake.mode = "ok"
        cdp.js("document.querySelector('.again').click()", sid)
        self.assertTrue(wait(lambda: cdp.js(OPEN_NAME, sid)
                             == "Example Programme", WAIT), "Try again brought the report back")

    def test_a_fault_in_the_data_shows_no_error_name_and_try_again_recovers(self):
        self.fake.mode = "keyerror"
        with chrome() as cdp:
            sid = self.visit(cdp)
            self.shown(cdp, sid, [WENT_WRONG, HIT_PROBLEM, "Try again"])
            self.recovers(cdp, sid)

    def test_a_project_that_is_not_there_says_so_and_what_to_check(self):
        self.fake.mode = "none"
        with chrome() as cdp:
            sid = self.visit(cdp)
            self.shown(cdp, sid, ["That project isn't here", "There is no project with that code. Check the code in the address, or choose a project from the list."])

    def test_a_connection_that_ends_without_a_reply_says_clark_is_not_answering(self):
        self.fake.mode = "drop"
        with chrome() as cdp:
            sid = self.visit(cdp)
            self.shown(cdp, sid, [WENT_WRONG, NOT_ANSWERING, "Try again"])
            self.recovers(cdp, sid)

    def test_in_docker_the_no_answer_words_do_not_say_it_stops_by_itself_or_name_clark_command(self):
        # row 1080: the container's page (data-container="1") has its own sentence; the outside words stay for everyone else
        self.fake.mode = "drop"
        with mock.patch.object(clark_platform, "container_mode", lambda: True), chrome() as cdp:
            sid = self.visit(cdp)
            self.shown(cdp, sid, [WENT_WRONG, "Nothing is running behind this page. Start clark again the same way you did before.", "Try again"])
            body = cdp.js("document.body.innerText", sid)
            self.assertNotIn("stops by itself", body)
            self.assertNotIn("clark.command", body)

    def test_a_server_that_is_stopped_says_clark_is_not_answering_and_try_again_works_when_it_is_back(self):
        port = self.s.port

        def page_then_stop():
            """Serves the page, then clark's window closes: the page's own request for the data finds nobody."""
            mine = threading.get_ident()
            def close():
                self.s.httpd.shutdown()
                self.s.httpd.server_close()
                self.s.httpd.drop_connections(keep=mine)      # Chrome's spare connections, accepted before the close, would still answer the page's request for the data
            closing = threading.Thread(target=close, daemon=True)
            closing.start()
            closing.join(10)      # the server is closed before the page is given out, not after a guess of how long that takes
            self.assertFalse(closing.is_alive(), "the server closed")
            return page.page_html(tempfile.mkdtemp())
        self.s.httpd.page_html = page_then_stop
        with chrome() as cdp:
            sid = navigate(cdp, port, for_project("?project=ABC#dashboard&p=ABC"))      # #944: served for ABC already, so the page does not load itself again from a server that is gone
            self.shown(cdp, sid, [WENT_WRONG, NOT_ANSWERING, "Try again"])
            back = sv.LocalServer((sv.HOST, port), data_for=self.fake)       # clark is opened again, on the same port
            threading.Thread(target=back.serve_forever, daemon=True).start()
            self.addCleanup(lambda: (back.shutdown(), back.server_close()))
            self.recovers(cdp, sid)

    def test_a_wrong_token_says_the_page_is_old_and_try_again_reloads_the_page(self):
        with chrome() as cdp:
            with mock.patch.object(sv, "token_ok", return_value=False):
                sid = self.visit(cdp)
                self.shown(cdp, sid, [WENT_WRONG, STALE, "Try again"])
            cdp.js("document.querySelector('.again').click()", sid)
            self.assertTrue(wait(lambda: cdp.js(OPEN_NAME, sid)
                                 == "Example Programme", WAIT), "Try again reloaded the page with this run's token")

    def test_a_refusal_with_the_servers_old_words_shows_clark_did_not_accept_that(self):
        def refuse(handler):
            handler.send(403, {"ok": False, "message": "Not allowed"})
            return False
        with chrome() as cdp:
            with mock.patch.object(sv.Handler, "authorised", refuse):
                sid = self.visit(cdp)
                self.shown(cdp, sid, [WENT_WRONG, NOT_ACCEPTED, "Try again"])
            cdp.js("document.querySelector('.again').click()", sid)
            self.assertTrue(wait(lambda: cdp.js(OPEN_NAME, sid)
                                 == "Example Programme", WAIT), "Try again reloaded the page")

    def test_a_message_the_page_does_not_know_is_never_shown(self):
        odd = "ValueError: bad JSON in /Users/someone/file.py"
        cases = {500: HIT_PROBLEM, 400: "That could not be read. Reload the page.", 403: NOT_ACCEPTED, 409: READ_FAILED}
        for code, wanted in cases.items():
            def route(handler, code=code):
                handler.send(code, {"ok": False, "message": odd})
            with self.subTest(status=code), mock.patch.dict(sv.GET_ROUTES, {"/api/data": route}), chrome() as cdp:
                sid = self.visit(cdp)
                self.shown(cdp, sid, [WENT_WRONG, wanted, "Try again"])
        def missing(handler):
            handler.send(404, {"ok": False, "message": odd})
        with mock.patch.dict(sv.GET_ROUTES, {"/api/data": missing}), chrome() as cdp:
            sid = self.visit(cdp)
            self.shown(cdp, sid, ["That project isn't here", "Check the project's code."])

    def test_the_empty_pages_say_what_is_happening_or_coming(self):
        none = Running(data_for=self.fake, page_html=lambda: page.page_html(tempfile.mkdtemp()), projects=lambda archived=False: [])   # #36: no projects yet
        self.addCleanup(none.close)
        with chrome() as cdp:
            sid = navigate(cdp, none.port, for_project("#dashboard"))
            self.shown(cdp, sid, ["No project open", "There are no projects yet.", "New project",     # #731: the one button
                                  "To look around with made-up projects, close clark and start it again from the clark folder with bash clark.command --demo."])
        # item 427: in the container the Docker route has no --demo flag, so the page leaves that sentence out
        boxed = Running(data_for=self.fake, page_html=lambda: page.page_html(tempfile.mkdtemp()), projects=lambda archived=False: [])
        self.addCleanup(boxed.close)
        with mock.patch.object(clark_platform, "container_mode", lambda: True), chrome() as cdp:
            sid = navigate(cdp, boxed.port, for_project("#dashboard"))
            self.shown(cdp, sid, ["No project open", "There are no projects yet.", "New project"])
            self.assertNotIn("made-up projects", cdp.js("document.body.innerText", sid))
        with chrome() as cdp:
            sid = self.visit(cdp)
            self.assertTrue(wait(lambda: cdp.js("!!document.querySelector('#report')", sid), WAIT))
            cdp.js("document.querySelector('#profile-btn').click()", sid)      # row 976: Settings is no tab; the profile circle's menu opens it
            self.assertTrue(wait(lambda: cdp.js("!!document.querySelector('#profile-menu')", sid), WAIT))
            cdp.js("document.querySelector('#profile-menu [data-kind=settings], #profile-menu [data-kind=who]').click()", sid)
            system = cdp.js("(navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || ''", sid).strip() or "unknown"   # what the page itself reads
            # row 1024: Settings shows one page at a time. The head and the grouped menu are the same words on every page; each page then shows its own cards.
            head = ["Settings",
                    "Where reports are published, how clark looks for you, when an item counts as not reviewed, the log, your backups and asking Claude.",
                    "Search settings",      # row 1115 S2: the box under the help line
                    "Skip to settings"]     # item 1170: the skip link, wording ruled in NEW-WORDS.md
            menu = (
                    ["Everyday", "Projects", "People", "Profile", "Publishing", "Folder", "Brand", "Theme", "Look and feel", "Appearance", "Reports", "Data and safety", "Backups", "Data",
                     "Advanced", "These are for setting up Claude, and for when something goes wrong. Most people never need them.", "Claude and AI", "Logs and diagnostics", "Version and updates"])
            pages = [
                ('profile', 'Profile', [
                    "Essentials", "Your name", "Alias", "Appearance", "System", "Light", "Dark", "Spacing", "Compact", "Comfortable", "Motion", "Single-key slash commands", "Backups", "Publishing folder",      # row 1115 S3: the first card
                    "No local folder yet.", "Choose folder", "ask clark",
                    "Connections, model, folders, instructions and slash commands for every project", "Open All projects",      # row 1294: the one row that opens the All projects tab (the asking switch is not on this page any more)
                    "Profile",      # row 950: the first card, with the About you boxes that were in Personal
                    "About you", "Your name", "Shown at the top of your menu, as the name on each change you make, and on Excel exports and publications. Optional.",     # #180
                    "Alias", "Your first name and your initials, worked out from your full name. You can change it.",     # item 613
                    "Your email", "Optional. Used only to tell which email addresses are your own. Nothing here sends email."
                ]),
                ('projects', 'Projects', [
                    "Projects", "Show archived (2)", "Add project",      # A-S6: the projects table comes before the Data card (#444: Add project is on it); this server's stub list answers the archived request too (#653), so the table and the archived count show
                    "Archive hides a project and everything in it from clark. Nothing is deleted: Show archived brings it back to the list, and Restore puts it back to work.",
                    "NAME", "CODE", "CLIENT", "WORKSTREAMS", "ITEMS", "Demo programme\tDEMO\t—\t—\t0\tOpenEditArchive", "ABC Open now\tABC\t—\t—\t1\tEditArchive"
                ]),
                ('people', 'People', [
                    "People", "Paste from Excel",             # #454: the People card; this server has no people routes, so the list can't be read
                    "Everyone who owns a work item or a milestone. Owners are still picked by name. Add an email, organisation and role so people can be found and emailed.",
                    "The people list could not be read. Reload the page. If it happens again, restart clark. Try again"
                ]),
                ('folder', 'Folder', [
                    "Publishing", "Where Publish saves the report. Local is always used; the client folder only when you tick To client.",
                    "LOCAL FOLDER", "Always saved. Publish's save window opens in this folder; with none chosen, it opens where you last saved this report.",
                    "No local folder yet.", "Choose folder",      # row 852: the Local folder is chosen once, like the client folder
                    "CLIENT FOLDER",      # #43: the client folder, now one half of the Publishing card (A-S9)
                    "This must be a folder OneDrive syncs to the client's SharePoint. Publish copies the finished page "
                    "into it when you tick To client; OneDrive then uploads it.",
                    "No client folder yet.", "Choose folder", "or paste the folder's path", "Use", "A folder on this computer."
                ]),
                ('brand', 'Brand', [
                    "Brands", "Add a brand from a file you were given, and clark uses its colours, fonts and pictures. Nothing changes until you choose Install.",
                    "Brands can't be shown right now. Restart clark the usual way and try again. Try again"
                ]),
                ('theme', 'Theme', [
                    "Theme", "Classic", "The only theme clark has."      # row 1363: one choice, nothing read from the server
                ]),
                ('appearance', 'Appearance', [
                    "Personal",    # #45: Settings › Personal, the section styles
                    "These are for you, on this computer. Your spacing choice is used on the published report too; Light or Dark is yours alone.",
                    "Spacing", "Compact", "The Dashboard sections run on in one flat page, with thin lines between them, so more fits on the screen.",
                    "Comfortable", "Each Dashboard section is its own card, with room between them.",
                    "Appearance", "System", "Light", "Dark", "Follows your computer's setting.",      # #179
                    "Keys", "Single-key slash commands",            # #193
                    "Letter keys such as V and E work alone on the page. Turn them off if you type by voice or hit keys by accident. Arrows, Enter, Esc and Ctrl or Cmd combinations still work."
                ]),
                ('reports', 'Reports', [
                    "Freshness",          # #160: the project's "Not reviewed after (days)"
                    "When an open item counts as not reviewed in this project. It sets the peek's note and the Freshness filter.",
                    "Not reviewed after (days)", "A whole number from 1 to 365. The default is 14. Not in the published report.",
                    "Gantt",          # #926: the project's Gantt tab setting
                    "Whether this project has a Gantt tab, and who sees it. The client sees only the lines you have put on the client view.",
                    "Show the Gantt to me", "Show the Gantt to the client", "It appears in a published report only when at least one line is shown to the client.",
                    "Tab name", "Up to 30 characters. The default is Gantt. You can also click the tab's name while editing the Gantt page.", "Gantt title", "The Gantt page's heading, up to 120 characters. Leave it empty to use the project's name.",
                    "Work items board", "Whether a published report lets the client switch the Work items page from the list to the board. The client can look and open a card, never change anything.",      # row 1533: the author's switch, wording approved in NEW-WORDS.md
                    "Show the board to clients", "The list stays the first view. A printed or saved page is always the list."
                ]),
                ('backups', 'Backups', [
                    "Backups",            # #111: the backups card; this server has no backups to list
                    "A copy of your data is kept each day, and before an undo or an import. Choose one to look at, or to put back.",
                    "Backups can't be shown right now. Restart clark the usual way and try again. Try again",
                    "Your preferences are kept with your data", "Reset all preferences"      # row 1781 (step 5 of 1535)
                ]),
                ('data', 'Data', [
                    "Data",               # A-S11: the Data card follows the Projects table (the prototype order)
                    "Export workbook (1)", "Import workbook", "Excel file layout", "Export to Word…", "Import from Word…", "Download the empty template",        # row 1299 AP24: with 2 projects the button counts the ticked ones; #444: Export and Import; row 831: the two Word buttons (the prototype's own words)
                    "Projects included", "Data for ABC", "DEMO Demo programme", "ABC ABC The project in the tab. Always included.",      # row 1299 AP24: the projects-included list (shows from 2 projects)
                    "The workbook has a sheet each for actions, risks and issues, decisions, milestones and use cases.",      # item 454: the prototype's one sentence (the owner approved the words)
                ]),
                ('claude', ASK_PAGE, [
                    "Settings for", "All projects", "ABC",      # row 1294: the two tabs; the project's own opens first
                    "Asking in ABC",             # row 1351: the project heading names the project (stale pin: the build's words, not new words)
                    "Claude is started on this computer for you.",
                    "Your question and the passages it needs go to Claude, which Anthropic runs, and are billed to the Claude account signed in on this computer.",
                    "Asking is off, because clark could not check the setting just now. Reload the page to try again.",   # this server has no switch route: off
                    "Turn on asking",
                    "Used from All projects",      # row 1294: the AI card (connections, model, the AI status line #72) is on the All projects tab; test_ai_settings reads its words
                    "Connections and the model are yours, not this project's. They are the same in every project.", "Change",
                    "Connectors in ABC",      # row 1306 C3: the Connectors block; this server has no connector route, so it says they cannot be checked
                    "Connectors can't be checked just now. None is used until they can be.",
                    "Only the connectors that are On for all projects appear here.",
                    "Source folders for ABC",      # row 1351: the folders card follows Connectors, headed by the project
                    "Asking may read the files in these folders, as well as this project's own data. It only reads: it never changes a file. "
                    "Parts of the files in these folders can be sent to Claude, which Anthropic runs, when they help answer a question.",
                    "Choosing folders isn't ready on this computer yet. Asking uses only this project's data until it is.",
                    "Standing instructions",      # row 1294, slice 3: the card for the project's own (this server has no instructions route, so it says they could not be read)
                    "The standing instructions could not be read just now. Reload the page to try again.",
                    "For all projects", "Set under All projects. Sent first.", "Change",
                    "For ABC", "Up to 4,000 characters, sent after the ones for all projects. Long instructions count towards the size of one question every time.", "0 of 4,000",
                ]),
                ('logs', 'Logs and diagnostics', [
                    "Logs and diagnostics",      # #110
                    "The log is a short record of what clark does, to help find faults. It never records report text, names, email addresses, notes or anything else you wrote: only counts, times and which part of clark was used. Nothing is sent anywhere.",
                    "Normal", "Debug", "Normal records what happened. Debug adds more detail. Warnings and errors are always recorded.",
                    "Open folder", "Copy diagnostics", "The log settings could not be read. Reload the page and try again."
                ]),
                ('version', 'Version and updates', [
                    "Version and updates",      # Settings › Version and updates: with no updater the server says so
                    "Install a newer version from a file you downloaded from the clark releases page. Your projects, "
                    "settings and published reports are kept.",
                    "Updates can't be shown right now. Restart clark the usual way and try again. Try again",
                    "Quit", "Quit clark when you have finished. Nothing is left running.", "Quit clark"
                ]),
            ]
            system_line = None
            for slug, name, words in pages:
                if slug != "profile":
                    cdp.js("[...document.querySelectorAll('.set-nav .set-chip')].find(b => b.textContent === %s).click()" % json.dumps(name), sid)
                self.shown(cdp, sid, head + menu + words)
        self.fake.mode = "wait"
        with chrome() as cdp:
            sid = self.visit(cdp)
            self.shown(cdp, sid, ["Loading", "Opening ABC."])
            self.fake.release.set()

    def test_a_count_and_its_noun_agree_through_one_helper(self):
        """#130 point 7: "1 day", never "1 days"; the helper is workItems.js `plural`, and no source joins a count to a noun by hand."""
        from test_work_items import CHROME, bundled  # noqa: E402
        script = bundled() + ";JSON.stringify([WI.plural(0, 'day'), WI.plural(1, 'day'), WI.plural(2, 'day'), WI.plural(1, 'open action'), WI.plural(3, 'open action'), WI.plural(2, 'entry', 'entries')])"
        with chrome() as cdp:
            tid = next(t["targetId"] for t in cdp.call("Target.getTargets")["targetInfos"] if t["type"] == "page")
            sid = cdp.call("Target.attachToTarget", {"targetId": tid, "flatten": True})["sessionId"]
            got = cdp.call("Runtime.evaluate", {"expression": script, "returnByValue": True}, sid)["result"]["value"]
        self.assertEqual(got, '["0 days","1 day","2 days","1 open action","3 open actions","2 entries"]')
        for name in ("workItems.js", "filters.js", "glanceTiles.js"):
            text = (PAGE_SRC / name).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"\$\{[^}]*\}\s+(days|items|actions|risks|decisions)\b|item\$\{", text), name)

    def test_the_empty_pages_say_why_and_name_one_control(self):
        empty = {"project": {"code": "EMP", "name": "Empty Project"}, "milestones": [], "workstreams": [], "actions": [], "raid": [],
                 "decisions": [], "use_cases": [], "links": [], "labels": {}, "report_sections": []}
        s = Running(data_for=lambda code, archived=None: empty, page_html=lambda: page.page_html(tempfile.mkdtemp()))
        self.addCleanup(s.close)
        want = {"#dashboard&p=EMP": "This report has no sections yet. Switch to Edit to add one.",
                "#work&p=EMP": "This project has no work items yet. Use Add item to add the first.",
                "#milestones&p=EMP": "No milestones are shown yet."}
        with chrome() as cdp:
            sid = navigate(cdp, s.port, for_project("#dashboard&p=EMP"))
            for hash_, words in want.items():
                cdp.js("location.hash = %r" % hash_, sid)
                self.assertTrue(wait(lambda: words in " ".join(lines(cdp, sid)), WAIT), f"{hash_}: {lines(cdp, sid)}")
        self.assertIsNone(NEVER.search(" ".join(want.values())))

    def test_the_export_says_only_what_is_known_about_where_the_file_went(self):
        """#147: the browser chooses the folder, so the page names the file and says the browser saved it, never a folder."""
        src = (PAGE_SRC / "edit" / "ProfileMenu.jsx").read_text(encoding="utf-8")
        self.assertIn("Your browser has saved \u201c${a.download}\u201d.", src)
        self.assertNotIn("Downloads folder", src)
        self.assertNotRegex(src, r"(?m)^\s*say\([^\n]*[`\"]clark")

    def test_no_text_the_page_shows_names_a_file_path_or_a_file_type(self):
        """#130 point 7: body copy names a folder by its name, never a path (the one command in the no-projects help is typed, not a path)."""
        for f in [f for f in PAGE_SRC.rglob("*.jsx")]:
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                shown = re.findall(r">([^<>{}]{8,})<|\"([A-Z][^\"]{20,})\"", line)
                for a, b in shown:
                    self.assertFalse(names_a_file_path_or_type(a or b), f"{f.name}:{n}: {line.strip()}")
        for name in ("publish.py", "to_client.py"):
            text = (Path(page.PAGE).parents[1] / name).read_text(encoding="utf-8")
            self.assertNotIn("The folder {folder} isn't there", text)
            self.assertNotIn("was saved in {folder},", text)

    def test_only_the_whole_approved_files_line_is_exempt_from_the_file_type_rule(self):
        """Row 1415 AP8: exact string equality; a changed word, a longer text and any other .xlsx text are flagged."""
        self.assertFalse(names_a_file_path_or_type(APPROVED_FILES_LINE))
        self.assertTrue(names_a_file_path_or_type(APPROVED_FILES_LINE.replace("5 files", "6 files")))
        self.assertTrue(names_a_file_path_or_type(APPROVED_FILES_LINE + " "))
        self.assertTrue(names_a_file_path_or_type("Open the .xlsx file in your folder."))
        self.assertTrue(names_a_file_path_or_type("Files: text, Excel (.xlsx) and PowerPoint (5 files of 10 MB, for that question only)."))
        self.assertTrue(names_a_file_path_or_type("Save it to ~/Documents/plan.json"))

    def test_the_page_words_say_data_not_database_and_that_not_request(self):
        """Item 1126: the refusal and backup words on screen use plain words."""
        root = SRC / "clark"
        shown = {
            "logic/safety.js": ["different set of data"],
            "stores/report.js": ["That was not accepted.", "That could not be read."],
            "help/helpContent.json": ["different set of data"],
        }
        for name, want in shown.items():
            text = (root / "page" / "src" / name).read_text(encoding="utf-8")
            for w in want:
                self.assertIn(w, text, name)
        for name in ("logic/safety.js", "stores/report.js"):
            text = (root / "page" / "src" / name).read_text(encoding="utf-8")
            self.assertNotIn("different database", text)
            self.assertNotIn("That request ", text)
        client = (root / "to_client.py").read_text(encoding="utf-8")
        self.assertNotIn("which holds the database", client)

    def test_no_text_in_the_page_source_says_report_editor_or_capital_clark(self):
        files = [f for f in PAGE_SRC.rglob("*") if f.is_file()] + [PAGE_SRC.parent / "shell.css"]
        self.assertTrue(files)
        for f in files:
            text = re.sub(r"X-Clark-(Token|Project|Section|File-Name)", "", f.read_text(encoding="utf-8"))     # the headers' names are the server's, not text
            self.assertNotIn("report editor", text.lower(), f.name)
            self.assertNotIn("Clark", text, f.name)
            self.assertIsNone(re.search(r"\bJSON\b(?!\.)", re.sub(r"//.*", "", text)) if f.suffix == ".jsx" else None, f.name)

    def test_no_sentence_on_the_page_starts_with_the_product_name(self):
        """A screen sentence does not start with the product name (the rule set in #170): every string in the page's code, and the
        words of Help (the page's and the prototype's), at the start of a string, after a full stop inside one and, since #225 and
        #318, after a colon or semicolon."""
        starts = SENTENCE_STARTS_WITH_PRODUCT_NAME
        headings = ("Version and updates", "clark version and updates", "clark ver. ")                  # headings in Help's list of Settings entries, not sentences; and the Help line's version label, in the words the ticket gives for it (row 1281), not a sentence
        files = (sorted(PAGE_SRC.rglob("*.js")) + sorted(PAGE_SRC.rglob("*.jsx")) + [PAGE_SRC / "help" / "helpContent.json",
                 PAGE_SRC.parents[3] / "system" / "prototype" / "help.js"])
        self.assertTrue(files)
        for f in files:
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if line.lstrip().startswith("//"):
                    continue
                for m in starts.finditer(line):
                    if line[m.start():].lstrip("`\"'>.!? ").startswith(headings):
                        continue
                    if is_approved_label(line, m.start()):
                        continue
                    self.fail(f"{f.name}:{n}: a sentence starts with the product name")

    def test_help_shows_no_real_looking_version_as_an_example(self):
        """#209: the held Updating clark entry and the prototype's say clark X.Y.Z, not a version that may not exist."""
        for path in (PAGE_SRC / "help" / "helpHeld.json", PAGE_SRC.parents[3] / "system" / "prototype" / "help.js"):
            text = path.read_text(encoding="utf-8")
            self.assertIn("clark X.Y.Z", text, path.name)                   # the placeholder is there; the wording around it is free
            self.assertNotRegex(text, r"clark \d+\.\d+\.\d+", path.name)

    def test_the_product_name_scan_catches_a_clause_after_a_colon_or_semicolon(self):
        """#318: the scan can fail. A clause that starts with the product name is caught after a colon or semicolon as well as after
        a full stop; a name inside a clause, an event name and a name not followed by a word are not."""
        for caught in ("note: clark does x", "Wait; clark does x", "\"Done. clark does x\"", "\"clark does x\"", "<p>clark does x</p>"):
            self.assertIsNotNone(SENTENCE_STARTS_WITH_PRODUCT_NAME.search(caught), caught)
        for passed in ("note, because clark does x", "after a while, clark does x", "dispatch('clark:open')", "note: the clark folder", "note: clark."):
            self.assertIsNone(SENTENCE_STARTS_WITH_PRODUCT_NAME.search(passed), passed)

    def test_only_the_exact_approved_label_clark_default_is_exempt_from_the_product_name_rule(self):
        """#318: the one exemption is the whole string literal "clark default" (NEW-WORDS.md :1600); anything broader is still flagged."""
        for label in ('"clark default"', "'clark default'", "`clark default`", 'x ? "clark default" : b'):
            self.assertFalse(starts_with_product_name(label), label)
        for flagged in ('"clark is ready"', '"clark defaults are on"', '"clark default is ready"', '"clark default x"', '" clark default x"',
                        '"clark default."', '"clark default" + " clark is ready"', '"Done. clark default"', '"clark default x"', '"clark d x"',
                        '"clark default\'', "'clark default\"", '"clark  default"', '"Clark default"'):
            self.assertTrue(starts_with_product_name(flagged), flagged)
        self.assertEqual(APPROVED_LABELS, ("clark default",))

    def test_help_names_no_version_that_may_not_exist(self):
        """#209: the Update entry shows the button as Review X.Y.Z, not a real-looking version."""
        for path in (PAGE_SRC / "help" / "helpContent.json", PAGE_SRC.parents[3] / "system" / "prototype" / "help.js"):
            text = path.read_text(encoding="utf-8")
            if path.suffix == ".js":
                self.assertIn("X.Y.Z", text, path.name)                              # the prototype keeps the placeholder
            self.assertNotRegex(text, r"Review v?\d+\.\d+\.\d+", path.name)

    def test_every_publish_message_a_person_can_see_is_plain_words(self):
        """#43: the publish routes' messages hold no system text slot, no jargon and no request talk."""
        from clark import publish_flow, to_client
        jargon = re.compile(r"(?i)\(\{reason\}\)|\bpath\b|\brequest\b|true or false|\btag\b|"
                            r"\battribute\b|\bstylesheet\b|\bcss\b|tokens\.css|\bkey of this session|permission denied|errno|oserror|!")
        for module in (to_client, publish_flow):
            for key, value in module.MESSAGES.items():
                for text in (value if isinstance(value, list) else [value]):
                    self.assertIsNone(jargon.search(text), f"{module.__name__}.{key}: {text}")
                    self.assertFalse(text.lower().startswith("clark"), f"{module.__name__}.{key}: starts with the product name")
                    self.assertLessEqual(text.count("client folder"), 1, f"{module.__name__}.{key}: says 'client folder' more than once")
        for key in ("local_failed", "not_recorded", "settings_failed"):
            self.assertNotIn("{reason}", publish_flow.MESSAGES[key], key)
            self.assertNotIn("(", publish_flow.MESSAGES[key], key)

    def test_a_publish_error_about_the_brand_or_the_page_is_a_fixed_sentence(self):
        """#43 (Head): PublishError text with internal names (tokens.css, @import, build_page.py, a server token) never reaches
        a person; each real error is raised by publish and read through made_words."""
        from clark import publish, publish_flow
        page_text = "<html lang=\"en-GB\"><head><style>%s</style></head><body></body></html>"
        faults = {
            "brand_address": [page_text % "@import url(x.css);", page_text % "a{background:url(https://x.test/a.png)}"],
            "brand_picture": [page_text % ".card{background:url(data:image/png;base64,AAAA)}"],
            "brand_styling": [page_text % "<svg></svg>"],
            "page_shape": ['<html><body id="clark-boot"></body></html>', "<p>no html element here</p>",
                           "<html lang=\"en-GB\"><head><title>t</title></head>"],
        }
        for key, pages in faults.items():
            for html in pages:
                with self.subTest(key=key, page=html[:40]):
                    with self.assertRaises(publish.PublishError) as caught:
                        publish.render({"data": {}}, html, "2026-10-28", "t")
                    said = publish_flow.made_words(caught.exception)
                    self.assertEqual(said, publish_flow.MESSAGES[key])
                    self.assertIsNone(re.search(r"(?i)tokens\.css|@import|build_page|\btoken\b|\bbody\b|\bcss\b|python", said), said)
        for key in ("brand_styling", "brand_address", "brand_picture", "page_shape"):
            self.assertRegex(publish_flow.MESSAGES[key], r"(?i)(ask |tell )")     # each says what to do next

    def test_what_is_said_about_the_export_record_claims_no_more_than_the_file_being_exactly_what_clark_wrote(self):
        """#147: the record is found only while the workbook is exactly what clark wrote (until #169). The words about an unrecorded
        workbook say so, start with no product name and promise no folder."""
        import tempfile
        from clark import excel_import
        src = (SRC / "clark" / "excel_import.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("recorded only while it is exactly what clark wrote"), 2)
        self.assertNotIn("whichever folder", src)
        for line in re.findall(r'f"(There is no record of exporting[^"]*)"', src):
            self.assertFalse(line.lower().startswith("clark"), line)
        toast = (PAGE_SRC / "edit" / "ProfileMenu.jsx").read_text(encoding="utf-8")
        self.assertNotRegex(toast, r"(?i)say\(\"done\".*(record|import)")

    def test_a_brand_link_refusal_does_not_contradict_itself(self):
        """#43: the refusal joins the held-back reason and the brand sentence; it must not say the report has something
        in it and then that the report is fine, and each brand sentence says where the link is from and what to do."""
        from clark import publish_flow, to_client
        held = to_client.MESSAGES["held_back"].format(what="a web link built into the page")
        joined = held + publish_flow.MESSAGES["brand_link"]
        self.assertNotIn("is fine", joined)
        self.assertIn("not from anything you wrote: ask whoever looks after the brand to remove it.", joined)
        self.assertNotIn("is fine", publish_flow.MESSAGES["brand_styling"])
        self.assertEqual(publish_flow.MESSAGES["brand_address"],
                         "The brand's styling file has a link to an address outside the report, so the report can't go out. Ask whoever looks after the brand to remove it.")
        self.assertEqual(publish_flow.MESSAGES["brand_picture"],
                         "The brand's styling file has a picture in a form clark cannot put in the report, so the report can't go out. Ask whoever looks after the brand to change it.")
        self.assertNotEqual(publish_flow.MESSAGES["brand_address"], publish_flow.MESSAGES["brand_picture"])
        self.assertEqual(publish_flow.MESSAGES["brand_styling"],
                         "The brand's styling file has a web link in it, so the report can't go out. Ask whoever looks after the brand to remove it.")

    def test_the_two_low_wording_points_are_fixed_sentences(self):
        """#43: page_shape names no one 'itself' and says nothing was published; local_not_html names the ending."""
        from clark import publish_flow
        self.assertEqual(publish_flow.MESSAGES["page_shape"],
                         "Something is wrong inside clark. Nothing was published. Tell the clark team, and say what you were doing.")
        self.assertEqual(publish_flow.MESSAGES["local_not_html"], "The local copy's name must end in .html. Nothing was published.")

    def test_the_demo_data_words_are_these_and_only_these(self):
        """#731: the banner, its button and the box that asks first; every visible word of them is in logic/demoWords.js."""
        text = (PAGE_SRC / "logic" / "demoWords.js").read_text(encoding="utf-8")
        said = dict(re.findall(r'^\s+(\w+): "([^"]*)",?$', text, re.M))
        self.assertEqual(said, {"banner": "This is demo data.", "remove": "Remove demo data", "confirmTitle": "Remove demo data?",
                                "confirmBody": "Remove the demo projects? Your own projects are not touched. A safety copy is made first.",
                                "cancel": "Cancel", "failed": "The demo data could not be removed. Nothing was changed.", "none": "There is no demo data to remove.",
                                "newProject": "New project"})
        for name in ("Demo.jsx", "demoApi.js"):
            source = (PAGE_SRC / "edit" / name).read_text(encoding="utf-8")
            self.assertNotRegex(re.sub(r"//.*", "", source), r">[A-Z][a-z]+ [a-z]", name)      # no sentence typed into the markup: it comes from DEMO


if __name__ == "__main__":
    unittest.main()
