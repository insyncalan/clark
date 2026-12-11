# Preference registry

Made from `src/clark/preferences.py` by `python3 -m clark.preferences`; `tests/test_preferences_1535.py` fails when this file and the code differ, or when the page or the Python names a storage key or settings key that is not in the list (row 1764, step 1 of 1535). A name in angle brackets stands for any value there (a project code, a table, a place). Scope is one of per project, app or this browser.

| Key | Place stored | Scope | Default | Shape | Version | How it migrates |
|---|---|---|---|---|---|---|
| `clark.db/app_settings` | database clark.db, table app_settings | app | ask off when the row is missing; theme and standing instructions as set | one row: ask on or off, report look (theme), standing instructions | database schema version | frozen schema_vN.sql migrations of the database |
| `clark.db/projects` | database clark.db, table projects and its Gantt columns | per project | as created with the project | one row a project: layout, brand, review days, Gantt settings, client name | database schema version | frozen schema_vN.sql migrations of the database |
| `clark.db/report_sections` | database clark.db, table report_sections | per project | the default sections | rows a project: sections, their order, titles, hidden sections | database schema version | frozen schema_vN.sql migrations of the database |
| `clark.db/glance_tiles` | database clark.db, table glance_tiles | per project | the default tiles | rows a project: dashboard tiles | database schema version | frozen schema_vN.sql migrations of the database |
| `clark.db/report_hidden` | database clark.db, table report_hidden | per project | none hidden | rows a project: items hidden from the report | database schema version | frozen schema_vN.sql migrations of the database |
| `clark.db/source_folders` | database clark.db, table source_folders | per project | none | rows a project: folders ask clark may read | database schema version | frozen schema_vN.sql migrations of the database |
| `clark.db/saved_views` | database clark.db, table saved_views | per project | none (0 rows in the audit; the views are in the browser, see clark.fviews) | rows a project: saved views | database schema version | frozen schema_vN.sql migrations of the database |
| `settings.json` | file in the data folder, settings.json | app | the file is missing: every key below takes its default | one JSON object, read whole and written whole | none | none today: kept as written |
| `settings.json:backups_kept` | file in the data folder, settings.json | app | 14 | whole number, 1 to 365 | none | none today: kept as written |
| `settings.json:backup_copy_folder` | file in the data folder, settings.json | app | no copy folder | text: a folder path | none | none today: kept as written |
| `settings.json:profile_name` | file in the data folder, settings.json | app | empty | text, one line | none | none today: kept as written |
| `settings.json:profile_email` | file in the data folder, settings.json | app | empty | text, one line, an address | none | none today: kept as written |
| `settings.json:profile_alias` | file in the data folder, settings.json | app | empty | text, one line | none | none today: kept as written |
| `settings.json:ai_model` | file in the data folder, settings.json | app | empty (the provider's own) | text: a model name | none | none today: kept as written |
| `settings.json:ai_claude_off` | file in the data folder, settings.json | app | false | true or false | none | none today: kept as written |
| `settings.json:ai_claude_place` | file in the data folder, settings.json | app | empty (the usual order of places) | text: a place pattern of a Claude clark found, no version folder | none | none today: kept as written |
| `settings.json:ai_ready_passed` | file in the data folder, settings.json | app | false (no check has passed yet: the first start shows the splash) | true or false | none | none today: kept as written |
| `settings.json:ai_chatgpt_on` | file in the data folder, settings.json | app | false | true or false | none | none today: kept as written |
| `settings.json:ai_accepted` | file in the data folder, settings.json | app | empty list | list of text: model names accepted | none | none today: kept as written |
| `settings.json:ask_size_value` | file in the data folder, settings.json | app | not checked (see settings.ask_size) | whole number of tokens, 10,000 to 500,000 | none | none today: kept as written |
| `settings.json:notices_path` | file in the data folder, settings.json | app | not checked (see settings.py) | text: a path | none | none today: kept as written |
| `ask_folders_all.json` | file in the data folder, ask_folders_all.json | app | empty list | list of full folder paths, in the order added (at most 20 with a project's own) | none | none today: kept as written |
| `ask-commands/` | file in the data folder, folder ask-commands/ (a folder for each project inside it) | app | no commands; the folder is made when the first is saved | one small JSON file for each slash command | none | none today: kept as written |
| `preferences.json` | file in the data folder, preferences.json (src/clark/preference_file.py; GET and POST /api/preferences) | app | the file is missing: the page draws with its own browser's values, and the first start offers them once | one JSON object: version, imported (true once the browser's values were taken), values (the browser's clark.* keys of this registry, each the text the browser holds; a published page's reader keys are never kept) | 1 (the "version" field) | a file written by a newer release is never replaced; an unknown key is kept as it is (step 3 of 1535) |
| `clark-brand.json` | file in the data folder, the manifest of a brand folder | app | the generic brand | one JSON manifest for each brand folder | none | none today: kept as written |
| `brand-last.json` | file in the data folder, brand-last.json | app | missing | one JSON object: the undo journal of the last brand change | none | none today: kept as written |
| `brand-backups/` | file in the data folder, folder brand-backups/ | app | empty | one folder copy of a brand for each change | none | none today: kept as written |
| `excel-export-state.json` | file in the data folder, excel-export-state.json | app | missing | one JSON object: what each Excel export wrote, by workbook | none | none today: kept as written |
| `diagnostics.json` | file in the data folder, diagnostics.json | app | normal | one JSON object: level (normal or debug) and the day Debug began | none | none today: kept as written |
| `clark.appearance` | browser localStorage | this browser | system | text: system, light or dark | none | none today: kept as written |
| `clark.density` | browser localStorage | this browser | compact | text: compact or comfortable | none | none today: kept as written |
| `clark.motion` | browser localStorage | this browser | follows the computer's reduced-motion setting | text: on or off | none | none today: kept as written |
| `clark.single-keys` | browser localStorage | this browser | on | text: on or off | none | none today: kept as written |
| `clark.welcome` | browser localStorage | this browser | not seen | text: done | none | none today: kept as written |
| `clark.lastProject` | browser localStorage | this browser | none | text: a project code | none | none today: kept as written |
| `clark.peekWidth` | browser localStorage | this browser | the peek panel's default width | number of pixels, kept between a minimum and the window | none | none today: kept as written |
| `clark.askWidth` | browser localStorage | this browser | 420 | number of pixels, 320 up to 90 percent of the window | none | none today: kept as written |
| `clark.peek.details` | browser localStorage | this browser | open | text: open or closed | none | none today: kept as written |
| `clark.helpTab` | browser localStorage | this browser | the first Help tab | text: a Help tab id | none | none today: kept as written |
| `clark.notices-read` | browser localStorage | this browser | none read | JSON list of notice ids | none | none today: kept as written |
| `clark.work.v1` | browser localStorage | per project | the standard table | one JSON object by project: work item table or board, group by, swimlane, collapsed groups, board column order and widths | v1 (the key name) | what the board does not understand is not drawn but kept when the rest is saved (step 2 of 1535) |
| `clark.work.<code>` | browser localStorage of the published page | this browser | the published file's own view | one JSON object, by file, of what a client chose on a published page | STORAGE_VERSION in clientView.js | an older version is carried forward by a step for its version, a newer one is left alone and not overwritten (step 2 of 1535) |
| `clark.cols.show.<table>.<project>` | browser localStorage | per project | the standard columns of the table | JSON list of column ids shown (milestones, work items, use cases) | none | a column id the table does not know is hidden, not drawn, and kept when the choice is saved (step 2 of 1535) |
| `clark.cols.<table>` | browser localStorage | this browser | the standard widths | JSON object of column widths, for each table | none | none today: kept as written |
| `clark.order.<table>` | browser localStorage | this browser | the standard order | JSON list of column ids, for each table | none | none today: kept as written |
| `clark.fviews` | browser localStorage | per project | none created | JSON object by project: the saved views a person created | none | none today: kept as written |
| `clark.forder` | browser localStorage | per project | the standard tab order | JSON object by project: the view ids in the order put | none | none today: kept as written |
| `clark.fcore` | browser localStorage | per project | the standard views | JSON object by project: names, deleted ids and lines of changed standard views | none | none today: kept as written |
| `clark.tlZoom.<place>` | browser localStorage | this browser | 1 | number: timeline zoom, for each place | none | none today: kept as written |
| `clark.tlScale.<place>` | browser localStorage | this browser | the place's default scale | text: a timeline scale, for each place | none | none today: kept as written |
| `clark.msv.<place>` | browser localStorage | this browser | the place's default view | text: the milestone view, for each place | none | none today: kept as written |
| `clark.msv.calv.<place>` | browser localStorage | this browser | the place's default calendar scale | text: the calendar scale, for each place | none | none today: kept as written |
| `clark.msDet.<place>` | browser localStorage | this browser | the place's default | true or false: details shown, for each place | none | none today: kept as written |
| `clark.msAll.<place>` | browser localStorage | this browser | false | true or false: all milestones shown, for each place | none | none today: kept as written |
| `clark.msp.view` | browser localStorage | this browser | the Plan view | text: Plan or Move view | none | none today: kept as written |
| `clark.ucAll` | browser localStorage | this browser | false | true or false: all use cases shown | none | none today: kept as written |
| `clark.ucPage` | browser localStorage | per project | the standard list | JSON object by project: the use case list's state | none | none today: kept as written |
| `clark.recentTemplates` | browser localStorage | this browser | none | JSON list of template ids, newest first | none | none today: kept as written |
| `clark.dragHintSeen` | browser localStorage | this browser | not seen | true or false | none | none today: kept as written |
| `clark.import.sheets` | browser localStorage | this browser | none chosen | JSON object: the sheets chosen for an Excel import | none | none today: kept as written |
| `clark.assignRecent.<project>` | browser localStorage | per project | none | JSON list of recent names for the Assign-to picker | none | none today: kept as written |
| `clark.askChats.<project>` | browser localStorage | per project | no chats | JSON list of ask clark chats, newest first | none | none today: kept as written |
| `clark.askChatsKeep` | browser localStorage | this browser | 30 | whole number: 10, 20, 30, 50 or 100 | none | none today: kept as written |
| `clark.reader.name` | browser localStorage of the published page (the reader's own browser) | this browser | empty | text, up to 80 characters | none | none today: kept as written |
| `clark.reader.look` | browser localStorage of the published page (the reader's own browser) | this browser | light | text: light or dark | none | none today: kept as written |

## Not preferences

Names the scan finds that clark keeps but that are not a person's choice.

| Name | Why |
|---|---|
| `clark.fline` | the filter line: kept for the session only (sessionStorage) |
| `clark-safety-done` | a one-time sentence carried across a reload (sessionStorage) |
| `clark-toast-carried` | a toast carried across a reload (sessionStorage) |
| `update.json` | the update's own record, not a choice |
| `pending.json` | the updater's pending record, not a choice |
| `notice.json` | the updater's notice, not a choice |
| `last-result.json` | the update helper's last result, not a choice |
| `.installing.json` | an install in progress, not a choice |
| `.restoring.json` | a restore in progress, not a choice |
| `clark-release.json` | the release's own file list, not a choice |
| `state.json` | the publish flow's Excel export record inside a publish folder, not a choice |
| `word-import-state.json` | fingerprints of what a Word import made, not a choice |
| `ask_usage.json` | a count of questions asked, not a choice |
| `.clark-branding-copy.json` | the journal of a branding copy in progress, not a choice |
| `help_pins.json` | a developer tool's file for the Help page, not shipped data |
| `help_shots.json` | a developer tool's file for the Help page, not shipped data |
| `info.json` | another program's file that clark only reads (Dropbox) |
| `.claude.json` | another program's file that clark refuses to read |
| `oauth.json` | a name clark's reach screen refuses, not a clark file |
| `private_key.json` | a name clark's reach screen refuses, not a clark file |
| `serviceAccountKey.json` | a name clark's reach screen refuses, not a clark file |
