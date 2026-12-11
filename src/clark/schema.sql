-- clark's database (SQLite). Written only by src/clark/store.py (#31).
-- creaite's tables are copied from creaite v2.6.9 (db5adb2) system/scripts/schema.sql, with their CHECKs unchanged; every
-- difference is a line marked "-- clark:" (tests/test_store_schema.py compares them). The tables after "clark's own tables"
-- are clark's. Source of truth for the shape: docs/handoff/data-model.md.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS projects (
  code            TEXT PRIMARY KEY CHECK (length(code) BETWEEN 3 AND 7 AND code GLOB '[A-Z]*' AND code NOT GLOB '*[^A-Z0-9]*'),
  name            TEXT NOT NULL,
  sponsor         TEXT,
  phase           TEXT,
  health          TEXT CHECK (health IN ('On track','At risk','Off track')),
  health_reason   TEXT,
  active          INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0,1)),
  archived        INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1) AND (archived = 0 OR active = 0)),
  client_name     TEXT,                                   -- clark: who the reports are for
  current_state   TEXT NOT NULL DEFAULT '',               -- clark: the Current state section (HTML)
  week_ending     TEXT CHECK (week_ending IS NULL OR week_ending GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),  -- clark: the report's date
  layout          TEXT NOT NULL DEFAULT 'boxed' CHECK (layout IN ('boxed','spine','cover')),             -- clark: report layout
  publish_local   TEXT,                                   -- clark: the local folder last used
  publish_client  TEXT,                                   -- clark: the client's SharePoint folder, as synced on this machine
  updated_at      TEXT NOT NULL DEFAULT (datetime('now')),
  review_after_days INTEGER NOT NULL DEFAULT 14 CHECK (typeof(review_after_days) = 'integer' AND review_after_days BETWEEN 1 AND 365),  -- clark: days before an open item counts as not reviewed (#171); as the migration's ADD COLUMN puts it
  show_gantt_editor INTEGER NOT NULL DEFAULT 0 CHECK (show_gantt_editor IN (0,1)),   -- clark: row 926, step 18: the Gantt tab is shown to the editor
  show_gantt_client INTEGER NOT NULL DEFAULT 0 CHECK (show_gantt_client IN (0,1)),   -- clark: row 926: and (with an eye-on line) in the published file
  gantt_tab_name TEXT NOT NULL DEFAULT 'Gantt' CHECK (length(trim(gantt_tab_name)) BETWEEN 1 AND 30),   -- clark: row 926: the tab's name
  gantt_title TEXT NOT NULL DEFAULT '' CHECK (length(gantt_title) <= 120),   -- clark: row 926: the Gantt page's own banner title; empty is the project's name
  gantt_hidden_columns TEXT NOT NULL DEFAULT 'show,note,budget,effort,baseline_start,baseline_end,owner' CHECK (length(gantt_hidden_columns) <= 300),   -- clark: row 926: the columns left out of every client file (store.GANTT_COLUMNS)
  gantt_default_rows INTEGER CHECK (gantt_default_rows IS NULL OR (typeof(gantt_default_rows) = 'integer' AND gantt_default_rows BETWEEN 1 AND 500)),   -- clark: row 926: the saved plan height in rows; NULL shows every row
  brand TEXT NOT NULL DEFAULT 'generic' CHECK (length(brand) BETWEEN 1 AND 60),   -- clark: #944: the project's brand id, as the migration's ADD COLUMN puts it
  ask_instructions TEXT NOT NULL DEFAULT '' CHECK (typeof(ask_instructions) = 'text' AND length(ask_instructions) <= 4000),   -- clark: row 1294: the project's own standing instructions for asking; last, as the migration's ADD COLUMN puts it
  ask_files_off INTEGER NOT NULL DEFAULT 0 CHECK (ask_files_off IN (0,1)),   -- clark: row 1294: 1 when this project keeps files off for asking; as the migration's ADD COLUMN puts it
  ask_off INTEGER NOT NULL DEFAULT 0 CHECK (ask_off IN (0,1)),   -- clark: row 1294: 1 when asking is off for this project (0 on; a new project gets the opposite of app_settings.ask_new_projects); as the migration's ADD COLUMN puts it,
  column_orders TEXT NOT NULL DEFAULT '{}' CHECK (typeof(column_orders) = 'text' AND length(column_orders) <= 1000),   -- clark: row 1534, step 35: the saved column order of the work item tables, JSON {table: [column ids]}; last, as the migration's ADD COLUMN puts it
  show_board_client INTEGER NOT NULL DEFAULT 0 CHECK (show_board_client IN (0,1)),   -- clark: row 1533: 1 when a published report offers the client the Work items board (read only); 0 is the list only; last, as the migration's ADD COLUMN puts it
  ask_pictures_off INTEGER NOT NULL DEFAULT 0 CHECK (ask_pictures_off IN (0,1))   -- clark: row 1786: 1 when this project keeps pictures off for asking; as the migration's ADD COLUMN puts it
);
-- Not copied: next_milestone and milestone_date. clark works the next milestone out from `milestones` (the Next milestone tile).

CREATE TABLE IF NOT EXISTS milestones (
  id            TEXT PRIMARY KEY CHECK (id GLOB '[A-Z]*-M-[0-9][0-9][0-9]' AND length(id) BETWEEN 9 AND 13 AND substr(id, 1, length(id) - 6) NOT GLOB '*[^A-Z0-9]*'),
  project       TEXT NOT NULL REFERENCES projects(code),
  name          TEXT NOT NULL,
  description   TEXT,
  baseline_date TEXT CHECK (baseline_date IS NULL OR baseline_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),   -- the Agreed date
  forecast_date TEXT CHECK (forecast_date IS NULL OR forecast_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  status        TEXT NOT NULL DEFAULT 'Planned' CHECK (status IN ('Planned','Done','Cancelled')),
  sort_order    INTEGER NOT NULL DEFAULT 0,
  percent_complete INTEGER CHECK (percent_complete IS NULL OR percent_complete BETWEEN 0 AND 100),
  state         TEXT CHECK (state IS NULL OR state IN ('Achieved','On track','At risk','Slipped','Overdue','Forecast')),  -- clark: + Forecast
  state_set     INTEGER NOT NULL DEFAULT 0 CHECK (state_set IN (0,1)),
  state_reason  TEXT,
  owner         TEXT,
  actual_date   TEXT CHECK (actual_date IS NULL OR actual_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),   -- the Achieved date
  client_visible INTEGER NOT NULL DEFAULT 1 CHECK (client_visible IN (0,1)),   -- clark: on by default
  client_message TEXT,
  internal_note TEXT,             -- Movement's note; never in any client output (as in creaite)
  movement      TEXT CHECK (movement IS NULL OR movement IN ('hold','rebaseline','recover','escalate')),   -- clark: FR-53's choice
  workstream    TEXT,                                   -- clark: the prototype groups milestones by workstream (checked like actions.workstream)
  source        TEXT NOT NULL,
  archived      INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
  updated_at    TEXT NOT NULL DEFAULT (datetime('now')),
  owner_id TEXT REFERENCES people(id),   -- clark: the link to the people table (#115), beside the free-text owner
  latest_update TEXT   -- clark: item 1185, the peek's Latest update (step 25); the last column, as the step adds it
);

CREATE TABLE IF NOT EXISTS workstreams (
  id         TEXT PRIMARY KEY CHECK (id GLOB '[A-Z]*-W-[0-9][0-9][0-9]' AND length(id) BETWEEN 9 AND 13
                                     AND substr(id, 1, length(id) - 6) NOT GLOB '*[^A-Z0-9]*'),
  project    TEXT NOT NULL REFERENCES projects(code),
  name       TEXT NOT NULL CHECK (length(trim(name)) > 0),
  lead       TEXT,
  keywords   TEXT,
  aliases    TEXT,
  status     TEXT NOT NULL DEFAULT 'Active' CHECK (status IN ('Active','Closed')),
  created    TEXT NOT NULL CHECK (created GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  source     TEXT NOT NULL,
  archived   INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  owner_id TEXT REFERENCES people(id),   -- clark: the link to the people table (#115), beside the free-text owner
  start TEXT,            -- clark: row 1417 (step 36), the workstream's first day (ISO), read by ask clark, never published
  end TEXT,              -- clark: row 1417 (step 36), its last day (ISO)
  latest_update TEXT,    -- clark: row 1417 (step 36), as raid and milestones carry it (step 25)
  UNIQUE (project, name COLLATE NOCASE)
);
-- Not copied: channel (a Teams channel; clark has no Teams).

CREATE TABLE IF NOT EXISTS actions (
  id           TEXT PRIMARY KEY CHECK (id GLOB '[A-Z]*-A-[0-9][0-9][0-9]' AND length(id) BETWEEN 9 AND 13 AND substr(id, 1, length(id) - 6) NOT GLOB '*[^A-Z0-9]*'),
  project      TEXT NOT NULL REFERENCES projects(code),
  description  TEXT NOT NULL,
  workstream   TEXT,
  owner        TEXT NOT NULL DEFAULT 'TBC',
  priority     TEXT NOT NULL DEFAULT 'Medium' CHECK (priority IN ('Urgent','High','Medium','Low')),
  due_date     TEXT CHECK (due_date IS NULL OR due_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  status       TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open','Delayed','Closed','Cancelled')),
  raised       TEXT NOT NULL,
  closed       TEXT CHECK (closed IS NULL OR closed >= raised),
  latest_update TEXT,
  client_visible INTEGER NOT NULL DEFAULT 1 CHECK (client_visible IN (0,1)),   -- clark: on by default
  client_message TEXT NOT NULL DEFAULT '',   -- clark: optional, no template (#24)
  milestone    TEXT REFERENCES milestones(id),
  use_case     TEXT,                                  -- clark: the use case it belongs to (FR-31; checked by the writer)
  source       TEXT NOT NULL,
  archived     INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
  updated_at   TEXT NOT NULL DEFAULT (datetime('now')),
  owner_id TEXT REFERENCES people(id),   -- clark: the link to the people table (#115), beside the free-text owner
  client_action INTEGER NOT NULL DEFAULT 0 CHECK (client_action IN (0,1))   -- clark: row 811, needed from the client (step 17); the last column, as the step adds it
);

CREATE TABLE IF NOT EXISTS raid (
  id           TEXT PRIMARY KEY CHECK (id GLOB '[A-Z]*-[0-9][0-9][0-9]' AND length(id) BETWEEN 7 AND 11 AND substr(id, 1, length(id) - 4) NOT GLOB '*[^A-Z0-9]*'),
  project      TEXT NOT NULL REFERENCES projects(code),
  type         TEXT NOT NULL CHECK (type IN ('Risk','Assumption','Issue','Dependency')),
  workstream   TEXT,
  description  TEXT NOT NULL,
  owner        TEXT NOT NULL DEFAULT 'TBC',
  response_action TEXT,
  due_date     TEXT CHECK (due_date IS NULL OR due_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  impact       TEXT CHECK (impact IN ('High','Medium','Low')),
  likelihood   TEXT CHECK (likelihood IN ('High','Medium','Low')),
  priority     TEXT CHECK (priority IN ('Urgent','High','Medium','Low')),   -- worked out from impact and likelihood
  status       TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open','Closed','Cancelled')),
  raised       TEXT NOT NULL,
  closed       TEXT CHECK (closed IS NULL OR closed >= raised),
  client_visible INTEGER NOT NULL DEFAULT 1 CHECK (client_visible IN (0,1)),   -- clark: on by default
  client_message TEXT NOT NULL DEFAULT '',   -- clark: optional, no template (#24)
  milestone    TEXT REFERENCES milestones(id),
  use_case     TEXT,                                  -- clark: as on actions
  source       TEXT NOT NULL,
  archived     INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
  updated_at   TEXT NOT NULL DEFAULT (datetime('now')),
  owner_id TEXT REFERENCES people(id),   -- clark: the link to the people table (#115), beside the free-text owner
  client_action INTEGER NOT NULL DEFAULT 0 CHECK (client_action IN (0,1)),   -- clark: row 811, needed from the client (step 17)
  latest_update TEXT   -- clark: item 1185, the peek's Latest update (step 25); the last column, as the step adds it
);

CREATE TABLE IF NOT EXISTS decisions (
  id           TEXT PRIMARY KEY CHECK (id GLOB '[A-Z]*-D-[0-9][0-9][0-9]' AND length(id) BETWEEN 9 AND 13 AND substr(id, 1, length(id) - 6) NOT GLOB '*[^A-Z0-9]*'),
  project      TEXT NOT NULL REFERENCES projects(code),
  decision     TEXT NOT NULL,
  made_by      TEXT,
  client_visible INTEGER NOT NULL DEFAULT 1 CHECK (client_visible IN (0,1)),   -- clark: on by default
  client_message TEXT NOT NULL DEFAULT '',
  date         TEXT CHECK (date IS NULL OR date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  status       TEXT NOT NULL DEFAULT 'Made' CHECK (status IN ('Pending','Made','Withdrawn')),
  needed_by    TEXT CHECK (needed_by IS NULL OR needed_by GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  reasoning    TEXT,
  options      TEXT,
  revisit      TEXT,
  replaces     TEXT REFERENCES decisions(id),
  use_case     TEXT,                                  -- clark: as on actions
  source       TEXT NOT NULL,
  archived     INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
  updated_at   TEXT NOT NULL DEFAULT (datetime('now')),
  owner_id TEXT REFERENCES people(id),   -- clark: the link to the people table (#115), beside the free-text owner
  priority TEXT NOT NULL DEFAULT 'Medium' CHECK (priority IN ('Urgent','High','Medium','Low')),   -- clark: row 1195, the Decision peek's Priority (step 26)
  latest_update TEXT,   -- clark: row 1195, the peek's Latest update (step 26); the last columns, as the step adds them
  CHECK (status <> 'Made' OR date IS NOT NULL),
  CHECK (replaces IS NULL OR replaces <> id)
);

CREATE TABLE IF NOT EXISTS links (
  from_item   TEXT NOT NULL,
  to_item     TEXT NOT NULL,
  kind        TEXT NOT NULL DEFAULT 'blocks' CHECK (kind IN ('blocks')),
  source      TEXT NOT NULL,
  created     TEXT NOT NULL DEFAULT (date('now')),
  PRIMARY KEY (from_item, to_item, kind),
  CHECK (from_item <> to_item)
);

-- Labels: kept because the built-in Sensitive label (exclude) keeps a row out of the published file, as in creaite.
CREATE TABLE IF NOT EXISTS labels (
  name           TEXT PRIMARY KEY COLLATE NOCASE CHECK (length(trim(name)) > 0 AND instr(name, ',') = 0),
  colour         TEXT NOT NULL DEFAULT 'grey',
  note           TEXT,
  behaviour      TEXT NOT NULL DEFAULT 'warn' CHECK (behaviour IN ('warn','exclude')),
  default_choice TEXT NOT NULL DEFAULT 'include' CHECK (default_choice IN ('include','exclude')),
  builtin        INTEGER NOT NULL DEFAULT 0 CHECK (builtin IN (0,1))
);
INSERT OR IGNORE INTO labels (name, colour, note, behaviour, default_choice, builtin)
  VALUES ('Sensitive', 'red', 'Commercially or client sensitive', 'warn', 'exclude', 1);
CREATE TRIGGER IF NOT EXISTS labels_keep_builtin_delete BEFORE DELETE ON labels WHEN OLD.builtin = 1
  BEGIN SELECT RAISE(ABORT, 'a built-in label cannot be deleted'); END;
CREATE TRIGGER IF NOT EXISTS labels_keep_builtin_rename BEFORE UPDATE OF name, builtin ON labels
  WHEN OLD.builtin = 1 AND (NEW.name <> OLD.name OR NEW.builtin = 0)
  BEGIN SELECT RAISE(ABORT, 'a built-in label cannot be renamed'); END;
CREATE TABLE IF NOT EXISTS item_labels (
  item_id    TEXT NOT NULL,
  label      TEXT NOT NULL REFERENCES labels(name) ON UPDATE CASCADE,
  added_by   TEXT,
  added_at   TEXT NOT NULL DEFAULT (datetime('now')),
  reason     TEXT,
  suggested  INTEGER NOT NULL DEFAULT 0 CHECK (suggested IN (0,1)),
  PRIMARY KEY (item_id, label)
);

-- The weekly health record, one row per project per report date (creaite's `updates`).
CREATE TABLE IF NOT EXISTS updates (
  week_ending  TEXT NOT NULL,
  project      TEXT NOT NULL REFERENCES projects(code),
  health       TEXT NOT NULL CHECK (health IN ('On track','At risk','Off track')),
  summary      TEXT NOT NULL,
  key_changes  TEXT,
  PRIMARY KEY (week_ending, project)
);

-- History and undo: creaite's three tables. One step (a save, a Sneak peek apply, an import, an accepted client change) is one
-- `applies` row; every field it changed is a `change_log` row; each change also has an `item_events` row saying how it came.
CREATE TABLE IF NOT EXISTS applies (
  apply_id    INTEGER PRIMARY KEY AUTOINCREMENT,
  at          TEXT NOT NULL DEFAULT (datetime('now')),
  proposals   TEXT NOT NULL DEFAULT '[]',   -- clark: always '[]' (no proposal files); kept so the copied code is unchanged
  file_ops    TEXT,
  undone_at   TEXT,
  by_user     TEXT NOT NULL,                -- clark: who made the step (the settings name); needed for history now, and for several users later
  device      TEXT NOT NULL,                -- clark: which installation wrote it (a random id made at setup); for several users later
  utc_offset  TEXT CHECK (utc_offset IS NULL OR (length(utc_offset) = 6 AND utc_offset GLOB '[+-][0-9][0-9]:[0-9][0-9]' AND substr(utc_offset, 2, 2) <= '14' AND substr(utc_offset, 5, 2) IN ('00','15','30','45') AND (substr(utc_offset, 2, 2) < '14' OR substr(utc_offset, 5, 2) = '00') AND utc_offset <> '-00:00'))   -- clark: (#123) the writer's offset from UTC when the step was made, e.g. '+04:00': a real offset, -14:00 to +14:00 in quarter hours, UTC as '+00:00'; NULL on a row made before (zone not recorded)
);
CREATE TABLE IF NOT EXISTS change_log (
  at         TEXT NOT NULL DEFAULT (datetime('now')),
  apply_id   INTEGER REFERENCES applies(apply_id),
  tbl        TEXT NOT NULL,
  item_id    TEXT NOT NULL,
  field      TEXT NOT NULL,
  old_value  TEXT,
  new_value  TEXT,
  op         TEXT NOT NULL DEFAULT 'update' CHECK (op IN ('insert','update','undo')),
  via        TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS item_events (
  event_id   INTEGER PRIMARY KEY AUTOINCREMENT,
  at         TEXT NOT NULL,
  apply_id   INTEGER REFERENCES applies(apply_id),
  item_id    TEXT NOT NULL,
  change     INTEGER,
  kind       TEXT NOT NULL CHECK (kind IN ('change','reject')),
  route      TEXT NOT NULL CHECK (route IN ('dashboard','assistant','excel','undo','client','team','migrate','word')),   -- clark: clark's routes (cut down; + client, team, word)
  place      TEXT CHECK (place IS NULL OR place IN ('peek','cell','bulk','menu','report','dashboard','excel','board','eye','draft','email','text','ask')),   -- clark: clark's places (+ board, #126: the board's own moves; + eye, draft, email, text, ask, #123)
  origin     TEXT CHECK (origin IS NULL OR origin IN ('report','sneak')),   -- clark: clark's origins
  actor      TEXT NOT NULL CHECK (actor IN ('you','clark')),          -- clark: creaite's two values, renamed
  src_ref    TEXT CHECK (src_ref IS NULL OR (length(src_ref) <= 300 AND instr(src_ref, char(10)) = 0)),
  undoes     INTEGER REFERENCES item_events(event_id)
);
CREATE INDEX IF NOT EXISTS item_events_item ON item_events(item_id);
CREATE INDEX IF NOT EXISTS item_events_change ON item_events(change);
CREATE INDEX IF NOT EXISTS change_log_item ON change_log(item_id);

-- ===== clark's own tables (creaite has none of these) =====

-- #709: use_cases.commitment is NULL (no flag) or one of store.COMMITMENTS; no CHECK, so a fourth word is no layout step. The last columns, as steps 16 and 22 add them (row 875: owner is free text as milestones.owner; owner_id links the people list)
CREATE TABLE IF NOT EXISTS use_cases (
  id            TEXT PRIMARY KEY CHECK (id GLOB '[A-Z]*-U-[0-9][0-9][0-9]' AND length(id) BETWEEN 9 AND 13 AND substr(id, 1, length(id) - 6) NOT GLOB '*[^A-Z0-9]*'),
  project       TEXT NOT NULL REFERENCES projects(code),
  ref           TEXT NOT NULL DEFAULT '',     -- the project's own reference as shown, e.g. "1.1" or "1.3 and 1.7"
  title         TEXT NOT NULL,
  status        TEXT NOT NULL CHECK (status IN ('On track','Flag','High risk','Done')),
  headline      TEXT NOT NULL DEFAULT '',
  standing      TEXT NOT NULL DEFAULT '',     -- HTML
  sort_order    INTEGER NOT NULL DEFAULT 0,
  client_visible INTEGER NOT NULL DEFAULT 1 CHECK (client_visible IN (0,1)),
  source        TEXT NOT NULL,
  archived      INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
  updated_at    TEXT NOT NULL DEFAULT (datetime('now')),
  commitment    TEXT,
  owner         TEXT,
  owner_id      TEXT REFERENCES people(id)
);

-- clark: row 1107, step 24. A use case linked straight to a milestone, besides the way through its work items (actions.milestone,
-- raid.milestone). One row per link made. Removing a link never deletes the row: removed_at and removed_by are set, so its history stays,
-- and linking again adds a new row. At most one live row (removed_at NULL) per pair, so a pair is never linked twice at once.
-- The same statements are store.UC_MILESTONES_TABLE and store.UC_MILESTONES_INDEXES, which migrate_use_case_milestones runs on an older file (a test pins them together).
CREATE TABLE IF NOT EXISTS use_case_milestones (
  link_id    INTEGER PRIMARY KEY,
  use_case   TEXT NOT NULL REFERENCES use_cases(id),
  milestone  TEXT NOT NULL REFERENCES milestones(id),
  created_at TEXT NOT NULL,
  created_by TEXT NOT NULL DEFAULT '',
  removed_at TEXT,
  removed_by TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS use_case_milestones_live ON use_case_milestones(use_case, milestone) WHERE removed_at IS NULL;
CREATE INDEX IF NOT EXISTS use_case_milestones_milestone ON use_case_milestones(milestone);

CREATE TABLE IF NOT EXISTS report_sections (
  project TEXT NOT NULL REFERENCES projects(code) ON DELETE CASCADE,
  id      TEXT NOT NULL,
  type    TEXT NOT NULL CHECK (type IN ('current','glance','usecases','milestones','text','raid','actions','decisions','docs','needs','tracker',
                                         'textimage','headline','figures4','figures3','gallery','table','doclinks','linkcard','raid3','raid4',
                                         'workitems','callout','imagecap','quote','contacts','checklist','keydates','onedoc','reportheadline','glancetemplate','gantt','gantttable')),
  title   TEXT NOT NULL,
  body    TEXT NOT NULL DEFAULT '',
  beside  INTEGER NOT NULL DEFAULT 0 CHECK (beside IN (0,1)),
  hidden  INTEGER NOT NULL DEFAULT 0 CHECK (hidden IN (0,1)),
  sort_order INTEGER NOT NULL,
  PRIMARY KEY (project, id)
);

CREATE TABLE IF NOT EXISTS glance_tiles (
  project TEXT NOT NULL REFERENCES projects(code) ON DELETE CASCADE,
  tile    TEXT NOT NULL CHECK (tile IN ('health','overdue','risks','decisions')),
  hidden  INTEGER NOT NULL DEFAULT 0 CHECK (hidden IN (0,1)),
  outline TEXT NOT NULL DEFAULT '' CHECK (outline IN ('','R','A','G','N')),
  sort_order INTEGER NOT NULL,
  PRIMARY KEY (project, tile)
);

CREATE TABLE IF NOT EXISTS report_hidden (            -- rows the editor left out of the published page
  project TEXT NOT NULL REFERENCES projects(code) ON DELETE CASCADE,
  item_id TEXT NOT NULL,                              -- an action, RAID item, decision, milestone or use case id
  PRIMARY KEY (project, item_id)
);

CREATE TABLE IF NOT EXISTS saved_views (
  project TEXT NOT NULL REFERENCES projects(code) ON DELETE CASCADE,
  name    TEXT NOT NULL,
  spec    TEXT NOT NULL,
  sort_order INTEGER NOT NULL,
  PRIMARY KEY (project, name)
);

CREATE TABLE IF NOT EXISTS documents (
  project TEXT NOT NULL REFERENCES projects(code) ON DELETE CASCADE,
  id      TEXT NOT NULL,
  title   TEXT NOT NULL,
  kind    TEXT NOT NULL DEFAULT '',
  url     TEXT NOT NULL,
  date    TEXT,
  sort_order INTEGER NOT NULL,
  archived INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),     -- clark (#126, schema version 2)
  PRIMARY KEY (project, id)
);

CREATE TABLE IF NOT EXISTS source_folders (
  project TEXT NOT NULL REFERENCES projects(code) ON DELETE CASCADE,
  path    TEXT NOT NULL,
  sort_order INTEGER NOT NULL,
  excluded TEXT NOT NULL DEFAULT '[]' CHECK (typeof(excluded) = 'text' AND length(excluded) <= 20000),     -- row 1365 (schema version 34): the subfolders left out, a JSON list of relative paths
  accepted INTEGER NOT NULL DEFAULT 0 CHECK (accepted IN (0, 1)),     -- row 1365 (schema version 34): 1 = the person pressed Accept for this folder; 0 = declined (the default)
  PRIMARY KEY (project, path)
);

CREATE TABLE IF NOT EXISTS publications (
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
  number      INTEGER NOT NULL CHECK (number >= 1),                 -- clark (#120, schema version 10): Publication N, per project, max + 1 in the insert's own transaction
  pdf_name    TEXT CHECK (pdf_name IS NULL OR (length(pdf_name) BETWEEN 1 AND 255 AND pdf_name NOT GLOB '*[/\]*')), -- clark (#269, schema version 15): the name of the Local PDF saved with this publication, set once when it is saved; NULL when no PDF was made or saved
  UNIQUE (project, number, word)                                  -- #368 (schema version 13): a number is given once to a web page and once to a Word file, so a Word copy can share its web page's number
);

-- #120: the numbers are never reused and a publication is never rewritten. REPLACE removes the old row without running the delete
-- trigger, so an insert that lands on a taken number or seq is refused as well.
CREATE TRIGGER IF NOT EXISTS publications_no_delete BEFORE DELETE ON publications
BEGIN SELECT RAISE(ABORT, 'a publication is never deleted'); END;
CREATE TRIGGER IF NOT EXISTS publications_number_fixed BEFORE UPDATE OF seq, at, week_ending, local_path, client_path, checks, number, project, word, file_sha256, by_user ON publications
BEGIN SELECT RAISE(ABORT, 'a publication''s number, project, kind, file, date, week, checks and publisher never change'); END;
CREATE TRIGGER IF NOT EXISTS publications_never_replaced BEFORE INSERT ON publications
WHEN EXISTS (SELECT 1 FROM publications WHERE (project = NEW.project AND number = NEW.number AND word = NEW.word) OR seq = NEW.seq)
BEGIN SELECT RAISE(ABORT, 'a publication is never replaced'); END;

-- #50: one row for each press of "I sent it" in the Draft email editor: the project, who, when, the mode and the day it was sent, and
-- the work item ids asked about. Never the email's text or address. Append only, like publications: no step, no Undo, never edited.
-- A row can't be changed, deleted or replaced: SQLite's REPLACE removes the old row without running a delete trigger, so each table
-- also refuses an insert that would land on a row already there (the BEFORE INSERT triggers).
CREATE TABLE IF NOT EXISTS email_sent (
  seq     INTEGER PRIMARY KEY AUTOINCREMENT,
  project TEXT NOT NULL REFERENCES projects(code),
  at      TEXT NOT NULL DEFAULT (datetime('now')),
  day     TEXT NOT NULL CHECK (day GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  mode    TEXT NOT NULL CHECK (mode IN ('update_request','chase','decision')),
  by_user TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS email_sent_items (
  seq     INTEGER NOT NULL REFERENCES email_sent(seq),
  item_id TEXT NOT NULL CHECK (length(item_id) BETWEEN 1 AND 13),
  PRIMARY KEY (seq, item_id)
);
CREATE TRIGGER IF NOT EXISTS email_sent_no_update BEFORE UPDATE ON email_sent
BEGIN SELECT RAISE(ABORT, 'a sent record is never changed'); END;
CREATE TRIGGER IF NOT EXISTS email_sent_no_delete BEFORE DELETE ON email_sent
BEGIN SELECT RAISE(ABORT, 'a sent record is never deleted'); END;
CREATE TRIGGER IF NOT EXISTS email_sent_no_replace BEFORE INSERT ON email_sent
WHEN EXISTS (SELECT 1 FROM email_sent WHERE seq = NEW.seq)
BEGIN SELECT RAISE(ABORT, 'a sent record is never replaced'); END;
CREATE TRIGGER IF NOT EXISTS email_sent_items_no_update BEFORE UPDATE ON email_sent_items
BEGIN SELECT RAISE(ABORT, 'a sent record is never changed'); END;
CREATE TRIGGER IF NOT EXISTS email_sent_items_no_delete BEFORE DELETE ON email_sent_items
BEGIN SELECT RAISE(ABORT, 'a sent record is never deleted'); END;
CREATE TRIGGER IF NOT EXISTS email_sent_items_no_replace BEFORE INSERT ON email_sent_items
WHEN EXISTS (SELECT 1 FROM email_sent_items WHERE seq = NEW.seq AND item_id = NEW.item_id)
BEGIN SELECT RAISE(ABORT, 'a sent record is never replaced'); END;

-- The changes inbox: changes files from teammates (team-changes.md) and from the published page (client-edits.md, option A).
CREATE TABLE IF NOT EXISTS change_files (
  sha256      TEXT PRIMARY KEY,                       -- a file already handled is never applied twice
  source      TEXT NOT NULL CHECK (source IN ('team','client')),
  project     TEXT NOT NULL REFERENCES projects(code),
  from_name   TEXT NOT NULL,                          -- as entered; a claim, not proof
  device      TEXT,                                   -- team only: the teammate's installation
  base        TEXT NOT NULL,                          -- team: "<master db_id>:<base apply_id>"; client: the published file's SHA-256
  read_at     TEXT NOT NULL DEFAULT (datetime('now')),
  refused     TEXT,                                   -- why the whole file was refused, if it was
  apply_id    INTEGER REFERENCES applies(apply_id)    -- the step that applied it
);
CREATE TABLE IF NOT EXISTS staged_changes (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  file        TEXT NOT NULL REFERENCES change_files(sha256),
  at          TEXT NOT NULL,                          -- when the change was made, from the file
  item_id     TEXT NOT NULL,
  field       TEXT NOT NULL,                          -- checked against the source's allowed list by the writer
  before      TEXT,                                   -- the value the sender started from (JSON)
  after       TEXT NOT NULL,                          -- the value they want (JSON)
  master_now  TEXT,                                   -- the master's value when staged (JSON)
  state       TEXT NOT NULL CHECK (state IN ('clean','same','clash','accepted','rejected')),
  new_id      TEXT,                                   -- team only: the master id given to an item the teammate created
  decided_at  TEXT                                    -- the allowed lists (a client file carries comments only, #21 and #22) are the writer's checks:
);                                                    -- SQLite allows no subquery in a CHECK

CREATE TABLE IF NOT EXISTS comments (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  project TEXT NOT NULL REFERENCES projects(code),
  item_id TEXT NOT NULL,
  author  TEXT NOT NULL,
  at      TEXT NOT NULL DEFAULT (datetime('now')),
  text    TEXT NOT NULL CHECK (length(text) <= 2000),
  client_visible INTEGER NOT NULL DEFAULT 1 CHECK (client_visible IN (0,1)),
  source  INTEGER REFERENCES staged_changes(id)
);

-- clark: (#47) one row for this computer: ask_enabled is asking's safety switch (1 on, the starting value; 0 off: nothing is sent).
-- The same statements as schema_v3.sql, which brings an older file to version 3.
CREATE TABLE IF NOT EXISTS app_settings (
  id          INTEGER PRIMARY KEY CHECK (id = 1),
  ask_enabled INTEGER NOT NULL DEFAULT 1 CHECK (ask_enabled IN (0,1)),
  updated_at  TEXT,                   -- set by the writer when the switch changes; empty until then (a new file is the same every time)
  theme       TEXT NOT NULL DEFAULT 'classic' CHECK (theme IN ('classic','cards')),   -- row 1269: the install's Theme; a new file is Clark Classic, migrate_theme gives a file that already exists 'cards'
  ask_instructions TEXT NOT NULL DEFAULT '' CHECK (typeof(ask_instructions) = 'text' AND length(ask_instructions) <= 4000),   -- clark: row 1294: the standing instructions for all projects, as the migration's ADD COLUMN puts it
  ask_files INTEGER NOT NULL DEFAULT 1 CHECK (ask_files IN (0,1)),   -- clark: row 1294: files may be added to a question (1 on, the starting value); as the migration's ADD COLUMN puts it
  ask_new_projects INTEGER NOT NULL DEFAULT 1 CHECK (ask_new_projects IN (0,1)),   -- clark: row 1294: a project made now starts with asking on (1) or off (0); last, as the migration's ADD COLUMN puts it
  ask_pictures INTEGER NOT NULL DEFAULT 1 CHECK (ask_pictures IN (0,1))   -- clark: row 1786: pictures may be added to a question (1 on, the starting value); as the migration's ADD COLUMN puts it
);

INSERT OR IGNORE INTO app_settings (id) VALUES (1);

-- clark: (row 1300) one row for this computer: the Defaults values, at today's values (settingsDefaults.json). The same statements as
-- INSTALL_DEFAULTS_DDL in store.py, which brings an older file to version 30. (row 1299) brand: the brand id a new project starts with, step 40.
CREATE TABLE IF NOT EXISTS install_defaults (
  id            INTEGER PRIMARY KEY CHECK (id = 1),
  review_days   INTEGER NOT NULL DEFAULT 14,
  gantt_editor  INTEGER NOT NULL DEFAULT 0 CHECK (gantt_editor IN (0,1)),
  gantt_client  INTEGER NOT NULL DEFAULT 0 CHECK (gantt_client IN (0,1)),
  gantt_name    TEXT NOT NULL DEFAULT 'Gantt',
  updated_at    TEXT,
  brand         TEXT NOT NULL DEFAULT 'generic' CHECK (length(brand) BETWEEN 1 AND 60)
);

INSERT OR IGNORE INTO install_defaults (id) VALUES (1);

-- clark: (row 1306) what asking may look at beyond the project's own files: one switch per connector for this computer (is_on 0 = Off, the
-- starting value) and, per project, the connectors that project keeps Off. Switch state only: nothing about a connector's content, no token,
-- key or app registration. The same statements as CONNECTOR_SWITCHES_DDL in store.py, which brings an older file to version 32.
CREATE TABLE IF NOT EXISTS connector_switches (
  connector  TEXT PRIMARY KEY CHECK (connector IN ('mail','calendar','teams','sharepoint','todoist')),
  is_on      INTEGER NOT NULL DEFAULT 0 CHECK (is_on IN (0,1)),
  updated_at TEXT
);

INSERT OR IGNORE INTO connector_switches (connector) VALUES ('mail'), ('calendar'), ('teams'), ('sharepoint'), ('todoist');

CREATE TABLE IF NOT EXISTS project_connectors (
  project_id TEXT NOT NULL REFERENCES projects(code),
  connector  TEXT NOT NULL CHECK (connector IN ('mail','calendar','teams','sharepoint','todoist')),
  off        INTEGER NOT NULL DEFAULT 1 CHECK (off IN (0,1)),
  updated_at TEXT,
  PRIMARY KEY (project_id, connector)
);

-- clark: (row 1252) the pages a person adds from Settings, at most five per project (the prebuilt Gantt page, switched by projects.show_gantt_editor, always
-- counts as one). `sections` is the page's sections as JSON text. The same statement as ADDED_PAGES_TABLE in store.py, which brings an older file to version 38.
CREATE TABLE IF NOT EXISTS added_pages (
  id         TEXT PRIMARY KEY CHECK (id GLOB '[A-Z]*-PG-[0-9][0-9][0-9]'),
  project    TEXT NOT NULL REFERENCES projects(code),
  name       TEXT NOT NULL CHECK (length(trim(name)) BETWEEN 1 AND 40),
  starter    TEXT NOT NULL CHECK (starter IN ('blank','status','documents','people')),
  sort_order INTEGER NOT NULL DEFAULT 0 CHECK (typeof(sort_order) = 'integer'),
  client     INTEGER NOT NULL DEFAULT 0 CHECK (client IN (0,1)),
  hidden     INTEGER NOT NULL DEFAULT 0 CHECK (hidden IN (0,1)),
  sections   TEXT NOT NULL DEFAULT '[]',
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS added_pages_project ON added_pages(project, sort_order, id);

CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);   -- schema_version, created_at, device, db_id, role (owner|teammate), share_folder; on a teammate's copy base_db_id, base_seq, base_apply_id

-- #115: people belong to the portfolio, not one project. A person is archived, never deleted. Version 9's migrate_people makes the
-- same table and the five owner_id links on a file made before it (schema_v9.sql, frozen); tests pin the two together.
CREATE TABLE IF NOT EXISTS people (
  id            TEXT PRIMARY KEY CHECK (id GLOB 'P-[0-9][0-9][0-9]'),
  name          TEXT NOT NULL CHECK (length(trim(name)) > 0),
  email         TEXT CHECK (email IS NULL OR (email = lower(trim(email)) AND length(email) BETWEEN 3 AND 254)),   -- stored trimmed and lower-cased; unique when set
  organisation  TEXT,
  role          TEXT,
  label         TEXT CHECK (label IS NULL OR length(label) <= 30),          -- shown after the name when two people share it; never matched on
  aliases       TEXT,                                                       -- ';'-separated, like workstreams.aliases
  kind          TEXT NOT NULL DEFAULT 'person' CHECK (kind IN ('person','group')),
  needs_details INTEGER NOT NULL DEFAULT 0 CHECK (needs_details IN (0,1)),
  archived      INTEGER NOT NULL DEFAULT 0 CHECK (archived IN (0,1)),
  source        TEXT NOT NULL,
  updated_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE UNIQUE INDEX IF NOT EXISTS people_email ON people(email) WHERE email IS NOT NULL;

-- clark: row 926, step 18. The Gantt lines of a project (phases, tasks and milestones), one row each. The id is the project's code
-- then -GNT- and a number (ABC-GNT-001; the page shows GNT-001, and the outline numbers 2.1 are worked out there, never stored).
-- parent (a phase of the same project) and depends (a comma list of line ids of the same project) are checked by the writer, not by
-- a foreign key. show is the line's eye: 0 keeps it out of every client file. The same statement is store.GANTT_LINES_TABLE, which
-- migrate_gantt runs on an older file (a test pins the two together).
CREATE TABLE IF NOT EXISTS gantt_lines (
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
);

CREATE INDEX IF NOT EXISTS gantt_lines_project ON gantt_lines(project, sort_order, id);
