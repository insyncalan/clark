"""The one writer of clark.db (#31). Guarded: a cut-down copy of creaite's tracker.py at v2.6.9 (db5adb2).

Every write goes through a Step: one BEGIN IMMEDIATE ... COMMIT, one `applies` row, one `change_log` row per field changed and
one `item_events` row per change, as in creaite. An undo copies creaite's `undo-changes` (revert_plan / revert_group): it is
a new step of ordinary rows with via "revert:<rowids>"; the step it reverses keeps undone_at NULL (Head ruling on #31,
28-10-2026). Only undoing an undo sets undone_at, on that undo's own step, so the change it reversed is in force again.

What is cut from tracker.py: proposals and staging, file operations, cards, promises, recode, the daily archiving of old closed items, rejected
fingerprints, the CLI, paths.py and the vault; deleting records (a work item closes as Cancelled, and any record can be
archived and restored, #126: nothing of the five kinds is ever deleted by a person). The one removal left is an Undo of a step that
created a row, which takes that row back out (undoing your own create is not deleting a record; it is logged as an ordinary step); creaite's backup engine (a zip, the vault, a copy
in OneDrive). clark's backups (#86) take creaite's `backup_db`: the SQL is below ("Backups"), the names, folder, timing and
retention are in backup.py, and `Store.step` takes one before every undo, import and first write of the day. What differs is
marked "clark:".

Standard library only, Python 3.9. Table and field names reach SQL only from TABLES and PRAGMA table_info, never from a caller.
"""
import collections
import json
import logging
import re
import sqlite3
import unicodedata
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from clark import doclinks, freshness as fresh, people as people_rules, platform, published_copies, sanitise, section_bodies
from clark import timefmt
from clark.default_sections import DEFAULT_SECTIONS
from clark.order import GAP

LOG = logging.getLogger("clark.store")

SCHEMA = Path(__file__).with_name("schema.sql")
EMAIL_PROJECT_ARCHIVED = "That project is archived, so no email can be drafted for it. Restore it first."   # one sentence: the Draft email refusal (draft_email_feed) and the I sent it refusal share it
SCHEMA_V2 = Path(__file__).with_name("schema_v2.sql")      # #126: version 2's tables as they were made, frozen: migrate_to_2 reads this, never schema.sql
SCHEMA_V9 = Path(__file__).with_name("schema_v9.sql")      # #115: the people table, frozen: migrate_people reads this, never schema.sql
SCHEMA_V6 = Path(__file__).with_name("schema_v6.sql")      # #47: app_settings (the ask switch), frozen: migrate_settings reads this, never schema.sql
SCHEMA_USE_CASES_DONE = Path(__file__).with_name("schema_v11.sql")   # #412: use_cases taking 'Done', frozen: migrate_use_case_done reads this, never schema.sql
SCHEMA_VERSION = 41          # 2 (#126): documents can be archived; 3 (#48): item_events takes the route 'word'; 4: a section may be of type needs or tracker; 5 (#123): applies.utc_offset and the wider places; 6 (#47): app_settings, the ask switch; 7 (#50): the sent record of the Draft email; 8 (#96): the section template types; 9 (#115): the people table and owner_id; 10 (#120): publications.number, one counter per project; 11 (#412): a use case can be Done; 12 (#325): the publications update trigger also guards client_path; 13 (#368): a web page and its Word copy can share one publication number; 14 (#171): projects.review_after_days; 15 (#269): publications.pdf_name, the name of the PDF saved with a publication; 16 (#709): use_cases.commitment, the flag; 17 (row 811): actions.client_action and raid.client_action, needed from the client; 18 (row 926): the gantt_lines table and the project's six Gantt columns; 19 (row 926): report_sections.type takes 'gantt'; 20 (#944): projects.brand; 21 (row 1061): the commitment Candidate is stored as Planned 2026; 22 (row 875): use_cases.owner and use_cases.owner_id; 23 (row 1068): report_sections.type takes 'gantttable'; 24 (row 1107): the use_case_milestones table, a use case linked straight to a milestone; 25 (item 1185): raid.latest_update and milestones.latest_update; 26 (row 1195): decisions.priority and decisions.latest_update; 27 (row 1269): app_settings.theme, Classic for a new file and Cards for every file that already exists.; 28 (row 1261): report_sections.type takes 'reportheadline'; 29 (row 1264): report_sections.type takes 'glancetemplate'; 30 (row 1300): install_defaults, the install's one row of Defaults values; 31 (row 1294): app_settings.ask_instructions and projects.ask_instructions; 32 (row 1306): connector_switches and project_connectors; 33 (row 1294): app_settings.ask_files and projects.ask_files_off, and app_settings.ask_new_projects and projects.ask_off; 34 (row 1365): source_folders.excluded, the subfolders left out, and source_folders.accepted, 0 = declined, 1 = accepted; 35 (row 1534): projects.column_orders, the saved column order of the work item tables; 36 (row 1417): workstreams.start, workstreams.end and workstreams.latest_update; 37 (row 1533): projects.show_board_client, the author's switch for the client's Work items board; 38 (row 1252): the added_pages table; 39 (row 1628): step 33 again, for a file that reached 33 before ask_new_projects and ask_off joined that step; 40 (row 1786): app_settings.ask_pictures and projects.ask_pictures_off, the Pictures switch for asking. 41 (row 1299): install_defaults.brand, the brand a new project starts with. The number is written as a literal beside its step in MIGRATIONS below too (a test pins them equal)

# ── Rules (mirror schema.sql; the schema is still the final check) ─────────────

TABLES = ("projects", "milestones", "workstreams", "actions", "raid", "decisions", "use_cases", "links", "labels",
          "item_labels", "updates", "report_sections", "glance_tiles", "report_hidden", "documents", "source_folders", "people", "gantt_lines", "use_case_milestones", "added_pages")
SETTINGS_TABLES = ("app_settings", "install_defaults", "connector_switches", "project_connectors")     # clark (#47): the writer's too, but kept apart from TABLES: what walks TABLES (backups, the demo, publishing) has no use for it
HIDDEN_CONNECTORS = ("todoist",)      # row 1306: found but never offered, never On: its read-only tools are not checked yet (filed as a Tech Debt row)
CONNECTORS = ("mail", "calendar", "teams", "sharepoint", "todoist")      # row 1306: the connectors asking may one day be allowed to read; the same five words as schema.sql's CHECKs
THEMES = ("classic", "cards")      # row 1269: the install's Theme, Clark Classic or Clark Cards (schema.sql's CHECK says the same)
THEME_WHEN_MISSING = "cards"   # row 1269: a file with no answer keeps today's look (Cards); it never turns a Theme on by itself
ASK_WHEN_MISSING = False      # clark (#47): asking reads as OFF when the file holds no answer (no app_settings table or no row): it never fails open
# clark: - promises, + use_cases, and + the report's own tables (#65, one amendment: the route admits only report_sections)
KEYS = {"projects": ("code",), "milestones": ("id",), "workstreams": ("id",), "actions": ("id",), "raid": ("id",),
        "decisions": ("id",), "use_cases": ("id",), "links": ("from_item", "to_item", "kind"), "labels": ("name",),
        "item_labels": ("item_id", "label"), "updates": ("week_ending", "project"),
        "report_sections": ("id",), "glance_tiles": ("project", "tile"), "report_hidden": ("project", "item_id"),
        "documents": ("project", "id"), "source_folders": ("project", "path"), "app_settings": ("id",), "install_defaults": ("id",),
        "connector_switches": ("connector",), "project_connectors": ("project_id", "connector"),
        "people": ("id",), "gantt_lines": ("id",), "added_pages": ("id",), "use_case_milestones": ("use_case", "milestone", "link_id")}      # row 1107: the key holds both ends, so History finds a link from either item
# clark (#65): a section's id holds its project's code, so one column finds the row (and next_id and history keep working)
REQUIRED_NEW = {
    "projects": ("code", "name"),
    "people": ("name", "source"),                              # #115
    "milestones": ("project", "name", "source"),
    "workstreams": ("project", "name", "source"),
    "actions": ("project", "description", "raised", "source"),
    "raid": ("project", "type", "description", "raised", "source"),
    "decisions": ("project", "decision", "source"),             # `date` is needed only once it is Made (check_row)
    "use_cases": ("project", "title", "status", "source"),      # clark
    "links": ("from_item", "to_item", "source"),
    "labels": ("name",),
    "item_labels": ("item_id", "label"),
    "updates": ("week_ending", "project", "health", "summary"),
    "report_sections": ("project", "type", "title"),                    # clark (#65)
    "glance_tiles": ("project", "tile"),                                # clark: its sort_order is a rule (0 is a number)
    "report_hidden": ("project", "item_id"),
    "source_folders": ("project", "path"),                              # clark (#47): its sort_order is a rule (0 is a number)
    "app_settings": ("id",),                                            # clark (#47): the migration makes its one row; a second is refused
    "install_defaults": ("id",),                                        # row 1300: the same, one row
    "connector_switches": ("connector",),                               # row 1306: the five rows are made by the migration step; a sixth is refused
    "project_connectors": ("project_id", "connector"),                  # row 1306: a project's Off (off is a flag: 0 is a value, so it is not required)
    "documents": ("project", "title", "url"),                           # clark (#126); #74: added and edited too (_document_rules)
    "gantt_lines": ("project", "type", "name", "start", "end"),   # row 926
    "use_case_milestones": ("use_case", "milestone"),                # row 1107
    "added_pages": ("project", "name", "starter"),                   # row 1252: client, hidden and sort_order are flags or numbers (0 is a value); sections default to none
}
ARCHIVE_KINDS = ("projects", "milestones", "actions", "raid", "decisions", "use_cases", "documents", "people")   # what Step.archive takes (#126)
SETTINGS_ROW = "This computer has one settings row. It can be changed, but not added, cancelled or archived."
SECTION_TYPES = ("current", "glance", "usecases", "milestones", "text", "raid", "actions", "decisions", "docs",
                 "needs", "tracker",
                 "textimage", "headline", "figures4", "figures3", "gallery", "table", "doclinks", "linkcard", "raid3", "raid4",
                 "workitems", "callout", "imagecap", "quote", "contacts", "checklist", "keydates", "onedoc",
                 "reportheadline",                                           # row 1261: the Report headline template
                 "glancetemplate",                                           # row 1264: the glance template (its own type; the built-in 'glance' is untouched)
                 "gantt",                                                    # row 926: the Gantt section, which carries no body of its own
                 "gantttable")                                               # row 1068: the Gantt table alone, the same lines and no body of its own
# the thirty-one of schema.sql's CHECK, the first twenty-nine of them: 'needs', 'tracker' and the eighteen section templates (#96) carry content, through the
# registry in section_bodies.py (section_kinds/); tests/test_section_registry.py pins this list to that registry
BODY_TYPES = ("text",) + section_bodies.BODY_TYPES   # the section types that may have a body; text is written only by its own item (#188), the others by changes.py through the checker
DELETABLE_TYPES = SECTION_TYPES                 # row 906: any section may be deleted; a built-in's row holds no data (its records live in their own tables)
# #709: the words of a use case's commitment flag, the owner's own, case exact. The ONE place they are written: changes.py, the Excel
# import and export, the data feed to the page and the tests all read this tuple. No flag is NULL. SQL has no CHECK on the column,
# so a fourth word later is a change here and not a layout step.
COMMITMENTS = ("Planned 2026", "Committed", "Planned 2027")
ALLOWED = {
    ("app_settings", "theme"): THEMES,                                  # row 1269
    ("connector_switches", "connector"): CONNECTORS,                    # row 1306
    ("project_connectors", "connector"): CONNECTORS,
    ("report_sections", "type"): SECTION_TYPES,                         # clark (#65): every type of schema.sql's CHECK
    ("glance_tiles", "tile"): ("health", "overdue", "risks", "decisions"),
    ("glance_tiles", "outline"): ("R", "A", "G", "N"),                  # and '' (a blank is never checked)
    ("actions", "status"): ("Open", "Delayed", "Closed", "Cancelled"),
    ("raid", "status"): ("Open", "Closed", "Cancelled"),
    ("milestones", "status"): ("Planned", "Done", "Cancelled"),
    ("milestones", "state"): ("Achieved", "On track", "At risk", "Slipped", "Overdue", "Forecast"),   # clark: + Forecast
    ("milestones", "movement"): ("hold", "rebaseline", "recover", "escalate"),                     # clark
    ("workstreams", "status"): ("Active", "Closed"),
    ("actions", "priority"): ("Urgent", "High", "Medium", "Low"),
    ("decisions", "priority"): ("Urgent", "High", "Medium", "Low"),                                # row 1195
    ("raid", "type"): ("Risk", "Assumption", "Issue", "Dependency"),
    ("raid", "impact"): ("High", "Medium", "Low"),
    ("raid", "likelihood"): ("High", "Medium", "Low"),
    ("decisions", "status"): ("Pending", "Made", "Withdrawn"),
    ("use_cases", "status"): ("On track", "Flag", "High risk", "Done"),                            # clark
    ("use_cases", "commitment"): COMMITMENTS,                                                      # #709: no flag is NULL, never a word
    ("links", "kind"): ("blocks",),
    ("labels", "behaviour"): ("warn", "exclude"),
    ("labels", "default_choice"): ("include", "exclude"),
    ("projects", "health"): ("On track", "At risk", "Off track"),
    ("projects", "layout"): ("boxed", "spine", "cover"),                                           # clark
    ("added_pages", "starter"): ("blank", "status", "documents", "people"),                       # row 1252: the four starters a row can hold; the Gantt starter is the prebuilt page, switched by show_gantt_editor
    ("gantt_lines", "type"): ("phase", "task", "milestone"),                                       # row 926
    ("gantt_lines", "health"): ("Green", "Amber", "Red"),                                          # row 926: and '' (no health, never checked)
    ("gantt_lines", "priority"): ("High", "Medium", "Low"),                                        # row 926: and ''
    ("updates", "health"): ("On track", "At risk", "Off track"),
}
RATED = {"Risk": True, "Assumption": False, "Issue": True, "Dependency": False}   # EVERY RAID type and whether it carries an impact and likelihood; its keys are pinned to ALLOWED[("raid", "type")] in tests/test_rating_kinds.py, so a new type must be decided here
RATING_TYPES = tuple(t for t, rated in RATED.items() if rated)   # derived: the RAID types that carry a rating
CODE_RE = r"[A-Z][A-Z0-9]{2,6}"      # project codes: 3 to 7 capital letters or digits, starting with a letter
DATE_FIELDS = {"due_date", "raised", "closed", "date", "week_ending", "baseline_date", "forecast_date", "created",
               "needed_by", "actual_date", "start", "end", "baseline_start", "baseline_end"}      # row 926: + a Gantt line's dates
NO_EDIT = {"id", "updated_at"}
ID_PREFIX = {"actions": "-A-", "decisions": "-D-", "raid": "-", "milestones": "-M-", "workstreams": "-W-",
             "use_cases": "-U-", "report_sections": "-S-", "documents": "-L-", "gantt_lines": "-GNT-", "added_pages": "-PG-"}      # clark: - promises, + use cases, + sections (#65), + documents (#74)
# ITEM_ID and ITEM_TABLE below stay as they are: a section is not linkable and carries no label
ITEM_ID = re.compile(r"([A-Z][A-Z0-9]{2,6})-(?:([ADMWU])-)?\d{3}")
GANTT_ID = re.compile(r"[A-Z][A-Z0-9]{2,6}-GNT-\d{3}")                # row 926: a Gantt line's id (CODE-GNT-001); never matches ITEM_ID
DOC_ID = re.compile(r"[A-Z][A-Z0-9]{2,6}-L-\d{3}")                    # #74: a document's id (CODE-L-001); never matches ITEM_ID
MAX_DOCUMENTS = 200                                                      # #74: a project's documents, archived ones included
ITEM_TABLE = {"A": "actions", "D": "decisions", "M": "milestones", "W": "workstreams", "U": "use_cases", None: "raid"}
LINKABLE = ("actions", "raid", "milestones", "decisions")               # either end of a link
LABELLED = ("actions", "raid", "decisions")                             # items that carry labels
ITEM_EXTRAS = ("labels", "label_reason", "label_suggested")              # on an item's values or changes, not columns
REMOVED = "(removed)"                 # change_log field for a deleted links / item_labels / labels row: old_value is the row as JSON
COLOUR_RE = r"[A-Za-z0-9#(),.% -]{1,30}"
CLOSED_STATUSES = ("Closed", "Cancelled")
SHARED_NUMBERS = ("actions", "raid", "decisions")    # one number sequence per project: ABC-A-002 and ABC-002 never both exist
BLANKABLE = {"decisions": ("date", "needed_by", "replaces", "reasoning", "options", "revisit"),
             "milestones": ("state", "state_reason", "owner", "actual_date", "client_message", "description", "internal_note",
                            "movement", "workstream"),
             "documents": ("date",),                                     # #74
             "gantt_lines": ("parent", "baseline_start", "baseline_end", "effort", "budget")}     # row 926: the columns that may hold no value
CLOSING = {"actions": CLOSED_STATUSES, "raid": CLOSED_STATUSES}          # statuses that set `closed`
DELETED_ON_CANCEL = ("links", "item_labels", "labels", "report_sections", "glance_tiles", "report_hidden", "source_folders", "gantt_lines", "added_pages")
# the only rows a step deletes (Head ruling on #31; #65: + the report's own tables; delete_row refuses a section that isn't text)
MAX_SECTIONS = 100                                                       # a project's sections (#65)
TITLE_LIMIT = 120                                                        # a section's title, in characters
CANCEL_CHANGES = {"actions": {"status": "Cancelled"}, "raid": {"status": "Cancelled"}, "projects": {"active": 0},
                  "workstreams": {"status": "Closed"}}

# clark: a step's route, as item_events records it (data-model.md), and the vias it is written with. "word" (#48, Head ruling Q4): a Word import.
ROUTES = ("dashboard", "assistant", "excel", "undo", "client", "team", "migrate", "word")
PLACES = ("peek", "cell", "bulk", "menu", "report", "dashboard", "excel", "board",      # + board (#126)
          "eye", "draft", "email", "text", "ask")                                           # + #123: with the eye, a draft, a sent email, selected text, ask clark
ORIGINS = ("report", "sneak")
ACTORS = ("you", "clark")
REVERT_VIA = "revert:"
REVIEW_DAYS_RANGE = (1, 365)         # #171: the whole numbers a project's review_after_days may be (schema.sql's CHECK says the same)
FRESH_TABLES = ("actions", "raid", "decisions")          # #158: the items whose review dates the peek shows (milestones have none)


def review_days_for(project_row):
    """N, the days after which an open item counts as not reviewed in this project (#160, #171): the project's own
    review_after_days, or the default (freshness.DEFAULT_DAYS) when the row has none or holds something that is not a whole
    number from 1 to 365 (a file from before step 12 read through a stand-in row, say). The one place that default is applied."""
    n = (project_row or {}).get("review_after_days")
    return n if type(n) is int and REVIEW_DAYS_RANGE[0] <= n <= REVIEW_DAYS_RANGE[1] else fresh.DEFAULT_DAYS


def attach_freshness(con, data, days, cache=None):
    """Add `freshness` {raised, last_reviewed, days, not_reviewed} (dates YYYY-MM-DD) to each open action, risk or issue and
    decision in `data` (#158). Closed, cancelled, made, withdrawn and archived items get none. Read only: it works from each
    item's first and latest by-a-person history rows (history.review_events), and writes nothing."""
    from clark import history          # history imports this module, so it is read here
    on = today()
    opened = [row for t in FRESH_TABLES for row in data.get(t, ()) if fresh.is_open(row)]
    events = history.review_events(con, [row["id"] for row in opened], cache)          # only the rows freshness reads, not the whole log
    for row in opened:
        f = fresh.freshness(row, events[row["id"]], on, days)
        row["freshness"] = {"raised": f["raised"], "last_reviewed": f["last_reviewed"], "days": days,
                            "not_reviewed": f["not_reviewed"]}


WORKSTREAM_ASK = ("lead", "start", "end", "latest_update")      # row 1417: the workstreams columns ask clark reads beyond the published ones
PUBLISH_TABLES = ("milestones", "workstreams", "actions", "raid", "decisions", "use_cases")     # what publish_inputs reads, in
# Columns publish_inputs refuses to read, whatever it is asked for: working notes and folders that no report carries (Head
# place that reads for a published file.
NEVER_PUBLISH = frozenset({"internal_note", "movement", "reasoning", "options", "response_action", "keywords",
                           "aliases", "lead", "publish_local", "publish_client", "by_user", "device", "ask_instructions"})
# `source` left this list on row 1077 (the owner's ruling of 10-11-2026): a published file carries a row's source by NAME only; publish.select
# puts the stored words through source_name.source_name, so a path never reaches a file.
PUBLISH_ORDER = {"milestones": "sort_order, id", "workstreams": "id", "actions": "id", "raid": "id", "decisions": "id",
                 "use_cases": "sort_order, id"}                                                  # this order
# #136: what the Movement read (Store.milestone_moves) may read from change_log: a fixed list, never a caller's. The internal
# note's history and every other field are not in it. `id` is only there so a milestone's creation can be told from a change.
# What "note" is here: a step's note (Step.update(note=...)) is a change_log row with field "note", history only; it is not the
# milestones.internal_note column, which only a milestone update can change (changes.py, #458: owner only, never in a reply). A Hold's
# dated line (dates only) and a rebaseline's reason line are stored this way, so a "note" row can sit in `shown` in
# milestone_moves, kept because its step also has a dated or Movement row. What keeps its text off the page is not this tuple but
# the Movement view's entries_for, which drops every entry of kind "note" or "internal_note"; the internal_note field itself is not in
# MOVE_FIELDS, so its history is never read.
MOVE_FIELDS = ("id", "baseline_date", "forecast_date", "actual_date", "status", "state", "state_reason", "movement", "note")
MOVE_DATED = ("baseline_date", "forecast_date", "actual_date", "status", "state", "movement")    # a note counts only beside one
MOVE_PER_MILESTONE = 50                 # events kept for one milestone
MOVE_PER_PROJECT = 1000                 # events kept for the whole project
MOVE_PLACE_NAME = "Movement"            # the src_ref a Movement change is written with (the place stays "dashboard")
MOVE_DECISION = re.compile(r"\b[A-Z][A-Z0-9]{2,6}-D-\d{3}\b")
MOVE_SQL = (
    "SELECT c.rowid AS rowid, c.item_id, c.field, c.old_value, c.new_value, c.op, c.via, c.apply_id, a.by_user, a.undone_at, "
    "e.event_id, e.at, e.route, e.place, e.origin, e.actor, e.src_ref, e.undoes "
    "FROM change_log c JOIN item_events e ON e.change = c.rowid LEFT JOIN applies a ON a.apply_id = c.apply_id "
    "WHERE c.tbl = 'milestones' AND c.item_id >= ? AND c.item_id < ? AND c.field IN (%s)")
OP_MADE = "insert"                    # the log's word for a row a step made; the one place it is spelt, changes.py imports it
SEED_VIA = "seed"                     # clark (#65): the via of the default sections a step makes (_seed_sections); an Undo never removes them
PENDING_VIA = "revert:pending"        # an undo's rows until it knows which rows it put back
BATCH_UNDO = "Undo several"           # #197: the src_ref of a step that undid several steps at once (Store.undo_many)
MAX_UNDO_MANY = 100                   # #197: the most steps one batch undo takes (the page asks a second time above 25)
# /api/undo's body is held to 1 KB by server.py: 100 step numbers of up to 7 digits fit; 8-digit numbers over about 100 steps do not
# (the server refuses the body as too big, in plain words). Raising either limit means raising both.
REVERT_CREATED: tuple[str, ...] = ("actions", "raid", "decisions", "milestones", "use_cases", "links", "item_labels", "labels",
                  "report_sections", "source_folders", "people")      # #115: a person is never deleted; only the Undo of the step that made them takes the row away
# a creation of these may be undone. clark: + use cases, and + links and labels, which creaite left to "undo last apply";
# clark has only this one undo.
REVERT_CREATED += ("project_connectors",)      # row 1306: a project's first Off can be undone
REVERT_CREATED += ("report_hidden", "documents", "gantt_lines", "use_case_milestones", "added_pages")    # #67: hiding a row from the report adds a report_hidden row; Undo takes it away (kept apart, so it merges with the other additions to the list above)
REVERT_REFS = (("actions", "milestone"), ("raid", "milestone"), ("decisions", "replaces"), ("links", "from_item"),
               ("links", "to_item"), ("item_labels", "item_id"),
               ("gantt_lines", "parent"),                                                   # row 926: a phase with lines under it (depends is a list: see referred_to)
               ("actions", "use_case"), ("raid", "use_case"), ("decisions", "use_case"),   # clark: + use_case
               ("item_labels", "label"),                                                # clark: a label still on an item
               ("use_case_milestones", "milestone"), ("use_case_milestones", "use_case"))   # row 1107: a live link between a use case and a milestone


class Invalid(Exception):
    """A change breaks a rule; the message is shown to the person."""


NUMBER_TAKEN = "Another publication was made at the same moment, so this one was not saved. Publish again."


class NumberTaken(Invalid):
    """log_publication found that another publication took the number first (#120); nothing was recorded."""


class Unfinished(Invalid):
    """A restore stopped part-way and the next start can't finish it. The message says where the database you had is; the
    launcher shows it as it stands, not as its general "can't read the data" text."""


# ── Small helpers ─────────────────────────────────────────────────────────────

def clock():
    """The current time, in UTC (a test replaces this to fix the time)."""
    return datetime.now(timezone.utc)


def local_offset():
    """The machine's offset from UTC at this moment as '+HH:MM' or '-HH:MM' (#123); a test replaces this one function. The step's
    own clock is used, so a test that fixes the time gets the offset of that instant."""
    off = clock().astimezone().utcoffset() or timedelta(0)
    minutes = int(off.total_seconds() // 60)
    sign = "+" if minutes >= 0 else "-"
    return f"{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


OFFSET_RE = r"[+-](?:(?:0[0-9]|1[0-3]):(?:00|15|30|45)|14:00)"     # a real offset (mirrors applies.utc_offset's CHECK); UTC is '+00:00', never 'Z' or '-00:00'


def checked_offset(text):
    """`text` when it is a real offset from UTC ('+HH:MM' or '-HH:MM', at most 14 hours, in quarter hours), else None, which the
    history shows as "Time zone not recorded": a machine that reports an odd offset never stops a step being written."""
    if isinstance(text, str) and re.fullmatch(OFFSET_RE, text) and text != "-00:00":
        return text
    return None


def now():
    """UTC to the millisecond, so steps within one second keep their order (clark: UTC, as datetime('now') in schema.sql)."""
    return clock().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def today():
    """Today's date as YYYY-MM-DD."""
    return date.today().isoformat()


def shown(iso):
    """YYYY-MM-DD → DD-MM-YYYY for anything a person reads."""
    return iso if iso is None else timefmt.day_text(iso, prefix=True)


def _table(table):
    """`table` if it is one the writer knows; the only way a table name reaches SQL."""
    if table not in TABLES and table not in SETTINGS_TABLES:
        raise Invalid(f"unknown table {table!r}")
    return table


def columns(con, table):
    """The column names of a table."""
    return [r["name"] for r in con.execute(f"PRAGMA table_info({_table(table)})")]


def key_of(table, row):
    """A row's key as one string: its key columns joined with '|' (an ID, or e.g. 'week_ending|project')."""
    return "|".join(str(row[k]) for k in KEYS[table])


def where_key(table):
    """The SQL WHERE clause matching a table's key columns."""
    return " AND ".join(f"{k} = ?" for k in KEYS[_table(table)])


def key_values(table, key):
    """The key column values in a key string made by key_of."""
    return key.split("|") if len(KEYS[table]) > 1 else [key]


def item_table(item_id):
    """The table an item ID belongs to (A actions, D decisions, M milestones, W workstreams, U use cases, plain RAID), or None."""
    m = ITEM_ID.fullmatch(str(item_id or ""))
    return ITEM_TABLE[m.group(2)] if m else None


def item_row(con, item_id, tables=LINKABLE):
    """The row an item ID names, if it is in one of `tables` and exists; else None."""
    t = item_table(item_id)
    return fetch(con, t, item_id) if t in tables else None


def fetch(con, table, key):
    """The row of `table` with key `key`, or None."""
    values = key_values(table, key)
    if len(values) != len(KEYS[_table(table)]):          # #126: a bare id for a two-part key (a document's) is not a key: no row
        return None
    return con.execute(f"SELECT * FROM {_table(table)} WHERE {where_key(table)}", values).fetchone()


def text(v):
    """A value as change_log stores it: str, or None (so NULL and '' stay different). A bool is the whole number SQLite keeps
    ("1" or "0", never "True" or "False"), so the log says what the column holds and an undo can see it still does (#89)."""
    if isinstance(v, bool):
        return "1" if v else "0"
    return None if v is None else str(v)


def label_names(value):
    """A labels value (a list, or comma-separated text) as a list of trimmed names, in order, without repeats."""
    if value is None or value == "":
        return []
    names = value.split(",") if isinstance(value, str) else list(value)
    out = []
    for n in names:
        n = str(n).strip()
        if n and n.lower() not in [o.lower() for o in out]:
            out.append(n)
    return out


def canonical_labels(con, value):
    """Each name in `value` in the spelling of the labels table; an unknown label is refused, never created."""
    out = []
    for n in label_names(value):
        r = con.execute("SELECT name FROM labels WHERE name = ?", (n,)).fetchone()
        if not r:
            known = ", ".join(x[0] for x in con.execute("SELECT name FROM labels ORDER BY name")) or "none"
            raise Invalid(f"unknown label {n!r} (labels: {known}); add it in Settings first")
        out.append(r[0])
    return out


def excluded_label_names(rules):
    """The label names (case-folded) that keep a row off every client file and out of every email: Sensitive, and any label whose
    behaviour or default choice is 'exclude'. The one place this rule is written; publish, changes and the sent record all call it."""
    out = {"sensitive"}
    out.update(str(r.get("name", "")).casefold() for r in rules or ()
               if r.get("behaviour") == "exclude" or r.get("default_choice") == "exclude")
    return out


def labels_of(con, item_id):
    """An item's label names, in alphabetical order."""
    return [r[0] for r in con.execute("SELECT label FROM item_labels WHERE item_id = ? ORDER BY label COLLATE NOCASE",
                                      (item_id,))]


def blocks_reach(con, start, goal):
    """True if `start` blocks `goal`, directly or through other items (so a new link goal→start would close a loop)."""
    edges = {}
    for a, b in con.execute("SELECT from_item, to_item FROM links WHERE kind = 'blocks'"):
        edges.setdefault(a, []).append(b)
    seen, todo = set(), [start]
    while todo:
        n = todo.pop()
        if n == goal:
            return True
        if n not in seen:
            seen.add(n)
            todo.extend(edges.get(n, []))
    return False


def priority(impact, likelihood):
    """A risk or issue's priority from its impact and likelihood: Urgent, High, Medium or Low; None if either is unset."""
    if not impact or not likelihood:
        return None
    if impact == "High" and likelihood == "High":
        return "Urgent"
    if "High" in (impact, likelihood):
        return "High"
    if impact == "Low" and likelihood == "Low":
        return "Low"
    return "Medium"


def is_archived(con, code):
    """Whether project `code` is archived."""
    r = con.execute("SELECT archived FROM projects WHERE code = ?", (code,)).fetchone()
    return bool(r and r[0])


# ── Values and rows ───────────────────────────────────────────────────────────

# Every column the schema holds as a 0/1 flag (CHECK (x IN (0,1))). `archived` is validated like the rest (#126), but only
# archive and restore (and the Undo of them) ever set it: refuse_archived_field turns it away from a new row and an update. tests/test_store_flags.py reads schema.sql and fails if a flag column is not named here,
# so a new flag can't slip past the rule (#89).
FLAG_COLUMNS = frozenset({"active", "builtin", "suggested", "state_set", "client_visible", "beside", "hidden", "word", "archived", "ask_enabled", "ask_files", "ask_files_off", "ask_pictures", "ask_pictures_off", "ask_new_projects", "ask_off", "needs_details", "client_action", "client",
                          "show", "show_gantt_editor", "show_gantt_client", "gantt_editor", "gantt_client", "is_on", "off", "accepted", "show_board_client"})      # row 1365: source_folders.accepted, 0 = declined, 1 = accepted; row 926: a Gantt line's eye and the project's two Gantt switches; row 1300: the install's two Gantt defaults
FLAGS_ELSEWHERE = frozenset({"archived"})       # also named here: the flags test still reads it (#89)


def flag_value(field, v):
    """A flag as the whole number the column holds: True and False become 1 and 0, 0 and 1 stay; anything else (0.0, 1.0, None,
    "", "1", 2, -1, a list) is refused in plain words, so what is stored and what is logged are the same (#89)."""
    if v is True or v is False:
        return int(v)
    if type(v) is int and v in (0, 1):
        return v
    raise Invalid(f"{field} must be 0 or 1 (got {v!r})")


def check_values(table, values):
    """Each value's own rules (dates, allowed values, flags, a label's colour and name), field by field, then a project's code.
    A flag is turned into 0 or 1 in place, before anything else reads it."""
    for f, v in values.items():
        if f in FLAG_COLUMNS:
            values[f] = flag_value(f, v)
            continue
        if v is None or v == "":
            continue
        _check_date(f, v)
        allowed = ALLOWED.get((table, f))
        if allowed and v not in allowed:
            raise Invalid(f"{f} must be one of {', '.join(allowed)} (got {v!r})")
        _check_number_and_flags(f, v)
        _check_instructions(f, v)
        _check_label_value(table, f, v)
    if table == "projects" and "code" in values and not re.fullmatch(CODE_RE, str(values["code"])):
        raise Invalid(f"project code must be 3 to 7 capital letters or digits, starting with a letter "
                      f"(got {values['code']!r})")


def _check_date(f, v):
    if f in DATE_FIELDS:
        if not (isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v)):
            raise Invalid(f"{f} must be a date stored as YYYY-MM-DD (got {v!r})")
        try:
            date.fromisoformat(v)
        except ValueError:
            raise Invalid(f"{f} is not a real date ({v!r})")


def _check_number_and_flags(f, v):
    if f == "percent_complete" and (isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 100):
        raise Invalid(f"percent_complete must be a whole number from 0 to 100 (got {v!r})")
    if f == "sort_order" and (isinstance(v, bool) or not isinstance(v, int)):
        raise Invalid(f"sort_order must be a whole number (got {v!r})")
    if f == "review_after_days" and (type(v) is not int or not REVIEW_DAYS_RANGE[0] <= v <= REVIEW_DAYS_RANGE[1]):
        raise Invalid(f"review_after_days must be a whole number from 1 to 365 (got {v!r})")


INSTRUCTIONS_MAX = 4000      # row 1294 (A8): the most characters of standing instructions, for all projects and for one project (schema.sql's CHECK says the same)


def _check_instructions(f, v):
    if f == "ask_instructions" and (type(v) is not str or len(v) > INSTRUCTIONS_MAX):
        raise Invalid(f"ask_instructions is text of at most {INSTRUCTIONS_MAX} characters")


def _check_label_value(table, f, v):
    if (table, f) == ("labels", "colour") and not re.fullmatch(COLOUR_RE, str(v)):
        raise Invalid(f"a label's colour is a short colour name or code (got {v!r})")
    if (table, f) == ("labels", "name") and (re.search(r"[,|]", str(v)) or not str(v).strip()):
        raise Invalid("a label's name can't be empty or hold a comma or a bar")


def check_row(con, table, row, changed):
    """Rules that need the whole row after the change, in creaite's order. clark: creaite's client-message rules
    (_client_headings, _client_complete) are not copied, because client wording is optional in clark (#24)."""
    for rule in ROW_RULES.get(table, ()):
        rule(con, table, row, changed)


def _decision_source(con, table, row, changed):
    if not (row.get("source") or "").strip():
        raise Invalid("a decision must record its source")


def _decision_rules(con, table, row, changed):
    check_decision(con, row, changed)


def _milestone_rules(con, table, row, changed):
    check_milestone(row, changed)


def _link_rules(con, table, row, changed):
    check_link(con, row)


def _item_label(con, table, row, changed):
    t = item_table(row.get("item_id"))
    if t not in LABELLED or not fetch(con, t, row["item_id"]):
        raise Invalid(f"{row.get('item_id')} isn't an action, RAID item or decision here, so it can't carry a label")
    row["label"] = canonical_labels(con, row.get("label"))[0]


def _label_name(con, table, row, changed):
    if "name" in changed:
        row["name"] = str(row.get("name") or "").strip()


def _item_workstream(con, table, row, changed):
    if "workstream" in changed and str(row.get("workstream") or "").strip():
        w = active_workstream(con, row.get("project"), row["workstream"])     # blank is still allowed
        if not w:
            raise Invalid(f"“{row['workstream']}” isn't an active workstream of {row.get('project')}: add it to "
                          f"{row.get('project')}'s workstreams first, or leave the workstream blank")
        row["workstream"] = w["name"]                                          # the workstream's own spelling


def _workstream_unique(con, table, row, changed):
    name = str(row.get("name") or "").strip()
    if row.get("lead") is not None and not str(row["lead"]).strip():
        row["lead"] = None
    same = con.execute("SELECT id, archived FROM workstreams WHERE project = ? AND name = ? COLLATE NOCASE AND id IS NOT ?",
                       (row.get("project"), name, row.get("id"))).fetchone()
    if same:
        if same[1]:
            raise Invalid(f"{row.get('project')} already has a workstream called “{name}” ({same[0]}), which is archived. "
                          "Restore it, or choose another name.")
        raise Invalid(f"{row.get('project')} already has a workstream called “{name}” ({same[0]})")


def _project_exists(con, table, row, changed):
    if row.get("project") and not con.execute("SELECT 1 FROM projects WHERE code = ?", (row["project"],)).fetchone():
        raise Invalid(f"project {row['project']} isn't here")
    if row.get("project") and is_archived(con, row["project"]):
        raise Invalid(f"Project {row['project']} is archived. Restore it first.")


def _milestone_link(con, table, row, changed):
    if row.get("milestone"):  # optional link; must exist, in the same project
        ms = con.execute("SELECT project, archived FROM milestones WHERE id = ?", (row["milestone"],)).fetchone()
        if not ms:
            raise Invalid(f"milestone {row['milestone']} isn't here")
        if ms[1] and "milestone" in changed:                  # #126: an item is not put on an archived milestone (one it already has stays)
            raise Invalid(f"Milestone {row['milestone']} is archived. Restore it first.")
        if row.get("project") and ms[0] != row["project"]:
            raise Invalid(f"milestone {row['milestone']} belongs to {ms[0]}, not {row['project']}")


def _use_case_link(con, table, row, changed):
    """clark (FR-31): a work item's use case exists, in the same project."""
    if str(row.get("use_case") or "").strip():
        uc = con.execute("SELECT project, archived FROM use_cases WHERE id = ?", (row["use_case"],)).fetchone()
        if not uc:
            raise Invalid(f"use case {row['use_case']} isn't here")
        if uc[1] and "use_case" in changed:                   # #126: as for a milestone
            raise Invalid(f"Use case {row['use_case']} is archived. Restore it first.")
        if row.get("project") and uc[0] != row["project"]:
            raise Invalid(f"use case {row['use_case']} belongs to {uc[0]}, not {row['project']}")


# control, format (bidi, zero-width), lone surrogate, private use, line and paragraph separator:
_BAD_TITLE_KINDS = frozenset({"Cc", "Cf", "Cs", "Co", "Zl", "Zp"})
# letters and symbols that draw nothing (the braille blank, the Hangul fillers, the musical null notehead, the object replacement mark): a title of only these looks blank
_BLANK_LOOKING = frozenset("\u2800\u115f\u1160\u3164\uffa0\U0001d159\ufffc")


def section_title(value):
    """clark (#65): a section's title as it is stored, or Invalid in plain words. Plain text only: made NFC and trimmed, then
    not blank, at most TITLE_LIMIT characters (code points), no control or Unicode format character (a bidi override such
    as U+202E, a zero-width space, a line break), and at least one visible letter, number, punctuation mark or symbol (not
    only marks, selectors, the braille blank, a Hangul filler, U+1D159 or U+FFFC), because a title reaches the published file and a title that
    shows nothing is blank. The title is never quoted back. (Which characters are letters is Python's Unicode table, so a
    character assigned in a later Unicode version may count as visible on one Python and not on another.)"""
    if not isinstance(value, str):
        raise Invalid("A title must be text.")
    title = unicodedata.normalize("NFC", value).strip()
    if not title:
        raise Invalid("A title can't be blank.")
    if any(unicodedata.category(c) in _BAD_TITLE_KINDS for c in title):
        raise Invalid("A title can't hold control or invisible characters.")
    if not any(unicodedata.category(c)[0] in "LNPS" and c not in _BLANK_LOOKING for c in title):     # not a lone mark, filler or selector
        raise Invalid("A title needs at least one visible letter, number or symbol.")
    if len(title) > TITLE_LIMIT:
        raise Invalid(f"A title can be at most {TITLE_LIMIT} characters.")
    return title


def _plain_ok(value):
    """The store's text rule for content: it can be saved as UTF-8 (a lone surrogate can't) and holds no control, format
    (bidi, zero-width), private-use or separator character, as a section title may not."""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return not any(unicodedata.category(c) in _BAD_TITLE_KINDS for c in value)


def _visible_ok(value):
    """Whether the text holds a visible letter, number or symbol (section_title's rule)."""
    return any(unicodedata.category(c)[0] in "LNPS" and c not in _BLANK_LOOKING for c in value)


def _html_ok(text):
    """The editor's words for a template field (row 1005): sanitise.clean_html, '' when there is nothing to read, a line break written
    as a space (a section's content holds none), or ValueError when the cleaner refuses the text (too long). Cleaning it again changes nothing."""
    try:
        out = sanitise.clean_html(text)
        if not sanitise.plain_text(out).strip():
            return ""
        return sanitise.clean_html(out.replace("\r", " ").replace("\n", " "))
    except sanitise.SanitiseError:
        raise ValueError("too long") from None


BODY_RULES = section_bodies.Rules(plain=_plain_ok, visible=_visible_ok, html=_html_ok)


def check_section_body(kind, body, stored=None):
    """The content of a `kind` section (needs or tracker) as it is stored, or Invalid in plain words (never quoting it). The one
    door to section_bodies.check: _section_rules (every write, an Undo too) and publish (a second look, at publish time) use it."""
    try:
        return section_bodies.check(kind, body, BODY_RULES, stored)
    except section_bodies.Bad as e:
        raise Invalid(str(e)) from None


UNDOING = "(undoing)"        # rides in `changed` (never a column) when revert_group puts a section's body back


def _section_rules(con, table, row, changed):
    """clark (#65): a section's own rules, in plain words. Runs before the id exists on a new row, so the id rules need an id."""
    row["title"] = section_title(row.get("title"))
    if type(row.get("sort_order")) is not int:
        raise Invalid("A section needs its place in the report (sort_order, a whole number).")
    if row.get("body") not in (None, ""):
        if row.get("type") not in BODY_TYPES:
            raise Invalid("Only a text, needs or tracker section has a body.")
        if not isinstance(row["body"], str):
            raise Invalid("A section's body must be text.")
    if row.get("type") in section_bodies.CHECKERS and ({"body", "type", "id"} & set(changed) or not row.get("id")):
        # content: the type's own checker whenever the body is written, a new row is made or a deleted one is put back (an Undo too);
        # what is stored is its canonical text, never the request's. A write that leaves the body alone (a rename, hide, move or
        # renumber) does not re-check it, so a body saved under an older, looser checker never locks its section; publish checks it again
        was = con.execute("SELECT body FROM report_sections WHERE id = ?", (row.get("id"),)).fetchone() if row.get("id") else None
        # what the section holds now: an old entry sent back unchanged stays. An Undo puts back the logged old text, so there that text
        # is what an entry may stay as (the row now holds the newer text, which has dropped the old entry); a changed or new entry still meets every rule
        row["body"] = check_section_body(row["type"], row.get("body"), row["body"] if UNDOING in changed else was[0] if was else None)
        changed.discard(UNDOING)
    if row.get("id") and not str(row["id"]).startswith(f"{row.get('project')}-S-"):
        raise Invalid("That section's id doesn't belong to its project.")
    if "id" in changed or not row.get("id"):          # a new section, or one put back by an undo: never count the row itself
        n = con.execute("SELECT count(*) FROM report_sections WHERE project = ? AND id IS NOT ?",
                        (row.get("project"), row.get("id"))).fetchone()[0]
        if n >= MAX_SECTIONS:
            raise Invalid(f"A report can have at most {MAX_SECTIONS} sections.")


def _tile_rules(con, table, row, changed):
    """clark (#65, registered now, written by #45): a tile has its place; 0 is a place."""
    if type(row.get("sort_order")) is not int:
        raise Invalid("A tile needs its place in the row (sort_order, a whole number).")


def _hidden_item(con, table, row, changed):
    """clark (#65, registered now, written by #67): what the report hides is an item of this same project."""
    t = item_table(row.get("item_id"))
    found = fetch(con, t, row["item_id"]) if t in LINKABLE + ("use_cases",) else None
    if DOC_ID.fullmatch(str(row.get("item_id") or "")):                 # #74: a document of this project, by its key
        found = fetch(con, "documents", f"{row.get('project')}|{row['item_id']}")
    if not found or found["project"] != row.get("project"):
        raise Invalid("That isn't an item of this project.")


DOC_KIND_WORDS = "Choose what kind of document it is: Minutes, Actions list, Report, Slides, Plan or Other."


def _document_rules(con, table, row, changed):
    """#74: a document link's own rules, in plain words, on a new row and on each field a step writes (a restore or a write that
    leaves a field alone does not check it again, so an older row never locks). The title is a section title's (plain text, not
    blank, at most TITLE_LIMIT characters); the kind is one of doclinks.KINDS; the link passes doclinks.check_link and is stored as
    that rule gives it; a title may not read as the address of another site; and a project holds at most MAX_DOCUMENTS."""
    fresh_row = not row.get("id") or "id" in changed
    if fresh_row or "title" in changed:
        row["title"] = section_title(row.get("title"))
    if (fresh_row or "kind" in changed) and row.get("kind") not in doclinks.KINDS:
        raise Invalid(DOC_KIND_WORDS)
    if fresh_row or {"title", "url"} & set(changed):
        try:
            row["url"] = doclinks.check_link(row.get("url"))
            elsewhere = doclinks.looks_like_other_place(row["title"], row["url"])
        except doclinks.LinkError as e:
            raise Invalid(str(e)) from None
        if elsewhere:
            raise Invalid(doclinks.TITLE_ELSEWHERE)
    if type(row.get("sort_order")) is not int:
        raise Invalid("A document needs its place in the list.")
    if fresh_row:
        n = con.execute("SELECT count(*) FROM documents WHERE project = ? AND id IS NOT ?", (row.get("project"), row.get("id"))).fetchone()[0]
        if n >= MAX_DOCUMENTS:
            raise Invalid(f"A project can have at most {MAX_DOCUMENTS} documents.")


def _project_connector(con, table, row, changed):
    """Row 1306: a project's connector switch names a project that is here and one of the five connectors; nothing else is kept in it."""
    if not con.execute("SELECT 1 FROM projects WHERE code = ?", (row.get("project_id"),)).fetchone():
        raise Invalid(f"project {row.get('project_id')} isn't here")
    if row.get("connector") not in CONNECTORS:
        raise Invalid("That is not a connector clark knows.")


def _source_folder(con, table, row, changed):
    """clark (#47): a folder asking may read is a whole path with a place in the list, and not one clark keeps off limits."""
    path = row.get("path")
    if type(row.get("sort_order")) is not int:
        raise Invalid("A folder needs its place in the list (sort_order, a whole number).")
    if not isinstance(path, str) or not path.startswith("/") or len(path) > 1000 or any(unicodedata.category(c).startswith("C") for c in path):
        raise Invalid("A folder is a full path on this computer, one line, starting with /.")
    if path.rstrip("/") == "":
        raise Invalid("The top of the disk can't be a folder for asking.")
    if "|" in path:                                     # key_of joins (project, path) with '|', so a '|' would split the key wrongly
        raise Invalid("A folder whose name has a | in it can't be used for asking.")
    from clark import reach
    file = next((r[2] for r in con.execute("PRAGMA database_list") if r[1] == "main"), "")
    why = reach.never_inside(path, Path(file).parent if file else None)
    if why:
        raise Invalid(f"Asking can't read that folder: it is, or holds, a place clark keeps closed ({why}).")
    if "excluded" in row:                               # row 1365: the subfolders left out, a JSON list of plain relative paths, never more than a short list
        from clark import ask_exclude
        try:
            if not isinstance(row["excluded"], str):
                raise ValueError("not text")
            ask_exclude.parse(row["excluded"])
        except ValueError:
            raise Invalid("The subfolders left out are a short list of folder names inside this folder.") from None
    if "accepted" in row and (type(row["accepted"]) is not int or row["accepted"] not in (0, 1)):      # row 1365: 1 = the person pressed Accept for this folder, 0 = Declined
        raise Invalid("A folder is accepted (1) or declined (0).")


# ── Added pages (row 1252, step 38) ───────────────────────────────────────────

MAX_ADDED_PAGES = 5                      # a project's added pages, the prebuilt Gantt page always included (hidden or shown)
ADDED_PAGE_NAME_LIMIT = 40
ADDED_PAGE_SECTION_LIMIT = 30            # sections one added page holds
ADDED_PAGE_CAP = "You have 5 added pages. Remove one to add another."      # the approved words
ADDED_PAGE_BAD_NAME = f"A page needs a name of one line, up to {ADDED_PAGE_NAME_LIMIT} letters."
ADDED_PAGE_BAD_STARTER = "That is not a starter clark has."
ADDED_PAGE_BAD_FLAG = "Shown to the client and Hide from the menu are on or off."
ADDED_PAGE_BAD_PLACE = "A page needs its place in the menu, as a whole number."
ADDED_PAGE_BAD_SECTIONS = "The page's sections are not in a form clark can keep."
ADDED_PAGE_NO_GANTT = "Only the Gantt starter holds a Gantt or a Work items section."
ADDED_PAGE_SECTION_KEYS = ("id", "type", "title", "body", "beside", "hidden")
ADDED_PAGE_NOT_HAND = ("gantt", "gantttable", "workitems")


def added_page_count(con, project):
    """How many of the five a project has used: its added_pages rows, and one more always for the prebuilt Gantt page, hidden or shown
    (PM ruling 24-11), so a project can add four more. show_gantt_editor and show_gantt_client stay the two switches; neither changes the count."""
    n = con.execute("SELECT count(*) FROM added_pages WHERE project = ?", (project,)).fetchone()[0]
    return n + 1


def added_page_sections(value):
    """The sections of an added page, as the list the column keeps (JSON text in, the same list out). Each is a dict of the keys above with a
    text id and title; no section is a Gantt or a Work items section."""
    try:
        got = json.loads(value) if isinstance(value, str) else value
    except (ValueError, RecursionError):  # Python 3.9 raises RecursionError on deep nesting such as "[" * 5000
        raise Invalid(ADDED_PAGE_BAD_SECTIONS) from None
    if not isinstance(got, list) or len(got) > ADDED_PAGE_SECTION_LIMIT:
        raise Invalid(ADDED_PAGE_BAD_SECTIONS)
    out, seen = [], set()
    for s in got:
        if not isinstance(s, dict) or set(s) - set(ADDED_PAGE_SECTION_KEYS):
            raise Invalid(ADDED_PAGE_BAD_SECTIONS)
        if s.get("type") not in SECTION_TYPES or not isinstance(s.get("id"), str) or not s["id"] or s["id"] in seen \
                or not isinstance(s.get("title", ""), str) or len(s.get("title", "")) > TITLE_LIMIT \
                or not isinstance(s.get("body", ""), (str, type(None))) or any(type(s.get(f, 0)) is not int or s.get(f, 0) not in (0, 1) for f in ("beside", "hidden")):
            raise Invalid(ADDED_PAGE_BAD_SECTIONS)
        if s["type"] in ADDED_PAGE_NOT_HAND:
            raise Invalid(ADDED_PAGE_NO_GANTT)
        seen.add(s["id"])
        out.append(dict(s))
    return json.dumps(out, ensure_ascii=False, separators=(",", ":"))


def _added_page_rules(con, table, row, changed):
    """Row 1252: an added page has a one-line name, one of the four starters, its place, two flags and its sections; a new page is refused
    when the project already has five (the prebuilt Gantt page always counts one). A page already there (an Undo putting it back) is not counted again."""
    name = row.get("name")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > ADDED_PAGE_NAME_LIMIT or any(unicodedata.category(c).startswith("C") for c in name):
        raise Invalid(ADDED_PAGE_BAD_NAME)
    row["name"] = " ".join(name.split())
    if row.get("starter") not in ALLOWED[("added_pages", "starter")]:
        raise Invalid(ADDED_PAGE_BAD_STARTER)
    if row.get("sort_order") is None:
        row["sort_order"] = 0
    if type(row["sort_order"]) is not int:
        raise Invalid(ADDED_PAGE_BAD_PLACE)
    for f in ("client", "hidden"):
        if row.get(f) is None:
            row[f] = 0
        if type(row[f]) is not int or row[f] not in (0, 1):
            raise Invalid(ADDED_PAGE_BAD_FLAG)
    row["sections"] = added_page_sections(row.get("sections") if row.get("sections") is not None else "[]")
    if (not row.get("id") or fetch(con, table, row["id"]) is None) and added_page_count(con, row.get("project")) >= MAX_ADDED_PAGES:
        raise Invalid(ADDED_PAGE_CAP)


_ITEM_RULES = (_item_workstream, _project_exists, _milestone_link, _use_case_link)
def _person_rules(con, table, row, changed):
    """#115: a person's fields are checked and written as people.check_person gives them (trimmed, email lower-cased, aliases joined,
    Needs details cleared by an email), against every person on the list (an email is unique, archived people included)."""
    if "people" not in {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}:
        raise Invalid(MIGRATE_FAILED)
    others = [dict(r) for r in con.execute("SELECT id, name, email FROM people")]
    clean, problems = people_rules.check_person(row, others, own_id=row.get("id"))
    if problems:
        raise Invalid(problems[0])
    row.update(clean)
    if not str(row.get("source") or "").strip():
        raise Invalid("a person must record its source")


# ── Gantt lines (row 926, step 18) ────────────────────────────────────────────

# The columns of a Gantt line that can be left out of a client file (the project's gantt_hidden_columns names them). The line's id and
# name can never be hidden. These are the table's own column names, in the order the table lists them.
GANTT_COLUMNS = ("type", "parent", "start", "end", "pct", "health", "depends", "owner", "workstream", "priority",
                 "baseline_start", "baseline_end", "effort", "budget", "deliverable", "show", "note")
GANTT_NEVER_HIDDEN = ("type", "start", "end", "pct")      # the chart cannot be drawn without these (what kind of line, where it sits, how far along), so a client file always has them
GANTT_HIDEABLE = tuple(c for c in GANTT_COLUMNS if c not in GANTT_NEVER_HIDDEN)
GANTT_MAX_EFFORT, GANTT_MAX_BUDGET = 1_000_000, 1_000_000_000_000      # the table's own limits (schema.sql CHECKs): a number above them is refused in words, never left to the database
GANTT_DEFAULT_HIDDEN = ("show", "note", "budget", "effort", "baseline_start", "baseline_end", "owner")     # the default of projects.gantt_hidden_columns
GANTT_DEFAULT_TAB = "Gantt"
MAX_GANTT_LINES = 500                    # a project's Gantt lines
MAX_GANTT_DEPENDS = 50                   # the lines one line depends on
GANTT_TAB_LIMIT, GANTT_TITLE_LIMIT = 30, 120
GANTT_ROWS_RANGE = (1, 500)              # projects.gantt_default_rows: the saved plan height, in rows (NULL: every row)
GANTT_TEXT_LIMITS = {"name": 200, "owner": 200, "workstream": 200, "deliverable": 500, "note": 2000}
# Every refusal is a fixed sentence (the Gantt spec, section 4, and the few it needed besides). A line's id is the only thing ever said back.
GANTT_NO_NAME = "A line needs a name."
GANTT_BAD_DATE = "Use DD-MM-YYYY, for example 06-11-2026."
GANTT_END_BEFORE_START = "The end cannot be before the start."
GANTT_BAD_PCT = "Done % is a number from 0 to 100."
GANTT_MILESTONE_ONE_DATE = "A milestone has one date: change Start."
GANTT_BAD_BASELINE = "The baseline end cannot be before the baseline start."
GANTT_BAD_TYPE = "A line is a phase, a task or a milestone."
GANTT_BAD_CHOICE = "That choice isn't one clark has."
GANTT_BAD_TEXT = "Use plain text, with no hidden characters, and keep it short."
GANTT_BAD_NUMBER = "Effort and budget are numbers, zero or more."
GANTT_SELF_DEPENDS = "A line cannot depend on itself."
GANTT_LOOP = "Those dependencies would go round in a circle."
GANTT_TOO_MANY_DEPENDS = f"A line can depend on at most {MAX_GANTT_DEPENDS} others."
GANTT_PARENT_PHASE = "The parent must be a phase."
GANTT_PHASE_TOP = "A phase is at the top level, so it has no parent."
GANTT_PHASE_KEEPS = "A phase with lines under it stays a phase. Move or delete those lines first."
GANTT_TOO_MANY = f"A project can have at most {MAX_GANTT_LINES} Gantt lines."
GANTT_BAD_PLACE = "A line needs its place in the list."
GANTT_BAD_TAB = f"The tab needs a name of 1 to {GANTT_TAB_LIMIT} characters, with no hidden characters."
GANTT_BAD_TITLE = f"The title can be at most {GANTT_TITLE_LIMIT} characters, with no hidden characters."
GANTT_BAD_ROWS = "Choose a whole number of rows from 1 to 500. Nothing was changed."
GANTT_BAD_COLUMNS = "Choose the columns to hide from the list of columns clark has. The ID and the Line can't be hidden."
GANTT_REFUSALS = frozenset({GANTT_NO_NAME, GANTT_BAD_DATE, GANTT_END_BEFORE_START, GANTT_BAD_PCT, GANTT_MILESTONE_ONE_DATE, GANTT_BAD_BASELINE,
                            GANTT_BAD_TYPE, GANTT_BAD_CHOICE, GANTT_BAD_TEXT, GANTT_BAD_NUMBER, GANTT_SELF_DEPENDS, GANTT_LOOP,
                            GANTT_TOO_MANY_DEPENDS, GANTT_PARENT_PHASE, GANTT_PHASE_TOP, GANTT_PHASE_KEEPS, GANTT_TOO_MANY, GANTT_BAD_PLACE,
                            GANTT_BAD_TAB, GANTT_BAD_TITLE, GANTT_BAD_COLUMNS, GANTT_BAD_ROWS})
GANTT_NO_DEPEND, GANTT_NO_PARENT = 'There is no line "{}" to depend on.', 'There is no line "{}" to be the parent.'     # the id is the request's, made safe: see _gantt_said


def _gantt_said(value):
    """A request's own id, made safe to say back: short, letters, digits and a few marks only."""
    return re.sub(r"[^\w .-]", "", str(value))[:30]


def gantt_list(value):
    """A comma list (a line's depends) as a list of trimmed, non-empty items, in order, without repeats."""
    out = []
    for n in str(value or "").split(","):
        n = n.strip()
        if n and n not in out:
            out.append(n)
    return out


def gantt_plain(value, limit, words, blank_ok=False, lines=False):
    """A Gantt text as it is stored: text, NFC, trimmed, at most `limit` characters, no control, format, separator or private-use
    character (a line break is allowed only with `lines`; a Windows one is made plain first). Blank is refused unless `blank_ok`.
    The refusal is `words`, and never quotes the text."""
    if value is None and blank_ok:
        return ""
    if not isinstance(value, str):
        raise Invalid(words)
    text = unicodedata.normalize("NFC", value.replace("\r\n", "\n") if lines else value).strip()
    if not text and not blank_ok:
        raise Invalid(words)
    if len(text) > limit or not _plain_ok(text.replace("\n", "") if lines else text):
        raise Invalid(GANTT_BAD_TEXT if words == GANTT_NO_NAME else words)
    return text


def gantt_hidden_columns(value):
    """The project's gantt_hidden_columns as it is stored: a comma list of keys from GANTT_COLUMNS, in the order given, without repeats (the default is written in that form, so an Undo of a change puts it back as it was).
    An unknown key (the id and the name included) is refused. Empty hides nothing."""
    if not isinstance(value, str):
        raise Invalid(GANTT_BAD_COLUMNS)
    names = gantt_list(value)
    if any(n not in GANTT_HIDEABLE for n in names):       # an unknown key, the id or name, and the columns the chart needs (GANTT_NEVER_HIDDEN)
        raise Invalid(GANTT_BAD_COLUMNS)
    return ",".join(names)


def _gantt_graph(con, project, row_id, depends):
    """The project's depends graph {id: [ids]} as stored, with row `row_id` taken as depending on `depends`."""
    graph = {r[0]: gantt_list(r[1]) for r in con.execute("SELECT id, depends FROM gantt_lines WHERE project = ?", (project,))}
    graph[row_id] = list(depends)
    return graph


def _gantt_reaches(graph, start, goal):
    seen, todo = set(), [start]
    while todo:
        n = todo.pop()
        if n == goal:
            return True
        if n not in seen:
            seen.add(n)
            todo.extend(graph.get(n, ()))
    return False


def gantt_number_limit(field):
    return GANTT_MAX_EFFORT if field == "effort" else GANTT_MAX_BUDGET


def _gantt_number(row, field):
    v = row.get(field)
    if v is None:
        return
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")) or v < 0 or v > gantt_number_limit(field):
        raise Invalid(GANTT_BAD_NUMBER)


def _gantt_rules(con, table, row, changed):
    """Row 926: a Gantt line's own rules, in fixed sentences, on a new row and on each field a step writes (a write that leaves a field
    alone does not check it again, so an older row never locks). The text is checked and tidied; the type, health and priority are
    one of their words; the dates are real days with the end not before the start and a milestone on one day; the done % is a whole number
    from 0 to 100; the parent is a phase of this project and the line is not one; depends names other lines of this project, never the
    line itself, and never goes round in a circle (an id already in the list is not asked about again, so a list written before a
    line went never locks); a phase with lines under it stays a phase."""
    fresh = not row.get("id") or "id" in changed

    def touched(*names):
        return fresh or bool(set(names) & set(changed))
    if row.get("type") not in ALLOWED[("gantt_lines", "type")]:
        raise Invalid(GANTT_BAD_TYPE)
    _gantt_text_rules(row, touched)
    _gantt_value_rules(row, fresh, touched)
    _gantt_date_rules(row, touched)
    row_id, project = row.get("id"), row.get("project")
    here = fetch(con, table, row_id) if row_id else None              # the row as stored now (None for a new row, or one an undo puts back)
    parent = row.get("parent") or None
    row["parent"] = parent
    if touched("parent", "type"):
        _gantt_parent_rules(con, table, row, here, row_id, project, parent)
    if touched("depends"):
        _gantt_depends_rules(con, table, row, here, row_id, project)
    if fresh:
        n = con.execute("SELECT count(*) FROM gantt_lines WHERE project = ? AND id IS NOT ?", (project, row_id)).fetchone()[0]
        if n >= MAX_GANTT_LINES:
            raise Invalid(GANTT_TOO_MANY)


def _gantt_text_rules(row, touched):
    """The line's texts: the name, the plain texts and the note, checked and tidied."""
    if touched("name"):
        row["name"] = gantt_plain(row.get("name"), GANTT_TEXT_LIMITS["name"], GANTT_NO_NAME)
    for f in ("owner", "workstream", "deliverable"):
        if touched(f):
            row[f] = gantt_plain(row.get(f), GANTT_TEXT_LIMITS[f], GANTT_BAD_TEXT, blank_ok=True)
    if touched("note"):
        row["note"] = gantt_plain(row.get("note"), GANTT_TEXT_LIMITS["note"], GANTT_BAD_TEXT, blank_ok=True, lines=True)


def _gantt_value_rules(row, fresh, touched):
    """The done %, the health and priority words, the effort and budget numbers and the place in the list."""
    if fresh and row.get("pct") is None:
        row["pct"] = 0                                   # a new line starts at 0 % done
    if touched("pct") and (type(row.get("pct")) is not int or not 0 <= row["pct"] <= 100):
        raise Invalid(GANTT_BAD_PCT)
    for f in ("health", "priority"):
        if touched(f):
            if row.get(f) is None:
                row[f] = ""
            if row[f] != "" and row[f] not in ALLOWED[("gantt_lines", f)]:
                raise Invalid(GANTT_BAD_CHOICE)
    for f in ("effort", "budget"):
        if touched(f):
            _gantt_number(row, f)
    if touched("sort_order") and type(row.get("sort_order")) is not int:
        raise Invalid(GANTT_BAD_PLACE)


def _gantt_date_rules(row, touched):
    """The dates are real days with the end not before the start and a milestone on one day; the baseline end is not before its start."""
    start, end = row.get("start"), row.get("end")
    if touched("start", "end", "type"):
        if not start or not end:
            raise Invalid(GANTT_BAD_DATE)
        if end < start:
            raise Invalid(GANTT_END_BEFORE_START)
        if row["type"] == "milestone" and end != start:
            raise Invalid(GANTT_MILESTONE_ONE_DATE)
    base_start, base_end = row.get("baseline_start"), row.get("baseline_end")
    if touched("baseline_start", "baseline_end") and base_start and base_end and base_end < base_start:
        raise Invalid(GANTT_BAD_BASELINE)


def _gantt_parent_rules(con, table, row, here, row_id, project, parent):
    """The parent is a phase of this project and the line is not one; a phase with lines under it stays a phase."""
    if parent is not None:
        if row["type"] == "phase":
            raise Invalid(GANTT_PHASE_TOP)
        found = fetch(con, table, parent) if GANTT_ID.fullmatch(str(parent)) else None
        if found is None or found["project"] != project or parent == row_id:
            raise Invalid(GANTT_NO_PARENT.format(_gantt_said(parent)))
        if found["type"] != "phase":
            raise Invalid(GANTT_PARENT_PHASE)
    if row["type"] != "phase" and here is not None and here["type"] == "phase" and \
            con.execute("SELECT 1 FROM gantt_lines WHERE parent = ? LIMIT 1", (row_id,)).fetchone():
        raise Invalid(GANTT_PHASE_KEEPS)


def _gantt_depends_rules(con, table, row, here, row_id, project):
    """Depends names other lines of this project, never the line itself, and never goes round in a circle (an id already in the list is
    not asked about again); the list is stored tidy."""
    wanted = gantt_list(row.get("depends"))
    had = gantt_list(here["depends"]) if here is not None else []
    if len(wanted) > MAX_GANTT_DEPENDS:
        raise Invalid(GANTT_TOO_MANY_DEPENDS)
    for d in wanted:
        if d == row_id:
            raise Invalid(GANTT_SELF_DEPENDS)
        if d in had:
            continue
        found = fetch(con, table, d) if GANTT_ID.fullmatch(d) else None
        if found is None or found["project"] != project:
            raise Invalid(GANTT_NO_DEPEND.format(_gantt_said(d)))
    if row_id and any(_gantt_reaches(_gantt_graph(con, project, row_id, wanted), d, row_id) for d in wanted if d not in had):
        raise Invalid(GANTT_LOOP)
    row["depends"] = ",".join(wanted)


def _gantt_detach(con, gone, step):
    """Before a Gantt line is deleted, in the caller's one step: every other line of the project that depends on it loses its id from
    depends, and every line under it (a phase's) loses its parent. Each is a logged change of its own, written before the delete, so the
    Undo of the step puts the line back first and the others after it."""
    cols = columns(con, "gantt_lines")
    for r in con.execute("SELECT * FROM gantt_lines WHERE project = ? AND id <> ? ORDER BY sort_order, id", (gone["project"], gone["id"])).fetchall():
        r, changes = dict(r), {}
        if r["parent"] == gone["id"]:
            changes["parent"] = None
        deps = gantt_list(r["depends"])
        if gone["id"] in deps:
            changes["depends"] = ",".join(d for d in deps if d != gone["id"])
        if changes:
            _update_row(con, "gantt_lines", {"table": "gantt_lines", "op": "update"}, r["id"], r, changes, cols, step)


UC_MS_NO_USE_CASE, UC_MS_NO_MILESTONE = "There is no use case {}.", "There is no milestone {}."
UC_MS_OTHER_PROJECT = "A use case can only be linked to a milestone of its own project."
UC_MS_ARCHIVED = "An archived use case or milestone cannot be linked. Restore it first."


def _uc_milestone_rules(con, table, row, changed):
    """Row 1107: a new link names a use case and a milestone that exist, are live, and belong to one project (an update only ends or
    restores a link, so this is judged on a new row, and on a change to the pair)."""
    if not ({"use_case", "milestone"} & set(changed)):
        return
    uc = con.execute("SELECT project, archived FROM use_cases WHERE id = ?", (row.get("use_case"),)).fetchone()
    if uc is None:
        raise Invalid(UC_MS_NO_USE_CASE.format(str(row.get("use_case"))[:40]))
    ms = con.execute("SELECT project, archived FROM milestones WHERE id = ?", (row.get("milestone"),)).fetchone()
    if ms is None:
        raise Invalid(UC_MS_NO_MILESTONE.format(str(row.get("milestone"))[:40]))
    if uc["project"] != ms["project"]:
        raise Invalid(UC_MS_OTHER_PROJECT)
    if uc["archived"] or ms["archived"]:
        raise Invalid(UC_MS_ARCHIVED)


ROW_RULES = {
    "actions": _ITEM_RULES,
    "raid": _ITEM_RULES,
    "decisions": (_decision_source, _decision_rules, _project_exists, _use_case_link),
    "milestones": (_milestone_rules, _item_workstream, _project_exists),     # clark: + workstream, as on actions (#60)
    "use_cases": (_project_exists,),                                         # clark
    "documents": (_project_exists, _document_rules),                         # #126: a document is not restored inside an archived project; #74
    "links": (_link_rules,),
    "item_labels": (_item_label,),
    "labels": (_label_name,),
    "workstreams": (_workstream_unique, _project_exists),
    "people": (_person_rules,),
    "report_sections": (_project_exists, _section_rules),                    # clark (#65)
    "glance_tiles": (_project_exists, _tile_rules),
    "report_hidden": (_project_exists, _hidden_item),
    "source_folders": (_project_exists, _source_folder),                     # clark (#47)
    "project_connectors": (_project_connector,),                             # row 1306
    "gantt_lines": (_project_exists, _gantt_rules),                          # row 926
    "added_pages": (_project_exists, _added_page_rules),                      # row 1252
    "use_case_milestones": (_uc_milestone_rules,),                           # row 1107
}


def check_decision(con, row, changed):
    """A Made decision has its date; a Pending one has none; `replaces` names an earlier decision of the same project."""
    status = row.get("status") or "Made"
    has_date = bool(str(row.get("date") or "").strip())
    if status == "Made" and not has_date:
        raise Invalid("a decision that is Made needs its date (a Pending one has none until it is made)")
    if status == "Pending" and has_date:
        raise Invalid("a Pending decision has no date until it is made; leave date empty, or set status to Made")
    if str(row.get("replaces") or "").strip():
        old = fetch(con, "decisions", row["replaces"])
        if not old:
            raise Invalid(f"{row['replaces']} (replaced by this decision) isn't here")
        if row.get("project") and old["project"] != row["project"]:
            raise Invalid(f"{row['replaces']} belongs to {old['project']}, not {row['project']}")
        if row.get("id"):
            seen, nxt = {row["id"]}, old
            while nxt is not None:                      # no loop: A replaces B replaces A
                if nxt["id"] in seen:
                    raise Invalid(f"{row['id']} and {row['replaces']} would replace each other")
                seen.add(nxt["id"])
                nxt = fetch(con, "decisions", nxt["replaces"]) if nxt["replaces"] else None


def check_link(con, row):
    """Both ends exist (any project), they differ, and the links don't loop."""
    a, b = row.get("from_item"), row.get("to_item")
    for end, label in ((a, "from_item"), (b, "to_item")):
        if item_table(end) not in LINKABLE:
            raise Invalid(f"{label} {end!r} isn't an action, RAID item, milestone or decision ID")
        found = item_row(con, end)
        if not found:
            raise Invalid(f"{label} {end} isn't here")
        if found["archived"]:
            raise Invalid(f"{end} is archived. Restore it first.")
    if a == b:
        raise Invalid("an item can't block itself")
    if blocks_reach(con, b, a):
        raise Invalid(f"{b} already blocks {a}, so {a} can't block {b} (the links would loop)")


def active_workstream(con, project, name):
    """The project's Active workstream with this name (any case), or None."""
    return con.execute("SELECT * FROM workstreams WHERE project = ? AND name = ? COLLATE NOCASE AND status = 'Active'",
                       (project, str(name).strip())).fetchone()


# ── Milestones (creaite BL-186; the states themselves are #32) ────────────────

MS_STATES = ("Achieved", "On track", "At risk", "Slipped", "Overdue")
MS_RANK = {s: i for i, s in enumerate(MS_STATES)}


def suggested_state(row, on=None):
    """What the dates say: Achieved when Done; Overdue when the agreed date has passed; Slipped when the forecast is later than
    the agreed date; On track otherwise. At risk is only ever the person's call."""
    on = on or today()
    if row.get("status") == "Done":
        return "Achieved"
    base = row.get("baseline_date")
    fc = row.get("forecast_date") or base
    if base and base < on:
        return "Overdue"
    if base and fc and fc > base:
        return "Slipped"
    return "On track"


def norm_milestone(row, current, changed):
    """In place, before the checks: a state set by hand marks state_set (and clearing it returns the state to the dates); Done
    fills the achieved date (today if none is given) and leaving Done clears it; a Done milestone's state is Achieved or empty."""
    if "state" in changed and "state_set" not in changed:
        row["state_set"] = 1 if row.get("state") else 0
    if "state_set" in changed and not row.get("state_set"):
        row["state"] = None
    if not row.get("state"):
        row["state_set"] = 0
        if {"state", "state_set"} & changed:
            row["state_reason"] = None
    if "status" in changed:
        if row.get("status") == "Done":
            fc = row.get("forecast_date")                       # a forecast already passed is when it was done; else today
            row["actual_date"] = row.get("actual_date") or (fc if fc and fc <= today() else today())
            if "state" not in changed and row.get("state") not in (None, "Achieved"):
                row["state"], row["state_set"], row["state_reason"] = None, 0, None
        elif current is not None and current.get("status") == "Done":
            if "actual_date" not in changed:
                row["actual_date"] = None
            if "state" not in changed and row.get("state") == "Achieved":
                row["state"], row["state_set"], row["state_reason"] = None, 0, None


def check_milestone(row, changed):
    """A milestone's status and state agree (Done is Achieved; state_set exactly when a state is set) and a state set by hand
    that is better than the dates has a reason. clark: Forecast needs no reason (the date isn't agreed yet), and client wording
    is optional (#24), so creaite's last rule (a client-visible milestone needs its wording) is not copied."""
    state, status = row.get("state"), row.get("status") or "Planned"
    if state == "Achieved" and status != "Done":
        raise Invalid("an Achieved milestone is Done: set status Done (with the achieved date, actual_date)")
    if status == "Done" and state not in (None, "Achieved"):
        raise Invalid(f"a Done milestone is Achieved, not {state}; reopen it (status Planned) to give it another state")
    if bool(row.get("state_set")) != bool(state):
        raise Invalid("state_set is 1 exactly when a state is set; leave both empty and clark suggests the state from the dates")
    if {"state", "state_set", "state_reason"} & changed and state in MS_RANK and state != "Achieved":
        sug = suggested_state(row)
        if MS_RANK[state] < MS_RANK[sug] and not str(row.get("state_reason") or "").strip():
            raise Invalid(f"{state} is better than the dates suggest ({sug}): give a one-line reason (state_reason)")
    if {"actual_date", "status"} & changed and row.get("actual_date"):
        if status != "Done":
            raise Invalid("the achieved date (actual_date) is set only when the milestone is Done")
        if row["actual_date"] > today():
            raise Invalid(f"the achieved date can't be after today ({shown(row['actual_date'])})")


def rebaseline_of(item, current, row):
    """A change to an existing agreed date (baseline_date) is a rebaseline: it needs who agreed it, why and where (the item's
    `rebaseline`: agreed_with, reason, source) and records a decision. Returns the decision's values, or None (no rebaseline).
    clark: an undo puts the agreed date back without a new decision; it removes the rebaseline's own decision instead."""
    old, new = current.get("baseline_date"), row.get("baseline_date")
    if not old or old == new or item.get("revert"):
        return None
    rb = item.get("rebaseline") if isinstance(item.get("rebaseline"), dict) else {}
    who = rb.get("agreed_with")
    who = ", ".join(str(w).strip() for w in who if str(w).strip()) if isinstance(who, list) else str(who or "").strip()
    reason, source = str(rb.get("reason") or "").strip(), str(rb.get("source") or "").strip()
    missing = [w for w, v in (("who agreed it (agreed_with)", who), ("the reason", reason), ("the source", source)) if not v]
    if not new:
        raise Invalid("a milestone's agreed date (baseline_date) can't be cleared once agreed; rebaseline it to a new date")
    if missing:
        raise Invalid(f"changing the agreed date is a rebaseline and records a decision: give {', '.join(missing)} "
                      "in the item's rebaseline")
    when = str(rb.get("date") or "").strip() or today()
    return {"project": row["project"], "decision": f"{row['name']}: agreed date moves from {shown(old)} to {shown(new)}",
            "made_by": who, "date": when, "status": "Made", "reasoning": reason, "source": source}


# ── IDs ───────────────────────────────────────────────────────────────────────

def next_id(con, table, project):
    """The next ID for `table`. Actions, RAID items and decisions share one sequence per project, so a number is never used twice
    across them (ABC-A-002 means ABC-002 and ABC-D-002 are never issued). Milestones, workstreams and use cases keep their own.
    clark: an ID ever logged in change_log counts too, so undoing a creation (which deletes the row) never frees its number
    (Head ruling on #31)."""
    tables = SHARED_NUMBERS if table in SHARED_NUMBERS else (table,)
    n = 0
    for t in tables:
        prefix = f"{project}{ID_PREFIX[t]}"
        logged = f"{project}|{prefix}" if t == "documents" else prefix     # #74: a document is logged by its key, CODE|CODE-L-001
        for (i,) in con.execute(f"SELECT id FROM {_table(t)} WHERE project = ? AND length(id) = ? AND id LIKE ? "
                                "UNION SELECT item_id FROM change_log WHERE tbl = ? AND length(item_id) = ? AND item_id LIKE ?",
                                (project, len(prefix) + 3, prefix + "%", t, len(logged) + 3, logged + "%")):
            tail = i[-3:]
            if tail.isdigit():
                n = max(n, int(tail))
    if n + 1 > 999:
        if table == "report_sections":              # clark (#65): said of sections, in everyday words; a deleted section keeps its number
            raise Invalid(f"{project}'s report has used up all the section numbers clark has (999), so no more sections can be added.")
        raise Invalid(f"{project} has used every number it can for this kind of item (999). Close or archive old items first.")
    return f"{project}{ID_PREFIX[table]}{n + 1:03d}"


# ── Logging ───────────────────────────────────────────────────────────────────

def log(con, step, table, key, field, old, new, op, undoes=None):
    """Record one field's change in change_log under the step, so undo can reverse it, and its event (undoes: the change_log
    rowid an undo reverses)."""
    cur = con.execute("INSERT INTO change_log (at, apply_id, tbl, item_id, field, old_value, new_value, op, via) "
                      "VALUES (?,?,?,?,?,?,?,?,?)",
                      (now(), step.apply_id(), table, key, field, text(old), text(new), op, step.via))
    emit_event(con, cur.lastrowid, step, key, field, undoes)


def emit_event(con, rowid, step, key, field, undoes=None):
    """The item_events row for change_log row `rowid` (none for updated_at, as in creaite). clark: the route, place, origin and
    actor come from the step, not from creaite's EVENT_CTX global."""
    if field == "updated_at":
        return
    was = con.execute("SELECT event_id FROM item_events WHERE change = ? ORDER BY event_id DESC LIMIT 1",
                      (undoes,)).fetchone() if undoes else None
    con.execute("INSERT INTO item_events (at, apply_id, item_id, change, kind, route, place, origin, actor, src_ref, undoes) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (now(), step.apply_id(), key, rowid, "change", step.route, step.place, step.origin, step.actor, step.src_ref,
                 was[0] if was else None))


# ── Writing one item ──────────────────────────────────────────────────────────

def write_item(con, item, step):
    """Write one item ({table, op: new|update|cancel|archive|restore, values | id and changes}). Returns its key (the given ID for
    a new row). archive and restore (#126) are the only ops that set `archived`; each builds its own change here."""
    table, op = item.get("table"), item.get("op")
    _table(table)
    reverting = bool(item.get("revert"))
    if not reverting:
        refuse_archived_field(item)
    if op not in ("new", "update", "cancel", "archive", "restore", "delete"):
        raise Invalid(f"op must be new, update, cancel, archive, restore or delete (got {op!r})")
    if table in SETTINGS_TABLES and table != "project_connectors" and op != "update":      # clark (#47): the one row is made by the migration step and only changed
        raise Invalid(SETTINGS_ROW)
    cols = columns(con, table)
    if op == "new":
        if not reverting:
            _refuse_label_on_archived(con, table, item.get("values") or {})
        return _insert_row(con, table, item, cols, step)
    if op in ("archive", "restore"):
        return _archive_or_restore(con, table, op, item, cols, step)
    key, current = _existing_row(con, table, item, op)
    if not reverting:
        _refuse_if_archived(table, key, current)
        _refuse_label_on_archived(con, table, current)
    if op == "cancel" and table in DELETED_ON_CANCEL:
        return delete_row(con, table, key, current, step)
    if op == "delete":
        return delete_item(con, table, key, current, step)
    changes = _cancel_changes(table) if op == "cancel" else dict(item.get("changes") or {})
    return _update_row(con, table, item, key, current, changes, cols, step)


def refuse_archived_field(item):
    """`archived` is never set by an ordinary new item, update or cancel; only archive and restore set it."""
    if "archived" in (item.get("values") or {}) or "archived" in (item.get("changes") or {}):
        raise Invalid("Use Archive or Restore to hide or bring back a record.")


def _refuse_if_archived(table, key, current):
    """An archived row is read-only: only restore changes it (#126)."""
    if current.get("archived"):
        raise Invalid(f"{key} is archived. Restore it first.")


def _refuse_label_on_archived(con, table, row):
    """A label can't be put on or taken off an archived item (#126)."""
    if table == "item_labels":
        t = item_table(row.get("item_id"))
        found = fetch(con, t, row["item_id"]) if t in LABELLED else None
        if found is not None and found["archived"]:
            raise Invalid(f"{row['item_id']} is archived. Restore it first.")


PROJECT_CHILDREN = ("workstreams", "milestones", "use_cases", "actions", "raid", "decisions", "documents")   # the order they archive in


def _archive_project(con, code, current, cols, step):
    """Archive a project (#126), all in the caller's one step: its children first, then the project, so an Undo (newest first)
    puts the project back before its children. The project gets archived = 1 and active = 0 in the same UPDATE (the schema's
    CHECK needs both). A child already archived is left alone and not logged. Links, labels, weekly updates, report sections,
    tiles, hidden flags and publications stay as they are."""
    counts = {}
    for t in PROJECT_CHILDREN:
        n = 0
        for row in con.execute(f"SELECT * FROM {_table(t)} WHERE project = ? AND archived = 0 ORDER BY rowid", (code,)).fetchall():
            row = dict(row)
            key = key_of(t, row)
            _update_row(con, t, {"table": t, "op": "archive", "id": key}, key, row, {"archived": 1}, columns(con, t), step)
            n += 1
        counts[t] = n
    _update_row(con, "projects", {"table": "projects", "op": "archive", "id": code}, code, current,
                {"archived": 1, "active": 0}, cols, step)
    step.result = {"counts": counts, "found_step": True}
    return code


def _restore_project(con, code, current, cols, step):
    """Restore a project (#126), in one step and in the reverse order: the project first, with `active` put back to what it was
    before the archive, then only the children that the project's last archive step archived (a child archived earlier on its
    own stays archived). With no such step in the log, only the project comes back and step.result says so."""
    last = con.execute("SELECT rowid, apply_id FROM change_log WHERE tbl = 'projects' AND item_id = ? AND field = 'archived' "
                       "AND new_value = '1' ORDER BY rowid DESC LIMIT 1", (code,)).fetchone()
    changes = {"archived": 0}
    if last is not None:
        was = con.execute("SELECT old_value FROM change_log WHERE apply_id = ? AND tbl = 'projects' AND item_id = ? "
                          "AND field = 'active'", (last["apply_id"], code)).fetchone()
        if was is not None and was["old_value"] in ("0", "1"):
            changes["active"] = int(was["old_value"])
    _update_row(con, "projects", {"table": "projects", "op": "restore", "id": code}, code, current, changes, cols, step)
    counts = {t: 0 for t in PROJECT_CHILDREN}
    if last is not None:
        for t in PROJECT_CHILDREN:
            for r in con.execute("SELECT item_id FROM change_log WHERE apply_id = ? AND tbl = ? AND field = 'archived' "
                                 "AND new_value = '1' ORDER BY rowid", (last["apply_id"], t)).fetchall():
                row = fetch(con, t, r["item_id"])
                if row is not None and row["archived"]:
                    _update_row(con, t, {"table": t, "op": "restore", "id": r["item_id"]}, r["item_id"], dict(row),
                                {"archived": 0}, columns(con, t), step)
                    counts[t] += 1
    step.result = {"counts": counts, "found_step": last is not None}
    return code


def _archive_or_restore(con, table, op, item, cols, step):
    """Archive or restore one existing row (#126), through the ordinary update: checked, stamped and logged field by field.
    An archive checks only the flag, so a legacy row that breaks a later rule can still be archived; a restore runs the full
    row rules (a clash is refused in plain words). Status is never touched."""
    if table not in ARCHIVE_KINDS:
        raise Invalid("That kind of record can't be archived here.")
    key, current = _existing_row(con, table, item, op)
    if op == "archive" and current["archived"]:
        raise Invalid(f"{key} is already archived. Nothing was changed.")
    if op == "restore" and not current["archived"]:
        raise Invalid(f"{key} is not archived. Nothing was changed. Only an archived record can be restored.")
    if table == "projects":
        return _archive_project(con, key, current, cols, step) if op == "archive" else _restore_project(con, key, current, cols, step)
    return _update_row(con, table, item, key, current, {"archived": 1 if op == "archive" else 0}, cols, step)


def _cancel_changes(table):
    """What cancelling a row of `table` changes; a table not listed can't be cancelled (work items are never deleted)."""
    if table not in CANCEL_CHANGES:
        raise Invalid(f"{table} rows can't be cancelled; edit them instead")
    return dict(CANCEL_CHANGES[table])


def _take_extras(table, fields):
    """Pop the item's label fields (not columns) from `fields`; only actions, RAID items and decisions carry labels."""
    extras = {k: fields.pop(k) for k in ITEM_EXTRAS if k in fields}
    if extras and table not in LABELLED:
        raise Invalid("labels can only be put on actions, RAID items and decisions")
    return extras


def _existing_row(con, table, item, op):
    """(key, current row as a dict) for an update or a cancel."""
    key = item.get("id")
    if not key:
        raise Invalid(f"{op} needs the item's id")
    current = fetch(con, table, key)
    if current is None:
        raise Invalid(f"{key} is not in {table}")
    return key, dict(current)


def _insert_sql(con, table, values):
    """Insert `values` (column names already checked against the table) into `table`."""
    cols = set(columns(con, table))
    bad = set(values) - cols
    if bad:
        raise Invalid(f"unknown field(s) for {table}: {', '.join(sorted(bad))}")
    con.execute(f"INSERT INTO {_table(table)} ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})",
                list(values.values()))


# ---------- new rows ----------
def _new_workstream(values):
    values["name"] = str(values["name"]).strip()
    values.setdefault("created", today())


def _new_raid(values):
    values["priority"] = priority(values.get("impact"), values.get("likelihood"))


def _new_label(values):
    if values.get("builtin"):
        raise Invalid("built-in labels come with clark; a new label is never built in")
    values["name"] = str(values["name"]).strip()


def _new_milestone(values):
    norm_milestone(values, None, set(values))


def _new_link(values):
    values.setdefault("kind", "blocks")


def _new_project(values):
    """clark (#45, review MEDIUM 2): a new project's health reason is held to the same text rules as a change to it."""
    if "health_reason" in values:
        values["health_reason"] = health_reason_text(values["health_reason"])
    _check_gantt_project(values, values)


NEW_HOOKS = {"projects": _new_project, "workstreams": _new_workstream, "raid": _new_raid, "labels": _new_label, "milestones": _new_milestone,
             "links": _new_link}


def next_person_id(con):
    """#115: P-001, P-002 ...: one more than the largest number ever used, counting the people on the list (archived too) and every
    id ever logged, so undoing a creation never frees its number. Refused past P-999 in words."""
    ids = [r[0] for r in con.execute("SELECT id FROM people UNION SELECT item_id FROM change_log WHERE tbl = 'people'")]
    try:
        return people_rules.next_person_id(ids)
    except ValueError as e:
        raise Invalid(str(e)) from e


def _check_new_fields(table, values, cols):
    unknown = set(values) - set(cols)
    if unknown:
        raise Invalid(f"unknown field(s) for {table}: {', '.join(sorted(map(str, unknown)))}. "
                      f"Valid: {', '.join(c for c in cols if c not in NO_EDIT)}")
    if (table in ID_PREFIX or table == "people") and values.get("id"):
        raise Invalid("new items carry no ID; clark gives them one")
    missing = [f for f in REQUIRED_NEW[table] if not str(values.get(f) or "").strip()]
    if missing:
        raise Invalid(f"missing required field(s): {', '.join(missing)}")


def _closed_for_new(table, values):
    if table in CLOSING:
        status = values.get("status") or "Open"
        if status in CLOSING[table]:
            values.setdefault("closed", today())
        else:
            values["closed"] = None


def blank_to_none(table, values):
    """In place: an empty text for an optional field is not set."""
    for f in BLANKABLE.get(table, ()):
        if f in values and values[f] is not None and not str(values[f]).strip():
            values[f] = None


def _insert_row(con, table, item, cols, step):
    """A new row: checked, normalised, given its ID, written and logged field by field."""
    values = dict(item.get("values") or {})
    extras = _take_extras(table, values)
    want = canonical_labels(con, extras.get("labels"))
    blank_to_none(table, values)
    _check_new_fields(table, values, cols)
    check_values(table, values)
    if table in NEW_HOOKS:
        NEW_HOOKS[table](values)
    _closed_for_new(table, values)
    _not_before_raised(table, values)
    check_row(con, table, values, set(values))
    if table in ID_PREFIX:
        values["id"] = next_id(con, table, values["project"])
    if table == "people":
        values["id"] = next_person_id(con)
    if table == "use_case_milestones":      # row 1107: the next link number (never one a logged link had), made and by whom
        used = [r[0] for r in con.execute("SELECT max(link_id) FROM use_case_milestones UNION ALL SELECT max(CAST(item_id AS INTEGER)) "
                                          "FROM change_log WHERE tbl = 'use_case_milestones'") if r[0] is not None]
        values["link_id"] = 1 + max(used + [0])
        values["created_at"], values["created_by"] = now(), step.by_user[:200]
    if "updated_at" in cols:
        values["updated_at"] = now()
    if fetch(con, table, key_of(table, values)):
        raise Invalid(f"{table} already has {key_of(table, values)}")
    values = {k: v for k, v in values.items() if v is not None}
    _insert_sql(con, table, values)
    key = key_of(table, values)
    row = fetch(con, table, key)
    for f in cols:
        if row[f] is not None and not (f == "archived" and not row[f]):     # a new row is never archived; not logged
            log(con, step, table, key, f, None, row[f], OP_MADE)
    if want:
        set_labels(con, key, want, extras.get("label_reason"), extras.get("label_suggested"), step)
    if table in AFTER_NEW:
        AFTER_NEW[table](con, key, step)
    return key


def _seed_sections(con, code, step):
    """clark (#65, FR-10): a new project starts with the default report sections (clark.default_sections), in its own step, so
    every project (the demo data too) has them. Ids and places are clark's. Their change_log rows carry SEED_VIA, so an Undo of
    the step (a new project's, or an old project's first change: Step.seed_sections) never takes the starting sections away."""
    was, step.via = step.via, SEED_VIA
    try:
        for n, section in enumerate(DEFAULT_SECTIONS, 1):
            values = {"project": code, "type": section["type"], "title": section["title"], "sort_order": GAP * n}
            if section.get("beside"):
                values["beside"] = 1
            if section.get("body"):                                   # items 1188, 1193: a default body is written only when it has words; the first section starts empty (its line is the editor hint)
                values["body"] = section["body"]
            write_item(con, {"table": "report_sections", "op": "new", "values": values}, step)
    finally:
        step.via = was


# clark (#45): the four tiles a project starts with, in order, and whether each is hidden. glance.py holds the same list for the
# page (glance.TILES, glance.DEFAULT_HIDDEN); a test says the two agree, so the writer does not import the page's module.
DEFAULT_TILES = (("health", 0), ("overdue", 0), ("risks", 0), ("decisions", 1))


def _seed_tiles(con, code, step):
    """clark (#45): give a project the four tile rows with the defaults, in the caller's step, with SEED_VIA. The rows are
    history only: an Undo of the step never removes them (REVERT_CREATED is not widened), and says nothing about them."""
    was, step.via = step.via, SEED_VIA
    try:
        for n, (tile, hidden) in enumerate(DEFAULT_TILES, 1):
            write_item(con, {"table": "glance_tiles", "op": "new",
                             "values": {"project": code, "tile": tile, "hidden": hidden, "outline": "", "sort_order": GAP * n}}, step)
    finally:
        step.via = was


# Decision (#45 review LOW, recorded for the Head): the tile rows are NOT seeded when a project is created. Nothing reads a missing row as
# an error: the editor and the published file take the four defaults from glance.tile_settings, and the rows are written, as
# history only, in the step of the first tile change (Step.seed_tiles). A test pins that a new project has no rows and shows the defaults.
AFTER_NEW = {"projects": _seed_sections}                   # run at the end of a new row's insert: table -> f(con, key, step)


def set_labels(con, item_id, want, reason, suggested, step):
    """Make `want` (canonical names) the item's label set: add the missing ones, remove the others, each logged."""
    have = labels_of(con, item_id)
    lower = {w.lower() for w in want}
    for old in have:
        if old.lower() not in lower:
            delete_row(con, "item_labels", f"{item_id}|{old}", fetch(con, "item_labels", f"{item_id}|{old}"), step)
    for name in want:
        if name.lower() not in {h.lower() for h in have}:
            row = {"item_id": item_id, "label": name, "added_by": step.by_user, "added_at": now(), "reason": reason or None,
                   "suggested": 1 if suggested else 0}
            _insert_sql(con, "item_labels", {k: v for k, v in row.items() if v is not None})
            stored = fetch(con, "item_labels", f"{item_id}|{name}")
            for f in stored.keys():
                if stored[f] is not None:
                    log(con, step, "item_labels", f"{item_id}|{name}", f, None, stored[f], OP_MADE)
    return bool(set(h.lower() for h in have) ^ lower)


def sections_were_made(con, code):
    """Row 906: whether the project's section rows were once made (the seed, a new one), whatever was deleted since. A plain function:
    as_at.py calls Store.data_for on a bare object, so data_for may not call a method of self."""
    return con.execute("SELECT 1 FROM change_log WHERE tbl = 'report_sections' AND item_id LIKE ? LIMIT 1", (code + "-%",)).fetchone() is not None


def all_sections_deleted(con, code):
    """Row 906: the project has no section rows now but had some (read from change_log, not from a column)."""
    return not con.execute("SELECT 1 FROM report_sections WHERE project = ? LIMIT 1", (code,)).fetchone() and sections_were_made(con, code)


def delete_row(con, table, key, current, step, item=False):
    """Remove a links, item_labels, labels (or, #65, report_sections, glance_tiles, report_hidden) row; item 658: or, when `item`
    is true (only delete_item says so), an action, RAID item or decision. The row is kept in change_log (field REMOVED) so undo can put it back."""
    if table not in DELETED_ON_CANCEL and not (item and (table in DELETABLE_ITEMS or table == "use_case_milestones")):
        raise Invalid(f"{table} rows are never deleted; close or cancel them instead")
    current = dict(current)
    if table == "labels":
        if current["builtin"]:
            raise Invalid(f"{current['name']} is a built-in label and can't be deleted")
        n = con.execute("SELECT count(*) FROM item_labels WHERE label = ?", (current["name"],)).fetchone()[0]
        if n:
            raise Invalid(f"{n} item(s) still carry {current['name']}; remove it from them first")
    if table == "gantt_lines":
        _gantt_detach(con, current, step)         # row 926: its dependents lose the id and its children the parent, in this same step, before the row goes
    con.execute(f"DELETE FROM {_table(table)} WHERE {where_key(table)}", key_values(table, key))
    log(con, step, table, key, REMOVED, json.dumps(current, ensure_ascii=False), None, "update")
    return key


DELETABLE_ITEMS = ("actions", "raid", "decisions", "milestones", "use_cases")     # item 658: the work items a person may delete (not by cancel: cancel closes them); item 1148: and a milestone and a use case, the same way


def item_pointer(con, key):
    """(table, the referring row's key) where another record names this item and the delete cannot take that pointer with it
    (a decision's 'replaces'), or None. A link, a label on it and its hiding from the report go with the item, so they are not pointers."""
    for table, col in REVERT_REFS:
        if table in ("links", "item_labels") or col not in columns(con, table):
            continue
        r = con.execute(f"SELECT * FROM {_table(table)} WHERE {col} = ?" + (" AND removed_at IS NULL" if table == "use_case_milestones" else "") + " LIMIT 1", (key,)).fetchone()   # item 1148: a link taken off is history, not a pointer
        if r:
            return table, key_of(table, r)
    return None


def delete_item(con, table, key, current, step):
    """Item 658: delete one action, RAID item or decision (item 1148: or a milestone or a use case), with its links, its labels and its hiding from the report, in the
    caller's one step. Each row is kept in change_log (field REMOVED) so one Undo puts all of them back while they are still gone.
    Refused for another table, an archived item or project, or an item another record points at. The ID is never reused
    (next_id reads change_log)."""
    if table not in DELETABLE_ITEMS:
        raise Invalid(f"{table} rows are never deleted; close or cancel them instead")
    _refuse_if_archived(table, key, current)
    if con.execute("SELECT 1 FROM projects WHERE code = ? AND archived = 1", (current["project"],)).fetchone():
        raise Invalid(f"{current['project']} is archived. Restore it first.")
    pointer = item_pointer(con, key)
    if pointer:
        raise Invalid(f"{key} can't be deleted: something refers to it ({_REF_WORDS.get(pointer[0], pointer[0])} {pointer[1]}).")
    for t, rows_ in (("links", con.execute("SELECT * FROM links WHERE from_item = ? OR to_item = ?", (key, key)).fetchall()),
                     ("item_labels", con.execute("SELECT * FROM item_labels WHERE item_id = ?", (key,)).fetchall()),
                     ("report_hidden", con.execute("SELECT * FROM report_hidden WHERE project = ? AND item_id = ?", (current["project"], key)).fetchall()),
                     # item 1148: the links of a milestone or use case that were taken off stay as history; they go with it (no live one is left: that is a pointer)
                     ("use_case_milestones", con.execute("SELECT * FROM use_case_milestones WHERE use_case = ? OR milestone = ?", (key, key)).fetchall()
                      if table in ("milestones", "use_cases") else [])):
        for r in rows_:
            delete_row(con, t, key_of(t, r), dict(r), step, item=(t == "use_case_milestones"))
    return delete_row(con, table, key, current, step, item=True)


# ---------- updates and cancels ----------
def _prepare_workstream(changes, current):
    if "project" in changes and changes["project"] != current["project"]:
        raise Invalid("a workstream stays in its project; close it and add one to the other project instead")
    if "name" in changes:
        changes["name"] = str(changes["name"]).strip()


UPDATE_PREPARE = {"workstreams": _prepare_workstream}


def _derive_raid(row, current, changes):
    row["priority"] = priority(row.get("impact"), row.get("likelihood"))


DERIVE = {"raid": _derive_raid}                            # fields worked out from the merged row (before `closed`)


def _check_decision(row, current, changes):
    if current.get("status") == "Made" and row.get("status") == "Pending":
        raise Invalid("a decision that has been Made can't go back to Pending; record a new decision that replaces it")


REASON_LIMIT = 2000                                                       # a project's health reason, in characters
REASON_NOT_TEXT = "A reason must be text."
REASON_TOO_LONG = f"A reason can be at most {REASON_LIMIT} characters."
REASON_BAD_CHARS = "A reason can't hold control or invisible characters (line breaks are fine)."
REASON_REFUSALS = (REASON_NOT_TEXT, REASON_TOO_LONG, REASON_BAD_CHARS)


def health_reason_text(value):
    """clark (#45, review): a project's health reason as it is stored, or Invalid in plain words. Several lines are
    fine (a Windows line break, \\r\\n, is made \\n first and the length is counted after that); at most REASON_LIMIT characters
    (code points); no other control character, no format, surrogate, private-use or separator character (a bidi override, a
    zero-width space), which would reach the published page unseen. The text is kept as given otherwise (never trimmed or
    changed), and never quoted back. None (no reason) passes as None. It lives here so that every writer of the reason is held
    to it: /api/change, a teammate's change, anything that later calls Step.update on a project."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise Invalid(REASON_NOT_TEXT)
    if sanitise.HTML_START.match(value):                                  # row 1005: the reason is the one rich editor's HTML now; an old row is still plain text
        return _reason_html(value)
    text = value.replace("\r\n", "\n").replace("\t", " ")             # a tab (pasted from a table) becomes a space, not a refusal
    if not text:
        return None                                                        # an empty reason is stored one way only: None
    if any(c != "\n" and unicodedata.category(c) in _BAD_TITLE_KINDS for c in text):
        raise Invalid(REASON_BAD_CHARS)
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise Invalid(REASON_BAD_CHARS) from None
    if len(text) > REASON_LIMIT:
        raise Invalid(REASON_TOO_LONG)
    if not text.strip():
        return None                                                        # spaces or line breaks only is blank: stored as None
    return text


REASON_MARKUP_LIMIT = 64 * 1024                                           # bytes of the reason as stored, markup and all (the words are held to REASON_LIMIT)


def _reason_html(value):
    """Row 1005: a reason written as the editor's HTML, as it is stored: cleaned by the server's own cleaner, the words (not the markup)
    held to REASON_LIMIT, no hidden character among them. No words at all is None."""
    value = sanitise.nfc_for_markup(value)                                # BEFORE the cleaner (a mark after a tag would compose into it and lose the words inside)
    if any(c not in "\n\r\t" and unicodedata.category(c) in _BAD_TITLE_KINDS for c in value):
        raise Invalid(REASON_BAD_CHARS)                                   # a NUL or a bidi mark is refused, not quietly dropped by the cleaner
    try:
        html = sanitise.clean_html(value)
    except sanitise.SanitiseError:
        raise Invalid(REASON_TOO_LONG) from None
    again = unicodedata.normalize("NFC", html)                            # an entity can decode to a mark that composes: take the composed text only if it is still clean
    if sanitise.clean_html(again) == again:
        html = again
    words = sanitise.plain_text(html)
    if any(c != "\n" and unicodedata.category(c) in _BAD_TITLE_KINDS for c in words):
        raise Invalid(REASON_BAD_CHARS)
    if not words.strip():
        return None
    if len(words) > REASON_LIMIT or len(html.encode("utf-8")) > REASON_MARKUP_LIMIT:
        raise Invalid(REASON_TOO_LONG)
    return html


def health_reason_html(value):
    """Row 1005: what the change route stores for a reason: the editor's HTML cleaned, or plain text from an older caller checked as
    before (health_reason_text) and then made into escaped paragraphs. None (no words) stays None."""
    if isinstance(value, str):
        value = sanitise.nfc_for_markup(value)                            # BEFORE the check and the cleaner, so a mark after a tag name cannot hide the tag from the HTML test
    text = health_reason_text(value)
    if text is None or sanitise.HTML_START.match(value):
        return text
    return health_reason_text(sanitise.legacy_to_html(text))


def _check_gantt_project(row, changes):
    """Row 926: the project's tab name, title and hidden columns as they are stored (the two switches are flags, checked with the rest)."""
    if "gantt_tab_name" in changes:
        row["gantt_tab_name"] = gantt_plain(row.get("gantt_tab_name"), GANTT_TAB_LIMIT, GANTT_BAD_TAB)
    if "gantt_title" in changes:
        row["gantt_title"] = gantt_plain(row.get("gantt_title"), GANTT_TITLE_LIMIT, GANTT_BAD_TITLE, blank_ok=True)
    if "gantt_hidden_columns" in changes:
        row["gantt_hidden_columns"] = gantt_hidden_columns(row.get("gantt_hidden_columns"))
    if "gantt_default_rows" in changes:
        n = row.get("gantt_default_rows")
        if n is not None and (type(n) is not int or not GANTT_ROWS_RANGE[0] <= n <= GANTT_ROWS_RANGE[1]):
            raise Invalid(GANTT_BAD_ROWS)


def _check_project(row, current, changes):
    _check_gantt_project(row, changes)
    if "column_orders" in changes:                    # row 1534: stored as the one canonical text
        changes["column_orders"] = row["column_orders"] = column_orders(row.get("column_orders"))
    if "health_reason" in changes:                    # the one place the reason's text is checked, whoever writes it
        changes["health_reason"] = row["health_reason"] = health_reason_text(changes["health_reason"])
    if "health" in changes and changes["health"] != current.get("health") \
            and not str(changes.get("health_reason") or "").strip():
        raise Invalid("a health change needs a reason (health_reason)")
    if "health_reason" in changes and not str(changes["health_reason"] or "").strip() \
            and changes.get("health", current.get("health")) != "On track":
        raise Invalid("a health change needs a reason (health_reason)")      # the reason can't be cleared while health isn't On track


def _check_milestone(row, current, changes):
    norm_milestone(row, current, set(changes))


CHECK = {"decisions": _check_decision, "projects": _check_project, "milestones": _check_milestone}   # after `closed`


def _check_changes(table, changes, extras, cols):
    if set(changes) - set(cols):
        raise Invalid(f"unknown field(s) for {table}: {', '.join(sorted(map(str, set(changes) - set(cols))))}. "
                      f"Valid: {', '.join(c for c in cols if c not in NO_EDIT)}")
    bad = (set(changes) & NO_EDIT) | (set(changes) & set(KEYS[table]))
    if table == "labels":
        bad |= set(changes) & {"builtin"}
    if table == "report_sections":
        bad |= set(changes) & {"type", "project"}              # clark (#65): a section keeps its type and its project
    if table == "gantt_lines":
        bad |= set(changes) & {"project"}                      # row 926: a line stays in its project
    if bad:
        raise Invalid(f"these fields can't be changed: {', '.join(sorted(bad))}")
    if not changes and "labels" not in extras:
        raise Invalid("update has no changes")


BEFORE_RAISED = "This item can't be closed or cancelled before the day it was raised. Check the raised date, then try again."
BEFORE_RAISED_KEY = "before the day it was raised"      # the part of that sentence the route matches on (changes.STORE_WORDS)


def _not_before_raised(table, row):
    """#135: the table's own rule (closed >= raised), said in plain words before the database fails it."""
    if table in CLOSING and row.get("closed") and row.get("raised") and str(row["closed"]) < str(row["raised"]):
        raise Invalid(BEFORE_RAISED)


def _closed_for_update(table, row, current, changes):
    if table in CLOSING and "status" in changes:
        if row["status"] in CLOSING[table]:
            row["closed"] = changes.get("closed") or current.get("closed") or today()
        else:
            row["closed"] = None


def _merged_row(con, table, current, changes, revert=False, archiving=False):
    """The row as it will be: the changes merged in, derived fields worked out, every rule checked. clark: an undo that puts a
    project's health back together with its reason is not a new health change, so it needs no new reason; one that puts
    health back alone (called straight) still does. revert_group sends the reason as it stands with such a health, so an Undo of a
    pick that kept the reason is not refused."""
    row = {**current, **changes}
    if archiving:                                      # #126: an archive checks only its own change (the flag), nothing else
        return row
    if table in DERIVE:
        DERIVE[table](row, current, changes)
    _closed_for_update(table, row, current, changes)
    _not_before_raised(table, row)
    if table in CHECK and not (revert and table == "projects" and "health_reason" in changes):
        CHECK[table](row, current, changes)
    check_row(con, table, row, set(changes) | ({UNDOING} if revert and table == "report_sections" and "body" in changes else set()))
    return row


def _carry_filter_names(step, field, old, new, project=None):
    """Row 1113: a saved Work items filter names an owner or a workstream by its words. A rename changes those words in every such
    filter (a person: every project's; a workstream: its project's), in the same step, so the section follows the live name."""
    same = lambda x: isinstance(x, str) and " ".join(x.split()).casefold() == " ".join(old.split()).casefold()
    sql, args = "SELECT id, body FROM report_sections WHERE type = 'workitems'", ()
    if project:
        sql, args = sql + " AND project = ?", (project,)
    for sid, body in step.con.execute(sql, args).fetchall():
        try:
            v = json.loads(body or "")
        except ValueError:
            continue
        if not isinstance(v, dict):
            continue
        changed = False
        for part in (v, v.get("not")):
            got = part.get(field) if isinstance(part, dict) else None
            if isinstance(got, list) and any(same(x) for x in got):
                out = []
                for x in got:
                    x = new if same(x) else x
                    if x not in out:
                        out.append(x)
                part[field], changed = out, True
        if changed:
            step.update("report_sections", sid, {"body": json.dumps(v)})


def _carry_workstream_rename(con, current, diff, step):
    """A rename carries the project's items with it (clark: milestones too, as they name a workstream)."""
    if "name" not in diff:
        return
    _carry_filter_names(step, "workstream", current["name"], diff["name"], current["project"])
    for t in ("actions", "raid", "milestones"):
        for r in con.execute(f"SELECT id, workstream, updated_at FROM {_table(t)} WHERE project = ? AND "
                             "workstream = ? COLLATE NOCASE", (current["project"], current["name"])).fetchall():
            at = now()
            con.execute(f"UPDATE {_table(t)} SET workstream = ?, updated_at = ? WHERE id = ?", (diff["name"], at, r[0]))
            log(con, step, t, r[0], "workstream", r[1], diff["name"], "update")
            log(con, step, t, r[0], "updated_at", r[2], at, "update")


AFTER_WRITE = {"workstreams": _carry_workstream_rename}


def _write_rebaseline(con, table, key, item, rebase, step):
    """The decision that goes with a rebaseline, in the same step (so one undo takes both)."""
    did = write_item(con, {"op": "new", "table": "decisions", "values": rebase}, step)
    why = str(item.get("note") or rebase["reasoning"]).strip().rstrip(".")
    log(con, step, table, key, "note", None, f"{why}. Agreed with {rebase['made_by']}. Decision {did}", "update")


def _update_row(con, table, item, key, current, changes, cols, step):
    """An update (or a cancel, as the update it makes): checked, the changed fields written and logged."""
    extras = _take_extras(table, changes)
    _check_changes(table, changes, extras, cols)
    want = canonical_labels(con, extras.get("labels")) if "labels" in extras else None
    blank_to_none(table, changes)
    check_values(table, changes)
    if table in UPDATE_PREPARE:
        UPDATE_PREPARE[table](changes, current)
    row = _merged_row(con, table, current, changes, revert=bool(item.get("revert")), archiving=item.get("op") == "archive")
    rebase = rebaseline_of(item, current, row) if table == "milestones" else None     # checked before anything is written
    diff = {f: row[f] for f in cols if f != "updated_at" and row.get(f) != current.get(f)}
    if want is not None:      # the item's labels; a label change alone leaves the item's own row (and updated_at) alone
        set_labels(con, key, want, extras.get("label_reason"), extras.get("label_suggested"), step)
    if not diff:
        return key
    if "updated_at" in cols:
        diff["updated_at"] = now()
    con.execute(f"UPDATE {_table(table)} SET {', '.join(f'{f} = ?' for f in diff)} WHERE {where_key(table)}",
                list(diff.values()) + key_values(table, key))
    for f, v in diff.items():
        log(con, step, table, key, f, current.get(f), v, "update", undoes=(item.get("undoes") or {}).get(f))
    if table in AFTER_WRITE:
        AFTER_WRITE[table](con, current, diff, step)
    if item.get("note") and not rebase:   # a reason that goes with the change; history only, not a column
        log(con, step, table, key, "note", None, item["note"], "update")
    if rebase:
        _write_rebaseline(con, table, key, item, rebase, step)
    return key


# ── Undo: creaite's undo-changes (revert_plan, revert_group) ──────────────────

def reverted_rowids(con):
    """change_log rowids put back by a revert step that is still in force."""
    out = set()
    for (via,) in con.execute("SELECT DISTINCT c.via FROM change_log c JOIN applies a ON a.apply_id = c.apply_id "
                              "WHERE c.via LIKE 'revert:%' AND a.undone_at IS NULL"):
        out |= {int(x) for x in via[len(REVERT_VIA):].split(",") if x.strip().isdigit()}
    return out


def holds(con, table, key, changes):
    """True while every field still holds the value these rows wrote."""
    row = fetch(con, table, key)
    if changes[-1]["field"] == REMOVED:                # a deleted row: it holds while it is still gone
        return row is None
    if row is None:
        return False
    return not any(c["field"] in row.keys() and c["field"] != "updated_at" and text(row[c["field"]]) != c["new_value"]
                   for c in changes)      # #197: the stamp follows every change and every undo; the fields say whether it holds


def changed_after(con, rowid, table, key, skip=()):
    """The newest later step still in force that touched the item (or a row keyed by it, such as its labels), or None.
    clark: steps in `skip` (the step being undone, and the undo itself) don't count, so a label put on a new item in the
    same step doesn't make its own creation look changed since. clark (#65): an undo's own rows, and the rows an undo still in
    force has put back, don't count either: a change that was undone is no longer a change, and an undo is never "the later
    change" (so Add, change it, undo that change, undo the Add works; a change that stays still blocks it)."""
    gone = reverted_rowids(con)
    for (apply_id, row, via) in con.execute(
            "SELECT c.apply_id, c.rowid, c.via FROM change_log c LEFT JOIN applies a ON a.apply_id = c.apply_id WHERE c.rowid > ? "
            "AND a.undone_at IS NULL AND c.field != 'updated_at' AND ((c.tbl = ? AND c.item_id = ?) OR c.item_id LIKE ?) "
            "ORDER BY c.rowid DESC",                    # #197: a stamp is never the later change: a field row always comes with it
            (rowid, table, key, key + "|%")):
        if apply_id not in skip and row not in gone and not str(via).startswith(REVERT_VIA):
            return apply_id
    return None


def referred_to(con, key):
    """(table, the referring row's key) where an item is named by another row (a milestone on an action, a link, a label, a
    decision it replaces, a use case), or None."""
    for table, col in REVERT_REFS:
        if col in columns(con, table):
            rows = con.execute(f"SELECT * FROM {_table(table)} WHERE {col} = ?", (key,)).fetchall()
            r = next((x for x in rows if not (table == "use_case_milestones" and x["removed_at"])), None)      # a link taken off is not a reference
            if r:
                return table, key_of(table, r)
    if GANTT_ID.fullmatch(str(key)):          # row 926: a Gantt line another line depends on (a comma list, so it is read, not matched)
        for r in con.execute("SELECT id, depends FROM gantt_lines WHERE depends LIKE ? ORDER BY id", (f"%{key}%",)):
            if key in gantt_list(r["depends"]):
                return "gantt_lines", r["id"]
    return None


def why_not(con, r, reverted, done_ids, undoing_a_revert):
    """Why a change_log row can't be put back at all, or None."""
    if r["tbl"] not in TABLES and r["tbl"] not in SETTINGS_TABLES:
        return "can't be undone"
    if not undoing_a_revert and r["rowid"] in reverted:
        return "already undone"
    if r["rowid"] in done_ids:
        return "already undone"
    if r["field"] in ("note", "updated_at") or (r["field"] != REMOVED and r["field"] not in columns(con, r["tbl"])):
        return "history only; nothing to put back"
    if r["op"] == OP_MADE and r["tbl"] == "glance_tiles" and r["via"] == SEED_VIA:      # clark (#45): the starting tiles: kept, not a skip
        return "history only; nothing to put back"
    if r["op"] == OP_MADE and r["tbl"] not in REVERT_CREATED:
        return "a new " + r["tbl"].rstrip("s") + " can't be removed by an undo"
    if r["op"] == OP_MADE and r["tbl"] == "report_sections" and con.execute(     # clark (#65): the sections a new project was made with
            "SELECT 1 FROM change_log WHERE apply_id = ? AND tbl = 'projects' AND op = 'insert' AND item_id = ? LIMIT 1",
            (r["apply_id"], str(r["item_id"]).split("-S-")[0])).fetchone():    # go with it: it stays, so they do (never half)
        return "a new project's sections can't be removed by an undo"
    if r["op"] == OP_MADE and r["via"] == SEED_VIA:           # an old project's starting sections: left alone, and not worth a line
        return "history only; nothing to put back"
    return None


def revert_plan(con, rows, step, undoing_a_revert):
    """Put back `rows` (one step's change_log rows) inside the caller's transaction. Returns (done, skipped)."""
    reverted = reverted_rowids(con)
    done, skipped, done_ids, groups = [], [], set(), {}
    for r in sorted(rows, key=lambda x: x["rowid"], reverse=True):     # newest first, so two changes to one field go back in turn
        why = why_not(con, r, reverted, done_ids, undoing_a_revert)
        if why:
            if why != "history only; nothing to put back":
                skipped.append({"rowid": r["rowid"], "ref": r["item_id"], "field": r["field"], "why": why, "by_step": None})
            continue
        groups.setdefault((r["apply_id"], r["tbl"], r["item_id"]), []).append(r)
    for (apply_id, table, key), rows_ in sorted(groups.items(), key=lambda kv: -max(x["rowid"] for x in kv[1])):
        con.execute("SAVEPOINT revert_item")
        try:
            got = revert_group(con, apply_id, table, key, sorted(rows_, key=lambda x: x["rowid"]), step)
        except (Invalid, sqlite3.IntegrityError) as e:          # clark: + a database rule, said plainly
            con.execute("ROLLBACK TO revert_item")
            if step.peek_apply_id() is not None and not con.execute(
                    "SELECT 1 FROM applies WHERE apply_id = ?", (step.peek_apply_id(),)).fetchone():
                step.forget_apply_id()                  # the rollback took this step's row: the next group makes a new one
            why = str(e) if isinstance(e, Invalid) else "other data depends on it: left as it is"
            got = [], [{"rowid": x["rowid"], "ref": key, "field": x["field"], "why": why, "by_step": None} for x in rows_]
        con.execute("RELEASE revert_item")
        done += got[0]
        skipped += got[1]
        done_ids |= {d["rowid"] for d in got[0]}
    return done, skipped


def _link_end_gone(con, old):
    """Item 658: whether either work item a removed link joined is not in the project now."""
    for end in (old.get("from_item"), old.get("to_item")):
        if end and not any(fetch(con, t, end) is not None for t in DELETABLE_ITEMS):
            return True
    return False


def _return_links(con, step, key, undoing):
    """Item 658: an item came back by Undo: put back each link to it that its own delete (or the delete of the item at the other end)
    took away while the other end was still gone, now that both ends are there. A link taken away by hand, or put back already, is left."""
    out = []
    for r in con.execute("SELECT rowid, * FROM change_log WHERE tbl = 'links' AND field = ? ORDER BY rowid", (REMOVED,)).fetchall():
        old = json.loads(r["old_value"])
        if key not in (old.get("from_item"), old.get("to_item")) or _link_end_gone(con, old):
            continue
        if r["apply_id"] == undoing:
            continue                                               # the step being undone puts its own links back itself
        lk = r["item_id"]
        if fetch(con, "links", lk) is not None:
            continue
        if con.execute("SELECT 1 FROM change_log WHERE tbl = 'links' AND item_id = ? AND rowid > ?", (lk, r["rowid"])).fetchone():
            continue                                               # the link was put back, or taken away again, since
        if not con.execute("SELECT 1 FROM change_log WHERE apply_id = ? AND field = ? AND tbl IN ('actions', 'raid', 'decisions', 'milestones', 'use_cases')",
                           (r["apply_id"], REMOVED)).fetchone():
            continue                                               # not removed by a delete of an item
        back = {k: v for k, v in old.items() if k in columns(con, "links") and v is not None}
        check_row(con, "links", dict(back), set(back))
        _insert_sql(con, "links", back)
        for f, v in back.items():
            log(con, step, "links", lk, f, None, v, OP_MADE, undoes=r["rowid"])
        out.append({"rowid": r["rowid"], "ref": lk, "field": REMOVED, "change": "put back"})
    return out


def _revert_entry(key, r, **k):
    return {"rowid": r["rowid"], "ref": key, "field": r["field"], **k}


def _revert_created(con, apply_id, table, key, rows_, step):
    """The step created the row: remove it, only if untouched since. Returns (done, skipped)."""
    made = con.execute("SELECT rowid, * FROM change_log WHERE apply_id = ? AND tbl = ? AND item_id = ? AND op = 'insert' "
                       "ORDER BY rowid", (apply_id, table, key)).fetchall()
    whole = con.execute("SELECT rowid, * FROM change_log WHERE apply_id = ? AND tbl = ? AND item_id = ? ORDER BY rowid",
                        (apply_id, table, key)).fetchall()
    final = list({c["field"]: c for c in whole}.values())      # the step's last word on each field: a row made and then
    #                                                            changed (or deleted) in the same step still goes back whole
    later = changed_after(con, whole[-1]["rowid"], table, key, skip=(apply_id, step.peek_apply_id()))
    if not holds(con, table, key, final) or later:
        return [], [_revert_entry(key, rows_[0], field=None, why="has changed since: left as it is", by_step=later)]
    if final[-1]["field"] == REMOVED:                          # made and deleted in this one step: nothing is there to remove
        return [_revert_entry(key, r, change="removed") for r in rows_], []
    ref = referred_to(con, key)
    if ref:
        return [], [_revert_entry(key, rows_[0], field=None, by_step=None,
                          why=f"something refers to it now ({_REF_WORDS.get(ref[0], ref[0])} {ref[1]}): left as it is")]
    current = fetch(con, table, key)
    if table == "milestones":                          # a link taken off is kept, marked removed; it must go before the row it names
        con.execute("DELETE FROM use_case_milestones WHERE milestone = ? AND removed_at IS NOT NULL", (key,))
    elif table == "use_cases":
        con.execute("DELETE FROM use_case_milestones WHERE use_case = ? AND removed_at IS NOT NULL", (key,))
    con.execute(f"DELETE FROM {_table(table)} WHERE {where_key(table)}", key_values(table, key))
    log(con, step, table, key, REMOVED, json.dumps(dict(current), ensure_ascii=False), None, "update",
        undoes=made[0]["rowid"])
    return [_revert_entry(key, r, change="removed") for r in rows_], []


def _revert_removed(con, table, key, rows_, step, apply_id, removed):
    """The step deleted a link, a label or an item: put it back while it is still gone. Returns (done, skipped)."""
    r = removed[0]
    if fetch(con, table, key) is not None:
        return [], [_revert_entry(key, x, why="is back already: left as it is", by_step=None) for x in rows_]
    old = json.loads(r["old_value"])
    if table == "links" and _link_end_gone(con, old):          # item 658: the other end of the link is still deleted; the link comes back
        return [], []                                          # with that item's own Undo (_return_links), so nothing is lost
    back = {k: v for k, v in old.items() if k in columns(con, table) and v is not None}
    before = {}                                    # #197: a field the step changed before the delete goes back to its first old value
    for x in rows_:
        if x["rowid"] < r["rowid"] and x["field"] in columns(con, table) and x["field"] not in before:
            before[x["field"]] = x["old_value"]
    back.update(_typed(con, table, before))       # a first old value of NULL is put back as NULL, never the column's default
    check_row(con, table, dict(back), set(back) | ({UNDOING} if table == "report_sections" else set()))   # item 1194: a section deleted with an old entry comes back whole
    _insert_sql(con, table, back)
    for f, v in back.items():
        log(con, step, table, key, f, None, v, OP_MADE, undoes=r["rowid"])
    out = [_revert_entry(key, x, change="put back") for x in rows_]
    if table in DELETABLE_ITEMS:
        out += _return_links(con, step, key, apply_id)
    return out, []


def _revert_judge_fields(con, table, key, rows_, row, step, skipped):
    """Each field the step changed: put back to its first old value unless it has changed since (then named in `skipped`).
    Returns (by_field, changes, undoes)."""
    changes, undoes = {}, {}
    by_field = {}                                     # a field changed twice in one step: judged by its last value, put back
    for r in rows_:                                   # to its first old value (the whole-step Undo)
        by_field.setdefault(r["field"], []).append(r)
    for f, rs in sorted(by_field.items(), key=lambda kv: kv[0] == "owner_id"):     # #620: the link is judged after its owner text
        if text(row[f]) != rs[-1]["new_value"]:
            skipped.append(_revert_entry(key, rs[-1], why="has changed since: left as it is",
                                 by_step=changed_after(con, rs[-1]["rowid"], table, key, skip=(step.peek_apply_id(),))))
        elif f == "owner_id" and any(x["field"] == OWNER_TEXT.get(table) and x["why"].startswith("has changed since") for x in skipped):
            gone = next(x for x in skipped if x["field"] == OWNER_TEXT[table])     # #620: an owner_id rides with its owner text. When the
            skipped.append(_revert_entry(key, rs[-1], why=gone["why"], by_step=gone["by_step"]))     # name was changed since, the link stays beside it and is
        else:                                                                       # never put back alone (the old link beside a new name)
            changes[f] = rs[0]["old_value"]
            undoes[f] = rs[-1]["rowid"]
    return by_field, changes, undoes


def _revert_health_reason(con, apply_id, table, key, row, changes, undoes, by_field):
    """A project's health change takes its reason back too, or leaves the reason as it stands."""
    if table == "projects" and "health" in changes and "health_reason" not in changes:    # a health change takes its reason back too
        hr = con.execute("SELECT rowid, * FROM change_log WHERE apply_id = ? AND tbl = 'projects' AND item_id = ? "
                         "AND field = 'health_reason' AND op = 'update' ORDER BY rowid", (apply_id, key)).fetchall()
        if hr and text(row["health_reason"]) == hr[-1]["new_value"]:
            changes["health_reason"] = hr[0]["old_value"]
            undoes["health_reason"] = hr[-1]["rowid"]
            by_field["health_reason"] = [dict(x) for x in hr]
    if table == "projects" and "health" in changes and "health_reason" not in changes:
        changes["health_reason"] = row["health_reason"]       # the pick kept the reason as it stood: put it back as it stands (no change)


def _revert_changed(con, apply_id, table, key, rows_, step):
    """The step changed fields of a row that is still there: put each back unless it has changed since. Returns (done, skipped)."""
    done, skipped = [], []
    row = fetch(con, table, key)
    if row is None:
        return [], [_revert_entry(key, rows_[0], field=None, why="no longer exists", by_step=None)]
    if "archived" in row.keys() and row["archived"] and not any(r["field"] == "archived" for r in rows_):
        raise Invalid(f"{key} is archived. Restore it first.")        # #126: an older step's edit is not put back onto an archived row
    by_field, changes, undoes = _revert_judge_fields(con, table, key, rows_, row, step, skipped)
    _revert_health_reason(con, apply_id, table, key, row, changes, undoes, by_field)
    if not changes:
        return done, skipped
    write_item(con, {"table": table, "op": "update", "id": key, "changes": _typed(con, table, changes), "revert": True,
                     "undoes": undoes}, step)
    after = fetch(con, table, key)
    for f, rs in by_field.items():
        if f not in changes:
            continue
        if text(after[f]) == rs[0]["old_value"]:
            done.extend(_revert_entry(key, r, change="set", **{"from": r["new_value"], "to": rs[0]["old_value"]}) for r in rs)
        else:                                          # derived (a RAID priority, a closed date): it follows other fields
            skipped.append(_revert_entry(key, rs[-1], why="it follows other fields: left as it is", by_step=None))
    return done, skipped


def revert_group(con, apply_id, table, key, rows_, step):
    """One item's rows from one step (`apply_id`), put back under `step`. Returns (done, skipped)."""
    if any(r["op"] == OP_MADE for r in rows_):
        return _revert_created(con, apply_id, table, key, rows_, step)
    removed = [r for r in rows_ if r["field"] == REMOVED]
    if removed:
        return _revert_removed(con, table, key, rows_, step, apply_id, removed)
    return _revert_changed(con, apply_id, table, key, rows_, step)


_REF_WORDS = {"actions": "an action", "raid": "a RAID item", "decisions": "a decision", "links": "a link",
              "item_labels": "a label on an item",
              "use_case_milestones": "a use case and milestone link"}   # named with the referring row's key


def _typed(con, table, changes):
    """change_log holds text; give an INTEGER column its number back, so the validated update path checks the real value."""
    kinds = {r["name"]: (r["type"] or "").upper() for r in con.execute(f"PRAGMA table_info({_table(table)})")}
    out = {}
    for f, v in changes.items():
        out[f] = int(v) if v is not None and kinds.get(f) == "INTEGER" and re.fullmatch(r"-?\d+", v) else v
    return out


def rewound_copy(path, dest, until):
    """#349: a copy of clark.db at `dest` (a new file in a temporary folder of the caller's) as it stood just before `until`
    ('YYYY-MM-DD HH:MM:SS', UTC, as change_log writes it), for the Dashboard as at a day (as_at.py). Read only as far as clark.db
    goes: it is read on a read-only connection and copied with SQLite's backup; every write below is to the copy. In the copy,
    every change_log row at or after `until` is undone, newest first: a changed field gets its old value back, a row made since is
    taken out, and a row deleted since is put back from the copy of it the log keeps (REMOVED). Then the log, its events and its steps
    from `until` on are dropped from the copy, so a reader of history (freshness) sees it as it was. A change the copy will not take
    back (a built-in label's guard, a value an older rule allowed) is left as it is now."""
    src = connect(path, readonly=True)
    try:
        out = sqlite3.connect(str(dest), isolation_level=None)
        try:
            src.backup(out)
        finally:
            out.close()
    finally:
        src.close()
    con = sqlite3.connect(str(dest), isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA foreign_keys = OFF")          # in the copy only: a row comes back before the row it refers to does
        con.execute("BEGIN")
        have = {}
        for r in con.execute("SELECT rowid, tbl, item_id, field, old_value, op FROM change_log WHERE at >= ? ORDER BY rowid DESC",
                             (until,)).fetchall():
            table, key, f = r["tbl"], r["item_id"], r["field"]
            if table not in TABLES or len(key_values(table, key)) != len(KEYS[table]):
                continue
            cols = have.setdefault(table, set(columns(con, table)))
            try:
                if f == REMOVED:                          # deleted since: put back as the log kept it
                    row = {k: v for k, v in json.loads(r["old_value"] or "{}").items() if k in cols}
                    if row and fetch(con, table, key) is None:
                        _insert_sql(con, table, row)
                elif r["op"] == OP_MADE:                  # made since: not there yet
                    con.execute(f"DELETE FROM {_table(table)} WHERE {where_key(table)}", key_values(table, key))
                elif f in cols:
                    con.execute(f"UPDATE {_table(table)} SET {f} = ? WHERE {where_key(table)}",
                                [_typed(con, table, {f: r["old_value"]})[f], *key_values(table, key)])
            except (sqlite3.DatabaseError, ValueError):
                continue
        con.execute("DELETE FROM item_events WHERE at >= ?", (until,))
        con.execute("DELETE FROM change_log WHERE at >= ?", (until,))
        con.execute("DELETE FROM applies WHERE at >= ?", (until,))
        con.execute("COMMIT")
    finally:
        con.close()


# ── The store ─────────────────────────────────────────────────────────────────

def connect(path, readonly=False, existing=False):
    """A connection to clark.db: rows by column name, foreign keys on, autocommit (a Step uses BEGIN IMMEDIATE).
    clark: WAL and a busy timeout, because the server and an import may write at once. `existing` opens a file that is there
    without the power to make it: a file that has moved away is refused instead of being made again."""
    if readonly:
        con = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, isolation_level=None,
                              check_same_thread=False)
    elif existing:
        con = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=rw", uri=True, isolation_level=None)
    else:
        con = sqlite3.connect(str(path), isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 5000")
    if not readonly:
        con.execute("PRAGMA journal_mode = WAL")
    return con


MIGRATE_DISK = ("The database could not be updated. Nothing was changed. Your data is as it was. "
                "Check that the folder has space and you can save files there, then restart clark and try again.")
MIGRATE_BUSY = ("The database could not be updated because it is in use by another program. Nothing was changed. "
                "Your data is as it was. Close the other program, or wait a moment, and try again.")
MIGRATE_FAILED = ("The database could not be updated. Nothing was changed. Your data is as it was. Try again; if it keeps "
                  "happening, ask the clark team for help and tell them the name of the data file.")
MIGRATE_INCONSISTENT = ("The database could not be updated because some of its records no longer match each other. Nothing was "
                        "changed. Your data is as it was. Ask the clark team for help, and tell them the name of the data file.")


MIGRATE_PART_WAY = ("The database could not be updated, and it may have been left part way. The copy taken before the update "
                    "is in the backups folder. Ask the clark team for help, and tell them the name of the data file.")
NEWER_DATA = "This data needs a newer clark. Nothing was changed. Install the latest clark, then try again."
# The same refusal as said by the check run before the server starts in Docker, where the fix is a folder, not an install.
# NEWER_DATA stays as it is for the Mac (tests pin it).
NEWER_FOLDER = "This data needs a newer clark. Start from the newer clark folder. Nothing was changed."

# The lowest SQLite the migration code is written for. Stated, not enforced at run time; a test checks the steps use nothing newer.
MIN_SQLITE = (3, 24, 0)


# How every plain refusal of an update begins (MIGRATE_FAILED, the safety-copy refusals from backup.refusal, the plan's refusals,
# a newer file): the server shows these sentences as they are instead of "clark can't read its data".
MIGRATE_REFUSAL_STARTS = ("The database could not be updated", "This copy of clark cannot bring the database",
                          "The database has a version clark does not know", "This data needs a newer clark")


def data_version(path):
    """The schema version written in the data file at `path`, read and nothing else (a read-only connection: no step, no copy,
    no migration, no table made), or None when there is no file. Raises Invalid when the file is not a clark database or has no
    usable version. Before the try: Path.is_file and stat (an OSError on an unreadable folder is left to the caller, which says it in words)."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        return None
    con = None
    try:
        con = connect(path, readonly=True)
        row = con.execute("SELECT v FROM meta WHERE k = 'schema_version'").fetchone()
    except sqlite3.OperationalError as e:        # a lock, or a read-only folder with no room for the -shm file: not a damaged file
        if "locked" in str(e) or "busy" in str(e):
            raise Invalid(_busy(e)) from e
        raise Invalid(f"{path.name} is not a database clark can read. Choose another file, or restore a backup.") from e
    except sqlite3.DatabaseError as e:           # a file that isn't a database, a database with no meta table, or one that can't be read
        raise Invalid(f"{path.name} is not a database clark can read. Choose another file, or restore a backup.") from e
    finally:
        if con is not None:
            con.close()
    if row is None or not str(row[0]).isdigit():
        raise Invalid(f"{path.name} is a clark database with no usable version. It may be damaged.")
    return int(row[0])


def bring_up_to_date(con, path, onedrive_roots=None):
    """The one way an existing file is brought to SCHEMA_VERSION, so no caller can migrate without the safety copy. In order: the
    file's version is read (a newer one is refused with NEWER_DATA, and nothing is changed or copied); the plan is checked (a gap
    or a missing step is refused before anything is copied); a safety copy is taken in backup.make's own `migrate` family (if it
    cannot be made, nothing runs); then `migrate` runs every step in one transaction. Any failure leaves the file as it was and
    is said in plain words. Returns the path of the safety copy, or None when the file was already up to date."""
    from clark import backup
    path = Path(path)
    row = con.execute("SELECT v FROM meta WHERE k = 'schema_version'").fetchone()
    if row is None or not str(row[0]).isdigit():
        raise Invalid(f"{path.name} is a clark database with no usable version. It may be damaged.")
    version = int(row[0])
    if version > SCHEMA_VERSION:
        raise Invalid(NEWER_DATA)
    if version == SCHEMA_VERSION:
        return None
    migration_plan(version)
    copy = backup.make(path, path.parent / "backups", onedrive_roots, "migrate")
    try:
        migrate(con)
    except Invalid:
        raise
    except sqlite3.OperationalError as e:
        raise Invalid(_migrate_words(e)) from e               # busy, a disk or file that can't be written, or neither
    except sqlite3.IntegrityError as e:                       # a foreign key or a CHECK: the records, not the space
        raise Invalid(MIGRATE_INCONSISTENT) from e
    except Exception as e:                # any other fault in a step: rolled back by migrate, said in plain words
        raise Invalid(MIGRATE_FAILED) from e
    return copy


def open_store(path, onedrive_roots=None):
    """The store at `path` (clark.db), made from schema.sql if it is new. Refuses a folder inside OneDrive and a database made by
    a newer clark."""
    path = Path(path)
    platform.check_data_dir(path.parent, onedrive_roots)
    from clark import backup
    backup.finish_restore(path)          # a restore that stopped half-way is finished (or refused) before a new database could be made
    existing = path.exists() or path.with_name(path.name + backup.MARKER).exists()     # looked at before the flag: a restore moving the file after this still finds it "there"
    if backup.restoring(path):           # one place for every "a restore is running" test made before connecting
        raise Invalid(backup.RESTORE_BUSY)
    try:
        con = connect(path, existing=existing)     # a file that is there is opened without the power to make it
    except sqlite3.OperationalError as e:     # a folder or file that can't be written to, or a lock: said in clark's words
        if backup.restoring(path):          # the file moved away between the check and the connect: a restore has begun
            raise Invalid(backup.RESTORE_BUSY) from e
        raise Invalid(_busy(e)) from e
    except sqlite3.DatabaseError as e:        # a file that isn't a database fails on the first pragma
        raise Invalid(f"{path.name} is not a database clark can read. Choose another file, or restore a backup.") from e
    try:
        if backup.restoring(path):          # a restore began after the check above: build nothing in a file it is about to move
            raise Invalid(backup.RESTORE_BUSY)
        have = con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta'").fetchone()
        if not have:
            if con.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]:
                raise Invalid(f"{path.name} is a database, but not one clark made. Choose another file.")
            con.execute("BEGIN IMMEDIATE")
            try:
                for statement in _statements(SCHEMA.read_text(encoding="utf-8")):
                    con.execute(statement)
                for k, v in (("schema_version", str(SCHEMA_VERSION)), ("created_at", now()), ("device", uuid.uuid4().hex),
                             ("db_id", uuid.uuid4().hex), ("role", "owner")):
                    con.execute("INSERT INTO meta (k, v) VALUES (?, ?)", (k, v))
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise
        copy = bring_up_to_date(con, path, onedrive_roots)
        try:
            ensure_settings_row(con)          # row 1628: a file at the current version with no row id 1 (step 39 does not run on it) gets it on open
        except sqlite3.Error:
            pass                              # a file opened without the power to write: settings_ready() stays false, as before
        store = Store(con, path, onedrive_roots)
        store.migration_backup = copy
        return store
    except sqlite3.OperationalError as e:
        con.close()
        raise Invalid(_busy(e)) from e
    except sqlite3.DatabaseError as e:
        con.close()
        raise Invalid(f"{path.name} is not a database clark can read. Choose another file, or restore a backup.") from e
    except Invalid:
        con.close()
        raise


def _table_statements():
    """The CREATE TABLE IF NOT EXISTS statements of schema_v2.sql (frozen: a later version never changes what version 2 makes), for
    migrate_to_2."""
    out = []
    for statement in _statements(SCHEMA_V2.read_text(encoding="utf-8")):
        code = "\n".join(line for line in statement.splitlines() if not line.strip().startswith("--")).strip()
        if code.upper().startswith("CREATE TABLE IF NOT EXISTS"):
            out.append(statement)
    return out


def _add_documents_archived(con):
    """The documents table's archived column, if it is not there yet (a half-applied copy is safe)."""
    if "archived" not in columns(con, "documents"):
        con.execute("ALTER TABLE documents ADD COLUMN archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1))")


def _item_events_allow_board(con):
    """item_events.place gains 'board' (#126). SQLite cannot change a CHECK in place, so the table is made again from schema_v2.sql's
    own statement, the rows are copied with their ids, the sequence is kept and the indexes are made again. Only when the table's
    own definition does not name 'board' yet, so a second run (or a new database) does nothing. Inside the caller's transaction."""
    have = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'item_events'").fetchone()
    if have is None or "'board'" in have[0]:
        return
    statement = next(st for st in _table_statements() if "CREATE TABLE IF NOT EXISTS item_events (" in st)
    seq = con.execute("SELECT seq FROM sqlite_sequence WHERE name = 'item_events'").fetchone()
    con.execute(statement.replace("CREATE TABLE IF NOT EXISTS item_events (", "CREATE TABLE item_events_v2 (", 1))
    con.execute("INSERT INTO item_events_v2 (event_id, at, apply_id, item_id, change, kind, route, place, origin, actor, src_ref, undoes) "
                "SELECT event_id, at, apply_id, item_id, change, kind, route, place, origin, actor, src_ref, undoes FROM item_events")
    con.execute("DROP TABLE item_events")
    con.execute("ALTER TABLE item_events_v2 RENAME TO item_events")
    if seq is not None:
        con.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = 'item_events'", (seq[0],))
    con.execute("CREATE INDEX IF NOT EXISTS item_events_item ON item_events(item_id)")
    con.execute("CREATE INDEX IF NOT EXISTS item_events_change ON item_events(change)")


def migrate_to_2(con):
    """Schema version 1 to 2 (#126): the idempotent CREATE TABLE IF NOT EXISTS statements (a version-1 file made before the report
    tables had no version bump may lack them), then documents.archived, then item_events accepting 'board'. Runs inside the
    caller's transaction and does not touch the version (the runner does)."""
    for statement in _table_statements():
        con.execute(statement)
    _add_documents_archived(con)
    _item_events_allow_board(con)


def _item_events_allow_word(con):
    """item_events.route gains 'word' (#48). SQLite cannot change a CHECK in place, so the table is made again from schema.sql's own
    definition (so an upgraded file matches a new one), the rows are copied across with their numbers, the sequence is kept and the
    indexes are made again. Only when the table's own definition does not name 'word' yet, so a second run (or a new database)
    does nothing. Inside the caller's transaction. (schema.sql is read here because it is still version 3's item_events; when a later
    version changes item_events, version 3's text must be frozen first, as schema_v2.sql is for version 2.)"""
    have = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'item_events'").fetchone()
    if have is None or "'word'" in have[0]:
        return
    made = None
    for statement in _statements(SCHEMA.read_text(encoding="utf-8")):
        if re.match(r"(?:\s*--[^\n]*\n|\s)*CREATE TABLE IF NOT EXISTS item_events \(", statement):
            made = re.sub(r"CREATE TABLE IF NOT EXISTS item_events \(", "CREATE TABLE item_events_3 (", statement, count=1)
    if made is None:
        raise Invalid(MIGRATE_FAILED)
    seq = con.execute("SELECT seq FROM sqlite_sequence WHERE name = 'item_events'").fetchone()
    con.execute(made)
    con.execute("INSERT INTO item_events_3 (event_id, at, apply_id, item_id, change, kind, route, place, origin, actor, src_ref, undoes) "
                "SELECT event_id, at, apply_id, item_id, change, kind, route, place, origin, actor, src_ref, undoes "
                "FROM item_events ORDER BY event_id")
    con.execute("DROP TABLE item_events")
    con.execute("ALTER TABLE item_events_3 RENAME TO item_events")
    if seq is not None:             # the renamed table keeps the counter's place: make sure it is the old one, never lower
        con.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = 'item_events'", (seq[0],))
        con.execute("INSERT INTO sqlite_sequence (name, seq) SELECT 'item_events', ? WHERE NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = 'item_events')", (seq[0],))
    con.execute("CREATE INDEX IF NOT EXISTS item_events_item ON item_events(item_id)")
    con.execute("CREATE INDEX IF NOT EXISTS item_events_change ON item_events(change)")


def migrate_to_3(con):
    """Schema version 2 to 3 (#48): item_events accepts the route 'word', which its CHECK did not allow. `publications.word` already
    exists in every version. Word takes the next free number, 3 at the time of writing: if #120 or #115 land first, this step is
    renumbered (and SCHEMA_VERSION with it). Runs inside the caller's transaction and does not touch the version (the runner does)."""
    _item_events_allow_word(con)


# The report_sections table as schema.sql makes it once a section may be of type needs or tracker, frozen here (a later change to
# schema.sql never changes what this step makes; tests/test_store_migration.py pins it to schema.sql as it is today).
REPORT_SECTIONS_WITH_CONTENT_TYPES = """CREATE TABLE IF NOT EXISTS report_sections (
  project TEXT NOT NULL REFERENCES projects(code) ON DELETE CASCADE,
  id      TEXT NOT NULL,
  type    TEXT NOT NULL CHECK (type IN ('current','glance','usecases','milestones','text','raid','actions','decisions','docs','needs','tracker')),
  title   TEXT NOT NULL,
  body    TEXT NOT NULL DEFAULT '',
  beside  INTEGER NOT NULL DEFAULT 0 CHECK (beside IN (0,1)),
  hidden  INTEGER NOT NULL DEFAULT 0 CHECK (hidden IN (0,1)),
  sort_order INTEGER NOT NULL,
  PRIMARY KEY (project, id)
)"""


def _report_sections_allow_content_types(con):
    """report_sections.type gains 'needs' and 'tracker'. SQLite cannot change a CHECK in place, so the table is made again from the
    frozen text above and the rows are copied in their order (nothing references this table, it has no trigger or index, and its
    one outgoing key is kept). Only when the table's own definition does not name 'needs' yet, so a second run (or a new database)
    does nothing. Inside the caller's transaction."""
    have = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'report_sections'").fetchone()
    if have is None:
        con.execute(REPORT_SECTIONS_WITH_CONTENT_TYPES)
        return
    if "'needs'" in have[0]:
        return
    con.execute(REPORT_SECTIONS_WITH_CONTENT_TYPES.replace("CREATE TABLE IF NOT EXISTS report_sections (", "CREATE TABLE report_sections_content (", 1))
    con.execute("INSERT INTO report_sections_content (project, id, type, title, body, beside, hidden, sort_order) "
                "SELECT project, id, type, title, body, beside, hidden, sort_order FROM report_sections ORDER BY rowid")
    con.execute("DROP TABLE report_sections")
    con.execute("ALTER TABLE report_sections_content RENAME TO report_sections")


def migrate_section_bodies(con):
    """A section may be of type needs or tracker (the shared base for #121 and #189): report_sections is made again with the wider
    type CHECK. Its own step and its own number (SCHEMA_VERSION: renumber at merge, the order is ruled by the Head); it touches no
    other table. Runs inside the caller's transaction and does not touch the version (the runner does)."""
    _report_sections_allow_content_types(con)


def migrate_settings(con):
    """The settings step (#47): the app_settings table with its one row (ask_enabled, on). The statements are schema_v6.sql's, so
    a second run changes nothing: the table and the row are made only if missing. It changes no existing value. Runs inside the
    caller's transaction and does not touch the version (the runner does). It is step 6 in MIGRATIONS."""
    for statement in _statements(SCHEMA_V6.read_text(encoding="utf-8")):
        con.execute(statement)


# The tables of the "I sent it" record (#50, step 7), frozen here: a later change to schema.sql must not change what this step
# builds (tests/test_store_email_sent.py pins it to what schema.sql creates today).
EMAIL_SENT_DDL = (
    """CREATE TABLE IF NOT EXISTS email_sent (
  seq     INTEGER PRIMARY KEY AUTOINCREMENT,
  project TEXT NOT NULL REFERENCES projects(code),
  at      TEXT NOT NULL DEFAULT (datetime('now')),
  day     TEXT NOT NULL CHECK (day GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  mode    TEXT NOT NULL CHECK (mode IN ('update_request','chase','decision')),
  by_user TEXT NOT NULL
);""",
    """CREATE TABLE IF NOT EXISTS email_sent_items (
  seq     INTEGER NOT NULL REFERENCES email_sent(seq),
  item_id TEXT NOT NULL CHECK (length(item_id) BETWEEN 1 AND 13),
  PRIMARY KEY (seq, item_id)
);""",
    """CREATE TRIGGER IF NOT EXISTS email_sent_no_update BEFORE UPDATE ON email_sent
BEGIN SELECT RAISE(ABORT, 'a sent record is never changed'); END;""",
    """CREATE TRIGGER IF NOT EXISTS email_sent_no_delete BEFORE DELETE ON email_sent
BEGIN SELECT RAISE(ABORT, 'a sent record is never deleted'); END;""",
    """CREATE TRIGGER IF NOT EXISTS email_sent_no_replace BEFORE INSERT ON email_sent
WHEN EXISTS (SELECT 1 FROM email_sent WHERE seq = NEW.seq)
BEGIN SELECT RAISE(ABORT, 'a sent record is never replaced'); END;""",
    """CREATE TRIGGER IF NOT EXISTS email_sent_items_no_update BEFORE UPDATE ON email_sent_items
BEGIN SELECT RAISE(ABORT, 'a sent record is never changed'); END;""",
    """CREATE TRIGGER IF NOT EXISTS email_sent_items_no_delete BEFORE DELETE ON email_sent_items
BEGIN SELECT RAISE(ABORT, 'a sent record is never deleted'); END;""",
    """CREATE TRIGGER IF NOT EXISTS email_sent_items_no_replace BEFORE INSERT ON email_sent_items
WHEN EXISTS (SELECT 1 FROM email_sent_items WHERE seq = NEW.seq AND item_id = NEW.item_id)
BEGIN SELECT RAISE(ABORT, 'a sent record is never replaced'); END;""",
)


def migrate_email_sent(con):
    """Schema version 6 to 7 (#50): the two tables and the triggers of the "I sent it" record.
    Every statement is IF NOT EXISTS, so a half-applied copy is safe. It touches no other table (item_events is not rebuilt, so every route and place a file allows stays). Runs inside the caller's transaction and does not touch the version (the runner does)."""
    for statement in EMAIL_SENT_DDL:
        con.execute(statement)


# #123: applies.utc_offset and the wider places, step 5 (the next free number after Word's 3 and the section bodies' 4). Frozen: never
# reads schema.sql. The rebuilt item_events keeps every route and place the earlier steps allow (Word's 'word' among them), so a file
# that already holds such a row still migrates and opens.
HISTORY_VERSION = 5
VERSION_5_ITEM_EVENTS = """CREATE TABLE item_events_v5 (
  event_id   INTEGER PRIMARY KEY AUTOINCREMENT,
  at         TEXT NOT NULL,
  apply_id   INTEGER REFERENCES applies(apply_id),
  item_id    TEXT NOT NULL,
  change     INTEGER,
  kind       TEXT NOT NULL CHECK (kind IN ('change','reject')),
  route      TEXT NOT NULL CHECK (route IN ('dashboard','assistant','excel','undo','client','team','migrate','word')),
  place      TEXT CHECK (place IS NULL OR place IN ('peek','cell','bulk','menu','report','dashboard','excel','board','eye','draft','email','text','ask')),
  origin     TEXT CHECK (origin IS NULL OR origin IN ('report','sneak')),
  actor      TEXT NOT NULL CHECK (actor IN ('you','clark')),
  src_ref    TEXT CHECK (src_ref IS NULL OR (length(src_ref) <= 300 AND instr(src_ref, char(10)) = 0)),
  undoes     INTEGER REFERENCES item_events(event_id)
)"""
VERSION_5_NEW_WORDS = ("'word'", "'eye'", "'draft'", "'email'", "'text'", "'ask'")     # the table is made again unless its definition names all of these


def migrate_to_history(con):
    """Schema version 4 to 5 (#123): applies.utc_offset (NULL on every old row: the zone was not recorded, and +00:00 would claim
    UTC), and item_events made again with the wider places, ids kept, sequence kept, both indexes made again. Each part is skipped
    when it is already done. Inside the caller's transaction; the runner writes the version."""
    if "utc_offset" not in [r[1] for r in con.execute("PRAGMA table_info(applies)")]:
        con.execute("ALTER TABLE applies ADD COLUMN utc_offset TEXT CHECK (utc_offset IS NULL OR "
                    "(length(utc_offset) = 6 AND utc_offset GLOB '[+-][0-9][0-9]:[0-9][0-9]' AND substr(utc_offset, 2, 2) <= '14' "
                    "AND substr(utc_offset, 5, 2) IN ('00','15','30','45') AND (substr(utc_offset, 2, 2) < '14' OR substr(utc_offset, 5, 2) = '00') "
                    "AND utc_offset <> '-00:00'))")
    have = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'item_events'").fetchone()
    if have is not None and not all(w in have[0] for w in VERSION_5_NEW_WORDS):
        seq = con.execute("SELECT seq FROM sqlite_sequence WHERE name = 'item_events'").fetchone()
        con.execute(VERSION_5_ITEM_EVENTS)
        con.execute("INSERT INTO item_events_v5 (event_id, at, apply_id, item_id, change, kind, route, place, origin, actor, src_ref, undoes) "
                    "SELECT event_id, at, apply_id, item_id, change, kind, route, place, origin, actor, src_ref, undoes FROM item_events ORDER BY event_id")
        con.execute("DROP TABLE item_events")
        con.execute("ALTER TABLE item_events_v5 RENAME TO item_events")
        if seq is not None:
            con.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = 'item_events'", (seq[0],))
            con.execute("INSERT INTO sqlite_sequence (name, seq) SELECT 'item_events', ? WHERE NOT EXISTS (SELECT 1 FROM sqlite_sequence WHERE name = 'item_events')", (seq[0],))
    con.execute("CREATE INDEX IF NOT EXISTS item_events_item ON item_events(item_id)")
    con.execute("CREATE INDEX IF NOT EXISTS item_events_change ON item_events(change)")


# #96: the eighteen section template types. The report_sections table as schema.sql makes it once a section may be of any of them,
# frozen here (a later change to schema.sql never changes what this step makes; tests/test_store_section_templates_migration.py
# pins it to schema.sql as it is today). It keeps every type the earlier steps allow, so a file that holds a needs or tracker
# section still migrates and opens.
REPORT_SECTIONS_WITH_TEMPLATE_TYPES = """CREATE TABLE IF NOT EXISTS report_sections (
  project TEXT NOT NULL REFERENCES projects(code) ON DELETE CASCADE,
  id      TEXT NOT NULL,
  type    TEXT NOT NULL CHECK (type IN ('current','glance','usecases','milestones','text','raid','actions','decisions','docs','needs','tracker',
                                         'textimage','headline','figures4','figures3','gallery','table','doclinks','linkcard','raid3','raid4',
                                         'workitems','callout','imagecap','quote','contacts','checklist','keydates','onedoc')),
  title   TEXT NOT NULL,
  body    TEXT NOT NULL DEFAULT '',
  beside  INTEGER NOT NULL DEFAULT 0 CHECK (beside IN (0,1)),
  hidden  INTEGER NOT NULL DEFAULT 0 CHECK (hidden IN (0,1)),
  sort_order INTEGER NOT NULL,
  PRIMARY KEY (project, id)
)"""
TEMPLATE_TYPE_WORDS = ("'textimage'", "'headline'", "'figures4'", "'figures3'", "'gallery'", "'table'", "'doclinks'", "'linkcard'",
                       "'raid3'", "'raid4'", "'workitems'", "'callout'", "'imagecap'", "'quote'", "'contacts'", "'checklist'",
                       "'keydates'", "'onedoc'")     # the table is made again unless its definition names all of these


def _report_sections_allow_template_types(con):
    """report_sections.type gains the eighteen section template types (#96). Made again from the frozen text above, the rows copied in
    their order, exactly as the needs and tracker step does (nothing references this table, it has no trigger or index, and its
    one outgoing key is kept). Only when the table's own definition does not name every template type yet, so a second run (or a
    new database) does nothing. Inside the caller's transaction."""
    have = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'report_sections'").fetchone()
    if have is None:
        con.execute(REPORT_SECTIONS_WITH_TEMPLATE_TYPES)
        return
    if all(w in have[0] for w in TEMPLATE_TYPE_WORDS):
        return
    con.execute(REPORT_SECTIONS_WITH_TEMPLATE_TYPES.replace("CREATE TABLE IF NOT EXISTS report_sections (", "CREATE TABLE report_sections_templates (", 1))
    con.execute("INSERT INTO report_sections_templates (project, id, type, title, body, beside, hidden, sort_order) "
                "SELECT project, id, type, title, body, beside, hidden, sort_order FROM report_sections ORDER BY rowid")
    con.execute("DROP TABLE report_sections")
    con.execute("ALTER TABLE report_sections_templates RENAME TO report_sections")


def migrate_section_templates(con):
    """A section may be of any of the eighteen section template types (#96, the registry change that lands first): report_sections
    is made again with the wider type CHECK. Its own step, number 8 (see SCHEMA_VERSION and MIGRATIONS); it touches no other
    table. Runs inside the caller's transaction and does not touch the version (the runner does)."""
    _report_sections_allow_template_types(con)


OWNER_ID_TABLES = ("actions", "raid", "milestones", "workstreams", "decisions")     # #115: each gets owner_id, beside its free-text owner (workstreams.lead, decisions.made_by)


def migrate_people(con):
    """The people step (#115): the people table (schema_v9.sql, idempotent) first, then an optional link column beside each of the
    five free-text owner columns (a column with a default of NULL is allowed in SQLite, and the table exists before the columns
    point at it). It creates no people and sets every link to NULL: the owner text keeps working exactly as before, and linking
    is a later, deliberate step. Runs inside the caller's transaction and does not touch the version (the runner does). It is step 9 in
    MIGRATIONS."""
    for statement in _statements(SCHEMA_V9.read_text(encoding="utf-8")):
        con.execute(statement)
    for table in OWNER_ID_TABLES:
        if "owner_id" not in columns(con, table):
            con.execute(f"ALTER TABLE {_table(table)} ADD COLUMN owner_id TEXT REFERENCES people(id)")


# `publications` as schema.sql makes it once each publication has its number (#120, step 10), frozen here: a later change to schema.sql
# must not change what this step builds (tests/test_publication_numbers.py pins it to what schema.sql creates today).
PUBLICATIONS_NUMBERED = """CREATE TABLE publications_v10 (
  seq         INTEGER PRIMARY KEY AUTOINCREMENT,
  project     TEXT NOT NULL REFERENCES projects(code),
  at          TEXT NOT NULL DEFAULT (datetime('now')),
  week_ending TEXT,
  local_path  TEXT NOT NULL,
  client_path TEXT,
  word        INTEGER NOT NULL DEFAULT 0 CHECK (word IN (0,1)),
  file_sha256 TEXT NOT NULL,
  checks      TEXT NOT NULL CHECK (checks IN ('passed','not needed')),
  by_user     TEXT NOT NULL,
  number      INTEGER NOT NULL CHECK (number >= 1),
  UNIQUE (project, number)
)"""
PUBLICATION_TRIGGERS = (
    """CREATE TRIGGER IF NOT EXISTS publications_no_delete BEFORE DELETE ON publications
BEGIN SELECT RAISE(ABORT, 'a publication is never deleted'); END;""",
    """CREATE TRIGGER IF NOT EXISTS publications_number_fixed BEFORE UPDATE OF seq, at, week_ending, local_path, client_path, checks, number, project, word, file_sha256, by_user ON publications
BEGIN SELECT RAISE(ABORT, 'a publication''s number, project, kind, file, date, week, checks and publisher never change'); END;""",
    """CREATE TRIGGER IF NOT EXISTS publications_never_replaced BEFORE INSERT ON publications
WHEN EXISTS (SELECT 1 FROM publications WHERE (project = NEW.project AND number = NEW.number AND word = NEW.word) OR seq = NEW.seq)
BEGIN SELECT RAISE(ABORT, 'a publication is never replaced'); END;""",
)


def migrate_publication_numbers(con):
    """Schema version 9 to 10 (#120): every publication gets its number, 1, 2, 3 ... within its project in the order they were made
    (`at`, then `seq`), whatever their kind, so a Word copy keeps its place in the one counter. `publications` is made again with the
    column (SQLite cannot add a NOT NULL column with no default), the rows copied with their seq (and so the sequence) kept, and the
    three triggers made. No window function is used (no SQLite minimum is stated). Skipped when the table already has the column,
    so a second run (or a new database) changes nothing but makes any missing trigger. Runs inside the caller's transaction and does
    not touch the version (the runner does)."""
    if "number" not in [r[1] for r in con.execute("PRAGMA table_info(publications)")]:
        con.execute(PUBLICATIONS_NUMBERED)
        con.execute(
            "INSERT INTO publications_v10 (seq, project, at, week_ending, local_path, client_path, word, file_sha256, checks, by_user, number) "
            "SELECT p.seq, p.project, p.at, p.week_ending, p.local_path, p.client_path, p.word, p.file_sha256, p.checks, p.by_user, "
            "(SELECT count(*) FROM publications q WHERE q.project = p.project AND (q.at < p.at OR (q.at = p.at AND q.seq <= p.seq))) "
            "FROM publications p ORDER BY p.seq")
        con.execute("DROP TABLE publications")
        con.execute("ALTER TABLE publications_v10 RENAME TO publications")
    old = con.execute("SELECT sql FROM sqlite_master WHERE type = 'trigger' AND name = 'publications_number_fixed'").fetchone()
    if old and "client_path" not in old[0]:       # #325: a narrower one (made before client_path was named) is replaced, not kept by IF NOT EXISTS
        con.execute("DROP TRIGGER publications_number_fixed")
    for statement in PUBLICATION_TRIGGERS:
        con.execute(statement)


def _use_cases_allow_done(con):
    """use_cases.status gains 'Done' (#412). SQLite cannot widen a CHECK in place, so the table is made again from its frozen
    text (SCHEMA_USE_CASES_DONE, never schema.sql), every row is copied by column name with its id and its rowid, the old table
    is dropped and the new one takes its name. Nothing else changes: no table points at use_cases by a key (a work item names
    its use case in a plain text column), and use_cases has no index or trigger of its own. Only when the table's own definition
    does not name 'Done' yet, so a second run (or a new database) does nothing. Inside the caller's transaction."""
    have = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'use_cases'").fetchone()
    if have is not None and "'Done'" in have[0]:
        return
    (made,) = [st for st in _statements(SCHEMA_USE_CASES_DONE.read_text(encoding="utf-8")) if "CREATE TABLE IF NOT EXISTS use_cases (" in st]
    if have is None:
        con.execute(made)
        return
    con.execute(made.replace("CREATE TABLE IF NOT EXISTS use_cases (", "CREATE TABLE use_cases_done (", 1))
    con.execute("INSERT INTO use_cases_done (rowid, id, project, ref, title, status, headline, standing, sort_order, client_visible, "
                "source, archived, updated_at) SELECT rowid, id, project, ref, title, status, headline, standing, sort_order, "
                "client_visible, source, archived, updated_at FROM use_cases ORDER BY rowid")
    con.execute("DROP TABLE use_cases")
    con.execute("ALTER TABLE use_cases_done RENAME TO use_cases")


def migrate_use_case_done(con):
    """A use case can be Done (#412): use_cases is made again with 'Done' in its status CHECK. Its own step, number 11 (see SCHEMA_VERSION and
    MIGRATIONS); it touches no other table. Runs inside the caller's transaction and does not touch the version (the runner does)."""
    _use_cases_allow_done(con)


def migrate_publication_trigger_client_path(con):
    """Schema version 11 to 12 (#325): the publications UPDATE trigger also guards client_path. A file made at step 10 by 0.6.0 has the
    narrower trigger, so it is dropped and made again from PUBLICATION_TRIGGERS (the other two are kept: IF NOT EXISTS). Trigger only: no
    table changes, so no frozen schema file. Safe to repeat. Inside the caller's transaction; does not touch the version (the runner does)."""
    con.execute("DROP TRIGGER IF EXISTS publications_number_fixed")
    for statement in PUBLICATION_TRIGGERS:
        con.execute(statement)


# `publications` as schema.sql makes it once a web page and its Word copy may share one number (#368, step 13), frozen here.
PUBLICATIONS_SHARED_NUMBER = PUBLICATIONS_NUMBERED.replace("publications_v10", "publications_v13").replace(
    "UNIQUE (project, number)", "UNIQUE (project, number, word)")


def migrate_publication_shared_number(con):
    """Schema version 12 to 13 (#368): `UNIQUE (project, number)` becomes `UNIQUE (project, number, word)`, so one number can hold one web
    page and one Word file. `publications` is made again from the frozen text, every row copied with its seq and its number unchanged
    (so no number moves and the sequence goes on), and the three triggers made again, the never-replaced one now naming the kind.
    Skipped when the table's own definition already has the wider key, so a second run (or a new database) changes nothing but makes any
    missing trigger. Inside the caller's transaction; does not touch the version (the runner does)."""
    have = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'publications'").fetchone()
    if have is not None and not re.search(r"UNIQUE\s*\(\s*project\s*,\s*number\s*,\s*word\s*\)", have[0]):
        con.execute("DROP TRIGGER IF EXISTS publications_no_delete")
        con.execute("DROP TRIGGER IF EXISTS publications_number_fixed")
        con.execute("DROP TRIGGER IF EXISTS publications_never_replaced")
        con.execute(PUBLICATIONS_SHARED_NUMBER)
        con.execute("INSERT INTO publications_v13 (seq, project, at, week_ending, local_path, client_path, word, file_sha256, checks, by_user, number) "
                    "SELECT seq, project, at, week_ending, local_path, client_path, word, file_sha256, checks, by_user, number "
                    "FROM publications ORDER BY seq")
        con.execute("DROP TABLE publications")
        con.execute("ALTER TABLE publications_v13 RENAME TO publications")
    for statement in PUBLICATION_TRIGGERS:
        con.execute(statement)


REVIEW_DAYS_STEP = 14        # #171's step number, written once here and used by MIGRATIONS. It is 14 because 12 (#325) and 13 (#368) are taken and the runner refuses a gap: if another step lands first, this becomes the next number together with SCHEMA_VERSION (and the test's STEP)


def migrate_review_after_days(con):
    """A project's own "not reviewed after N days" (#171): projects gains review_after_days, 14 on every project that is there
    (the number clark used for all of them before). A column added at the end of the table, with the CHECK of schema.sql, so no
    table is made again and no frozen schema file is needed. Skipped when the column is already there. Its own step, number 14 (see
    SCHEMA_VERSION and MIGRATIONS); it touches no other table. Runs inside the caller's transaction; the runner writes the version."""
    if "review_after_days" not in columns(con, "projects"):
        con.execute("ALTER TABLE projects ADD COLUMN review_after_days INTEGER NOT NULL DEFAULT 14 "
                    "CHECK (typeof(review_after_days) = 'integer' AND review_after_days BETWEEN 1 AND 365)")


def migrate_publication_pdf_name(con):
    """Schema version 14 to 15 (#269): `publications.pdf_name`, the name of the PDF file saved with a publication, NULL for every row
    already there and for any publish that made no PDF. An optional column with no default can be added in place, so no table is
    rebuilt and the triggers made by steps 10, 12 and 13 stay as they are. Skipped when the column is already there (a new database, or a
    second run). Runs inside the caller's transaction and does not touch the version (the runner does). It is step 15 in MIGRATIONS."""
    if "pdf_name" not in [r[1] for r in con.execute("PRAGMA table_info(publications)")]:
        con.execute("ALTER TABLE publications ADD COLUMN pdf_name TEXT CHECK (pdf_name IS NULL OR (length(pdf_name) BETWEEN 1 AND 255 "
                    "AND pdf_name NOT GLOB '*[/\\]*'))")


def migrate_use_case_commitment(con):
    """Schema version 15 to 16 (#709): `use_cases.commitment`, the flag that says how firm a use case is (Candidate, Committed or
    Planned 2027; Candidate became Planned 2026 in step 21). NULL for every row already there: no flag is guessed. An optional column with no default and no CHECK (the words are
    store.COMMITMENTS, so a fourth is not another layout step), added in place: no table is made again. Skipped when the column is
    already there (a new database, or a second run). Runs inside the caller's transaction and does not touch the version (the runner
    does). It is step 16 in MIGRATIONS."""
    if "commitment" not in columns(con, "use_cases"):
        con.execute("ALTER TABLE use_cases ADD COLUMN commitment TEXT")


def migrate_client_action(con):
    """Schema version 16 to 17 (row 811): `actions.client_action` and `raid.client_action`, the 0/1 flag "needed from the client" the
    peek's switch sets (a decision has no such flag). 0 on every row already there: nothing is guessed
    and no row is changed. A column added at the end of each table with the CHECK of schema.sql, so no table is made again. Each is skipped
    when it is already there (a new database, or a second run). Runs inside the caller's transaction and does not touch the version (the
    runner does). It is step 17 in MIGRATIONS."""
    if "client_action" not in columns(con, "actions"):
        con.execute("ALTER TABLE actions ADD COLUMN client_action INTEGER NOT NULL DEFAULT 0 CHECK (client_action IN (0,1))")
    if "client_action" not in columns(con, "raid"):
        con.execute("ALTER TABLE raid ADD COLUMN client_action INTEGER NOT NULL DEFAULT 0 CHECK (client_action IN (0,1))")


LATEST_UPDATE_STEP = 25        # item 1185's step number, written once here and used by MIGRATIONS


def migrate_latest_update(con):
    """Schema version 24 to 25 (item 1185): `raid.latest_update` and `milestones.latest_update`, the peek's Latest update a risk, an issue
    and a milestone now carry as an action does. Empty on every row already there. A column added at the end of each table, so no table
    is made again; each is skipped when it is already there (a new database, or a second run). Runs inside the caller's transaction and
    does not touch the version (the runner does). It is step 25 in MIGRATIONS."""
    for table in ("raid", "milestones"):
        if "latest_update" not in columns(con, table):
            con.execute(f"ALTER TABLE {_table(table)} ADD COLUMN latest_update TEXT")


DECISION_PEEK_STEP = 26        # row 1195's step number, written once here and used by MIGRATIONS


def migrate_decision_peek(con):
    """Schema version 25 to 26 (row 1195): `decisions.priority` (Urgent, High, Medium or Low; Medium on every row already there) and
    `decisions.latest_update` (empty on every row already there), the Decision peek's two new fields. Two columns added at the end of the
    table, so no table is made again; each is skipped when it is already there (a new database, or a second run). Runs inside the caller's
    transaction and does not touch the version (the runner does). It is step 26 in MIGRATIONS."""
    have = columns(con, "decisions")
    if "priority" not in have:
        con.execute("ALTER TABLE decisions ADD COLUMN priority TEXT NOT NULL DEFAULT 'Medium' CHECK (priority IN ('Urgent','High','Medium','Low'))")
    if "latest_update" not in have:
        con.execute("ALTER TABLE decisions ADD COLUMN latest_update TEXT")


GANTT_LINES_INDEX = "CREATE INDEX IF NOT EXISTS gantt_lines_project ON gantt_lines(project, sort_order, id)"
GANTT_PROJECT_COLUMNS = (          # (name, definition) in the order schema.sql lists them; the same text as schema.sql's projects table
    ("show_gantt_editor", "INTEGER NOT NULL DEFAULT 0 CHECK (show_gantt_editor IN (0,1))"),
    ("show_gantt_client", "INTEGER NOT NULL DEFAULT 0 CHECK (show_gantt_client IN (0,1))"),
    ("gantt_tab_name", "TEXT NOT NULL DEFAULT 'Gantt' CHECK (length(trim(gantt_tab_name)) BETWEEN 1 AND 30)"),
    ("gantt_title", "TEXT NOT NULL DEFAULT '' CHECK (length(gantt_title) <= 120)"),
    ("gantt_hidden_columns", "TEXT NOT NULL DEFAULT 'show,note,budget,effort,baseline_start,baseline_end,owner' CHECK (length(gantt_hidden_columns) <= 300)"),
    ("gantt_default_rows", "INTEGER CHECK (gantt_default_rows IS NULL OR (typeof(gantt_default_rows) = 'integer' AND gantt_default_rows BETWEEN 1 AND 500))"))
GANTT_LINES_TABLE = """CREATE TABLE IF NOT EXISTS gantt_lines (
  id TEXT PRIMARY KEY,
  project TEXT NOT NULL REFERENCES projects(code),
  type TEXT NOT NULL CHECK (type IN ('phase','task','milestone')),
  name TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 200),
  parent TEXT,
  start TEXT NOT NULL CHECK (start GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  end TEXT NOT NULL CHECK (end GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  pct INTEGER NOT NULL DEFAULT 0 CHECK (typeof(pct) = 'integer' AND pct BETWEEN 0 AND 100),
  health TEXT NOT NULL DEFAULT '' CHECK (health IN ('','Green','Amber','Red')),
  depends TEXT NOT NULL DEFAULT '' CHECK (length(depends) <= 1000),
  owner TEXT NOT NULL DEFAULT '' CHECK (length(owner) <= 200),
  workstream TEXT NOT NULL DEFAULT '' CHECK (length(workstream) <= 200),
  priority TEXT NOT NULL DEFAULT '' CHECK (priority IN ('','High','Medium','Low')),
  baseline_start TEXT CHECK (baseline_start IS NULL OR baseline_start GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  baseline_end TEXT CHECK (baseline_end IS NULL OR baseline_end GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  effort REAL CHECK (effort IS NULL OR (typeof(effort) IN ('integer','real') AND effort >= 0 AND effort <= 1000000)),
  budget REAL CHECK (budget IS NULL OR (typeof(budget) IN ('integer','real') AND budget >= 0 AND budget <= 1000000000000)),
  deliverable TEXT NOT NULL DEFAULT '' CHECK (length(deliverable) <= 500),
  show INTEGER NOT NULL DEFAULT 0 CHECK (show IN (0,1)),
  note TEXT NOT NULL DEFAULT '' CHECK (length(note) <= 2000),
  sort_order INTEGER NOT NULL DEFAULT 0 CHECK (typeof(sort_order) = 'integer'),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  CHECK (id GLOB '[A-Z]*-GNT-[0-9][0-9][0-9]' AND length(id) BETWEEN 11 AND 15 AND substr(id, 1, length(id) - 8) = project),
  CHECK (end >= start),
  CHECK (type <> 'milestone' OR end = start),
  CHECK (parent IS NULL OR (parent <> id AND type <> 'phase')),
  CHECK (baseline_start IS NULL OR baseline_end IS NULL OR baseline_end >= baseline_start)
)"""      # the same statement as schema.sql's (a test pins the two together)


def migrate_gantt(con):
    """Schema version 17 to 18 (row 926): the `gantt_lines` table and the project's six Gantt columns (show_gantt_editor and
    show_gantt_client, both 0; gantt_tab_name 'Gantt'; gantt_title empty; gantt_hidden_columns the GANTT_DEFAULT_HIDDEN seven; gantt_default_rows empty). The table
    is new and empty, and each column is added at the end of projects with the CHECK of schema.sql, so no table is made again, no
    existing value changes and no frozen schema file is needed. Each part is skipped when it is already there (a new database, or a
    second run). The safety copy is taken by the runner before this runs (bring_up_to_date). Runs inside the caller's transaction and
    does not touch the version (the runner does). It is step 18 in MIGRATIONS."""
    con.execute(GANTT_LINES_TABLE)
    con.execute(GANTT_LINES_INDEX)
    have = columns(con, "projects")
    for name, definition in GANTT_PROJECT_COLUMNS:
        if name not in have:
            con.execute("ALTER TABLE projects ADD COLUMN " + name + " " + definition)      # fixed names and text from GANTT_PROJECT_COLUMNS above


# Row 926: the Gantt section type. The report_sections table as schema.sql makes it once a section may be of type 'gantt', frozen here
# (tests/test_gantt_section_type.py pins it to schema.sql as it is today). It keeps every type the earlier steps allow.
REPORT_SECTIONS_WITH_GANTT = REPORT_SECTIONS_WITH_TEMPLATE_TYPES.replace("'keydates','onedoc')),", "'keydates','onedoc','gantt')),", 1)


def migrate_gantt_section_type(con):
    """Schema version 18 to 19 (row 926): report_sections.type gains 'gantt'. SQLite cannot change a CHECK in place, so the table is
    made again from the frozen text above, the rows copied in their order (as step 8 does; nothing references this table, it has no
    trigger or index, and its one outgoing key is kept). Skipped when the table's own definition already names 'gantt' (a new
    database, or a second run). The safety copy is taken by the runner before this runs. Runs inside the caller's transaction and
    does not touch the version (the runner does). It is step 19 in MIGRATIONS."""
    have = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'report_sections'").fetchone()
    if have is None:
        con.execute(REPORT_SECTIONS_WITH_GANTT)
        return
    if "'gantt'" in have[0]:
        return
    con.execute(REPORT_SECTIONS_WITH_GANTT.replace("CREATE TABLE IF NOT EXISTS report_sections (", "CREATE TABLE report_sections_gantt (", 1))
    con.execute("INSERT INTO report_sections_gantt (project, id, type, title, body, beside, hidden, sort_order) "
                "SELECT project, id, type, title, body, beside, hidden, sort_order FROM report_sections ORDER BY rowid")
    con.execute("DROP TABLE report_sections")
    con.execute("ALTER TABLE report_sections_gantt RENAME TO report_sections")


BRAND_STEP = 20        # #944's step number, written once here and used by MIGRATIONS
BRAND_COLUMN = "brand TEXT NOT NULL DEFAULT 'generic' CHECK (length(brand) BETWEEN 1 AND 60)"      # the same text as schema.sql's projects table


def migrate_brand(con):
    """Schema version 19 to 20 (#944): projects.brand, the project's brand id, 'generic' for every existing project. The column is added
    at the end of projects with the text of schema.sql, so no table is made again and no existing value changes. Skipped when the column
    is already there (a new database, or a second run). The safety copy is taken by the runner before this runs. Runs inside the
    caller's transaction and does not touch the version (the runner does). It is step 20 in MIGRATIONS."""
    if "brand" not in columns(con, "projects"):
        con.execute("ALTER TABLE projects ADD COLUMN " + BRAND_COLUMN)


def migrate_commitment_planned_2026(con):
    """Schema version 20 to 21 (row 1061): the commitment word Candidate is now Planned 2026. Every use case that holds Candidate is
    rewritten to Planned 2026; no other value is touched. History lines are not rewritten (they keep the word they were written with)
    and no new one is written. Safe to run twice (nothing holds Candidate the second time). Runs inside the caller's transaction and does
    not touch the version (the runner does). It is step 21 in MIGRATIONS."""
    con.execute("UPDATE use_cases SET commitment = 'Planned 2026' WHERE commitment = 'Candidate'")


OWNER_STEP = 22        # row 875's step number, written once here and used by MIGRATIONS
OWNER_COLUMNS = ("owner TEXT", "owner_id TEXT REFERENCES people(id)")      # the same text as schema.sql's use_cases table, in this order


def migrate_use_case_owner(con):
    """Schema version 21 to 22 (row 875): use_cases.owner (free text, as milestones.owner) and use_cases.owner_id (the link to the people
    list). Both are added at the end of use_cases with the text of schema.sql, so no table is made again; every existing use case has no
    owner (NULL), nothing is backfilled and no existing value changes. Each column is skipped when it is already there (a new database, or
    a second run). The safety copy is taken by the runner before this runs. Runs inside the caller's transaction and does not touch the
    version (the runner does). It is step 22 in MIGRATIONS."""
    have = columns(con, "use_cases")
    for text in OWNER_COLUMNS:
        if text.split()[0] not in have:
            con.execute("ALTER TABLE use_cases ADD COLUMN " + text)


# Row 1068: the table-only section type. The report_sections table as schema.sql makes it once a section may be of type 'gantttable',
# frozen here (tests/test_gantt_table_section.py pins it to schema.sql as it is today). It keeps every type the earlier steps allow.
REPORT_SECTIONS_WITH_GANTT_TABLE = REPORT_SECTIONS_WITH_GANTT.replace("'onedoc','gantt')),", "'onedoc','gantt','gantttable')),", 1)
GANTT_TABLE_STEP = 23        # row 1068's step number, written once here and used by MIGRATIONS


def migrate_gantt_table_section_type(con):
    """Schema version 22 to 23 (row 1068): report_sections.type gains 'gantttable'. SQLite cannot change a CHECK in place, so the table
    is made again from the frozen text above, the rows copied in their order (as steps 8 and 19 do; nothing references this table, it
    has no trigger or index, and its one outgoing key is kept). Skipped when the table's own definition already names 'gantttable' (a
    new database, or a second run). The safety copy is taken by the runner before this runs. Runs inside the caller's transaction and
    does not touch the version (the runner does). It is step 23 in MIGRATIONS."""
    have = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'report_sections'").fetchone()
    if have is None:
        con.execute(REPORT_SECTIONS_WITH_GANTT_TABLE)
        return
    if "'gantttable'" in have[0]:
        return
    con.execute(REPORT_SECTIONS_WITH_GANTT_TABLE.replace("CREATE TABLE IF NOT EXISTS report_sections (", "CREATE TABLE report_sections_table (", 1))
    con.execute("INSERT INTO report_sections_table (project, id, type, title, body, beside, hidden, sort_order) "
                "SELECT project, id, type, title, body, beside, hidden, sort_order FROM report_sections ORDER BY rowid")
    con.execute("DROP TABLE report_sections")
    con.execute("ALTER TABLE report_sections_table RENAME TO report_sections")


UC_MILESTONES_STEP = 24        # row 1107's step number, written once here and used by MIGRATIONS
UC_MILESTONES_TABLE = """CREATE TABLE IF NOT EXISTS use_case_milestones (
  link_id    INTEGER PRIMARY KEY,
  use_case   TEXT NOT NULL REFERENCES use_cases(id),
  milestone  TEXT NOT NULL REFERENCES milestones(id),
  created_at TEXT NOT NULL,
  created_by TEXT NOT NULL DEFAULT '',
  removed_at TEXT,
  removed_by TEXT
)"""      # the same statement as schema.sql's (a test pins the two together)
UC_MILESTONES_INDEXES = (
    "CREATE UNIQUE INDEX IF NOT EXISTS use_case_milestones_live ON use_case_milestones(use_case, milestone) WHERE removed_at IS NULL",
    "CREATE INDEX IF NOT EXISTS use_case_milestones_milestone ON use_case_milestones(milestone)")


def migrate_use_case_milestones(con):
    """Schema version 23 to 24 (row 1107): the `use_case_milestones` table, a use case linked straight to a milestone. The table is new
    and empty, so no table is made again and no existing value changes (the work item to milestone links stay where they are). Skipped
    when it is already there (a new database, or a second run). The safety copy is taken by the runner before this runs. Runs inside the
    caller's transaction and does not touch the version (the runner does). It is step 24 in MIGRATIONS."""
    con.execute(UC_MILESTONES_TABLE)
    for sql in UC_MILESTONES_INDEXES:
        con.execute(sql)


def link_use_case_milestone(st, use_case, milestone):
    """Link a use case straight to a milestone of its project (row 1107), in the step `st`: logged, so History shows it and Undo takes it
    back. True when a link was made, False when it was already live. Linking again after a removal adds a new row."""
    if st.con.execute("SELECT 1 FROM use_case_milestones WHERE use_case = ? AND milestone = ? AND removed_at IS NULL", (use_case, milestone)).fetchone():
        return False
    st.create("use_case_milestones", {"use_case": use_case, "milestone": milestone})
    return True


def use_case_link_ids(con, project):
    """Row 1107: the link numbers (as text) of every direct use case to milestone link of THIS project's use cases, live or removed."""
    return {str(r[0]) for r in con.execute(
        "SELECT l.link_id FROM use_case_milestones l JOIN use_cases u ON u.id = l.use_case WHERE u.project = ?", (project,))}


def unlink_use_case_milestone(st, use_case, milestone):
    """End a direct link (row 1107), in the step `st`: the row is kept with removed_at and removed_by set, never deleted, and the change
    is logged (Undo puts the link back). True when a live link was ended."""
    row = st.con.execute("SELECT link_id FROM use_case_milestones WHERE use_case = ? AND milestone = ? AND removed_at IS NULL", (use_case, milestone)).fetchone()
    if row is None:
        return False
    st.update("use_case_milestones", f"{use_case}|{milestone}|{row[0]}", {"removed_at": now(), "removed_by": st.by_user[:200]})
    return True


def use_case_milestone_ids(con, use_case):
    """The milestone ids a use case is linked to directly (live links), sorted. Not the ones its work items reach."""
    return [r[0] for r in con.execute("SELECT milestone FROM use_case_milestones WHERE use_case = ? AND removed_at IS NULL ORDER BY milestone", (use_case,))]


def milestone_use_case_ids(con, milestone):
    """The use case ids linked directly to a milestone (live links), sorted."""
    return [r[0] for r in con.execute("SELECT use_case FROM use_case_milestones WHERE milestone = ? AND removed_at IS NULL ORDER BY use_case", (milestone,))]


def use_case_milestone_history(con, use_case=None, milestone=None):
    """Every link row ever made (ended ones too), oldest first, as dicts; narrowed to a use case and/or a milestone when given."""
    where, args = [], []
    for col, v in (("use_case", use_case), ("milestone", milestone)):
        if v is not None:
            where.append(col + " = ?")        # fixed column names
            args.append(v)
    sql = "SELECT * FROM use_case_milestones" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY link_id"
    return [dict(r) for r in con.execute(sql, args)]


THEME_STEP = 27        # row 1269's step number, written once here and used by MIGRATIONS
THEME_COLUMN = "theme TEXT NOT NULL DEFAULT 'cards' CHECK (theme IN ('classic','cards'))"      # a file that already exists keeps today's look; schema.sql's own default is 'classic' for a new file


def migrate_theme(con):
    """Schema version 26 to 27 (row 1269): app_settings.theme, the install's Theme. Every file that exists when this runs gets 'cards' (today's
    look), so nothing changes under its owner until they choose; a new file is made from schema.sql, whose default is 'classic'. The column
    is added at the end of app_settings, so no table is made again; skipped when it is already there (a new database, or a second run), and
    when the table is missing. Runs inside the caller's transaction and does not touch the version (the runner does). It is step 27 in MIGRATIONS."""
    have = columns(con, "app_settings")
    if have and "theme" not in have:
        con.execute("ALTER TABLE app_settings ADD COLUMN " + THEME_COLUMN)


REPORT_HEADLINE_STEP = 28        # row 1261's step number, written once here and used by MIGRATIONS
REPORT_SECTIONS_WITH_REPORT_HEADLINE = REPORT_SECTIONS_WITH_GANTT_TABLE.replace("'onedoc','gantt','gantttable'", "'onedoc','reportheadline','gantt','gantttable'", 1)


def migrate_report_headline_section_type(con):
    """Schema version 27 to 28 (row 1261): report_sections.type gains 'reportheadline'. Made again from the frozen text above, the rows
    copied in their order, exactly as step 23 does. Skipped when the table's own definition already names 'reportheadline' (a new
    database, or a second run). Runs inside the caller's transaction and does not touch the version (the runner does)."""
    have = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'report_sections'").fetchone()
    if have is None:
        con.execute(REPORT_SECTIONS_WITH_REPORT_HEADLINE)
        return
    if "'reportheadline'" in have[0]:
        return
    con.execute(REPORT_SECTIONS_WITH_REPORT_HEADLINE.replace("CREATE TABLE IF NOT EXISTS report_sections (", "CREATE TABLE report_sections_rh (", 1))
    con.execute("INSERT INTO report_sections_rh (project, id, type, title, body, beside, hidden, sort_order) "
                "SELECT project, id, type, title, body, beside, hidden, sort_order FROM report_sections ORDER BY rowid")
    con.execute("DROP TABLE report_sections")
    con.execute("ALTER TABLE report_sections_rh RENAME TO report_sections")


GLANCE_TEMPLATE_STEP = 29        # row 1264's step number, written once here and used by MIGRATIONS
REPORT_SECTIONS_WITH_GLANCE_TEMPLATE = REPORT_SECTIONS_WITH_REPORT_HEADLINE.replace("'reportheadline','gantt'", "'reportheadline','glancetemplate','gantt'", 1)


def migrate_glance_template_section_type(con):
    """Schema version 28 to 29 (row 1264): report_sections.type gains 'glancetemplate'. Made again from the frozen text above, the rows
    copied in their order, exactly as step 28 does. Skipped when the table's own definition already names 'glancetemplate' (a new
    database, or a second run). Runs inside the caller's transaction and does not touch the version (the runner does)."""
    have = con.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'report_sections'").fetchone()
    if have is None:
        con.execute(REPORT_SECTIONS_WITH_GLANCE_TEMPLATE)
        return
    if "'glancetemplate'" in have[0]:
        return
    con.execute(REPORT_SECTIONS_WITH_GLANCE_TEMPLATE.replace("CREATE TABLE IF NOT EXISTS report_sections (", "CREATE TABLE report_sections_gt (", 1))
    con.execute("INSERT INTO report_sections_gt (project, id, type, title, body, beside, hidden, sort_order) "
                "SELECT project, id, type, title, body, beside, hidden, sort_order FROM report_sections ORDER BY rowid")
    con.execute("DROP TABLE report_sections")
    con.execute("ALTER TABLE report_sections_gt RENAME TO report_sections")


INSTALL_DEFAULTS_STEP = 30        # row 1300's step number, written once here and used by MIGRATIONS
INSTALL_DEFAULTS_DDL = (
    """CREATE TABLE IF NOT EXISTS install_defaults (
  id            INTEGER PRIMARY KEY CHECK (id = 1),
  review_days   INTEGER NOT NULL DEFAULT 14,
  gantt_editor  INTEGER NOT NULL DEFAULT 0 CHECK (gantt_editor IN (0,1)),
  gantt_client  INTEGER NOT NULL DEFAULT 0 CHECK (gantt_client IN (0,1)),
  gantt_name    TEXT NOT NULL DEFAULT 'Gantt',
  updated_at    TEXT,
  brand         TEXT NOT NULL DEFAULT 'generic' CHECK (length(brand) BETWEEN 1 AND 60)
)""",
    "INSERT OR IGNORE INTO install_defaults (id) VALUES (1)",
)      # frozen here, as EMAIL_SENT_DDL is: tests/test_install_defaults_store.py pins it to what schema.sql creates


def migrate_install_defaults(con):
    """Schema version 29 to 30 (row 1300): install_defaults, one row for this computer holding the Defaults values at today's values
    (review days 14, Gantt tab off for the editor and the client, the tab called Gantt), so nothing changes. Made only if missing, so a
    second run changes nothing and a row already there keeps its values. Runs inside the caller's transaction and does not touch the
    version (the runner does). It is step 30 in MIGRATIONS."""
    for statement in INSTALL_DEFAULTS_DDL:
        con.execute(statement)


BRAND_DEFAULT_STEP = 41        # row 1299's step number (AP22), written once here and used by MIGRATIONS
BRAND_DEFAULT_COLUMN = "brand TEXT NOT NULL DEFAULT 'generic' CHECK (length(brand) BETWEEN 1 AND 60)"      # the same text as schema.sql's column


def migrate_brand_default(con):
    """Schema version 40 to 41 (row 1299, AP22): install_defaults.brand, the brand id a new project starts with, 'generic' (shown as "clark
    default") for the row that is there, so nothing changes. Added at the end of the table; a column already there (a new database, step 30
    run on an older file, or a second run) is skipped, and so is a missing table. Runs inside the caller's transaction and does not touch
    the version (the runner does). It is step 41 in MIGRATIONS."""
    have = columns(con, "install_defaults")
    if have and "brand" not in have:
        con.execute("ALTER TABLE install_defaults ADD COLUMN brand TEXT NOT NULL DEFAULT 'generic' CHECK (length(brand) BETWEEN 1 AND 60)")      # one literal (test_sql_fixed_identifiers_1387), the same text as BRAND_DEFAULT_COLUMN and schema.sql


def brand_default(con):
    """Named read 1 (row 1299): the brand id a new project starts with, from install_defaults; 'generic' when the row or column is missing."""
    if "brand" not in columns(con, "install_defaults"):
        return "generic"
    row = con.execute("SELECT brand FROM install_defaults WHERE id = 1").fetchone()
    return row[0] if row and row[0] else "generic"


def brand_default_label(con):
    """Named read 2 (row 1299): the words that show the default brand: 'generic' shows as "clark default", any other brand as its id."""
    brand = brand_default(con)
    return "clark default" if brand == "generic" else brand


ASK_INSTRUCTIONS_STEP = 31        # row 1294's step number, written once here and used by MIGRATIONS
ASK_INSTRUCTIONS_COLUMN = f"ask_instructions TEXT NOT NULL DEFAULT '' CHECK (typeof(ask_instructions) = 'text' AND length(ask_instructions) <= {INSTRUCTIONS_MAX})"      # the same text as schema.sql's two tables


def migrate_ask_instructions(con):
    """Schema version 30 to 31 (row 1294): app_settings.ask_instructions (the standing instructions for all projects) and projects.ask_instructions
    (a project's own), empty for every row that is there. Each is added at the end of its table, so no table is made again and no value changes; a
    column already there (a new database, or a second run) is skipped, and so is a table that is missing. Runs inside the caller's transaction and
    does not touch the version (the runner does). It is step 31 in MIGRATIONS."""
    for table, alter in (("app_settings", "ALTER TABLE app_settings ADD COLUMN "), ("projects", "ALTER TABLE projects ADD COLUMN ")):      # fixed SQL per table
        have = columns(con, table)
        if have and "ask_instructions" not in have:
            con.execute(alter + ASK_INSTRUCTIONS_COLUMN)


CONNECTOR_SWITCHES_STEP = 32        # row 1306's step number (31 is row 1294's ask_instructions), written once here and used by MIGRATIONS
CONNECTOR_SWITCHES_DDL = (
    """CREATE TABLE IF NOT EXISTS connector_switches (
  connector  TEXT PRIMARY KEY CHECK (connector IN ('mail','calendar','teams','sharepoint','todoist')),
  is_on      INTEGER NOT NULL DEFAULT 0 CHECK (is_on IN (0,1)),
  updated_at TEXT
)""",
    "INSERT OR IGNORE INTO connector_switches (connector) VALUES ('mail'), ('calendar'), ('teams'), ('sharepoint'), ('todoist')",
    """CREATE TABLE IF NOT EXISTS project_connectors (
  project_id TEXT NOT NULL REFERENCES projects(code),
  connector  TEXT NOT NULL CHECK (connector IN ('mail','calendar','teams','sharepoint','todoist')),
  off        INTEGER NOT NULL DEFAULT 1 CHECK (off IN (0,1)),
  updated_at TEXT,
  PRIMARY KEY (project_id, connector)
)""",
)      # frozen here, as INSTALL_DEFAULTS_DDL is: tests/test_connector_switches_store.py pins it to what schema.sql creates


def migrate_connector_switches(con):
    """Schema version 31 to 32 (row 1306): connector_switches (the five connectors, each Off) and project_connectors (empty). Made only if
    missing, so a second run changes nothing and a switch already set keeps its value. Switch state only. Runs inside the caller's
    transaction and does not touch the version (the runner does). It is step 32 in MIGRATIONS."""
    for statement in CONNECTOR_SWITCHES_DDL:
        con.execute(statement)


ASK_FILES_STEP = 33        # row 1294's second step number (31 was its standing instructions), written once here and used by MIGRATIONS
ASK_FILES_COLUMNS = (
    ("app_settings", "ask_files INTEGER NOT NULL DEFAULT 1 CHECK (ask_files IN (0,1))"),
    ("projects", "ask_files_off INTEGER NOT NULL DEFAULT 0 CHECK (ask_files_off IN (0,1))"),
    ("app_settings", "ask_new_projects INTEGER NOT NULL DEFAULT 1 CHECK (ask_new_projects IN (0,1))"),
    ("projects", "ask_off INTEGER NOT NULL DEFAULT 0 CHECK (ask_off IN (0,1))"),
)      # the same text as schema.sql's four columns; ask_new_projects and ask_off are row 1294's asking for new projects, inside this same step (no second version)


def migrate_ask_files(con):
    """Schema version 32 to 33 (row 1294): app_settings.ask_files (files may be added to a question, 1 for every file) and projects.ask_files_off
    (a project's own turn-off, 0 for every project), and app_settings.ask_new_projects (the starting value for a new project, 1 on) and
    projects.ask_off (the project's own turn-off of asking, 0 for every project, so an existing project asks as it did). Each is added at the end of its table, so no table is made again and no value changes; a
    column already there (a new database, or a second run) is skipped, and so is a table that is missing. Runs inside the caller's transaction and
    does not touch the version (the runner does). It is step 33 in MIGRATIONS."""
    for table, column in ASK_FILES_COLUMNS:
        have = columns(con, table)
        if have and column.split()[0] not in have:
            con.execute(f"ALTER TABLE {_table(table)} ADD COLUMN " + column)      # fixed text per table, never a person's value


EXCLUDED_STEP = 34        # row 1365's one step number (33 was row 1294's ask_files), written once here and used by MIGRATIONS
EXCLUDED_COLUMN = "excluded TEXT NOT NULL DEFAULT '[]' CHECK (typeof(excluded) = 'text' AND length(excluded) <= 20000)"      # the same text as schema.sql's column
ACCEPTED_COLUMN = "accepted INTEGER NOT NULL DEFAULT 0 CHECK (accepted IN (0, 1))"      # the same text as schema.sql's column


def migrate_source_folders_1365(con):
    """Schema version 33 to 34 (row 1365): source_folders.excluded, the subfolders a person leaves out of a saved folder, '[]' (nothing left
    out) for every row that is there; and source_folders.accepted, 1 when the person pressed Accept for a saved folder whose names hold a people
    or contract word, 0 (declined, the default) for every row that is there. Both are added at the end of the table, so no table is made again
    and no value changes; a column already there (a new database, or a second run) is skipped, and so is a table that is missing. Runs inside
    the caller's transaction and does not touch the version (the runner does). It is step 34 in MIGRATIONS. Taken back the way every step is:
    the backup the updater makes before a migration."""
    have = columns(con, "source_folders")
    if not have:
        return
    if "excluded" not in have:
        con.execute("ALTER TABLE source_folders ADD COLUMN " + EXCLUDED_COLUMN)
    if "accepted" not in have:
        con.execute("ALTER TABLE source_folders ADD COLUMN " + ACCEPTED_COLUMN)


ASK_COLUMNS_AGAIN_STEP = 39        # row 1628's step number, written once here and used by MIGRATIONS


def migrate_ask_columns_again(con):
    """Schema version 38 to 39 (row 1628): step 33 again. Row 1294 put app_settings.ask_new_projects and projects.ask_off into step 33 a day
    after that step first shipped with ask_files and ask_files_off alone, with no new version, so a file that reached version 33 in that day
    never got the two columns, and turning a project's asking on answered not_ready (app_settings.py). migrate_ask_files adds only a column
    that is missing, so a file that has them all is not changed. Runs inside the caller's transaction and does not touch the version."""
    migrate_ask_files(con)
    ensure_settings_row(con)


ASK_PICTURES_STEP = 40        # row 1786's step number, written once here and used by MIGRATIONS
ASK_PICTURES_COLUMNS = (
    ("app_settings", "ask_pictures INTEGER NOT NULL DEFAULT 1 CHECK (ask_pictures IN (0,1))"),
    ("projects", "ask_pictures_off INTEGER NOT NULL DEFAULT 0 CHECK (ask_pictures_off IN (0,1))"),
)      # the same text as schema.sql's two columns


def migrate_ask_pictures(con):
    """Schema version 39 to 40 (row 1786): app_settings.ask_pictures (a picture may be added to a question, 1 for every file) and
    projects.ask_pictures_off (a project's own turn-off, 0 for every project), so pictures are read as they were. Each is added at the end of its
    table, so no table is made again and no value changes; a column already there (a new database, or a second run) is skipped, and so is a
    table that is missing. Runs inside the caller's transaction and does not touch the version (the runner does). It is step 40 in MIGRATIONS."""
    for table, column in ASK_PICTURES_COLUMNS:
        have = columns(con, table)
        if have and column.split()[0] not in have:
            con.execute(f"ALTER TABLE {_table(table)} ADD COLUMN " + column)      # fixed text per table, never a person's value


def ensure_settings_row(con):
    """Row 1628: app_settings' one row (id 1) is made when the table is there and the row is not (a file that lost it). The row is the table's
    column defaults, so no value of a file that has it changes; nothing is done when the table is missing or the row is there."""
    if columns(con, "app_settings") and not con.execute("SELECT 1 FROM app_settings WHERE id = 1").fetchone():
        con.execute("INSERT OR IGNORE INTO app_settings (id) VALUES (1)")


ADDED_PAGES_STEP = 38        # row 1252's step number, written once here and used by MIGRATIONS
ADDED_PAGES_TABLE = """CREATE TABLE IF NOT EXISTS added_pages (
  id         TEXT PRIMARY KEY CHECK (id GLOB '[A-Z]*-PG-[0-9][0-9][0-9]'),
  project    TEXT NOT NULL REFERENCES projects(code),
  name       TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 40),
  starter    TEXT NOT NULL CHECK (starter IN ('blank','status','documents','people')),
  sort_order INTEGER NOT NULL DEFAULT 0 CHECK (typeof(sort_order) = 'integer'),
  client     INTEGER NOT NULL DEFAULT 0 CHECK (client IN (0,1)),
  hidden     INTEGER NOT NULL DEFAULT 0 CHECK (hidden IN (0,1)),
  sections   TEXT NOT NULL DEFAULT '[]',
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
)"""      # the same statement as schema.sql's (a test pins the two together)
ADDED_PAGES_INDEX = "CREATE INDEX IF NOT EXISTS added_pages_project ON added_pages(project, sort_order, id)"


def migrate_added_pages(con):
    """Schema version 37 to 38 (row 1252): the `added_pages` table, new and empty. No existing table or value changes: show_gantt_editor and
    show_gantt_client stay the two switches of the prebuilt Gantt page, values kept. Skipped when the table is already there (a new
    database, or a second run). Runs inside the caller's transaction and does not touch the version (the runner does). It is step 38 in MIGRATIONS."""
    con.execute(ADDED_PAGES_TABLE)
    con.execute(ADDED_PAGES_INDEX)


# version -> the step that brings a file TO that version. Each number is a literal; a step that lands before another takes the next
# number and the later one is renumbered (its literal and SCHEMA_VERSION's line); the runner refuses a gap.
# Row 1534: the column order of the work item tables, saved with the project (published for everyone, a ruling) and not in the browser. One saved
# order for each work item table (actions, risks, issues, decisions): the Work items page and that table's Dashboard section draw the same one.
# The Milestones and Use cases tables are not part of it, and the Excel export does not read it. Which columns a person SHOWS stays their own
# choice in the browser. A saved list holds ids from WORK_COLUMN_IDS (the ids of TABLE_COLUMNS.work in page/src/logic/tableColumns.js; the table PR of row 1534 adds the test that pins
# the two together), none twice, and starts with status then item, so the Item can never lose its place. Only the SHOWN columns are ordered (PM ruling, row 1534):
# a hidden column has no place in the saved list until it is shown; the list is not required to hold every column id.
ORDER_TABLES = ("actions", "risks", "issues", "decisions")
WORK_COLUMN_IDS = ("status", "item", "owner", "due", "prio", "id", "type", "workstream", "milestone", "raised", "closed", "usecase", "labels", "latest", "wording")
COLUMN_ORDERS_LIMIT = 1000
COLUMN_ORDERS_BAD = "The column order is a short list of this table's columns, with the Status first and the Item second. Nothing was changed."


def column_orders(value):
    """The project's column_orders as it is stored: JSON text of an object {table: [column ids]} (a dict is accepted and written the same way).
    A table not in ORDER_TABLES, an id not in WORK_COLUMN_IDS, a repeat, or a list that does not start with status then item is Invalid; an empty
    object (nothing saved, every table in its standard order) is '{}'. The same input always gives the same text (sorted tables, no spaces)."""
    try:
        got = json.loads(value) if isinstance(value, str) else value
    except ValueError:
        raise Invalid(COLUMN_ORDERS_BAD) from None
    if type(got) is not dict:
        raise Invalid(COLUMN_ORDERS_BAD)
    for table, ids in got.items():
        if table not in ORDER_TABLES or type(ids) is not list or len(ids) > len(WORK_COLUMN_IDS) or ids[:2] != ["status", "item"] \
                or len(set(ids)) != len(ids) or any(type(i) is not str or i not in WORK_COLUMN_IDS for i in ids):
            raise Invalid(COLUMN_ORDERS_BAD)
    text = json.dumps(got, sort_keys=True, separators=(",", ":"))
    if len(text) > COLUMN_ORDERS_LIMIT:
        raise Invalid(COLUMN_ORDERS_BAD)
    return text


COLUMN_ORDERS_STEP = 35        # row 1534's step number (row 1365 took 34), written once here and used by MIGRATIONS
COLUMN_ORDERS_COLUMN = "column_orders TEXT NOT NULL DEFAULT '{}' CHECK (typeof(column_orders) = 'text' AND length(column_orders) <= 1000)"      # the same text as schema.sql's column


def migrate_column_orders(con):
    """Schema version 34 to 35 (row 1534): projects.column_orders, '{}' (every table in its standard order) for every project that is there. Added at the end
    of the table, so no table is made again and no value changes; a column already there (a new database, or a second run) is skipped, and so is a missing
    table. Runs inside the caller's transaction and does not touch the version (the runner does). It is step 35 in MIGRATIONS."""
    have = columns(con, "projects")
    if have and "column_orders" not in have:
        con.execute("ALTER TABLE projects ADD COLUMN " + COLUMN_ORDERS_COLUMN)


WORKSTREAM_COLUMNS_STEP = 36        # row 1417's step number (after row 1365's 34 and row 1534's 35), written once here and used by MIGRATIONS
WORKSTREAM_COLUMNS = ("start TEXT", "end TEXT", "latest_update TEXT")      # the same text as schema.sql's three columns; links are rows in the links table, no column


def migrate_workstream_columns(con):
    """Schema version 36 (row 1417): workstreams.start, workstreams.end (both dates, DATE_FIELDS) and workstreams.latest_update, read by ask
    clark and never published. Each is added at the end of the table, empty on every row already there, so no table is made again; a column
    already there (a new database, or a second run) is skipped, and so is a missing table. Runs inside the caller's transaction and does not
    touch the version (the runner does). It is step 36 in MIGRATIONS."""
    have = columns(con, "workstreams")
    for column in WORKSTREAM_COLUMNS:
        if have and column.split()[0] not in have:
            con.execute("ALTER TABLE workstreams ADD COLUMN " + column)      # fixed text, never a person's value


BOARD_CLIENT_STEP = 37        # row 1533's step number, written once here and used by MIGRATIONS (after row 1417's 36)
BOARD_CLIENT_COLUMN = "show_board_client INTEGER NOT NULL DEFAULT 0 CHECK (show_board_client IN (0,1))"      # the same text as schema.sql's column


def migrate_board_client(con):
    """Schema version 36 to 37 (row 1533): projects.show_board_client, the author's switch for the client's Work items board, 0 (off) for
    every project. Added at the end of the table; a column already there or a missing table is skipped. Runs inside the caller's
    transaction and does not touch the version (the runner does)."""
    have = columns(con, "projects")
    if have and "show_board_client" not in have:
        con.execute("ALTER TABLE projects ADD COLUMN " + BOARD_CLIENT_COLUMN)      # fixed text, never a person's value


MIGRATIONS = ((2, migrate_to_2), (3, migrate_to_3), (4, migrate_section_bodies), (5, migrate_to_history), (6, migrate_settings),
              (7, migrate_email_sent), (8, migrate_section_templates), (9, migrate_people), (10, migrate_publication_numbers),
              (11, migrate_use_case_done), (12, migrate_publication_trigger_client_path),
              (13, migrate_publication_shared_number),
              (REVIEW_DAYS_STEP, migrate_review_after_days), (15, migrate_publication_pdf_name), (16, migrate_use_case_commitment),
              (17, migrate_client_action), (18, migrate_gantt), (19, migrate_gantt_section_type), (BRAND_STEP, migrate_brand),
              (21, migrate_commitment_planned_2026), (OWNER_STEP, migrate_use_case_owner), (GANTT_TABLE_STEP, migrate_gantt_table_section_type),
              (UC_MILESTONES_STEP, migrate_use_case_milestones), (LATEST_UPDATE_STEP, migrate_latest_update),
              (DECISION_PEEK_STEP, migrate_decision_peek), (THEME_STEP, migrate_theme),
              (REPORT_HEADLINE_STEP, migrate_report_headline_section_type),
              (GLANCE_TEMPLATE_STEP, migrate_glance_template_section_type),
              (INSTALL_DEFAULTS_STEP, migrate_install_defaults), (ASK_INSTRUCTIONS_STEP, migrate_ask_instructions),
              (CONNECTOR_SWITCHES_STEP, migrate_connector_switches), (ASK_FILES_STEP, migrate_ask_files),
              (EXCLUDED_STEP, migrate_source_folders_1365), (COLUMN_ORDERS_STEP, migrate_column_orders),
              (WORKSTREAM_COLUMNS_STEP, migrate_workstream_columns),
              (BOARD_CLIENT_STEP, migrate_board_client),
              (ADDED_PAGES_STEP, migrate_added_pages),
              (ASK_COLUMNS_AGAIN_STEP, migrate_ask_columns_again),
              (ASK_PICTURES_STEP, migrate_ask_pictures),
              (BRAND_DEFAULT_STEP, migrate_brand_default))


def migration_plan(version, table=None):
    """The steps that take a file at `version` to SCHEMA_VERSION, in order. The table must run 2, 3, ... with no gap and end at
    SCHEMA_VERSION (an empty table is right only while SCHEMA_VERSION is 1), and the file's version must be one clark knows (1 or later); anything else is refused in plain words."""
    table = MIGRATIONS if table is None else table
    numbers = [n for n, _ in table]
    if numbers != list(range(2, 2 + len(numbers))) or (numbers[-1] if numbers else 1) != SCHEMA_VERSION:
        raise Invalid("This copy of clark cannot bring the database up to date because it is missing a step. Install the latest clark, then try again.")
    if version > SCHEMA_VERSION:
        raise Invalid(f"The database has a version clark does not know ({version}). Install the latest clark, then try again.")
    if version < 1:
        raise Invalid(f"The database has a version clark does not know ({version}). Restore a backup, or ask the clark team for help.")
    return [(n, fn) for n, fn in table if n > version]


def _violations(con):
    """Foreign-key problems already in the file, counted by table, parent and key (not by row, which a rebuilt table renumbers)."""
    return collections.Counter((r[0], r[2], r[3]) for r in con.execute("PRAGMA foreign_key_check"))


def migrate(con, table=None):
    """Bring a file to SCHEMA_VERSION: every step still to run, in order, in ONE BEGIN IMMEDIATE, the version written after each
    step. The version is read again after the lock is taken, so a second window that found an old version finds the new one and
    does nothing. Any error rolls back and leaves the file as it was. A migration is not a step: no applies row, no Undo.

    Foreign keys are switched OFF before the transaction begins (the pragma does nothing inside one) and back ON afterwards, also
    after a failure: item_events is made again, and with the keys on the drop of the old table refuses when an Undo row points at
    it. A row that was ALREADY dangling before the update is not the update's doing and never blocks it; only a NEW violation
    (more than before, by table, parent and key) refuses and rolls back.

    A step must never end the transaction (executescript, COMMIT or ROLLBACK would). One that does anyway is stopped there, and
    the words say the file may be part way and where the safety copy is, never "nothing was changed"."""
    con.execute("PRAGMA foreign_keys = OFF")
    try:
        con.execute("BEGIN IMMEDIATE")
        try:
            row = con.execute("SELECT v FROM meta WHERE k = 'schema_version'").fetchone()
            if row is not None and str(row[0]).isdigit():
                steps = migration_plan(int(row[0]), table)
                if steps:
                    before = _violations(con)
                    for n, step in steps:
                        step(con)
                        if not con.in_transaction:
                            raise Invalid(MIGRATE_PART_WAY)
                        con.execute("UPDATE meta SET v = ? WHERE k = 'schema_version'", (str(n),))
                    if _violations(con) - before:
                        raise Invalid(MIGRATE_INCONSISTENT)
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:            # #48: a COMMIT that failed may have ended it already: the real error is the one to report
                con.execute("ROLLBACK")
            raise
    finally:
        con.execute("PRAGMA foreign_keys = ON")


# ── Backups (#86): the SQL is here, so backup.py holds none. A copy of creaite v2.6.9 `backup_db` (tracker.py:2826) ──

HISTORY_COUNTS = {"applies": "SELECT count(*) FROM applies", "change_log": "SELECT count(*) FROM change_log",
                  "item_events": "SELECT count(*) FROM item_events"}


def _summary(con):
    """What a copy holds, to compare with the live database: the last step and a row count for every table the file has. A
    table it lacks (an older file made before a later table existed) counts as absent, not as an error, on both sides of a
    comparison."""
    have = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    rows = {t: con.execute(f"SELECT count(*) FROM {_table(t)}").fetchone()[0] for t in TABLES if t in have}
    rows.update({t: con.execute(sql).fetchone()[0] for t, sql in HISTORY_COUNTS.items()})
    return {"last_step": con.execute("SELECT max(apply_id) FROM applies").fetchone()[0] or 0, "rows": rows}


CHECK_FAILED = "One was made, but clark could not confirm it is complete, so it was not kept."   # backup.refusal puts it after its own first sentence


def snapshot(path, dest):
    """Copy the committed data of the database at `path` into `dest`, an empty file the caller made private. A separate
    read-only connection, never the store's own (that one may be mid-step and belongs to one thread); `backup()` with the
    default pages=-1 copies in one read transaction, so the copy is one moment even while another program commits (a positive
    page count would restart it on every write). The row counts of the copy are compared with the source's, read in that same
    transaction. The copy is made a single finished file (journal mode DELETE, no -wal or -shm
    left beside it, which Python 3.9's SQLite does leave) and checked. Returns _summary. A failure removes `dest`, raises Invalid."""
    dest, src, dst, done = Path(dest), None, None, False
    try:
        src = connect(path, readonly=True)
        dst = sqlite3.connect(str(dest), isolation_level=None)
        src.execute("BEGIN")
        try:
            wanted = _summary(src)               # inside the read transaction the backup() below also reads: the same moment
            src.backup(dst)
        finally:
            src.execute("ROLLBACK")
        dst.execute("PRAGMA journal_mode = DELETE")
        if dst.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise Invalid(CHECK_FAILED)
        summary = _summary(dst)
        if summary != wanted:
            raise Invalid(CHECK_FAILED)
        done = True
        return summary
    except sqlite3.Error as e:
        raise Invalid("The backup could not be saved.") from e          # the system's own words stay in the cause, never the message
    finally:
        for con in (dst, src):
            if con is not None:
                con.close()
        for side in ("-wal", "-shm", "-journal"):
            Path(str(dest) + side).unlink(missing_ok=True)
        if not done:
            dest.unlink(missing_ok=True)


def check_copy(path):
    """Open `path` read-only and check it is a whole clark database that clark can put back: integrity_check ok, a schema_version
    that is a number from 1 up to this clark's (a newer one needs a newer clark; an older one can be put back, and #126's
    migration brings it up to date when it is opened), a db_id, and no foreign-key violation. Returns _summary plus
    schema_version and db_id; Invalid otherwise."""
    name = Path(path).name
    try:
        con = connect(path, readonly=True)
    except sqlite3.Error as e:
        raise Invalid(f"{name} is damaged, so it can't be used. Choose another backup.") from e
    try:
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise Invalid(f"{name} is damaged, so it can't be used. Choose another backup.")
        meta = {r[0]: r[1] for r in con.execute("SELECT k, v FROM meta")}
        version = str(meta.get("schema_version", ""))
        if not version.isdigit():
            raise Invalid(f"{name} is a clark database with no usable version, so it can't be used.")
        if int(version) > SCHEMA_VERSION:
            raise Invalid(f"{name} was made by a newer clark (version {version}); update clark to use it.")
        if int(version) < 1:
            raise Invalid(f"{name} is a clark database with no usable version, so it can't be used.")
        if not meta.get("db_id"):
            raise Invalid(f"{name} has no identity, so it isn't a clark backup.")
        if con.execute("PRAGMA foreign_key_check").fetchall():
            raise Invalid(f"{name} is damaged, so it can't be used. Choose another backup.")
        return {**_summary(con), "schema_version": int(version), "db_id": meta["db_id"]}
    except sqlite3.Error as e:
        raise Invalid(f"{name} is damaged, so it can't be used. Choose another backup.") from e
    finally:
        con.close()


def identity(path):
    """The db_id of the database at `path`, or None if it can't be read (a restore is for a damaged one too)."""
    try:
        con = connect(path, readonly=True)
    except sqlite3.Error:
        return None
    try:
        row = con.execute("SELECT v FROM meta WHERE k = 'db_id'").fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None
    finally:
        con.close()


def _held(path):
    """The refusal when the database can't be taken over for a restore. The system's reason stays in the cause, never the words."""
    return (f"{path.name} can't be opened right now. Close any other window or program using clark, then try again. "
            "Nothing was changed.")


def in_use(path):
    """Is another program using the database at `path`? Opens it with no wait and takes the lock for itself, then reads. Returns
    that open probe connection, which the caller keeps open until its move is done, so no program can open the file between;
    None when there is no file. "Locked" means in use; any other error (permission, read-only) also refuses, in its own words, as Invalid.
    A file that is not a database at all passes: nobody can have it open, and a damaged database is what a restore is for."""
    path = Path(path)
    if not path.exists():
        return None
    try:
        probe = sqlite3.connect(str(path), timeout=0, isolation_level=None)
    except sqlite3.Error as e:
        raise Invalid(_held(path)) from e
    try:
        probe.execute("PRAGMA locking_mode = EXCLUSIVE")
        probe.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return probe
    except sqlite3.OperationalError as e:
        probe.close()
        if "locked" in str(e) or "busy" in str(e):
            raise Invalid("Another window or program has clark's data open, so it can't be replaced. Close it there and "
                          "try again. Nothing was changed.") from e
        raise Invalid(_held(path)) from e
    except sqlite3.DatabaseError:
        return probe          # not a database (damaged): the lock was ours to take, so no program has it open; a restore is for this


_DISK_NAMES = ("SQLITE_FULL", "SQLITE_IOERR", "SQLITE_CANTOPEN", "SQLITE_READONLY")
_DISK_WORDS = ("disk is full", "disk i/o error", "unable to open database file", "readonly database", "read-only")


def _migrate_words(e):
    """The plain words for an OperationalError during an update: busy, disk or file access, or the neutral failure."""
    text = str(e).lower()
    if "locked" in text or "busy" in text:
        return MIGRATE_BUSY
    name = str(getattr(e, "sqlite_errorname", "") or "")        # Python 3.11 and later; absent on 3.9
    if name.startswith(_DISK_NAMES) or any(w in text for w in _DISK_WORDS):
        return MIGRATE_DISK
    return MIGRATE_FAILED


def _busy(e):
    """A plain message for a database that is locked by another program for more than the busy timeout."""
    if "locked" in str(e) or "busy" in str(e):
        return "clark's data is in use by another program or step. Wait a moment and try again."
    return "clark's data could not be opened for writing."          # never SQLite's own words: the person doesn't read them


def _statements(sql):
    """schema.sql split into whole statements (executescript would commit, so the schema goes in one transaction)."""
    out, buf = [], ""
    for line in sql.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            if buf.strip():
                out.append(buf)
            buf = ""
    return out


def cut_whole_steps(events, cap):
    """#136: the newest `cap` events or a little fewer, cut by whole step: the steps are taken newest first (by their newest event)
    and a step is never split. The newest step is always kept, whatever its size. Newest first, as given."""
    if len(events) <= cap:
        return list(events)
    steps = {}
    for e in events:
        steps.setdefault(e["step"], []).append(e)
    keep, used = set(), 0
    for step, g in sorted(steps.items(), key=lambda kv: max(e["event_id"] for e in kv[1]), reverse=True):
        if keep and used + len(g) > cap:
            break
        keep.add(step)
        used += len(g)
    return [e for e in events if e["step"] in keep]


EMAIL_NOTE_KEY = "sent:"             # row 983: the item_events item_id of an "I sent it" sentence, then the email_sent number
EMAIL_NOTE_MAX = 300                 # item_events.src_ref's own limit
EMAIL_NOTE_NAME_MAX = 100
_HIDDEN_CATEGORIES = frozenset({"Cf", "Co", "Cs"})


def _note_text(text):
    """One plain line: line breaks and controls become spaces, hidden marks (bidi, zero width) go, white space is collapsed."""
    flat = "".join(" " if unicodedata.category(c) in ("Cc", "Zl", "Zp") else "" if unicodedata.category(c) in _HIDDEN_CATEGORIES else c
                   for c in str(text or ""))
    return " ".join(flat.split())


def email_note(name, day, subject):
    """The one History sentence for "I sent it" (row 983): NEW words, ruled by the Head, exactly
    `Emailed Pat Example on 29-10-2026, "Example Programme · ABC-A-004 · Chase: Order the laptops"`, or without the name when no
    person is named. Never an address, never the body. A double quote inside the subject becomes a single one, and a subject too long
    for src_ref is cut with an ellipsis, so the sentence always fits (300 characters) and has no line break."""
    y, m, d = str(day).split("-")
    who = _note_text(name)[:EMAIL_NOTE_NAME_MAX].rstrip()
    lead = "Emailed " + (who + " " if who else "") + f"on {d}-{m}-{y}, \""      # NEW
    what = _note_text(subject).replace('"', "'")
    room = EMAIL_NOTE_MAX - len(lead) - 1
    if len(what) > room:
        what = what[:room - 1].rstrip() + "\u2026"
    return lead + what + '"'


class Store:
    """clark.db, written only through steps."""

    def __init__(self, con, path, onedrive_roots=None):
        self.con = con
        self.onedrive_roots = onedrive_roots                   # None: the OneDrive folders on this computer (a test passes its own)
        self.path = Path(path)
        self.backups_dir = self.path.parent / "backups"        # beside the database, never inside OneDrive (backup.py checks)
        self._backup_hold = None                               # set by backup.py alone, and only inside `with store.backup_once(...)`
        self.review_cache = None                               # #251: made by the first data_for (history.ReviewCache)
        self.backup_warning = None                             # plain words when the last daily copy failed (backup.before); else None
        self.migration_backup = None                           # the safety copy taken when this open brought the file up to date; else None
        self.device = con.execute("SELECT v FROM meta WHERE k = 'device'").fetchone()[0]

    def close(self):
        self.con.close()

    def backup_once(self, tag):
        """`with store.backup_once("changes"):` one backup for every step inside it (an import of several files), taken now.
        Nothing outlives the `with`."""
        from clark import backup
        return backup.once(self, tag)

    @contextmanager
    def step(self, via, by_user, place=None, origin=None, actor="you", src_ref=None, dry=False):
        """One step: BEGIN IMMEDIATE ... COMMIT, and one `applies` row once something is written. An error anywhere rolls the
        whole step back. A step that changes nothing writes nothing.

        clark (#86): before the step opens, a safety copy is taken when the route is an undo or an import, or no copy has been
        made today (backup.before). If an undo's or an import's copy can't be made this raises Invalid and nothing has been written;
        if only the daily copy can't be made the step goes ahead with a warning in `backup_warning`. `dry=True` (an Excel
        preview) takes none and is ALWAYS rolled back at the end, whatever the body wrote: it can never save a change, and so it is
        no way round the copy."""
        st = Step(self, via, by_user, place, origin, actor, src_ref)
        from clark import backup
        pending = None if dry else backup.before(self, st.route)
        try:
            self.con.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as e:
            backup.finish(pending, False)
            raise Invalid(_busy(e)) from e
        try:
            yield st
            self.con.execute("ROLLBACK" if dry else "COMMIT")
            st.committed = not dry
        except BaseException:
            self.con.execute("ROLLBACK")
            backup.finish(pending, False)        # a failed undo or import leaves no copy behind and costs no older one its place
            raise
        backup.finish(pending, st.peek_apply_id() is not None)

    def read(self, kind, project=None, ref=None, archived=None):
        """Rows of `kind` (one project's, or one row by ref) as dicts. `archived` None keeps today's behaviour (every row, so the
        exporter and the glance callers are untouched); False is live rows only; True is archived rows only (#126). A row asked
        for by ref is returned whatever its flag. The SQL comes from the table list and a fixed fragment, never from the caller."""
        _table(kind)
        if archived not in (None, False, True):
            raise Invalid("archived is None, False or True")
        if ref is not None:
            r = fetch(self.con, kind, ref)
            return dict(r) if r else None
        where, args = [], []
        if project is not None:
            where.append("project = ?")
            args.append(project)
        if archived is not None:
            if "archived" not in columns(self.con, kind):
                raise Invalid(f"{kind} cannot be archived")
            where.append("archived = 1" if archived else "archived = 0")
        sql = f"SELECT * FROM {_table(kind)}" + (" WHERE " + " AND ".join(where) if where else "")
        return [dict(r) for r in self.con.execute(sql, args)]

    def mark_demo(self, identity):
        """#731: a file just built from the demo (dev/demo_data.py) takes this installation's own identity (meta created_at, device,
        db_id, and the device on each step) and records which projects and steps are the demo (meta demo_projects, demo_applies):
        what demo_seed.py reads to know what Remove may take away. One transaction. No table changes."""
        con = self.con
        con.execute("BEGIN IMMEDIATE")
        try:
            for k, v in identity.items():
                con.execute("UPDATE meta SET v = ? WHERE k = ?", (v, k))
            con.execute("UPDATE applies SET device = ?", (identity["device"],))
            con.execute("INSERT INTO meta (k, v) VALUES ('demo_projects', ?)", (json.dumps([r[0] for r in con.execute("SELECT code FROM projects ORDER BY code")]),))
            con.execute("INSERT INTO meta (k, v) VALUES ('demo_applies', ?)", (json.dumps([r[0] for r in con.execute("SELECT apply_id FROM applies ORDER BY apply_id")]),))
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise

    def remove_demo(self, found):
        """#731: remove the demo projects in `found` ({code: [(table, key), ...]}, every row each holds, worked out and checked by
        demo_seed.py) in ONE transaction: the rows, their change history, the demo steps left with nothing, and the meta note that
        the demo is gone for good (demo_removed). Nothing else is touched. The caller has already taken the safety copy."""
        con = self.con
        con.execute("PRAGMA defer_foreign_keys = ON")
        con.execute("BEGIN IMMEDIATE")
        try:
            made = set(json.loads((con.execute("SELECT v FROM meta WHERE k = 'demo_applies'").fetchone() or ["[]"])[0]))
            for code, keys in found.items():
                for table, key in keys:
                    if table == "links":
                        con.execute("DELETE FROM links WHERE from_item = ? AND to_item = ? AND kind = ?", key.split("|"))
                    elif table == "item_labels":
                        con.execute("DELETE FROM item_labels WHERE item_id = ? AND label = ?", key.split("|"))
                for sql in ("DELETE FROM actions WHERE project = ?", "DELETE FROM raid WHERE project = ?", "DELETE FROM decisions WHERE project = ?",
                            "DELETE FROM use_case_milestones WHERE use_case IN (SELECT id FROM use_cases WHERE project = ?)",
                            "DELETE FROM use_cases WHERE project = ?", "DELETE FROM milestones WHERE project = ?", "DELETE FROM workstreams WHERE project = ?",
                            "DELETE FROM updates WHERE project = ?", "DELETE FROM report_sections WHERE project = ?", "DELETE FROM glance_tiles WHERE project = ?",
                            "DELETE FROM report_hidden WHERE project = ?", "DELETE FROM documents WHERE project = ?", "DELETE FROM source_folders WHERE project = ?", "DELETE FROM project_connectors WHERE project_id = ?", "DELETE FROM gantt_lines WHERE project = ?", "DELETE FROM added_pages WHERE project = ?",
                            "DELETE FROM projects WHERE code = ?"):
                    con.execute(sql, (code,))
                con.executemany("DELETE FROM change_log WHERE tbl = ? AND item_id = ?", sorted(keys))
                con.executemany("DELETE FROM item_events WHERE item_id = ?", [(key,) for _, key in sorted(keys)])
            for apply_id in made:
                if not con.execute("SELECT 1 FROM change_log WHERE apply_id = ? UNION ALL SELECT 1 FROM item_events WHERE apply_id = ?", (apply_id, apply_id)).fetchone():
                    con.execute("DELETE FROM applies WHERE apply_id = ?", (apply_id,))
            con.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('demo_removed', '1')")
            con.execute("DELETE FROM meta WHERE k IN ('demo_projects', 'demo_applies')")
            con.execute("COMMIT")
        except BaseException:
            con.execute("ROLLBACK")
            raise

    def live_holder_of_freed_email(self, person_ids):
        """#115: read only. For people whose email a step cleared, the name of a live person who now holds that address, or None.
        It is why an Undo of the merge can't give the address back."""
        for pid in sorted(set(person_ids)):
            for (mail,) in self.con.execute("SELECT old_value FROM change_log WHERE tbl = 'people' AND item_id = ? AND field = 'email' "
                                            "ORDER BY rowid DESC", (pid,)):
                if not mail:
                    continue
                other = self.con.execute("SELECT name FROM people WHERE email = ? AND id <> ? AND archived = 0", (mail, pid)).fetchone()
                if other:
                    return other[0]
                break
        return None

    def people(self, archived=False):
        """The people list (#115), read only: live people (the default), archived ones (True) or both (None), in id order. The
        people table is made by migration step 9; a file without it (never after open_store) reads as an empty list."""
        if archived not in (None, False, True):
            raise Invalid("archived is None, False or True")
        if not self.con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'people'").fetchone():
            return []
        where = "" if archived is None else (" WHERE archived = 1" if archived else " WHERE archived = 0")
        return [dict(r) for r in self.con.execute("SELECT * FROM people" + where + " ORDER BY id")]

    def gone_owners(self):
        """Row 1113: the names (lower case, spaces tidied) of archived people that no live person also has: an owner that is no longer on
        the list, so a Work items filter naming it matches nothing."""
        return gone_owner_names(self.con)

    def resolve_owner(self, text):
        """What an owner name typed on a work item points at (#115), read only. The one resolver: the same answer for the page's
        edit, an Excel import and a teammate's file. Returns people.resolve's dict (status blank, one, many, archived or none, and
        the ids). It never makes a person, never guesses and never matches on a fuzzy likeness."""
        return people_rules.resolve(text, self.people(archived=None))

    def plan_people_import(self, text):
        """The plan for rows pasted into the People list's import box (#115), read only: nothing is written here. Pasted text over
        people.TEXT_LIMIT characters or people.ROW_LIMIT rows is refused whole, in words. Each row is checked (people.check_person),
        then set against the list: an email already on the list is a problem; a name or alias already there is marked 'same'
        (with the ids) so the box can ask, never merged by itself. Returns {rows, problems, ok}; ok is True only with no problem."""
        rows, problems = people_rules.parse_rows(text)
        have = self.people(archived=None)
        for row in rows:
            clean = row["clean"]
            if clean["email"]:
                for person in have:
                    if (person.get("email") or "") == clean["email"]:
                        msg = f"Row {row['row']}: " + people_rules.duplicate_email(person["name"])
                        row["problems"].append(msg)
                        problems.append(msg)
                        break
            found = people_rules.resolve(clean["name"], have)
            row["same"] = found["ids"] if found["status"] in ("one", "many", "archived") else []
        return {"rows": rows, "problems": problems, "ok": bool(rows) and not problems}

    def data_for(self, code, archived="hide"):
        """One project's data for the page (#33), from its own read-only connection; None if there's no such project.
        `archived` is "hide" (live rows: today's), "only" (archived rows, for Show archived) or "show" (both) (#126). An archived
        project's children are all archived, so for it "hide" returns them too: the page opens it read-only with Restore."""
        if archived not in ("hide", "only", "show"):
            raise Invalid('archived is "hide", "only" or "show"')
        con = connect(self.path, readonly=True)
        try:
            p = con.execute("SELECT * FROM projects WHERE code = ?", (code,)).fetchone()
            if p is None:
                return None
            if p["archived"] and archived == "hide":
                archived = "show"
            flags = {"hide": (0, 0), "only": (1, 1), "show": (0, 1)}[archived]      # the flags to keep, as values: no SQL is built
            out = {"project": dict(p)}
            for t in PUBLISH_TABLES:
                out[t] = [dict(r) for r in con.execute(
                    f"SELECT * FROM {_table(t)} WHERE project = ? AND archived IN (?, ?) ORDER BY {PUBLISH_ORDER[t]}", (code, *flags))]
            ids = {r["id"] for t in ("milestones", "actions", "raid", "decisions") for r in out[t]}
            shut = {}                                       # #126: is an end an archived item? (links may cross projects)

            def archived_end(end):
                if end not in shut:
                    found = item_row(con, end)
                    shut[end] = bool(found and found["archived"])
                return shut[end]
            out["links"] = [dict(r) for r in con.execute("SELECT * FROM links ORDER BY from_item, to_item")
                            if (r["from_item"] in ids or r["to_item"] in ids)
                            and (archived != "hide" or not (archived_end(r["from_item"]) or archived_end(r["to_item"])))]
            labels = {}
            for r in con.execute("SELECT item_id, label FROM item_labels ORDER BY item_id, label COLLATE NOCASE"):
                if r["item_id"] in ids:
                    labels.setdefault(r["item_id"], []).append(r["label"])
            out["labels"] = labels
            out["uc_milestones"] = [{"use_case": r["use_case"], "milestone": r["milestone"]} for r in con.execute(      # row 1107: the live direct links of this project's use cases
                "SELECT use_case, milestone FROM use_case_milestones WHERE removed_at IS NULL AND use_case IN "
                "(SELECT id FROM use_cases WHERE project = ?) ORDER BY use_case, milestone", (code,))]
            out["report_sections"] = [dict(r) for r in con.execute(           # #65: its own query; no archived column
                "SELECT id, type, title, body, beside, hidden, sort_order FROM report_sections WHERE project = ? "
                "ORDER BY sort_order, id", (code,))]
            out["sections_deleted"] = all_sections_deleted(con, code)           # row 906: no section rows because all were deleted (the client paths must not fall back to the defaults)
            out["glance_tiles"] = [dict(r) for r in con.execute(              # #45: the tiles' place, hidden flag and outline; no archived column
                "SELECT project, tile, hidden, outline, sort_order FROM glance_tiles WHERE project = ? "
                "ORDER BY sort_order, tile", (code,))]
            # #96: what publish keeps out, so a template's live part in the served View leaves out what the file leaves out (FR-11):
            # the ids hidden from the report by the eye, and the label rules (as publish_inputs reads them).
            out["report_hidden"] = [r["item_id"] for r in con.execute(
                "SELECT item_id FROM report_hidden WHERE project = ? ORDER BY item_id", (code,))]
            out["label_rules"] = [dict(r) for r in con.execute(
                "SELECT name, behaviour, default_choice FROM labels ORDER BY name COLLATE NOCASE")]
            out["gantt_lines"] = [dict(r) for r in con.execute(               # row 926: the editor's own read keeps every line and every column (the eye and the hidden columns only matter to a client file: publish.select)
                "SELECT * FROM gantt_lines WHERE project = ? ORDER BY sort_order, id", (code,))]
            out["added_pages"] = [dict(r) for r in con.execute(               # row 1252: the project's added pages, in menu order; none on a file made before step 34
                "SELECT * FROM added_pages WHERE project = ? ORDER BY sort_order, id", (code,))] if columns(con, "added_pages") else []
            out["documents"] = [dict(r) for r in con.execute(                 # #74: the Supporting documents section's links
                "SELECT id, title, kind, url, date, sort_order, archived FROM documents WHERE project = ? AND archived IN (?, ?) "
                "ORDER BY sort_order, id", (code, *flags))]
            if self.review_cache is None:
                from clark import history                  # history imports this module, so it is read here
                self.review_cache = history.ReviewCache()
            attach_freshness(con, out, review_days_for(out["project"]), self.review_cache)
            out["gone_owners"] = gone_owner_names(con)             # row 1113: an owner archived from the people list, for a Work items filter
            out["commitments"] = list(COMMITMENTS)                 # #709: the flag's words, so the page never writes them itself
            return out
        finally:
            con.close()

    def had_sections(self, code):
        """Row 906: true when the project's section rows were once made (the seed, a new one) whatever has been deleted since."""
        return sections_were_made(self.con, code)

    def publish_inputs(self, code, fields, ask=False):
        """What clark.publish needs to make a report for project `code`: one project's rows with only the columns in `fields`
        ({table: columns}; every name is checked against the table's own columns, never taken as given), the links, labels,
        hidden rows, sections, label rules and the milestone dates' history, all read from ONE read-only connection in ONE
        transaction, so a write can't come between two reads. None when there is no such project (#39; a clark addition: creaite
        has no published page of its own data).
        Row 1417: `ask` (ask clark's read, never a published file) also allows the workstreams' lead, skips a workstreams column an older file
        has not got yet, and adds "ask_links": the links that have a workstream at one end."""
        con = connect(self.path, readonly=True)
        try:
            con.execute("BEGIN")
            try:
                def pick(table):
                    have = set(columns(con, table))
                    wanted = fields[table]
                    if ask and table == "workstreams":      # row 1417: a file not yet at this step reads without the new columns
                        wanted = tuple(c for c in wanted if c in have or c not in WORKSTREAM_ASK)
                    bad = [c for c in wanted if c not in have]
                    if bad:
                        raise Invalid(f"unknown field(s) for {table}: {', '.join(bad)}")
                    never = [c for c in wanted if c in NEVER_PUBLISH and not (ask and (table, c) == ("workstreams", "lead"))]
                    if never:
                        raise Invalid(f"{', '.join(never)} is never read for a published file")
                    return ", ".join(dict.fromkeys(wanted))

                picked_columns = pick("projects")
                p = con.execute(f"SELECT {picked_columns} FROM projects WHERE code = ?", (code,)).fetchone()
                if p is None:
                    return None
                data = {"project": dict(p)}
                for t in PUBLISH_TABLES:
                    picked_columns = pick(t)
                    data[t] = [dict(r) for r in con.execute(
                        f"SELECT {picked_columns} FROM {_table(t)} WHERE project = ? ORDER BY {PUBLISH_ORDER[t]}", (code,))]
                if "gantt_lines" in fields:                  # row 926: asked for by name; publish.select drops the eye-off lines and the hidden columns
                    picked_columns = pick("gantt_lines")
                    data["gantt_lines"] = [dict(r) for r in con.execute(
                        f"SELECT {picked_columns} FROM gantt_lines WHERE project = ? ORDER BY sort_order, id", (code,))]
                ids = {r["id"] for t in ("milestones", "actions", "raid", "decisions") for r in data[t]}
                mine_like = code + "-%"                      # every id of a project starts with its code and a hyphen
                #                                              (links are kept only when BOTH ends are this project's rows)
                data["links"] = [dict(r) for r in con.execute(
                    "SELECT from_item, to_item, kind FROM links WHERE from_item LIKE ? OR to_item LIKE ? "
                    "ORDER BY from_item, to_item", (mine_like, mine_like))
                                 if r["from_item"] in ids and r["to_item"] in ids]
                labelled = ids | {r["id"] for r in data["use_cases"]}      # use cases too: Sensitive must be seen on them
                data["labels"] = {}
                for r in con.execute("SELECT item_id, label FROM item_labels WHERE item_id LIKE ? "
                                     "ORDER BY item_id, label COLLATE NOCASE", (mine_like,)):
                    if r["item_id"] in labelled:
                        data["labels"].setdefault(r["item_id"], []).append(r["label"])
                mine = {r["id"] for r in data["milestones"]}
                extra = {}
                if ask:
                    extra["ask_links"] = [dict(r) for r in con.execute(
                        "SELECT from_item, to_item FROM links WHERE from_item LIKE ? OR to_item LIKE ? ORDER BY from_item, to_item",
                        (code + "-W-%", code + "-W-%"))]
                return {
                    **extra,
                    "data": data,
                    "hidden": [r["item_id"] for r in con.execute("SELECT item_id FROM report_hidden WHERE project = ?", (code,))],
                    "sections": [dict(r) for r in con.execute(
                        "SELECT id, type, title, body, beside, hidden, sort_order FROM report_sections WHERE project = ? "
                        "ORDER BY sort_order, id", (code,))],
                    "sections_deleted": all_sections_deleted(con, code),
                    "gone_owners": gone_owner_names(con),
                    "glance_tiles": [dict(r) for r in con.execute(           # #45: the same query as data_for's, in this transaction
                        "SELECT project, tile, hidden, outline, sort_order FROM glance_tiles WHERE project = ? "
                        "ORDER BY sort_order, tile", (code,))],
                    "label_rules": [dict(r) for r in con.execute("SELECT name, behaviour, default_choice FROM labels")],
                    "changes": [dict(r) for r in con.execute(
                        "SELECT apply_id, tbl, item_id, field, op, new_value FROM change_log WHERE tbl = 'milestones' "
                        "AND field = 'baseline_date' AND item_id LIKE ? ORDER BY rowid", (mine_like,)) if r["item_id"] in mine],
                    "undone": [r["apply_id"] for r in con.execute("SELECT apply_id FROM applies WHERE undone_at IS NOT NULL")],
                    "added_pages": [dict(r) for r in con.execute(            # row 1252: publish.select keeps only a page that is on for the client
                        "SELECT * FROM added_pages WHERE project = ? ORDER BY sort_order, id", (code,))],
                    "documents": [dict(r) for r in con.execute(              # #74: every one, archived too: publish.select keeps only what may go
                        "SELECT id, title, kind, url, date, sort_order, archived FROM documents WHERE project = ? "
                        "ORDER BY sort_order, id", (code,))],
                }
            finally:
                con.execute("COMMIT")
        finally:
            con.close()

    def log_publication(self, code, path, week_ending, sha256, by_user, client_path=None, word=0, number=None, same_as=None):
        """Record one published file: a `publications` row with the file's SHA-256, and nothing else. No change_log,
        no step and no write to any other table: a publication is a record of a file, not an edit (#39; Head ruling,
        28-10-2026), so Undo never meets it. The folder to offer next time is read back from the latest publication
        (`last_publish_folder`), not kept as a field of the project. `client_path` (#43) is the verified copy in the client
        folder, given only when To client was ticked and the copy read back with the same SHA-256; it is the same file, so it
        is never the Local path. `word` is 1 for a Word report (#48, Head ruling Q2: one row for the Word file, with its own SHA-256, beside the web page's).

        #120: the row also has its `number`: max + 1 for the project, taken in this same transaction as the insert (so two publishes
        cannot take one number), never reused (a publication is never deleted) and shared by every kind, Local only included. When the
        caller put a `number` in the file it wrote (from `next_publication`), that number must still be the next one or nothing is
        written and NumberTaken is raised, so the caller takes its files back. Returns the publication's seq; `number_of(seq)` reads
        its number.

        #368: `same_as` (a Word row only) is the seq of the web page this Word file is the copy of: the row then takes that page's number
        instead of the next one. It is refused (Invalid, nothing written) unless that row is a web publication of the same project that
        has no Word file yet; it cannot be combined with `number`. Without it a Word file takes the next number, as before."""
        if not str(by_user or "").strip():
            raise Invalid("a publication needs who made it (by_user)")
        if not re.fullmatch(r"[0-9a-f]{64}", str(sha256 or "")):
            raise Invalid("a publication needs the file's SHA-256")
        if not Path(str(path)).is_absolute():
            raise Invalid("a publication needs the file's full path")
        if type(word) is not int or word not in (0, 1):
            raise Invalid("a publication's word must be 0 or 1")
        if client_path is not None and not Path(str(client_path)).is_absolute():
            raise Invalid("a publication needs the client copy's full path")
        if same_as is not None and (type(same_as) is not int or word != 1 or number is not None):
            raise Invalid("only a Word file can share a web page's number, by the page's seq alone")
        if week_ending is not None:
            try:
                if not re.fullmatch(r"\d{4}-\d\d-\d\d", str(week_ending)):
                    raise ValueError
                date.fromisoformat(str(week_ending))
            except ValueError:
                raise Invalid(f"the report's date must be YYYY-MM-DD (got {week_ending!r})") from None
        if client_path is not None:
            if not Path(str(client_path)).is_absolute():
                raise Invalid("a publication needs the client copy's full path")
            if Path(str(client_path)) == Path(str(path)):
                raise Invalid("the client copy can't be the Local file")
        if self.con.in_transaction:
            raise Invalid("A publication can't be recorded in the middle of a step: finish the step first.")
        try:
            self.con.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as e:
            raise Invalid(_busy(e)) from e
        try:
            if not self.con.execute("SELECT 1 FROM projects WHERE code = ?", (code,)).fetchone():
                raise Invalid(f"project {code} isn't here")
            nxt = self.con.execute("SELECT coalesce(max(number), 0) + 1 FROM publications WHERE project = ?", (code,)).fetchone()[0]
            if number is not None and (type(number) is not int or number != nxt):
                raise NumberTaken(NUMBER_TAKEN)
            if same_as is not None:
                page = self.con.execute("SELECT number FROM publications WHERE seq = ? AND project = ? AND word = 0",
                                        (same_as, code)).fetchone()
                if page is None:
                    raise Invalid("That web page isn't one of this project's publications, so the Word file can't share its number.")
                if self.con.execute("SELECT 1 FROM publications WHERE project = ? AND number = ? AND word = 1",
                                    (code, page["number"])).fetchone():
                    raise Invalid(f"Publication {page['number']} already has its Word file.")
                nxt = page["number"]
            cur = self.con.execute(
                "INSERT INTO publications (project, week_ending, local_path, client_path, word, file_sha256, checks, by_user, number) "
                "VALUES (?, ?, ?, ?, ?, ?, 'not needed', ?, ?)",
                (code, week_ending, str(path), None if client_path is None else str(client_path), word, sha256, str(by_user).strip(), nxt))
            self.con.execute("COMMIT")
            seq = cur.lastrowid
        except BaseException:
            self.con.execute("ROLLBACK")
            raise
        if not word:
            self.keep_copy(code, nxt, path, sha256)
        return seq

    def keep_copy(self, code, number, source, sha256):
        """#443 (from #342): keep a copy of a web page's file in clark's own `published-copies` folder, beside this database, once the
        publication's row is in (so a refused number keeps nothing). The copy is made from the file at `source` only while it still
        holds the bytes whose SHA-256 the row has; it is written once, never changed and never removed (published_copies.py). It is
        best effort: a publication is made when its row is, so a copy that could not be kept is logged (#577: one line, no path and no hash) and listed as "Not kept".
        True when a copy was written. A Word file is not kept (its row has no page to open). #342: a copy of the page's data is kept
        beside it, cut from the same bytes (published_copies.keep)."""
        if str(self.path) == ":memory:":
            return False
        try:
            kept = published_copies.keep(self.path.parent, code, number, source, sha256)
        except Exception as e:   # noqa: BLE001  never let a copy that could not be kept undo a publication that was made
            LOG.warning("published copy not kept: publication %s of %s (%s)", number, code, type(e).__name__)      # #577: the kind only; a fault's words can hold a path
            return False
        if not kept:
            LOG.warning("published copy not kept: publication %s of %s (refused, already there, or the file changed)", number, code)
        return kept

    def archive_publication(self, code, number, by_user=None):
        """#342: archive Publication `number` of `code`: the list leaves it out, and nothing is removed or changed (its row, its kept
        page and its data copy stay as they are; FR-43c, archive never delete). The mark is written once beside the kept copies
        (published_copies.archive). #345: it is a plain write through this writer, logged as a history line (Archived) under a step of
        its own, and no Undo is offered for it (the log line names the publications table, which an Undo never puts back): Restore
        (`unarchive_publication`) is the way back. Refused in plain words when there is no such publication or it is archived
        already. True when archived."""
        return self._mark_publication(code, number, by_user, True)

    def unarchive_publication(self, code, number, by_user=None):
        """#345: take the archive mark off Publication `number` of `code` (Restore): the list shows it again. Nothing else is touched.
        Logged as a history line (Restored) and, as for archive, no Undo. Refused in plain words when there is no such publication
        or it is not archived. True when restored."""
        return self._mark_publication(code, number, by_user, False)

    def _mark_publication(self, code, number, by_user, on):
        if published_copies.file_name(code, number) is None:
            raise Invalid("Give the project's code and the publication's number.")
        if str(self.path) == ":memory:":
            raise Invalid("A publication can't be archived in a database that is not saved to a file.")
        if not self.con.execute("SELECT 1 FROM publications WHERE project = ? AND number = ?", (code, number)).fetchone():
            raise Invalid(f"There is no Publication {number} for {code}. Nothing was changed.")
        if published_copies.is_archived(self.path.parent, code, number) == on:
            raise Invalid(f"Publication {number} is already archived. Nothing was changed." if on
                          else f"Publication {number} is not archived. Nothing was changed.")
        # the line is written first, in a step the file change cannot outrun: a file that could not be changed rolls the line back
        with self.step("dashboard", by_user or platform.login_name(), place="report") as st:
            log(self.con, st, "publications", f"{code}-{number}", "archived", "0" if on else "1", "1" if on else "0", "update")
            if not (published_copies.archive if on else published_copies.unarchive)(self.path.parent, code, number):
                raise Invalid(f"Publication {number} could not be archived. Nothing was changed. Try again." if on
                              else f"Publication {number} could not be restored. Nothing was changed. Try again.")
        return True

    def next_publication(self, code):
        """The number the next publication of `code` will have (#120), to be put in the file before it is made. Nothing is reserved:
        log_publication refuses if it is no longer the next one. Every row counts, whatever its kind. Read-only."""
        return self.con.execute("SELECT coalesce(max(number), 0) + 1 FROM publications WHERE project = ?", (code,)).fetchone()[0]

    def record_pdf_name(self, seq, name):
        """Name the PDF file saved with the publication `seq` (#269). It is a file name only (no folder), set once: a row that
        already has a name is never changed, and a `seq` that is not there changes nothing. Like the row itself it is no step
        and no change_log line, so Undo never meets it. Returns True when the name was written."""
        name = str(name or "")
        if not name or len(name) > 255 or "/" in name or "\\" in name or "\x00" in name:
            raise Invalid("a PDF's name must be a file name, with no folder in it")
        if self.con.in_transaction:
            raise Invalid("A PDF's name can't be recorded in the middle of a step: finish the step first.")
        try:
            self.con.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as e:
            raise Invalid(_busy(e)) from e
        try:
            cur = self.con.execute("UPDATE publications SET pdf_name = ? WHERE seq = ? AND pdf_name IS NULL", (name, seq))
            self.con.execute("COMMIT")
            return cur.rowcount == 1
        except BaseException:
            self.con.execute("ROLLBACK")
            raise

    def web_publication_seq(self, code, number):
        """The seq of project `code`'s web publication numbered `number` (#368), or None. Read-only."""
        r = self.con.execute("SELECT seq FROM publications WHERE project = ? AND number = ? AND word = 0", (code, number)).fetchone()
        return r["seq"] if r else None

    def word_copy_exists(self, code, number):
        """Whether project `code`'s publication `number` already has its Word file (#368). Read-only."""
        return self.con.execute("SELECT 1 FROM publications WHERE project = ? AND number = ? AND word = 1", (code, number)).fetchone() is not None

    def number_of(self, seq):
        """The publication number of the `publications` row `seq` (#120), or None. Read-only."""
        r = self.con.execute("SELECT number FROM publications WHERE seq = ?", (seq,)).fetchone()
        return r["number"] if r else None

    def latest_publication(self, code):
        """The project's latest publication for the report bar (#43): {"at", "to_client"} (when, and whether a verified copy went
        into the client folder), or None. Read-only; no path and no hash leave it."""
        r = self.con.execute("SELECT at, client_path FROM publications WHERE project = ? ORDER BY seq DESC LIMIT 1",
                             (code,)).fetchone()
        return {"at": r["at"], "to_client": r["client_path"] is not None} if r else None

    def last_publish_folder(self, code):
        """The folder the project's report was last published to (from the latest `publications` row), or None."""
        r = self.con.execute("SELECT local_path FROM publications WHERE project = ? AND local_path IS NOT NULL "
                             "ORDER BY seq DESC LIMIT 1", (code,)).fetchone()
        return str(Path(r["local_path"]).parent) if r else None

    EMAIL_MODES = ("update_request", "chase", "decision")
    EMAIL_MAX_IDS = 50
    EMAIL_REPEAT_SECONDS = 10               # the same press from a second tab inside this long is the same record

    def log_email_sent(self, code, ids, mode, day, by_user, today=None, person=None, subject=None):
        """Record one press of "I sent it" in the Draft email editor (#50): an `email_sent` row (project, who, when, mode, the day it
        was sent) and one `email_sent_items` row for each item asked about. Never the email's text or address. Like a publication it
        is a record of something done outside clark, not an edit: no step, no change_log, no Undo. Refused in plain words, before
        anything is written: a project that isn't here or is archived, a mode that isn't one of the three, no id or more than 50, an
        id that is not a work item (action, risk or issue, decision) of this project, a day that is not a real date or is more than
        one day either side of the server's today (a time zone may differ by that much), and no name for who pressed it. Duplicate ids count once. One
        transaction. Returns the record's number.

        Row 983: with a `subject` (the server's own, composed again from the ticks, never the page's) the one History sentence is
        written once, in the same transaction, as an item_events row with no change (place "email", item_id "sent:<seq>", the
        sentence in src_ref): an existing history store, no schema change, and the email_sent rows still hold ids, mode and day only. `person` is a
        people id; the name in the sentence is that record's name now (a snapshot: a later rename does not rewrite it), and a
        person who is not on file, or none, gives the sentence without a name. A press repeated inside the repeat window writes nothing more."""
        if not str(by_user or "").strip():
            raise Invalid("Add your name in Settings, then try again. Nothing was saved.")
        if mode not in self.EMAIL_MODES:
            raise Invalid("That kind of email isn't one clark records. Choose Update request, Chase or Decision. Nothing was saved.")
        if not isinstance(ids, (list, tuple)) or not all(isinstance(i, str) for i in ids):
            raise Invalid("Tick at least one item before you press I sent it. Nothing was saved.")
        ids = list(dict.fromkeys(i.strip() for i in ids if i.strip()))
        if not ids:
            raise Invalid("Tick at least one item before you press I sent it. Nothing was saved.")
        if len(ids) > self.EMAIL_MAX_IDS:
            raise Invalid(f"At most {self.EMAIL_MAX_IDS} items can be recorded in one email. Send it in parts. Nothing was saved.")
        try:
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", str(day)):
                raise ValueError
            sent = date.fromisoformat(str(day))
        except ValueError:
            raise Invalid("The date this page sent is not a real date. Reload the page and try again. Nothing was saved.") from None
        server_day = today or date.today()                      # the server's own clock; the page's day is only accepted within a day of it
        if sent < server_day - timedelta(days=1):
            raise Invalid("The date on this computer is too far in the past to be right. Check its clock, then reload the page and try again. Nothing was saved.")
        if sent > server_day + timedelta(days=1):
            raise Invalid("The date on this computer is ahead of today. Check its clock, then reload the page and try again. Nothing was saved.")
        if self.con.in_transaction:
            raise Invalid("Another change is still being saved. Wait a moment, then try again. Nothing was saved.")
        try:
            self.con.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as e:
            raise Invalid(_busy(e)) from e
        try:
            row = self.con.execute("SELECT archived FROM projects WHERE code = ?", (code,)).fetchone()
            if row is None:
                raise Invalid("There is no project with that code. Nothing was saved.")
            if row["archived"]:
                raise Invalid(f"{EMAIL_PROJECT_ARCHIVED} Nothing was saved.")
            def ours(item):
                return any(self.con.execute(f"SELECT 1 FROM {_table(table)} WHERE project = ? AND id = ?", (code, item)).fetchone()
                           for table in ("actions", "raid", "decisions"))
            if not all(ours(i) for i in ids):
                raise Invalid("One of the ticked items is not in this project. Reload the page and tick again.")
            # #258: an item the email could not have been about (left out of the report, closed, or labelled to be kept out) is refused.
            values = list(ids)
            if (self.con.execute(f"SELECT 1 FROM report_hidden WHERE project = ? AND item_id IN ({', '.join('?' * len(values))})",
                                 (code, *values)).fetchone()
                    or self.sensitive_among(values)
                    or any(self.con.execute(f"SELECT 1 FROM {_table(t)} WHERE project = ? AND id IN ({', '.join('?' * len(values))}) "
                                            "AND (archived = 1 OR status IN (?, ?))", (code, *values, *states)).fetchone()
                           for t, states in (("actions", ("Closed", "Cancelled")), ("raid", ("Closed", "Cancelled")),
                                             ("decisions", ("Withdrawn", "Withdrawn"))))):
                raise Invalid("One of the ticked items can't be recorded: it is hidden, closed or labelled to be kept out of emails. Nothing was saved. Reload the page and tick again.")
            # The same person pressing the same record again within seconds (a second tab) is the same record, not a second chase.
            for r in self.con.execute("SELECT seq FROM email_sent WHERE project = ? AND day = ? AND mode = ? AND by_user = ? "
                                      "AND at >= datetime('now', ?)",
                                      (code, str(day), mode, str(by_user).strip(), f"-{self.EMAIL_REPEAT_SECONDS} seconds")).fetchall():
                if {x["item_id"] for x in self.con.execute("SELECT item_id FROM email_sent_items WHERE seq = ?", (r["seq"],))} == set(ids):
                    self.con.execute("COMMIT")
                    return r["seq"]
            seq = self.con.execute("INSERT INTO email_sent (project, day, mode, by_user) VALUES (?, ?, ?, ?)",
                                   (code, str(day), mode, str(by_user).strip())).lastrowid
            self.con.executemany("INSERT INTO email_sent_items (seq, item_id) VALUES (?, ?)", [(seq, i) for i in ids])
            if isinstance(subject, str) and subject.strip():
                name = ""
                if isinstance(person, str) and person:
                    found = self.con.execute("SELECT name FROM people WHERE id = ?", (person,)).fetchone()
                    name = found["name"] if found else ""
                self.con.execute("INSERT INTO item_events (at, apply_id, item_id, change, kind, route, place, origin, actor, src_ref, undoes) "
                                 "VALUES (?, NULL, ?, NULL, 'change', 'dashboard', 'email', NULL, 'you', ?, NULL)",
                                 (now(), EMAIL_NOTE_KEY + str(seq), email_note(name, day, subject)))
            self.con.execute("COMMIT")
            return seq
        except BaseException:
            self.con.execute("ROLLBACK")
            raise

    def sensitive_among(self, ids):
        """True when any of the item ids carries a label kept off every client file (excluded_label_names: the one rule publish.py and
        changes.py use too), so the sent record refuses it here."""
        values = list(ids)
        if not values:
            return False
        blocked = excluded_label_names(dict(r) for r in self.con.execute("SELECT name, behaviour, default_choice FROM labels"))
        return any(str(r["label"]).casefold() in blocked for r in self.con.execute(
            f"SELECT label FROM item_labels WHERE item_id IN ({', '.join('?' * len(values))})", values))

    def email_sent_for(self, code, limit=200):
        """The project's sent records, newest first (at most `limit`, never more than 200): [{seq, at, day, mode, by_user, ids}],
        from a read-only connection. Chase counts for the tone come from this (draft_email.chase_counts)."""
        con = connect(self.path, readonly=True)
        try:
            out = []
            for r in con.execute("SELECT seq, at, day, mode, by_user FROM email_sent WHERE project = ? ORDER BY seq DESC LIMIT ?",
                                 (code, max(1, min(int(limit), 200)))):
                ids = [x["item_id"] for x in con.execute("SELECT item_id FROM email_sent_items WHERE seq = ? ORDER BY item_id", (r["seq"],))]
                out.append({"seq": r["seq"], "at": r["at"], "day": r["day"], "mode": r["mode"], "by_user": r["by_user"], "ids": ids})
            return out
        finally:
            con.close()

    def undo(self, step_id, by_user, place=None):
        """Reverse step `step_id` as a new step (creaite's undo-changes). Returns {"step_id", "reversed", "skipped"}; each
        skipped row names its ref, why, and the later step that changed it (by_step) when there is one. step_id is None when
        nothing could be put back (no step is written then).

        The new step's rows say which change_log rows they put back (via "revert:<rowids>"), and only rows actually put back
        are named: a row that is skipped stays in force. The step reversed keeps undone_at NULL, except that undoing an undo
        sets undone_at on that undo's step, once at least one row is put back, so the change it reversed is in force again.
        An undo of an undo can't be undone a third time (the change can be made again instead)."""
        with self.step("undo", by_user, place=place) as st:
            con = self.con
            a = con.execute("SELECT * FROM applies WHERE apply_id = ?", (step_id,)).fetchone()
            if a is None:
                raise Invalid(f"There's no step {step_id} to undo.")
            rows = [dict(r) for r in con.execute("SELECT rowid, * FROM change_log WHERE apply_id = ? ORDER BY rowid",
                                                 (step_id,))]
            undoing_a_revert = bool(rows) and all(str(r["via"]).startswith(REVERT_VIA) for r in rows)
            if a["undone_at"]:
                raise Invalid(f"Step {step_id} has been undone already.")
            reverted = reverted_rowids(con)
            real = [r for r in rows if r["field"] not in ("note", "updated_at") and r["via"] != SEED_VIA]   # the rows an undo can put back
            if not undoing_a_revert and real and all(r["rowid"] in reverted for r in real):
                raise Invalid(f"Step {step_id} has been undone already.")
            if undoing_a_revert:
                named = {int(x) for r in rows for x in str(r["via"])[len(REVERT_VIA):].split(",") if x.strip().isdigit()}
                if any(con.execute("SELECT 1 FROM change_log WHERE rowid = ? AND via LIKE 'revert:%'", (n,)).fetchone()
                       for n in sorted(named)):
                    raise Invalid(f"Step {step_id} undid an undo, so it can't be undone again. Make the change again instead.")
            st.via = PENDING_VIA
            done, skipped = revert_plan(con, rows, st, undoing_a_revert)
            new = st.peek_apply_id()
            if new is not None:
                con.execute("UPDATE change_log SET via = ? WHERE apply_id = ? AND via = ?",
                            (REVERT_VIA + ",".join(str(d["rowid"]) for d in done), new, PENDING_VIA))
                if undoing_a_revert and done:        # the change this undo reversed is in force again
                    con.execute("UPDATE applies SET undone_at = ? WHERE apply_id = ?", (now(), step_id))
            return {"step_id": new, "reversed": done, "skipped": skipped}

    def undo_many(self, step_ids, by_user, dry=False):
        """#197: reverse several steps, newest first, as ONE new step (its src_ref is BATCH_UNDO), so one Undo of it puts them all
        back (Store.undo of a revert step). Returns Store.undo's shape; each entry also says its `step`. A step that is an undo, or
        that has been undone already, is skipped and named, never refused. Each later step's put-back rows count as gone while an
        earlier one is judged, so a change and the creation it followed go back together. `dry=True` is the preview: the very same
        run, always rolled back. A step that isn't there refuses the whole request; nothing is written then."""
        ids = sorted({int(i) for i in step_ids}, reverse=True)
        if not ids or len(ids) > MAX_UNDO_MANY:
            raise Invalid(f"Choose 1 to {MAX_UNDO_MANY} changes to undo.")
        with self.step("undo", by_user, src_ref=BATCH_UNDO, dry=dry) as st:
            con, done_all, skipped_all = self.con, [], []
            st.via = PENDING_VIA
            for sid in ids:
                a = con.execute("SELECT undone_at FROM applies WHERE apply_id = ?", (sid,)).fetchone()
                rows = [dict(r) for r in con.execute("SELECT rowid, * FROM change_log WHERE apply_id = ? ORDER BY rowid", (sid,))]
                if a is None or not rows:
                    raise Invalid(f"There's no step {sid} to undo.")
                real, reverted = [r for r in rows if r["field"] not in ("note", "updated_at") and r["via"] != SEED_VIA], reverted_rowids(con)
                why = ("is an undo" if all(str(r["via"]).startswith(REVERT_VIA) for r in rows) else
                       "already undone" if a["undone_at"] or (real and all(r["rowid"] in reverted for r in real)) else None)
                if why:
                    done, skipped = [], [{"rowid": r["rowid"], "ref": r["item_id"], "field": r["field"], "why": why, "by_step": None}
                                         for r in real]
                else:
                    done, skipped = revert_plan(con, rows, st, False)
                tbl = {r["rowid"]: r["tbl"] for r in rows}
                done_all += [dict(d, step=sid, table=tbl.get(d["rowid"])) for d in done]
                skipped_all += [dict(x, step=sid, table=tbl.get(x["rowid"])) for x in skipped]
                if st.peek_apply_id() is not None:      # the rows put back so far count as gone for the older steps still to come
                    con.execute("UPDATE change_log SET via = ? WHERE apply_id = ? AND via LIKE 'revert:%'",
                                (REVERT_VIA + ",".join(str(d["rowid"]) for d in done_all), st.peek_apply_id()))
            return {"step_id": None if dry else st.peek_apply_id(), "reversed": done_all, "skipped": skipped_all}

    def batch_undo_steps(self, apply_id):
        """#197: the steps a batch undo (Store.undo_many) reversed, oldest first, or None when `apply_id` is not one. Read only."""
        if not self.con.execute("SELECT 1 FROM item_events WHERE apply_id = ? AND src_ref = ? LIMIT 1", (apply_id, BATCH_UNDO)).fetchone():
            return None
        vias = [r[0] for r in self.con.execute("SELECT via FROM change_log WHERE apply_id = ?", (apply_id,))]
        if not vias or not all(str(v).startswith(REVERT_VIA) for v in vias):
            return None
        named = {int(x) for v in vias for x in str(v)[len(REVERT_VIA):].split(",") if x.strip().isdigit()}
        return sorted({r[0] for n in sorted(named) for r in self.con.execute(
            "SELECT apply_id FROM change_log WHERE rowid = ?", (n,)) if r[0] is not None})

    def step_rows(self, apply_id):
        """What step `apply_id` wrote, read only: [{"table", "key", "field", "via", "op"}], one per change_log row, oldest first; [] for a step
        that wrote nothing or is not there. #65: so /api/undo can refuse a step that is not the report's before it asks for an
        undo. It changes nothing. #45: each row also says its `field`, so an Undo can check the field and not only the table."""
        return [{"table": r["tbl"], "key": r["item_id"], "field": r["field"], "via": r["via"], "op": r["op"]} for r in self.con.execute(
            "SELECT tbl, item_id, field, via, op FROM change_log WHERE apply_id = ? ORDER BY rowid", (apply_id,))]

    def step_undone(self, apply_id, reverted=None):
        """Whether step `apply_id` has been undone already: every row it really wrote (not a note, an updated_at stamp or a starting
        section) has been put back by an undo still in force, or the step's applies row says undone_at: the two rules undo_many skips a step by. Read only. #377: a caller that asks about
        many steps passes `reverted` (reverted_rowids, computed once) so it is not rescanned for every step."""
        flagged = self.con.execute("SELECT undone_at FROM applies WHERE apply_id = ?", (apply_id,)).fetchone()
        if flagged and flagged[0]:                         # #600: the flag undo_many also skips a step by
            return True
        real = [r[0] for r in self.con.execute("SELECT rowid FROM change_log WHERE apply_id = ? AND field NOT IN ('note', 'updated_at') "
                                               "AND via != ?", (apply_id, SEED_VIA))]
        back = (reverted if reverted is not None else reverted_rowids(self.con)) if real else set()
        return bool(real) and all(r in back for r in real)

    def step_actors(self, apply_id):
        """Who made step `apply_id`, read only (#47e): the set of item_events actors for it ('you', 'clark'); empty when it wrote no
        event or is not there. So /api/undo takes a step on the assistant route only when ask clark itself made it."""
        return {r[0] for r in self.con.execute("SELECT DISTINCT actor FROM item_events WHERE apply_id = ?", (apply_id,))}

    def history(self, ref):
        from clark import history
        return history.history(self.con, ref)

    def settings_ready(self):
        """True when this file has the settings step's table with its one row (#47). A file without them makes the settings route
        say so instead of failing, and asking reads as off (ASK_WHEN_MISSING)."""
        try:
            have = self.con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'app_settings'").fetchone()
            return bool(have and self.con.execute("SELECT 1 FROM app_settings WHERE id = 1").fetchone())
        except sqlite3.Error:
            return False

    def connectors_ready(self):
        """True when this file has the connector switches' step (row 1306): both tables, and a row for each of the five connectors."""
        try:
            have = {r[0] for r in self.con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name IN ('connector_switches', 'project_connectors')")}
            return have == {"connector_switches", "project_connectors"} and \
                self.con.execute("SELECT count(*) FROM connector_switches").fetchone()[0] == len(CONNECTORS)
        except sqlite3.Error:
            return False

    def connector_switches(self):
        """{connector: bool}, the global switch of each of the five connectors. A file without the step, a row that is missing, a value that
        is not exactly 1 and any database error all read as Off: it never fails open. Read only."""
        out = {c: False for c in CONNECTORS}
        try:
            if self.connectors_ready():
                for c, v in self.con.execute("SELECT connector, is_on FROM connector_switches"):
                    if c in out:
                        out[c] = v == 1 and c not in HIDDEN_CONNECTORS
        except sqlite3.Error:
            return {c: False for c in CONNECTORS}
        return out

    def project_connectors_off(self, project):
        """The connectors this project keeps Off, as a tuple in CONNECTORS' order. Read only; an unknown project has none."""
        try:
            if not self.connectors_ready():
                return ()
            got = {r[0] for r in self.con.execute("SELECT connector FROM project_connectors WHERE project_id = ? AND off = 1", (project,))}
        except sqlite3.Error:
            return ()
        return tuple(c for c in CONNECTORS if c in got)

    def connector_allowed(self, connector, project):
        """True only when the connector's global switch is On and the project has not turned it Off: Off wins. An unknown name, an unknown
        project, a file without the step and any database error read as False. Read only."""
        if connector not in CONNECTORS:
            return False
        return self.connector_switches()[connector] and connector not in self.project_connectors_off(project)

    def ask_files_on(self):
        """True only while files may be added to a question on this computer (row 1294): the one row's ask_files is exactly 1. A file without
        the column, a value that is not 1 and any database error read as False: it never fails open. Read only."""
        try:
            if not self.settings_ready() or "ask_files" not in columns(self.con, "app_settings"):
                return False
            row = self.con.execute("SELECT ask_files FROM app_settings WHERE id = 1").fetchone()
        except sqlite3.Error:
            return False
        return row is not None and row[0] == 1

    def ask_files_off_here(self, project):
        """True when `project` keeps files off for itself (row 1294). An unknown project, a file without the column and any database error read
        as True (off): it never fails open. Read only."""
        try:
            if "ask_files_off" not in columns(self.con, "projects"):
                return True
            row = self.con.execute("SELECT ask_files_off FROM projects WHERE code = ?", (project,)).fetchone()
        except sqlite3.Error:
            return True
        return row is None or row[0] != 0

    def ask_files_allowed(self, project):
        """True only when the computer-wide Files switch is on and `project` has not turned files off for itself: off wins. Read only."""
        return self.ask_files_on() and not self.ask_files_off_here(project)

    def ask_pictures_on(self):
        """True only while a picture may be added to a question on this computer (row 1786): the one row's ask_pictures is exactly 1. A file without
        the column, a value that is not 1 and any database error read as False: it never fails open. Read only."""
        try:
            if not self.settings_ready() or "ask_pictures" not in columns(self.con, "app_settings"):
                return False
            row = self.con.execute("SELECT ask_pictures FROM app_settings WHERE id = 1").fetchone()
        except sqlite3.Error:
            return False
        return row is not None and row[0] == 1

    def ask_pictures_off_here(self, project):
        """True when `project` keeps pictures off for itself (row 1786). An unknown project, a file without the column and any database error read
        as True (off): it never fails open. Read only."""
        try:
            if "ask_pictures_off" not in columns(self.con, "projects"):
                return True
            row = self.con.execute("SELECT ask_pictures_off FROM projects WHERE code = ?", (project,)).fetchone()
        except sqlite3.Error:
            return True
        return row is None or row[0] != 0

    def ask_pictures_allowed(self, project):
        """True only when the computer-wide Pictures switch is on and `project` has not turned pictures off for itself: off wins. Read only."""
        return self.ask_pictures_on() and not self.ask_pictures_off_here(project)

    def ask_new_projects_on(self):
        """True only while a project made now starts with asking on (row 1294): the one row's ask_new_projects is exactly 1. A file without the
        column, a value that is not 1 and any database error read as False, so a new project never starts with asking on by mistake. Read only."""
        try:
            if not self.settings_ready() or "ask_new_projects" not in columns(self.con, "app_settings"):
                return False
            row = self.con.execute("SELECT ask_new_projects FROM app_settings WHERE id = 1").fetchone()
        except sqlite3.Error:
            return False
        return row is not None and row[0] == 1

    def ask_off_here(self, project):
        """True when asking is off for `project` itself (row 1294). An unknown project, a file without the column and any database error read as
        True (off): it never fails open. Read only."""
        try:
            if "ask_off" not in columns(self.con, "projects"):
                return True
            row = self.con.execute("SELECT ask_off FROM projects WHERE code = ?", (project,)).fetchone()
        except sqlite3.Error:
            return True
        return row is None or row[0] != 0

    def ask_allowed(self, project):
        """True only when the computer-wide switch (ask_enabled) is on and `project` has not turned asking off: either off wins. Read only."""
        return self.ask_enabled() is True and not self.ask_off_here(project)

    def ask_enabled(self):
        """True only while asking is on for this computer (#47): the one row's switch is 1. The server calls this before anything is
        sent to a model. It never fails open: a file with no such table or row, a value that is not exactly 1, or any database
        error reads as ASK_WHEN_MISSING (off). Read only."""
        try:
            if not self.settings_ready():
                return ASK_WHEN_MISSING
            row = self.con.execute("SELECT ask_enabled FROM app_settings WHERE id = 1").fetchone()
        except sqlite3.Error:
            return ASK_WHEN_MISSING
        return row is not None and row[0] == 1

    def theme(self):
        """The install's Theme, 'classic' or 'cards' (row 1269). Anything but exactly one of those two, a file with no such column, table or row,
        or any database error, reads as THEME_WHEN_MISSING ('cards': today's look). Read only."""
        try:
            if not self.settings_ready() or "theme" not in columns(self.con, "app_settings"):
                return THEME_WHEN_MISSING
            row = self.con.execute("SELECT theme FROM app_settings WHERE id = 1").fetchone()
        except sqlite3.Error:
            return THEME_WHEN_MISSING
        return row[0] if row is not None and row[0] in THEMES else THEME_WHEN_MISSING

    def ask_instructions(self, code=None):
        """The standing instructions of asking (row 1294): the text for all projects (`code` None), or the project's own. '' when there is none, when
        the file has no such column, table or row, or on any database error: nothing is ever invented. Read only."""
        table = "app_settings" if code is None else "projects"
        try:
            if "ask_instructions" not in columns(self.con, table):
                return ""
            if code is None:      # fixed SQL per table
                row = self.con.execute("SELECT ask_instructions FROM app_settings WHERE id = 1").fetchone()
            else:
                row = self.con.execute("SELECT ask_instructions FROM projects WHERE code = ?", (code,)).fetchone()
        except sqlite3.Error:
            return ""
        return row[0] if row is not None and isinstance(row[0], str) else ""

    def milestone_moves(self, code):
        """#136: the date and state history of a project's live milestones, for Movement (owner only: never published, never in
        data_for or publish_inputs). One read-only connection, one transaction, one query on MOVE_FIELDS (the internal note is not
        among them), which uses the index on change_log's item_id. Writes nothing. None when there is no such project, else
        {"project", "milestones": {id: {"original", "total", "events"}}, "truncated"}: every live milestone (one with no changes
        has events []; the step that made it is not listed), its events newest first in history.history's shape (plus the last decision ID its step names and src_ref
        when it is Movement), at most MOVE_PER_MILESTONE each and MOVE_PER_PROJECT in all (the newest across the project);
        `total` counts them before the cut and `truncated` says something was cut. A note row is kept only in a step that also
        has a date, status, state or Movement row, so a note written alone (a Hold's dated line) never comes out."""
        read = _move_read(self.path, code)
        if read is None:
            return None
        live, rows, reverted = read
        by_milestone = {m: [] for m in live}
        for r in rows:
            if r["item_id"] in by_milestone:
                by_milestone[r["item_id"]].append(r)
        out = {mid: _move_block(mid, mine, reverted) for mid, mine in by_milestone.items()}
        truncated = any(len(b["events"]) < b["total"] for b in out.values())
        if sum(len(b["events"]) for b in out.values()) > MOVE_PER_PROJECT:
            _cut_project_moves(out)
            truncated = True
        return {"project": code, "milestones": out, "truncated": truncated}


def _move_read(path, code):
    """milestone_moves, the read: (live milestone ids, change rows oldest first, reverted rowids) in one read-only transaction, or None
    when there is no such project."""
    con = connect(path, readonly=True)
    try:
        con.execute("BEGIN")
        if con.execute("SELECT 1 FROM projects WHERE code = ?", (code,)).fetchone() is None:
            return None
        live = [r["id"] for r in con.execute("SELECT id FROM milestones WHERE project = ? AND archived = 0 ORDER BY id", (code,))]
        rows = sorted(con.execute(MOVE_SQL % ", ".join("?" * len(MOVE_FIELDS)), (code + "-M-", code + "-M.") + MOVE_FIELDS),
                      key=lambda r: r["rowid"])
        return live, rows, reverted_rowids(con)
    finally:
        con.close()


def _move_original(mine, reverted):
    """The first agreed date still standing: the first baseline_date row that was not undone or reverted."""
    return next((r["new_value"] for r in mine if r["field"] == "baseline_date" and r["new_value"] is not None
                 and r["undone_at"] is None and not str(r["via"]).startswith(REVERT_VIA)
                 and r["rowid"] not in reverted), None)


def _move_events(mid, mine, reverted):
    """One milestone's events, newest first: the step that made it is left out, and a note row stays only in a step that also has a date,
    status, state or Movement row."""
    beside = {r["apply_id"] for r in mine if r["field"] in MOVE_DATED}
    steps = {}
    for r in mine:
        if r["field"] == "note":
            steps.setdefault(r["apply_id"], []).append(r["new_value"] or "")
    made = {r["apply_id"] for r in mine if r["field"] == "id"}     # the step that made the milestone is not a movement
    shown = [r for r in mine if r["apply_id"] not in made and (r["field"] != "note" or r["apply_id"] in beside)]
    undone_by = {r["undoes"]: r["event_id"] for r in shown if r["undoes"] is not None}
    events = []
    for r in shown:
        found = MOVE_DECISION.findall(" ".join(steps.get(r["apply_id"], ())))
        events.append({
            "event_id": r["event_id"], "at": r["at"], "step": r["apply_id"], "by_user": r["by_user"], "table": "milestones",
            "ref": r["item_id"], "field": r["field"], "before": r["old_value"], "after": r["new_value"], "op": r["op"],
            "route": r["route"], "place": r["place"], "origin": r["origin"], "actor": r["actor"],
            "src_ref": r["src_ref"] if r["src_ref"] == MOVE_PLACE_NAME else None, "decision": found[-1] if found else "",
            "undoes": r["undoes"], "is_undo": str(r["via"]).startswith(REVERT_VIA),
            "undone_by": undone_by.get(r["event_id"]), "in_force": not r["undone_at"] and r["rowid"] not in reverted})
    events.sort(key=lambda e: e["event_id"], reverse=True)
    return events


def _move_block(mid, mine, reverted):
    """One milestone's reply block: original, total, moves and the events cut to MOVE_PER_MILESTONE."""
    from clark import milestone_rows        # the count of moves is made here, over the whole history, before any cut
    events = _move_events(mid, mine, reverted)
    # Same counting rule as the Movement page's list and card (one function, milestone_rows.moves); test_store_movement pins the two together.
    moves = milestone_rows.moves(milestone_rows.movement(events, mid))
    return {"original": _move_original(mine, reverted), "total": len(events), "moves": moves,
            "events": cut_whole_steps(events, MOVE_PER_MILESTONE)}


def _cut_project_moves(out):
    """Keep the newest whole steps across the project, at most MOVE_PER_PROJECT events (the newest step is always kept)."""
    groups = {}
    for b_id, b in out.items():
        for e in b["events"]:
            groups.setdefault((b_id, e["step"]), []).append(e)
    keep, used = set(), 0
    for key, g in sorted(groups.items(), key=lambda kv: max(e["event_id"] for e in kv[1]), reverse=True):
        if keep and used + len(g) > MOVE_PER_PROJECT:
            break
        keep.add(key)
        used += len(g)
    for b_id, b in out.items():
        b["events"] = [e for e in b["events"] if (b_id, e["step"]) in keep]


OWNER_TEXT = {"actions": "owner", "raid": "owner", "milestones": "owner", "workstreams": "lead", "decisions": "made_by", "use_cases": "owner"}   # #115: the text column beside each owner_id


def gone_owner_names(con):
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'people'").fetchone():
        return []
    tidy = lambda n: " ".join(str(n or "").split()).casefold()
    live = {tidy(r[0]) for r in con.execute("SELECT name FROM people WHERE archived = 0")}
    return sorted({tidy(r[0]) for r in con.execute("SELECT name FROM people WHERE archived = 1")} - live - {""})


def _live_person(con, ref):
    row = fetch(con, "people", ref)
    if row is None:
        raise Invalid(f"{ref} is not on the people list")
    if row["archived"]:
        raise Invalid(f"{row['name']} is archived. Restore them first.")
    return dict(row)


def _repoint_owner_text(step, old_id, new_id, name):
    """#115: every live (not archived) row that points at `old_id` gets owner_id `new_id` and the owner text `name`, in the caller's
    step and through the one writer (each field logged). Returns how many rows changed."""
    con, n = step.con, 0
    for table, col in OWNER_TEXT.items():
        for (key,) in con.execute(f"SELECT id FROM {_table(table)} WHERE owner_id = ? AND archived = 0 ORDER BY id", (old_id,)).fetchall():
            step.update(table, key, {col: name, "owner_id": new_id})
            n += 1
    return n


class Step:
    """The step being written: who, how (route, place, origin, actor), and its applies row once it has one."""

    def __init__(self, store, via, by_user, place, origin, actor, src_ref):
        route = "undo" if via == "undo" else via
        if route not in ROUTES:
            raise Invalid(f"unknown route {via!r}")
        if place is not None and place not in PLACES or origin is not None and origin not in ORIGINS or actor not in ACTORS:
            raise Invalid("unknown place, origin or actor")
        if not str(by_user or "").strip():
            raise Invalid("a step needs who made it (by_user)")
        self.store, self.con = store, store.con
        self.via, self.route, self.place, self.origin, self.actor, self.src_ref = via, route, place, origin, actor, src_ref
        self.by_user = str(by_user).strip()
        self._apply_id = None
        self.committed = False                 # Row 1293: set once COMMIT has run, so a fault after it is known to have saved
        self.result = {}                       # #126: what a project's archive or restore did: {"counts": {table: n}, "found_step": bool}

    def apply_id(self):
        """This step's applies row, made the first time something is logged."""
        if self._apply_id is None:
            cur = self.con.execute("INSERT INTO applies (at, proposals, by_user, device, utc_offset) VALUES (?, '[]', ?, ?, ?)",
                                   (now(), self.by_user, self.store.device, checked_offset(local_offset())))
            self._apply_id = cur.lastrowid
        return self._apply_id

    def forget_apply_id(self):
        """The applies row was rolled back with a failed group: the next write makes a new one."""
        self._apply_id = None

    def peek_apply_id(self):
        """This step's applies row, or None if nothing is written yet."""
        return self._apply_id

    def is_hidden(self, project, item_id):
        """#487: read only. Whether a report_hidden row already hides this item (its key is project + item, so a second would fail)."""
        return self.con.execute("SELECT 1 FROM report_hidden WHERE project = ? AND item_id = ?", (project, item_id)).fetchone() is not None

    def create(self, kind, values):
        """A new row; returns its ref (the ID clark gives it, or its key). A new project takes asking's starting value (row 1294): its ask_off
        is the opposite of app_settings.ask_new_projects, written in this same step, unless the caller says its own."""
        if kind == "projects" and "ask_off" not in values and "ask_off" in columns(self.con, "projects"):
            values = {**values, "ask_off": 0 if self.store.ask_new_projects_on() else 1}
        if kind == "projects" and "brand" not in values and "brand" in columns(self.con, "projects"):          # row 1299 AP22: a new project starts with the Defaults brand
            values = {**values, "brand": brand_default(self.con)}
        return write_item(self.con, {"table": kind, "op": "new", "values": dict(values)}, self)

    def seed_sections(self, code):
        """clark (#65, FR-10): give a project that has no report sections (one made before #65) the default ones, in THIS step,
        with the ids and places a new project gets. An Undo of the step takes back the change only: the seed stays (SEED_VIA)."""
        if self.store.read("report_sections", code):
            raise Invalid(f"{code} has its report sections already.")
        _seed_sections(self.con, code, self)

    def seed_tiles(self, code):
        """clark (#45): give a project that has no tile rows the four default ones, in THIS step, as history only (SEED_VIA). An
        Undo of the step takes back the change only: the tiles stay. Refused when the project has tile rows already."""
        if self.store.read("glance_tiles", code):
            raise Invalid(f"{code} has its At a glance tiles already.")
        _seed_tiles(self.con, code, self)

    def update(self, kind, ref, changes, rebaseline=None, note=None):
        """Change fields of one row; only fields that differ are written."""
        item = {"table": kind, "op": "update", "id": ref, "changes": dict(changes)}
        if rebaseline is not None:
            item["rebaseline"] = rebaseline
        if note:
            item["note"] = note
        return write_item(self.con, item, self)

    def add_person(self, **fields):
        """#115: a new person on the people list (name and source needed); returns their id (P-001 ...). One undoable step."""
        return write_item(self.con, {"table": "people", "op": "new", "values": dict(fields)}, self)

    def edit_person(self, ref, changes):
        """#115: change a person's fields. Owner text on work items is not touched: use rename_person for a new name."""
        return self.update("people", ref, changes)

    def archive_person(self, ref):
        """#115: take a person off the lists; nothing is deleted, old items keep the name."""
        return write_item(self.con, {"table": "people", "op": "archive", "id": ref}, self)

    def restore_person(self, ref):
        """#115: bring an archived person back."""
        return write_item(self.con, {"table": "people", "op": "restore", "id": ref}, self)

    def rename_person(self, ref, new_name):
        """#115: a new name for a person and, in this one step, on every live work item that points at them. Returns the number of
        items changed. Archived items keep the name they had."""
        was = _live_person(self.con, ref)["name"]
        self.update("people", ref, {"name": new_name})
        name = fetch(self.con, "people", ref)["name"]
        _carry_filter_names(self, "owner", was, name)
        return _repoint_owner_text(self, ref, ref, name)

    def merge_people(self, source, target):
        """#115: one person into another, in one step. Live items that pointed at the source point at the target and show the
        target's name; the source's name and aliases become the target's aliases; the source is archived and gives up its email
        first (the target keeps its own email and never takes the source's, so one Undo can always put both back). Returns the number of items changed."""
        if source == target:
            raise Invalid("Choose two different people to merge.")
        src, tgt = _live_person(self.con, source), _live_person(self.con, target)
        aliases = people_rules.join_aliases(people_rules.aliases_of(tgt) + [src["name"]] + people_rules.aliases_of(src))
        own_key = people_rules.name_key(tgt["name"])
        aliases = ";".join(a for a in aliases.split(";") if people_rules.name_key(a) != own_key)
        if src["email"]:
            self.update("people", source, {"email": None})
        self.update("people", target, {"aliases": aliases or None})
        n = _repoint_owner_text(self, source, target, tgt["name"])
        _carry_filter_names(self, "owner", src["name"], tgt["name"])
        write_item(self.con, {"table": "people", "op": "archive", "id": source}, self)
        return n

    def archive(self, kind, ref):
        """Hide a record (#126): nothing is deleted and its status is unchanged. One of the only two setters of `archived`."""
        return write_item(self.con, {"table": kind, "op": "archive", "id": ref}, self)

    def restore(self, kind, ref):
        """Bring an archived record back, as it was (#126)."""
        return write_item(self.con, {"table": kind, "op": "restore", "id": ref}, self)

    def delete(self, kind, ref):
        """Item 658: delete an action, RAID item or decision with its links and labels: one step, one Undo."""
        return write_item(self.con, {"table": kind, "op": "delete", "id": ref}, self)

    def cancel(self, kind, ref):
        """Close a row as cancelled (work items, projects, workstreams), or remove a link, label or item label."""
        return write_item(self.con, {"table": kind, "op": "cancel", "id": ref}, self)
