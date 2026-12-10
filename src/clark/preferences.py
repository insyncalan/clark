"""Row 1764 (step 1 of 1535): the one list of every preference clark keeps.

A preference is a choice a person made that clark keeps: in the database (clark.db), in a file in the data folder, or in the
browser's own storage. Each entry states its key, the place it is stored, its scope ("per project", "app" or "this browser"), its
default, its shape, its version and how it migrates. This step only lists what is there today (the audit in 1535, version one):
nothing is moved, migrated or changed. tests/test_preferences_1535.py scans the page and the Python for storage keys and settings
and fails when one is neither listed here nor in NOT_PREFERENCES. dev/preferences-registry.md is made from this list by
document(); `python3 -m clark.preferences` rewrites it. A key written <name> stands for any value there (a project code, a table).
Standard library only, Python 3.9.
"""
import sys
from collections import namedtuple
from pathlib import Path

Preference = namedtuple("Preference", "key place scope default shape version migration")

PER_PROJECT, APP, BROWSER = "per project", "app", "this browser"
SCOPES = (PER_PROJECT, APP, BROWSER)

_DB = "database clark.db"
_FILE = "file in the data folder"
_LS = "browser localStorage"
_NONE_MIG = "none today: kept as written"
_DB_MIG = "frozen schema_vN.sql migrations of the database"
_NO_VERSION = "none"


def _e(key, place, scope, default, shape, version=_NO_VERSION, migration=_NONE_MIG):
    return Preference(key, place, scope, default, shape, version, migration)


ENTRIES = (
    # --- 1. In the database (audit table 1) ---
    _e("clark.db/app_settings", _DB + ", table app_settings", APP, "ask off when the row is missing; theme and standing instructions as set",
       "one row: ask on or off, report look (theme), standing instructions", "database schema version", _DB_MIG),
    _e("clark.db/projects", _DB + ", table projects and its Gantt columns", PER_PROJECT, "as created with the project",
       "one row a project: layout, brand, review days, Gantt settings, client name", "database schema version", _DB_MIG),
    _e("clark.db/report_sections", _DB + ", table report_sections", PER_PROJECT, "the default sections",
       "rows a project: sections, their order, titles, hidden sections", "database schema version", _DB_MIG),
    _e("clark.db/glance_tiles", _DB + ", table glance_tiles", PER_PROJECT, "the default tiles", "rows a project: dashboard tiles",
       "database schema version", _DB_MIG),
    _e("clark.db/report_hidden", _DB + ", table report_hidden", PER_PROJECT, "none hidden", "rows a project: items hidden from the report",
       "database schema version", _DB_MIG),
    _e("clark.db/source_folders", _DB + ", table source_folders", PER_PROJECT, "none", "rows a project: folders ask clark may read",
       "database schema version", _DB_MIG),
    _e("clark.db/saved_views", _DB + ", table saved_views", PER_PROJECT, "none (0 rows in the audit; the views are in the browser, see clark.fviews)",
       "rows a project: saved views", "database schema version", _DB_MIG),
    # --- 2. In files in the data folder (audit table 2) ---
    _e("settings.json", _FILE + ", settings.json", APP, "the file is missing: every key below takes its default",
       "one JSON object, read whole and written whole", _NO_VERSION, _NONE_MIG),
    _e("settings.json:backups_kept", _FILE + ", settings.json", APP, "14", "whole number, 1 to 365"),
    _e("settings.json:backup_copy_folder", _FILE + ", settings.json", APP, "no copy folder", "text: a folder path"),
    _e("settings.json:profile_name", _FILE + ", settings.json", APP, "empty", "text, one line"),
    _e("settings.json:profile_email", _FILE + ", settings.json", APP, "empty", "text, one line, an address"),
    _e("settings.json:profile_alias", _FILE + ", settings.json", APP, "empty", "text, one line"),
    _e("settings.json:ai_model", _FILE + ", settings.json", APP, "empty (the provider's own)", "text: a model name"),
    _e("settings.json:ai_claude_off", _FILE + ", settings.json", APP, "false", "true or false"),
    _e("settings.json:ai_claude_place", _FILE + ", settings.json", APP, "empty (the usual order of places)", "text: a place pattern of a Claude clark found, no version folder"),
    _e("settings.json:ai_ready_passed", _FILE + ", settings.json", APP, "false (no check has passed yet: the first start shows the splash)", "true or false"),
    _e("settings.json:ai_chatgpt_on", _FILE + ", settings.json", APP, "false", "true or false"),
    _e("settings.json:ai_accepted", _FILE + ", settings.json", APP, "empty list", "list of text: model names accepted"),
    _e("settings.json:ask_size_value", _FILE + ", settings.json", APP, "not checked (see settings.ask_size)", "whole number of tokens, 10,000 to 500,000"),
    _e("settings.json:notices_path", _FILE + ", settings.json", APP, "not checked (see settings.py)", "text: a path"),
    _e("ask_folders_all.json", _FILE + ", ask_folders_all.json", APP, "empty list", "list of full folder paths, in the order added (at most 20 with a project's own)"),
    _e("ask-commands/", _FILE + ", folder ask-commands/ (a folder for each project inside it)", APP, "no commands; the folder is made when the first is saved",
       "one small JSON file for each slash command"),
    _e("preferences.json", _FILE + ", preferences.json (src/clark/preference_file.py; GET and POST /api/preferences)", APP,
       "the file is missing: the page draws with its own browser's values, and the first start offers them once",
       "one JSON object: version, imported (true once the browser's values were taken), values (the browser's clark.* keys of this registry, each the text the browser holds; a published page's reader keys are never kept)",
       "1 (the \"version\" field)", "a file written by a newer release is never replaced; an unknown key is kept as it is (step 3 of 1535)"),
    _e("clark-brand.json", _FILE + ", the manifest of a brand folder", APP, "the generic brand", "one JSON manifest for each brand folder"),
    _e("brand-last.json", _FILE + ", brand-last.json", APP, "missing", "one JSON object: the undo journal of the last brand change"),
    _e("brand-backups/", _FILE + ", folder brand-backups/", APP, "empty", "one folder copy of a brand for each change"),
    _e("excel-export-state.json", _FILE + ", excel-export-state.json", APP, "missing", "one JSON object: what each Excel export wrote, by workbook"),
    _e("diagnostics.json", _FILE + ", diagnostics.json", APP, "normal", "one JSON object: level (normal or debug) and the day Debug began"),
    # --- 3. In the browser's storage (audit table 3) ---
    _e("clark.appearance", _LS, BROWSER, "system", "text: system, light or dark"),
    _e("clark.density", _LS, BROWSER, "compact", "text: compact or comfortable"),
    _e("clark.motion", _LS, BROWSER, "follows the computer's reduced-motion setting", "text: on or off"),
    _e("clark.single-keys", _LS, BROWSER, "on", "text: on or off"),
    _e("clark.welcome", _LS, BROWSER, "not seen", "text: done"),
    _e("clark.lastProject", _LS, BROWSER, "none", "text: a project code"),
    _e("clark.peekWidth", _LS, BROWSER, "the peek panel's default width", "number of pixels, kept between a minimum and the window"),
    _e("clark.askWidth", _LS, BROWSER, "420", "number of pixels, 320 up to 90 percent of the window"),
    _e("clark.peek.details", _LS, BROWSER, "open", "text: open or closed"),
    _e("clark.helpTab", _LS, BROWSER, "the first Help tab", "text: a Help tab id"),
    _e("clark.notices-read", _LS, BROWSER, "none read", "JSON list of notice ids"),
    _e("clark.work.v1", _LS, PER_PROJECT, "the standard table", "one JSON object by project: work item table or board, group by, swimlane, collapsed groups, board column order and widths",
       "v1 (the key name)", "what the board does not understand is not drawn but kept when the rest is saved (step 2 of 1535)"),
    _e("clark.work.<code>", _LS + " of the published page", BROWSER, "the published file's own view", "one JSON object, by file, of what a client chose on a published page",
       "STORAGE_VERSION in clientView.js", "an older version is carried forward by a step for its version, a newer one is left alone and not overwritten (step 2 of 1535)"),
    _e("clark.cols.show.<table>.<project>", _LS, PER_PROJECT, "the standard columns of the table", "JSON list of column ids shown (milestones, work items, use cases)",
       migration="a column id the table does not know is hidden, not drawn, and kept when the choice is saved (step 2 of 1535)"),
    _e("clark.cols.<table>", _LS, BROWSER, "the standard widths", "JSON object of column widths, for each table"),
    _e("clark.order.<table>", _LS, BROWSER, "the standard order", "JSON list of column ids, for each table"),
    _e("clark.fviews", _LS, PER_PROJECT, "none created", "JSON object by project: the saved views a person created"),
    _e("clark.forder", _LS, PER_PROJECT, "the standard tab order", "JSON object by project: the view ids in the order put"),
    _e("clark.fcore", _LS, PER_PROJECT, "the standard views", "JSON object by project: names, deleted ids and lines of changed standard views"),
    _e("clark.tlZoom.<place>", _LS, BROWSER, "1", "number: timeline zoom, for each place"),
    _e("clark.tlScale.<place>", _LS, BROWSER, "the place's default scale", "text: a timeline scale, for each place"),
    _e("clark.msv.<place>", _LS, BROWSER, "the place's default view", "text: the milestone view, for each place"),
    _e("clark.msv.calv.<place>", _LS, BROWSER, "the place's default calendar scale", "text: the calendar scale, for each place"),
    _e("clark.msDet.<place>", _LS, BROWSER, "the place's default", "true or false: details shown, for each place"),
    _e("clark.msAll.<place>", _LS, BROWSER, "false", "true or false: all milestones shown, for each place"),
    _e("clark.msp.view", _LS, BROWSER, "the Plan view", "text: Plan or Move view"),
    _e("clark.ucAll", _LS, BROWSER, "false", "true or false: all use cases shown"),
    _e("clark.ucPage", _LS, PER_PROJECT, "the standard list", "JSON object by project: the use case list's state"),
    _e("clark.recentTemplates", _LS, BROWSER, "none", "JSON list of template ids, newest first"),
    _e("clark.dragHintSeen", _LS, BROWSER, "not seen", "true or false"),
    _e("clark.import.sheets", _LS, BROWSER, "none chosen", "JSON object: the sheets chosen for an Excel import"),
    _e("clark.assignRecent.<project>", _LS, PER_PROJECT, "none", "JSON list of recent names for the Assign-to picker"),
    _e("clark.askChats.<project>", _LS, PER_PROJECT, "no chats", "JSON list of ask clark chats, newest first"),
    _e("clark.askChatsKeep", _LS, BROWSER, "30", "whole number: 10, 20, 30, 50 or 100"),
    _e("clark.reader.name", _LS + " of the published page (the reader's own browser)", BROWSER, "empty", "text, up to 80 characters"),
    _e("clark.reader.look", _LS + " of the published page (the reader's own browser)", BROWSER, "light", "text: light or dark"),
)

# Names the scan finds that are not preferences, each with the reason. A new name needs a reason here or an entry above.
NOT_PREFERENCES = {
    "clark.fline": "the filter line: kept for the session only (sessionStorage)",
    "clark-safety-done": "a one-time sentence carried across a reload (sessionStorage)",
    "clark-toast-carried": "a toast carried across a reload (sessionStorage)",
    "update.json": "the update's own record, not a choice",
    "pending.json": "the updater's pending record, not a choice",
    "notice.json": "the updater's notice, not a choice",
    "last-result.json": "the update helper's last result, not a choice",
    ".installing.json": "an install in progress, not a choice",
    ".restoring.json": "a restore in progress, not a choice",
    "clark-release.json": "the release's own file list, not a choice",
    "state.json": "the publish flow's Excel export record inside a publish folder, not a choice",
    "word-import-state.json": "fingerprints of what a Word import made, not a choice",
    "ask_usage.json": "a count of questions asked, not a choice",
    ".clark-branding-copy.json": "the journal of a branding copy in progress, not a choice",
    "help_pins.json": "a developer tool's file for the Help page, not shipped data",
    "help_shots.json": "a developer tool's file for the Help page, not shipped data",
    "info.json": "another program's file that clark only reads (Dropbox)",
    ".claude.json": "another program's file that clark refuses to read",
    "oauth.json": "a name clark's reach screen refuses, not a clark file",
    "private_key.json": "a name clark's reach screen refuses, not a clark file",
    "serviceAccountKey.json": "a name clark's reach screen refuses, not a clark file",
}


# Row 1781 (step 5): the Settings items added under #1294, as seven groups of registry keys (every key is an entry above, with its own place and
# scope). The ask clark settings are kept by the app, so they are registered from the start and a later change to one is caught by the scan.
GROUPS_1294 = {
    "models": ("settings.json:ai_model", "settings.json:ai_accepted", "settings.json:ask_size_value"),
    "connectors": ("settings.json:ai_claude_off", "settings.json:ai_chatgpt_on"),
    "standing instructions": ("clark.db/app_settings",),
    "folders": ("ask_folders_all.json", "clark.db/source_folders"),
    "slash commands": ("ask-commands/",),
    "files and pictures": ("clark.db/app_settings",),
    "chats kept": ("clark.askChatsKeep", "clark.askChats.<project>"),
}


def group_of(key):
    """The #1294 group a registered key belongs to (the first, when a key serves two), or None."""
    return next((g for g, ks in GROUPS_1294.items() if key in ks), None)


def keys():
    """Every registered key."""
    return [e.key for e in ENTRIES]


def document():
    """The text of dev/preferences-registry.md: one row for each entry, in the order of ENTRIES."""
    out = ["# Preference registry", "",
           "Made from `src/clark/preferences.py` by `python3 -m clark.preferences`; `tests/test_preferences_1535.py` fails when this file and the code differ, "
           "or when the page or the Python names a storage key or settings key that is not in the list (row 1764, step 1 of 1535). "
           "A name in angle brackets stands for any value there (a project code, a table, a place). Scope is one of per project, app or this browser.",
           "", "| Key | Place stored | Scope | Default | Shape | Version | How it migrates |", "|---|---|---|---|---|---|---|"]
    for e in ENTRIES:
        out.append("| " + " | ".join(f"`{e.key}`" if i == 0 else c for i, c in enumerate(e)).replace("\n", " ") + " |")
    out += ["", "## Not preferences", "", "Names the scan finds that clark keeps but that are not a person's choice.", "", "| Name | Why |", "|---|---|"]
    out += [f"| `{k}` | {v} |" for k, v in NOT_PREFERENCES.items()]
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[2] / "dev" / "preferences-registry.md"
    target.write_text(document(), encoding="utf-8")
    print(f"wrote {target}", file=sys.stderr)
