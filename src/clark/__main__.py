"""python3 -m clark: the plain launcher that starts the page (#90).

    python3 -m clark [--data FOLDER] [--port N] [--open] [--demo]
    python3 -m clark restore [NAME] [--data FOLDER]       (#86: list the backups, or put one back; clark closed)

Plain wording: the server (server.py) and the store (store.py) are guarded and keep their own error text. The launcher says the
plain thing itself instead: it checks the port before starting, replaces the server's start line as it is printed (see
ServerOutput), and turns the store's "not a database" refusal into one line without the raw error.

Opens the store in the data folder (platform.data_dir() unless --data), makes it on first run, and starts the server (#33)
with the store's data and the built page (#35). The address is 127.0.0.1 only on the Mac; in the Docker container it listens on the container's addresses and accepts only the loopback and the default-gateway peer (server.py, container_mode). Ctrl+C stops it. The `change` and `undo`
handlers (#65, clark.changes) are built for this data's file, each call on a store of its own; a test may pass its own through
main(change=..., undo=...).

The logic is in main() so a test can run it with fakes; everything that touches the system goes through platform.py.
"""
import argparse
import errno
import json
import logging
import os
import re
import shutil
import socket
import signal
import sys
import threading
import tempfile
from pathlib import Path

from clark import __version__, activity_read, ai_connect, brands, app_settings, as_at, appfiles, ask_commands_service, ask_folders, ask_index, ask_service, backup, changes, demo_seed, draft_email_feed, excel_route, history, idle, log as clog, log_routes, mail_open, notices_file, milestone_feed, movement_read, page, past_reports, platform, profile_settings, project_route, projects_overview, publish, publish_flow, safety, same_version, server, sneak, standing_instructions, store as clark_store, theme, typed, updater as clark_updater, use_cases_read, word_route

LOG = logging.getLogger("clark.main")
DB_NAME = "clark.db"
HERE = Path(__file__).resolve().parent
VENDOR = HERE.parents[1] / "vendor"       # the bundled Python libraries (openpyxl); put last on the path, so they never hide the system's own
if VENDOR.is_dir() and str(VENDOR) not in sys.path:
    sys.path.append(str(VENDOR))
DEV = HERE.parents[1] / "dev"            # dev/demo_data.py builds the demo database; it is not part of the package
ADDRESS_LINE = "Open http://"           # the start of the line server.serve prints once it is listening
LISTENING = re.compile(r"^Open http://127\.0\.0\.1:(\d+)/")


DEMO_CODE = "TUL"                       # the first project dev/demo_data.py makes (its CODES[0]); a test keeps the two together


class Quiet(Exception):
    """Something to say in one plain line, then exit with code 1."""


class Usage(Quiet):
    """A mistake in the options: one plain line, the hint to --help, and exit code 2 (as the parser's own errors)."""


def hint():
    return f"Run {typed.clark('--help')} to see the options."


def stop_with_usage(text):
    """A mistake in the options: one plain line, the hint to --help, and exit code 2 (as argparse's own errors)."""
    print(f"{text}\n{hint()}", file=sys.stderr)
    sys.exit(2)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        unknown = re.match(r"unrecognized arguments: (.*)", message)
        missing = re.match(r"argument (\S+): expected one argument", message)
        if unknown:
            names = unknown.group(1).split()
            text = (f"The option {names[0]} isn't recognised." if len(names) == 1
                    else f"These options aren't recognised: {', '.join(names)}.")
        elif missing:
            text = f"{missing.group(1)} needs a value after it."
        else:
            text = f"These options can't be read. {hint()}"
        stop_with_usage(text)


class RestoreParser(Parser):
    def error(self, message):
        unknown = re.match(r"unrecognized arguments: (.*)", message)
        missing = re.match(r"argument (\S+): expected one argument", message)
        if unknown:
            names = unknown.group(1).split()
            text = (f"Restore has no option {names[0]}." if names[0].startswith("-")
                    else f"Restore takes one backup name at most. You gave: {unknown.group(1)}.")
        elif missing:
            text = f"{missing.group(1)} needs a value after it."
        else:
            text = "These options aren't recognised."           # argparse's own words are technical; the next line points to --help
        print(f"{text}\nRun {typed.clark('restore --help')} to see the options.", file=sys.stderr)
        sys.exit(2)


def restore_parser():
    p = RestoreParser(prog=typed.clark("restore"),
                      description="List clark's backups, or put one back. Close clark first: stop every running copy. With no NAME it only lists the copies.")
    p.add_argument("name", nargs="?", metavar="NAME", help="the backup to put back (as listed, for example clark-20261028T143005Z-undo.db)")
    p.add_argument("--data", metavar="FOLDER", help="the folder for clark's data (default: clark's own folder for your system)")
    p.add_argument("--from", dest="source", metavar="FOLDER", help="read the backups from this folder instead (the folder your backups are "
                   "copied to in Settings, for example in OneDrive). Nothing is written there.")
    return p


class CheckParser(Parser):
    def error(self, message):
        print(f"check-data takes only --data FOLDER.\nRun {typed.clark('check-data --help')} to see the options.", file=sys.stderr)
        raise SystemExit(2)


def check_parser():
    p = CheckParser(prog=typed.clark("check-data"),
                    description="Check that your data matches this clark before clark starts (Docker does this first). If it matches, nothing "
                                "happens. If it is older, a copy is kept in the backups folder, then the data is brought up to date. "
                                "If it is newer, nothing is changed and the exit code is 2. If something goes wrong, the exit code is 1.")
    p.add_argument("--data", metavar="FOLDER", help="the folder for clark's data (default: clark's own folder for your system)")
    return p


def parser():
    p = Parser(prog=typed.clark(), description="Start clark on this computer. Only this computer can reach it.",
               epilog=f"To list the backups or put one back: {typed.clark('restore --help')}")
    p.add_argument("--data", metavar="FOLDER", help="the folder for clark's data (default: clark's own folder for your system)")
    p.add_argument("--port", metavar="N", help=f"the port clark listens on (default: the CLARK_PORT setting, or {server.DEFAULT_PORT})")
    p.add_argument("--open", action="store_true", help="also open the page in your browser")
    p.add_argument("--demo", action="store_true", help="use fictional demo data, in a temporary folder removed when you stop")
    return p


def port_number(text, where):
    """`text` as a port from 1 to 65535, or a plain error naming where it came from."""
    try:
        port = int(text)
    except (TypeError, ValueError):
        port = 0
    if not 1 <= port <= 65535:
        raise Usage(f"The start-up number (set with {where}) must be a whole number from 1 to 65535. Change it, then start clark again.")
    return port


def port_free(port):
    """True when nothing is listening on `port` of the address the server binds: 127.0.0.1, or in the Docker container (item 575) the
    container's own bind address, so a listener on any of the container's addresses counts."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if os.name == "posix":
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)       # as the server binds: a recent stop is not "in use"
        try:
            probe.bind((server.CONTAINER_BIND if platform.container_mode() else "127.0.0.1", port))
        except OSError as e:
            if e.errno == errno.EADDRINUSE:
                return False
            raise
    return True


def free_port_near(port, free=port_free):
    """A port that is free now, close above `port` if there is one (None if none is found). launch.py offers it as a second line."""
    for other in range(port + 1, min(port + 50, 65535) + 1):
        if free(other):
            return other
    return None


def address_for(port, code):
    """The address to open: with `#dashboard&p=CODE` when there is one project to open, so the page is not empty (#36 will
    list the projects; until then the address names one)."""
    return f"http://127.0.0.1:{port}/" + (f"#dashboard&p={code}" if code else "")


def shown_port(port):
    """item 652: in the container the port clark listens on is always 8766, but the person opens the one compose published
    (CLARK_PUBLISHED_PORT, from CLARK_PORT). Outside the container, or without a usable number, the port as given."""
    if platform.container_mode():
        text = os.environ.get("CLARK_PUBLISHED_PORT", "")
        if len(text) <= 5 and text.isascii() and text.isdigit() and 1 <= int(text) <= 65535:
            return int(text)
    return port


HOST_NETWORK_WARNING = ("Warning: this container shares the computer's network, so clark listens on every address of this computer, "
                        "not only this one. Start it with docker/compose.yaml, which publishes the port to this computer only.")


def start_line(address):
    if platform.container_mode():      # #696: in Docker there is no window to leave open, and Ctrl+C is not how it is stopped
        return f"Open {address} to use clark. Stop it with: docker compose -f docker/compose.yaml down"
    return f"Open {address} to use clark. Leave this window open. Press Ctrl+C to stop."


class ServerOutput:
    """Wraps the output stream. The server (guarded, so not edited here) prints its own start line when it is listening, in
    its old words (not the product's name). This writes the launcher's line in its place (the same address, plus the
    project to open), and opens the browser then if asked."""

    def __init__(self, out, code, opener, err):
        self.out, self.code, self.opener, self.err, self.done = out, code, opener, err, False

    def write(self, text):
        found = None if self.done else LISTENING.match(text)
        if not found:
            return self.out.write(text)
        self.done = True
        address = address_for(shown_port(int(found.group(1))), self.code)
        self.out.write(start_line(address))
        if platform.container_on_host_network():      # item 575: a 0.0.0.0 bind on the host's own network is reachable from the LAN
            print(HOST_NETWORK_WARNING, file=self.err, flush=True)
        if self.opener:
            try:
                self.opener(address)
            except platform.PlatformError as e:
                why = str(e).replace(" " + platform.TRY_AGAIN, "")        # one next step only: the address, not "try again" as well
                print(f"{why} Open {address} yourself.", file=self.err, flush=True)
        return len(text)

    def flush(self):
        self.out.flush()


def demo_database(folder):
    """Build the fictional demo database (dev/demo_data.py, #30) in `folder`; its path."""
    if str(DEV) not in sys.path:
        sys.path.insert(0, str(DEV))
    try:
        import demo_data
    except ImportError as e:
        raise Quiet("--demo needs a file that is missing (dev/demo_data.py). Use a full copy of the clark folder.") from e
    try:
        demo_data.build(Path(folder) / DB_NAME, demo_data.parse_now(os.environ.get("CLARK_NOW")))
    except demo_data.DemoError as e:
        raise Quiet(str(e)) from e
    return Path(folder) / DB_NAME


def finish_unfinished_update(folder, err):
    """An update that stopped part way leaves its marker in the data folder. Started by hand (python3 -m clark) there is no
    launcher to finish it, so it is finished here, the same safe way back as the launcher's (launch.finish_update: never
    forward). The server the update's own helper starts is the one exception: the helper is running and has reached its
    start step, so that server goes on. True when clark may start."""
    from clark import launch, update_helper
    marker = update_helper.marker_path(folder)
    try:
        if not marker.exists():
            return True
        doc = json.loads(marker.read_text(encoding="utf-8"))
        if doc.get("phase") == "started" and update_helper.Seams().helper_running(doc.get("helper_pid"), doc.get("helper_ident"), doc.get("started_at")):
            return True
    except (OSError, ValueError, AttributeError):
        pass                                     # a marker that can't be read is for finish_update to deal with
    return launch.finish_update(folder, lambda text: print(text, file=err, flush=True))


def open_data(folder, onedrive_roots):
    """The store in `folder`, made on first run. OneDrive is refused before anything is created there."""
    folder = platform.check_data_dir(folder, onedrive_roots)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise Quiet(f"The data folder {folder} can't be made ({backup.plain_reason(e)}). Check you may write there, or choose "
                    f"another folder with --data.") from e
    platform.hold_data_lock(folder)                       # a second clark on this folder is refused here, before the database is touched
    try:
        return _open_store(folder, onedrive_roots)
    except BaseException:
        platform.release_data_lock(folder)
        raise


def _open_store(folder, onedrive_roots):
    try:
        return clark_store.open_store(folder / DB_NAME, onedrive_roots=onedrive_roots)
    except clark_store.Unfinished as e:                   # its own words say where the database you had is (F1)
        raise Quiet(str(e)) from e
    except clark_store.Invalid as e:
        if not str(e).startswith(f"{DB_NAME} is "):       # the store's own wording for a file it can't use; never shown raw
            raise
        raise Quiet(f"The data in {DB_NAME} can't be read. Start clark with --data to use another folder, or restore a "
                    f"backup.") from e


def only_project(store):
    """The code of the one project in the store, or None when there are none or several."""
    codes = [r["code"] for r in store.read("projects", archived=False)]
    return codes[0] if len(codes) == 1 else None


def projects_of(path, onedrive_roots=None):
    """The `projects` function the server calls for GET /api/projects: [{"code", "name", "open"}] for every project that isn't archived
    ("open": its open work items, from open_counts; the archived list has no "open"), by code (`projects(archived=True)` gives the archived ones instead, for Show archived, #126). Each call opens its own short-lived store, because the server answers from several threads and a SQLite
    connection belongs to the thread that made it: it must not use the launcher's own store (#90)."""
    def projects(archived=False):
        try:
            found = clark_store.open_store(path, onedrive_roots=onedrive_roots)
        except clark_store.Invalid as e:
            if str(e) == backup.RESTORE_BUSY:
                raise server.Busy(str(e)) from None             # a reload during a restore: its own sentence, 503
            raise
        try:
            rows = found.read("projects", archived=bool(archived))
            opened = {} if archived else open_counts(found, [r["code"] for r in rows])     # #439: the switcher's "N open items"
        finally:
            found.close()
        return [{"code": r["code"], "name": r["name"], **({"open": opened[r["code"]]} if r["code"] in opened else {})}
                for r in sorted(rows, key=lambda r: r["code"])]
    return projects


def page_of(path, onedrive_roots=None):
    """The `page_html` the server calls for GET / (#944): page_html(project) gives the page in that open project's brand, one
    brand-local block or none (Generic, no project, an unknown code, a removed brand). The brand is read from the project's row."""
    def page_html(project=None):
        brand = "generic"
        try:
            found = clark_store.open_store(path, onedrive_roots=onedrive_roots)
        except clark_store.Invalid as e:
            if str(e) == backup.RESTORE_BUSY:
                raise server.Busy(str(e)) from None
            if project is not None:
                raise
            found = None            # row 1269: no readable file yet, so no Theme setting: today's look (Cards)
        look = None
        if found is not None:
            try:
                look = theme.of_store(found)        # row 1269: the install's Theme, read at every request
                if project is not None:
                    brand = next((r["brand"] for r in found.read("projects") if r["code"] == project), "generic")
            finally:
                found.close()
        folder = brands.folder(page.BRANDING.parent, brand)
        return page.page_html(branding=page.NO_BRAND if folder is brands.GENERIC else folder,
                              brand_id=None if folder is brands.GENERIC or folder == page.BRANDING else brand, theme=look)
    return page_html


CLOSED_STATUSES = ("Closed", "Cancelled", "Made", "Withdrawn")      # as the page's isOpen (workItems.js): an action, risk, issue or decision with any other status is open


def open_counts(found, codes):
    """{code: how many of the project's work items (actions, risks and issues, decisions) are open and not archived} for every code
    in `codes`: the number the project switcher says under each name. Counts only; never a title. One read of each kind for all
    projects, not one per project (#528)."""
    counts = dict.fromkeys(codes, 0)
    for kind in ("actions", "raid", "decisions"):
        for r in found.read(kind, archived=False):
            if r["status"] not in CLOSED_STATUSES and r["project"] in counts:
                counts[r["project"]] += 1
    return counts


def restore_main(argv, out, err, home=None, onedrive_roots=None):
    """`python3 -m clark restore [NAME] [--data FOLDER]` (#86): the exit code. With no NAME, the copies in local time and nothing
    else happens. With one, it is put back over clark.db, which must not be open anywhere (backup.restore_path)."""
    args = restore_parser().parse_args(argv)
    shown_data = "the data folder"
    try:
        folder = platform.check_data_dir(Path(args.data).expanduser() if args.data else platform.data_dir(home), onedrive_roots)
        shown_data = backup.shown(folder)
        folder_shown = backup.shown(folder / "backups")
        source = Path(args.source).expanduser() if args.source else None          # #622: the copy folder, read only
        if source is not None and args.name is None:
            found = backup.listing(source)
            if not found:
                print(f"There are no backups in {backup.shown(source)}.", file=out, flush=True)
                return 0
            print(f"Backups in {backup.shown(source)}, newest first (times are your local time):", file=out)
            for row in found:
                print(f"  {row['when']}  {row['kind']:<17} {row['name']}", file=out)
            print("To put one back, close clark, then run this, with NAME the file name from the list above and FOLDER this folder:\n"
                  f"    {typed.clark('restore --from FOLDER NAME')}", file=out, flush=True)
            return 0
        if args.name is None:
            found = backup.listing(folder / "backups")
            if not found:
                print(f"There are no backups in {folder_shown} yet. clark makes one before every undo and every import, and on "
                      "the first change you save each day.", file=out, flush=True)
                return 0
            print(f"Backups in {folder_shown}, newest first (times are your local time):", file=out)
            for row in found:
                print(f"  {row['when']}  {row['kind']:<17} {row['name']}", file=out)
            print(backup.restore_help(), file=out, flush=True)
            return 0
        database = folder / DB_NAME
        locked = folder.is_dir()
        if locked:
            platform.hold_data_lock(folder, restoring=True)       # a clark open on this folder refuses the restore, before the database is touched
        held = None
        try:
            if database.exists() and database.stat().st_size > 0:    # never open an empty file: that would build a new database in it
                try:
                    held = clark_store.open_store(database, onedrive_roots=onedrive_roots)
                except clark_store.Invalid:
                    held = None               # too damaged to open: that is when a restore is needed, and it is moved aside whole
            try:
                if source is not None:          # the file is checked and copied beside the data first, so the restore writes nothing in the copy folder
                    args.name = backup.bring_in(source, args.name, folder / "backups", onedrive_roots).name
                done = backup.restore_path(database, args.name, folder / "backups", onedrive_roots, held)
            finally:
                if held is not None:
                    held.close()
        finally:
            if locked:
                platform.release_data_lock(folder)
        if not done["replaced"]:
            where = ""
        elif done["backed_up"]:
            where = f" The database you had before is kept in {backup.shown(done['replaced'])}, and clark made a backup of it first."
        else:
            where = (f" The database you had before is kept in {backup.shown(done['replaced'])}. clark could not make a backup of it "
                     "first, because it was empty or damaged, so that folder holds the only copy.")
        print(f"Put {args.name} back as your clark data.{where} Start clark again to use it.", file=out, flush=True)
        return 0
    except (Quiet, platform.PlatformError, clark_store.Invalid) as e:
        print(e, file=err, flush=True)
        return 1
    except KeyboardInterrupt:             # Ctrl+C in the move window: what was done is kept, and starting clark finishes the rest
        print("Stopped. Nothing has been lost. Start clark again to finish the restore, or to carry on as before if it had not begun.",
              file=err, flush=True)
        return 130
    except OSError as e:                  # a folder that is a file or can't be read: words, never a traceback or the user's name
        print(f"A file clark needs couldn't be read or written ({backup.plain_reason(e)}). Check {shown_data} "
              f"and the backups folder in it, then try again.", file=err, flush=True)
        return 1


def check_main(argv, out, err, home=None, onedrive_roots=None):
    """`python3 -m clark check-data [--data FOLDER]`: the exit code. 0: the data is at this version, there is none yet, or it was
    older and is now brought up to date (after the copy store.bring_up_to_date takes). 2: it needs a newer clark, and nothing was
    changed (the version is read only, never written). 1: anything else, in plain words, with the data as it was."""
    args = check_parser().parse_args(argv)
    try:
        folder = platform.check_data_dir(Path(args.data).expanduser() if args.data else platform.data_dir(home), onedrive_roots)
        database = folder / DB_NAME
        found = clark_store.data_version(database)
        if found is None:
            return 0
        if found > clark_store.SCHEMA_VERSION:
            print(clark_store.NEWER_FOLDER, file=err, flush=True)
            return 2
        if found == clark_store.SCHEMA_VERSION:
            print("The data is up to date.", file=out, flush=True)
            return 0
        held = clark_store.open_store(database, onedrive_roots=onedrive_roots)      # takes the copy first, then updates in one step
        try:
            copy = held.migration_backup
        finally:
            held.close()
        named = f" A copy of your data from before the update is in the backups folder. Its name is {Path(copy).name}." if copy else ""
        print(f"The data was brought up to date.{named}", file=out, flush=True)
        return 0
    except (platform.PlatformError, clark_store.Invalid) as e:
        print(e, file=err, flush=True)
        return 1
    except OSError as e:
        print(f"A file clark needs couldn't be read or written ({backup.plain_reason(e)}). Check the data folder, then try again.",
              file=err, flush=True)
        return 1


def use_case_ids_on_file(store):
    """The rule for Use Cases' on_dashboard, as a function of the project code: the use cases the published file's Use Cases
    tab carries, which publish.client_use_cases decides (select stores its answer as use_case_pages). The route never
    repeats the rule."""
    def ids(code):
        chosen = publish.select(publish.read_inputs(store, code))
        return {p["id"] for p in chosen["data"]["use_case_pages"]}
    return ids


def use_case_history(store):
    """The use cases' history for the Use cases page (#157): {ref: events} for the refs asked, from one read-only connection.
    It writes nothing."""
    def read(refs):
        con = clark_store.connect(store.path, readonly=True)
        try:
            return {ref: history.history(con, ref) for ref in refs}
        finally:
            con.close()
    return read


def start_log(data_folder, projects, home=None, scratch=None):
    """The daily log for this run (#110): the log folder of platform.log_folder (<data>/logs when --data names a folder other
    than clark's own default, issue 742; inside the temporary demo folder with --demo, so a demo leaves nothing in the real log), the level kept in the data folder, and clark's standard loggers routed into it.
    (log, handler, Logs) or (None, None, None) when the log folder cannot be named (a system clark is not built for yet): clark
    never stops for want of a log."""
    try:
        folder = Path(scratch) / "logs" if scratch else platform.log_folder(data_folder, home)
    except platform.PlatformError:
        return None, None, None
    routes = set(server.GET_ROUTES) | set(server.POST_ROUTES) | {"/health", server.CSP_REPORT_ROUTE}
    log = clog.Log(folder, data=data_folder, routes=routes)
    return log, clog.install(log), log_routes.Logs(log, counts=lambda: {"projects": len(projects())})


def log_connector_used(part):
    """Row 1306: one log line 'ask used connector <name>' (the log adds the time) for a connector an answer read; the name only, never what it
    returned. A log message must be a fixed text, so each name has its own line."""
    if part == "Mail":
        LOG.info("ask used connector Mail")
    elif part == "Calendar":
        LOG.info("ask used connector Calendar")
    elif part == "Teams":
        LOG.info("ask used connector Teams")
    elif part == "SharePoint and OneDrive":
        LOG.info("ask used connector SharePoint and OneDrive")
    elif part == "Todoist":
        LOG.info("ask used connector Todoist")


def main(argv=None, out=None, err=None, serve=server.serve, open_url=platform.open_url, home=None, onedrive_roots=None,
         change=None, undo=None, environ=None, is_free=port_free, word_import=None, word_export=None):
    """Run the launcher; the exit code. `serve`, `open_url`, `home` (for the default data folder) and `onedrive_roots` are
    `is_free` (the check that the port is taken or not) are seams for tests. `change` and `undo` are the handlers for POST
    /api/change and /api/undo (#65): built from clark.changes for this data's file unless a test gives its own."""
    out, err = out or sys.stdout, err or sys.stderr
    environ = os.environ if environ is None else environ
    given = sys.argv[1:] if argv is None else list(argv)
    if given[:1] in (["restore"], ["check-data"]) and same_version.refuse(err, argv=given):
        return 1
    if given[:1] == ["check-data"]:
        return check_main(given[1:], out, err, home, onedrive_roots)
    if given[:1] == ["restore"]:
        return restore_main(given[1:], out, err, home, onedrive_roots)
    p = parser()
    args = p.parse_args(argv)
    store, scratch, code, handler, indexer = None, None, None, None, None
    try:
        try:
            if args.demo and args.data:
                raise Usage("--demo makes its own temporary folder. Use --data or --demo, not both.")
            if args.port is not None:
                port = port_number(args.port, "--port")
            else:
                port = port_number(environ.get("CLARK_PORT") or server.DEFAULT_PORT, "CLARK_PORT")
            if not is_free(port):                    # before anything is made or started, and the server's own line is not used
                print(server.PORT_TAKEN, file=err, flush=True)
                return 1
            if args.demo:
                scratch = tempfile.mkdtemp(prefix="clark-demo-")
                store = clark_store.open_store(demo_database(scratch), onedrive_roots=[])
                code = DEMO_CODE
                if same_version.refuse(err, argv=given):        # row 760: a folder of mixed versions never starts
                    return 1
                print("Using fictional demo data in a temporary folder; it is removed when you stop.", file=out, flush=True)
            else:
                folder = Path(args.data).expanduser() if args.data else platform.data_dir(home)
                if not finish_unfinished_update(folder, err):
                    return 1
                if same_version.refuse(err, argv=given):        # row 760: after the recovery of an interrupted update, never before it
                    return 1
                store = demo_seed.load_if_fresh(open_data(folder, onedrive_roots), onedrive_roots)      # #731: only a folder with nothing in it
                code = only_project(store)
                print(f"Using the data in {store.path.parent}", file=out, flush=True)
        except Usage as e:
            stop_with_usage(str(e))
        except (Quiet, platform.PlatformError, clark_store.Invalid) as e:
            print(e, file=err, flush=True)
            return 1
        roots = [] if args.demo else onedrive_roots
        store.close()           # #111: nothing keeps the database open while clark runs (each request opens its own), so Restore can swap the file
        who = profile_settings.Profile(store.path.parent)          # #180: the name typed in Settings, else the login name, is the name on each change
        handlers = {"change": change or changes.make_change(store.path, roots, who.who),
                    "undo": undo or changes.make_undo(store.path, roots, who.who),
                    "section_image": changes.make_section_image(store.path, roots, who.who),    # #96 R1
                    "section_body": changes.make_section_body(store.path, roots, who.who),      # #273
                    "sneak": sneak.make_read(store.data_for),
                    "people": changes.make_people(store.path, roots, who.who),
                    "people_undo": changes.make_people_undo(store.path, roots, who.who),
                    "people_list": changes.make_people_list(store.path, roots, who.who),
                    "excel_import": excel_route.make_excel_import(store.path, roots, who.who),     # #444
                    "project_save": project_route.make_project(store.path, roots, who.who),        # #444
                    "word_import": word_import or word_route.make_word_import(store.path, roots),
                    "word_export": word_export or word_route.make_word_export(store.path, roots)}
        server.set_open_files(appfiles.open_files())
        server.set_idle(idle.Idle.from_environ(environ) if idle.launched(environ) else None)
        server.set_data_mark(appfiles.data_mark(store.path.parent))
        server.set_version(__version__)
        server.set_code_mark(appfiles.code_mark())
        shown = ServerOutput(out, code, open_url if args.open else None, err)
        projects = projects_of(store.path, roots)
        log, handler, logs = start_log(store.path.parent, projects, home, scratch)
        LOG.info("started on port %d", port)
        updates_seam = None if args.demo else clark_updater.Updater(store.path.parent, store.path, port, migration_backup=store.migration_backup, open_db=store,
                                                                       writes_running=server.others_busy)   # demo data is never updated
        if updates_seam is not None:
            updates_seam.watch()              # records how an update or undo that started this server ended, once the helper is done
        try:
            page.ensure_built()          # #495: a source checkout builds its pages now, before the first request
        except page.PageError as e:
            if platform.container_mode():       # item 427: in the container there is nothing to fall back on; stop at once, in plain words
                LOG.error("%s", e)
                print(str(e), file=err or sys.stderr, flush=True)
                return 1
            print(str(e), file=err or sys.stderr)
        brand_root = page.BRANDING.parent         # #944: the clark folder that holds branding/ (as page.BRANDING finds it)
        try:
            brands.copy_old_folder(brand_root)    # 1.0.6: the first start copies system/branding to branding/ (never over one, never deleting); before the server or the page reads it
        except Exception as e:                    # a very deep folder (RecursionError) or anything else: start without the copy, branding/ stays absent, the next start tries again
            LOG.warning("brands: could not copy the old brand folder: %s", e)
        server.set_brand_paths(brand_root, store.path.parent)       # before serve(): until it is told, the brand routes answer 503
        try:
            brands.recover(brand_root)           # a crash between a brand's two renames is put right now, not at the next brand action
        except OSError as e:
            LOG.warning("brands: could not put right a leftover from a crash: %s", e)
        indexer = ask_index.Indexer(store.path.parent, allowed=ask_service.AskService(store.path, None, roots).enabled)      # Row 1366: the background reader of the saved folders; stopped in the finally below
        folders_seam = ask_folders.AskFolders(store.path, roots, data_dir=store.path.parent, indexer=indexer)
        folders_seam.start_missing()                                # Row 1366: a saved folder with no index file is read from launch, not only once the page or a question asks
        connect, asker = ai_connect.chain(store.path.parent)       # #54: Settings › AI; asking goes through it
        if logs is not None:
            logs.readiness = connect.readiness_codes                # row 1626 (AP12): Copy diagnostics holds the last readiness check as fixed codes
        if store.ask_enabled():                                    # row 1626: at every start while asking is on, the readiness check runs in the background and the page does not wait for it
            threading.Thread(target=lambda: connect.start_check("start", True), daemon=True).start()
        draft_seam = draft_email_feed.make(
            store.data_for, profile=lambda: {"name": who.get()[1]["name"], "own_domains": who.own_domains()},
            rules_for=lambda c: draft_email_feed.rules_from_inputs(publish.read_inputs(store, c)),
            chased=lambda c: draft_email_feed.chase_counts_of(store.email_sent_for(c)))
        done = serve(port=port, data_for=store.data_for, page_html=page_of(store.path, roots),
                     projects=projects, out=shown,
                     err=err,
                     publisher=publish_flow.Publisher(store.path, roots, by_user=who.who, data_dir=store.path.parent),
                     profile=who,
                     draft_email=draft_seam,
                     draft_email_sent=draft_email_feed.make_sent(store.path, roots, by_user=who.who, subject_for=draft_email_feed.subject_of(draft_seam)),
                     milestones=milestone_feed.make_feed(store.data_for),
                     movement=movement_read.make_read(store.milestone_moves, store.data_for),
                     use_cases=use_cases_read.make_read(store.data_for, use_case_ids_on_file(store), use_case_history(store)),
                     safety=safety.Safety(store.path, roots), logs=logs, mail=mail_open.MailOpen(),
                     ask_folders=folders_seam,
                     ask_instructions=standing_instructions.StandingInstructions(store.path, roots),
                     ask_commands=ask_commands_service.AskCommandsService(store.path.parent),
                     projects_overview=projects_overview.ProjectsOverview(store.path, roots),
                     app_settings=app_settings.AppSettings(store.path, roots), notices=notices_file.Notices(store.path.parent),
                     ask=ask_service.AskService(store.path, asker, roots, indexer=indexer, used_hook=log_connector_used), ai_connect=connect,      # #54: Settings › AI applies to every question
                     # No ai= here on purpose: the /api/ai/* routes answer 404 until suggestions run under their own system
                     # prompt (#72 slice 5) AND the real canary exists (#277). Do not pass ai= before both; test_main pins it.
                     activity=activity_read.make_read(store.path, store.data_for),
                     past=past_reports.PastReports(store.path),
                     publication_mark=changes.make_publication_mark(store.path, roots, by_user=who.who),
                     as_at=as_at.AsAt(store.path),
                     demo=None if args.demo else demo_seed.Demo(store.path, roots),      # #731: --demo has its own demo, which is not removable
                     brand_picture=page.brand_picture_of,
                     updater=updates_seam,
                     **handlers)
        LOG.info("stopped with code %d", done)
        if done == 0:
            print("Stopped.", file=out, flush=True)
        return done
    except KeyboardInterrupt:
        print("Stopped.", file=out, flush=True)
        return 0
    finally:
        if indexer is not None:
            indexer.shutdown()
        if handler is not None:
            logging.getLogger("clark").removeHandler(handler)
        if store is not None:
            store.close()
            platform.release_data_lock(store.path.parent)
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)


def stop(_signum, frame):
    raise KeyboardInterrupt


def run():
    """The command: Ctrl+C and a plain kill both stop it cleanly, even if the shell started it with Ctrl+C ignored."""
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGTERM, stop)
    return main()


if __name__ == "__main__":
    sys.exit(run())
