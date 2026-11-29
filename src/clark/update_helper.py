"""The update helper: swaps clark's own files for the new version's, and puts the old ones back if anything fails.

Standard library only, Python 3.9. It imports nothing from clark (the one lazy exception, in begin(), is the caller's own
check and runs inside the server), because begin() copies it into `<data>/updates/helper-<stamp>/` and it runs from there while
the app folder is being replaced. Beside it begin() puts a copy of platform.py as `clark_platform.py` (platform.py is standard
library only), and the helper loads that copy by its file path. So the helper starts no program itself: the new server and the
health check go through platform.start_detached and platform.run_python_check, the one place for that (tests/test_platform_source.py
still bars subprocess here). The copy is not called platform.py because the folder of a running script comes first on the import
path, and a file of that name would hide Python's own platform module. It is a guarded file (CODEOWNERS and the guarded list in dev/run_tests.py); read it as the riskiest part.

The caller (the server) has already read and hashed the update, checked the app folder, backed up and written the new files
into a staging folder inside the app folder (`.clark-update-<stamp>/`, laid out as the app folder is). The helper:

  begin(...)    the caller's call. Checks the app folder (updates.check_app_folder: no .git, no link, the record, writable) and that
                the update does not have an older data layout than the data, then writes the MARKER `<data>/updates/.installing.json` before anything else
                changes. The marker holds the stamp, the folders, the order of the swap, the server to wait for and a hash of
                every file that is there now. While the marker exists, an update is unfinished.
  run(marker)   the helper itself, started by the server (`update_helper.py --marker FILE`). Steps, in this order, each one a
                point where a test injects a fault or kills the process: ready, wait_server, verify_staged, prepare, then for
                each top-level entry swap:old:<entry> (the old one is renamed into `.clark-old-<stamp>/`) and swap:new:<entry>
                (the staged one is renamed into place), carry, verify_installed, health, start_new, commit. Entries are swapped in
                a fixed order: src, vendor, python, the rest, then the `clark/` stand-in and the launcher files, and the record
                (clark-release.json) last, so the stand-in and launcher stay the old ones until the end.
  rollback      any failed step puts everything back, from what is on disk and not from what was recorded (a crash can fall
                between a rename and the note about it). It is the same code whether it runs after a failure or after a crash,
                so running it twice does no harm. It ends by hashing the old files against the hashes in the marker.
  --finish      `update_helper.py --finish --data FOLDER`, run by the launcher before it asks /health when a marker exists. It
                never goes forward: it stops a new server that was started, puts the old version back, checks it and removes the
                marker. No marker: nothing to do. If the helper itself is still running, it says so and changes nothing.

Anything not in the old or the new release's file list (what the person added) is never removed: it stays where it is, and a
file inside a replaced folder is copied into the new folder (`carry`). `.clark-old-<stamp>/` is kept after a good update and
removed by cleanup_old() once the new version has answered; `update.log` in the updates folder has one line per step, with the
home folder written ~, and is started again past 1 MB.

The things that differ between computers are in one small class, Seams (here the Mac and Linux way): is_link, make_executable,
free_space, helper_python, rename, process_gone, helper_running, port_free, stop_process, start_server, server_answers, check_install. The
platform module will fill the same names for Windows; tests pass their own. A sentence a person reads never starts with the
product name, and holds no file path except the log's, and none of the words zip, manifest or SHA.
"""
import argparse
import errno
import hashlib
import http.client
import importlib.util
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import stat
import sys
import time
from pathlib import Path
from typing import Any

fcntl: Any                       # None where there is no file lock
try:
    import fcntl                       # macOS and Linux; where there is none, the restore's in-use probe alone guards it
except ImportError:
    fcntl = None

MARKER_NAME = ".installing.json"
STAGED_GRACE = 60          # seconds: a marker still "staged" this soon after it was written is a hand-over in progress, not a stopped update
PLATFORM_COPY = "clark_platform.py"
HELPER_PREFIX = "helper-"
LOG_NAME = "update.log"
RESULT_NAME = "last-result.json"
UPDATES = "updates"
MANIFEST = "clark-release.json"
OLD_PREFIX = ".clark-old-"
STAGING_PREFIX = ".clark-update-"
LOG_LIMIT = 1024 * 1024
WAIT_CLOSE_SECONDS = 30
WAIT_START_SECONDS = 15
HIDDEN = ".app"                        # the one hidden folder that holds the program files of a download (issue 694); mirrors release_files.HIDDEN
PROTECTED = ("system", "data", "branding")         # top-level folders that are the person's: never swapped, moved, counted or removed; mirrors release_files.PROTECTED
FIRST = (HIDDEN, "src", "vendor", "python")        # .app is one entry for all program files; src and vendor are the flat layout (a source checkout, an older download)
LAST = ("clark", "clark.command", "clark.cmd")
SKIP_DIRS = {"__pycache__"}
SKIP_FILES = {".DS_Store"}
MARKER_VERSION = 1
# The same retry rule as platform.replace_file; a test keeps the two alike (this file imports nothing from clark).
REPLACE_ATTEMPTS = 5
REPLACE_FIRST_WAIT = 0.05
LOCKED = {errno.EACCES, errno.EPERM, errno.EBUSY}
SPACE_MARGIN = 1024 * 1024

# The way back for the data (#280). These mirror backup.py (NAME, ASIDE, RESTORING, MARKER, LOCK_SUFFIX), which this file cannot import;
# tests/test_update_rollback_data.py keeps the two alike and proves that both put back the same files.
DB_NAME = "clark.db"
BACKUPS = "backups"
MIGRATE_COPY = re.compile(r"clark-([0-9]{8}T[0-9]{6}Z)-migrate(?:-([0-9]+))?\.db")
RESTORING = ".restoring"
RESTORE_MARKER = ".restoring.json"
LOCK_SUFFIX = ".restore.lock"
SIDES = ("", "-wal", "-shm", "-journal")
COPY_SLACK = 2.0                       # seconds: a file time may be rounded down by the disk

# Exit codes of main(): installed or nothing to do; rolled back; not everything could be put back; still running.
OK, ROLLED_BACK, NOT_RESTORED, BUSY = 0, 1, 2, 3
HELPER_MAX_AGE = 6 * 60 * 60                 # #561: seconds after an update began past which an unreadable identity no longer counts as "still the helper"

MESSAGES = {
    "installed": "Version {to} is installed. One moment while clark restarts.",
    "rolled_back": "The update didn't install, and version {from_} has been restored. Your projects and settings are safe. {why}",
    "close": "The update couldn't start because clark didn't close in time. Nothing was changed. "
             "Close every clark window, open clark again and try again.",
    "held": "Another program is using one of clark's files, so the update stopped and the old version was put back. "
            "Close other programs, then try again.",
    "space": "There isn't enough room on the disk for this update, so nothing was changed. Free up some space, then try again.",
    "unsafe": "The update has something in it that could change things outside clark's own files, so it wasn't installed. "
              "Download it again from the clark releases page.",
    "damaged": "The update files were not complete, so the update wasn't installed. Download it again, then try again.",
    "no_start": "The new version didn't start. Try again later.",
    "generic": "Try again. If it keeps happening, send the file {log} to the clark team.",
    "not_restored": "The update didn't install, and not everything could be put back yet. Your projects and settings are safe. "
                    "Open clark again to finish putting it back. If that doesn't work, send the file {log} to the clark team.",
    "rolled_back_data": "The update didn't install, and version {from_} has been restored with your data as it was before the "
                        "update. {why}",
    "data_pending": "The update didn't install, and version {from_} has been restored. Your data was not put back automatically "
                    "because {why}. Your data is safe, but it is in the newer layout, so version {from_} can't open it yet. "
                    "Install the update again and choose Undo update to put it back, or send the file {log} to the clark team.",
    "finished": "The last update stopped part way, so the old version was put back. Your projects and settings are safe. "
                "You can try the update again from Settings.",
    "busy": "An update is still being installed. Wait a minute, then open clark again.",
    "nothing": "No update is waiting to be finished.",
}
WHY = {"close": "close", "held": "held", "space": "space", "unsafe": "unsafe", "damaged": "damaged"}


class StepError(Exception):
    """A step failed. `key` picks the sentence a person reads; the text is for the log."""

    def __init__(self, key, text=""):
        self.key = key
        super().__init__(text or key)


def tilde(text, home=None):
    """`text` with the home folder written ~ wherever it appears (the log never shows the account's folder name)."""
    home = str(Path(home) if home else Path.home()).rstrip("/")
    return str(text).replace(home, "~") if home and home != "~" else str(text)


# --- the things that differ between computers -------------------------------------------------------------------------

def load_platform(folder=None):
    """The copy of platform.py that sits beside this file (clark_platform.py), loaded by its path. In the server's own tree,
    where there is no copy, it is platform.py beside this file. Raises OSError if there is neither."""
    here = Path(folder) if folder else Path(__file__).resolve().parent
    path = here / PLATFORM_COPY
    if not path.is_file():
        path = here / "platform.py"
    spec = importlib.util.spec_from_file_location("clark_platform_copy", str(path))
    if spec is None or spec.loader is None:
        raise OSError(f"{path.name} can't be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Seams:
    """The Mac and Linux way. The guarded platform module fills the same names for Windows; tests override single ones."""

    def __init__(self, sleep=time.sleep, clock=time.monotonic, platform=None):
        self.sleep = sleep
        self.clock = clock
        self._platform = platform

    @property
    def platform(self):
        """The platform functions, loaded the first time they are needed (a test that overrides the seams never loads them)."""
        if self._platform is None:
            self._platform = load_platform()
        return self._platform

    def _on(self):
        return self.platform.WINDOWS if sys.platform == self.platform.WINDOWS else self.platform.MAC     # Linux takes the Mac way

    def is_link(self, path):
        try:
            st = os.lstat(path)
        except OSError:
            return False
        return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & 0x400)

    def make_executable(self, path):
        os.chmod(path, 0o755)

    def free_space(self, path):
        return shutil.disk_usage(str(path)).free

    def helper_python(self):
        return sys.executable

    def rename(self, source, dest):
        os.rename(source, dest)

    def process_gone(self, pid):
        if not pid:
            return True
        try:                                    # a server this helper started and that has exited is a zombie until it is reaped (#476)
            if os.waitpid(pid, os.WNOHANG)[0] == pid:
                return True
        except (ChildProcessError, OSError, AttributeError):     # not this process's child: the usual case for a helper's or an old server's id
            pass
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        try:                                     # exited but not collected by its parent (Linux): gone for every purpose here
            state = Path(f"/proc/{int(pid)}/stat").read_text(encoding="utf-8", errors="replace").rsplit(")", 1)[1].split()[0]
            return state in ("Z", "X")
        except (OSError, IndexError, ValueError):
            return False

    def helper_running(self, pid, ident, started_at=None):
        """Whether the helper that wrote `pid` is still running: the id is alive AND, when an identity was recorded, it is still
        the same process (a recycled id belongs to another program and is not the helper). A marker with no recorded identity
        counts by the id alone, the careful way: a live helper is never rolled back from under itself. An identity that can not be
        read right now (None: `ps` failed, timed out or printed nothing, as on a busy Mac) also counts as still the helper; only a
        different, readable identity means the id was recycled. #561: but only for HELPER_MAX_AGE seconds after the update began
        (`started_at`, the marker's): past that, an identity that still can not be read means the id was recycled, not that the
        helper is still working. With no `started_at` there is no bound (the careful way)."""
        if self.process_gone(pid):
            return False
        if not ident:
            return True
        now = self.identity(pid)
        if now is None:
            return not (isinstance(started_at, (int, float)) and time.time() - started_at > HELPER_MAX_AGE)
        return now == ident

    def port_free(self, port):
        if not port:
            return True
        with socket.socket() as s:
            s.settimeout(0.5)
            return s.connect_ex(("127.0.0.1", int(port))) != 0

    def identity(self, pid):
        """Who `pid` is right now: its start time (Linux: /proc; elsewhere `ps`, run through platform.run_python_check so this
        file starts no program). None when there is no such process or it can't be told. A recycled id has another start time."""
        if not pid:
            return None
        try:
            fields = Path(f"/proc/{int(pid)}/stat").read_text(encoding="utf-8", errors="replace").rsplit(")", 1)[1].split()
            return "proc:" + fields[19]
        except (OSError, IndexError, ValueError):
            pass
        code = ("import subprocess, sys\n"
                "r = subprocess.run(['ps', '-o', 'lstart=', '-p', sys.argv[1]], capture_output=True, text=True)\n"
                "sys.stderr.write(r.stdout.strip())\n")
        try:
            status, text = self.platform.run_python_check(self.helper_python(), code, [int(pid)], timeout=20)
        except Exception:                       # a timeout or a missing program: the identity can not be told
            return None
        text = text.strip()
        return "ps:" + text if status == 0 and text else None

    def stop_process(self, pid, ident=None):
        """End a server this helper started (a stopped update never leaves the new one running). Only if the process with this
        id is still the one that was recorded: after a crash or a restart the id may belong to an unrelated program, which is
        left alone (the old server counts as gone). With no recorded identity nothing is signalled."""
        if self.process_gone(pid):
            return
        if not ident or self.identity(pid) != ident:
            return
        os.kill(pid, signal.SIGTERM)
        end = self.clock() + 10
        while not self.process_gone(pid) and self.clock() < end:
            self.sleep(0.2)

    def start_server(self, app_dir, data_dir, port, log_path):
        """Start clark detached from the app folder's own files, as the launcher does. The process id."""
        env = {**os.environ, "CLARK_LAUNCHED": "1", "CLARK_PORT": str(port), "PYTHONPATH": str(code_root(app_dir) / "src")}
        process = self.platform.start_detached([self.helper_python(), "-m", "clark", "--data", str(data_dir), "--port", str(port)],
                                               env, log_path, cwd=str(data_dir), on=self._on())
        return process.pid

    def server_answers(self, port, header, mark, timeout=2):
        """Whether clark answers /health on `port` for this data folder (the launcher's rule)."""
        conn = http.client.HTTPConnection("127.0.0.1", int(port), timeout=timeout)
        try:
            conn.request("GET", "/health", headers={header: mark})
            reply = conn.getresponse()
            answer = json.loads(reply.read(65536)) if reply.status == 200 else None
        except (OSError, http.client.HTTPException, ValueError):
            return False
        finally:
            conn.close()
        return isinstance(answer, dict) and answer.get("ok") is True and answer.get("this_data") is True

    def check_install(self, app_dir):
        """The second health check: every module under src/clark imports, in a fresh interpreter run with -I -B. Raises."""
        code = ("import importlib, pkgutil, sys\n"
                "src, vendor = sys.argv[1], sys.argv[2]\n"
                "sys.path[:0] = [src, vendor]\n"
                "import clark\n"
                "for m in pkgutil.iter_modules(clark.__path__):\n"
                "    importlib.import_module('clark.' + m.name)\n")
        root = code_root(app_dir)
        status, errors = self.platform.run_python_check(self.helper_python(), code, [root / "src", root / "vendor"], timeout=120)
        if status != 0:
            raise StepError("damaged", "a module does not import: " + errors[-300:])


def rename_with_retry(source, dest, seams, attempts=REPLACE_ATTEMPTS, first_wait=REPLACE_FIRST_WAIT):
    """Rename, retrying a short while when another program holds a file (the rule of platform.replace_file)."""
    wait = first_wait
    for attempt in range(1, attempts + 1):
        try:
            seams.rename(source, dest)
            return
        except OSError as e:
            if e.errno not in LOCKED and not isinstance(e, PermissionError):
                raise
            if attempt == attempts:
                raise
            seams.sleep(wait)
            wait *= 2


# --- small file helpers -----------------------------------------------------------------------------------------------

def write_json(path, doc):
    """Write `doc` so that a reader sees the old file or the new one, never half of either."""
    path = Path(path)
    temp = path.with_name(path.name + ".part")
    data = json.dumps(doc, indent=1, sort_keys=True).encode("utf-8")
    with open(temp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def files_under(base, rel):
    """Every file at or under base/rel as a "/" name relative to base. Links are not followed (a link counts as a file)."""
    top = Path(base) / rel
    if not os.path.lexists(top):
        return []
    if not top.is_dir() or top.is_symlink():
        return [rel]
    found = []
    for folder, dirs, names in os.walk(top, followlinks=False):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in names:
            if name in SKIP_FILES or name.endswith(".pyc"):
                continue
            found.append(Path(folder, name).relative_to(base).as_posix())
    return sorted(found)


def hash_tree(base, entries):
    """{name: sha256} for every file in the named top-level entries of `base`."""
    out = {}
    for entry in entries:
        for rel in files_under(base, entry):
            out[rel] = sha256_of(Path(base) / rel)
    return out


def updates_dir(data_dir):
    return Path(data_dir) / UPDATES


def marker_path(data_dir):
    return updates_dir(data_dir) / MARKER_NAME


def protected_name(rel):
    """Whether `rel` ("/" or backslash names) is, or is inside, one of the person's own folders (case does not matter on a Mac disk)."""
    return rel.replace("\\", "/").split("/")[0].casefold() in PROTECTED


def code_root(app_dir):
    """The folder that holds src/ and vendor/: `<app>/.app` when that is a real folder (a download in the hidden-folder layout),
    else the app folder itself (a source checkout, or an install from before issue 694)."""
    hidden = Path(app_dir) / HIDDEN
    return hidden if hidden.is_dir() and not hidden.is_symlink() else Path(app_dir)


def order_entries(names):
    """The fixed swap order: .app (then src, vendor, python), the rest (sorted), the stand-in and launchers, and the record last.
    Names that are the person's own (system, data) are never entries."""
    names = {n for n in names if not protected_name(n)}
    ordered = [n for n in FIRST if n in names]
    ordered += sorted(n for n in names if n not in FIRST and n not in LAST and n != MANIFEST)
    ordered += [n for n in LAST if n in names]
    return ordered + ([MANIFEST] if MANIFEST in names else [])


def stamp_of(now=None):
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(now))


# --- the caller's side ------------------------------------------------------------------------------------------------

def begin(data_dir, app_dir, staging, stamp, from_version, to_version, installed_schema, server_pid, port, mark_header, mark,
          backup_dir="", check=True):
    """Write the marker. Call it with the new files already in `staging` and hashed, and the backup made. Nothing in the app
    folder has changed yet; if this raises, nothing was written. Returns the marker's path.

    It refuses a folder that holds .git, has a link in it, has no record of what it holds or can't be written to, and an update
    whose data layout is older than the data's, with the plain sentences of updates.py (an UpdateError)."""
    app, staging = Path(app_dir), Path(staging)
    if marker_path(data_dir).exists():           # an earlier update is unfinished: its marker holds what to put back, so it is never overwritten
        from clark import updates
        raise updates.UpdateError("unfinished", "a marker is there already")
    if os.path.islink(Path(data_dir) / DB_NAME):  # the helper reads and replaces <data>/clark.db only as a regular file, never through a link
        raise StepError("unsafe", "the database is a link")
    if check:
        from clark import updates            # the caller runs inside the server, where it can be imported; run() never does
        updates.check_app_folder(app)
    try:
        new = read_json(staging / MANIFEST)
        old = read_json(app / MANIFEST)
    except (OSError, ValueError):
        raise StepError("damaged", "a record of the files can't be read")
    if check and new.get("schema_version") < installed_schema:
        from clark import updates
        raise updates.UpdateError("newer_data", f"data layout {new.get('schema_version')}, installed {installed_schema}")
    from clark import updates                # the names come from files on disk: '', '..' and absolute names are refused
    updates.check_record_names(old)
    updates.check_record_names(new)
    state = read_db_state(Path(data_dir) / DB_NAME) or {}          # a read-only look; no database, or one that can't be read: no data step later
    shipped = sorted(set(old["files"]) | set(new["files"]) | {MANIFEST})
    if any(protected_name(rel) for rel in shipped):         # check_record_names refuses these first; this is the second lock
        raise updates.UpdateError("unsafe", "a record names the person's own folder")
    names = order_entries({rel.split("/")[0] for rel in shipped})
    entries = [{"name": n, "had_old": os.path.lexists(app / n), "in_new": os.path.lexists(staging / n)} for n in names]
    marker = {
        "version": MARKER_VERSION, "stamp": stamp, "app_dir": str(app), "data_dir": str(data_dir), "staging": str(staging),
        "old_dir": str(app / (OLD_PREFIX + stamp)), "backup_dir": str(backup_dir), "from": from_version, "to": to_version,
        "entries": entries, "shipped": shipped, "new_files": {r: row for r, row in new["files"].items()},
        "manifest_sha": sha256_of(staging / MANIFEST), "before": hash_tree(app, names), "server_pid": server_pid, "port": port,
        "mark_header": mark_header, "mark": mark, "phase": "staged", "helper_pid": None, "new_pid": None, "done": [],
        "schema_before": state.get("schema"), "db_id_before": state.get("db_id"), "started_at": time.time(),
    }
    updates_dir(data_dir).mkdir(parents=True, exist_ok=True)
    marker["helper_dir"] = str(copy_helper(data_dir, stamp))
    marker["helper_sha"] = {n: sha256_of(Path(marker["helper_dir"]) / n) for n in ("update_helper.py", PLATFORM_COPY)}
    write_json(marker_path(data_dir), marker)
    return marker_path(data_dir)


def copy_helper(data_dir, stamp, source=None):
    """Put the helper and a copy of platform.py (as clark_platform.py) in `<data>/updates/helper-<stamp>/`, where the helper is
    run from while the app folder is replaced. The folders of earlier updates are removed. The new folder's path."""
    here = Path(source) if source else Path(__file__).resolve().parent
    folder = updates_dir(data_dir) / (HELPER_PREFIX + stamp)
    for old in updates_dir(data_dir).glob(HELPER_PREFIX + "*"):
        if old != folder and old.is_dir() and not old.is_symlink():
            shutil.rmtree(old, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(here / "update_helper.py", folder / "update_helper.py")
    shutil.copyfile(here / "platform.py", folder / PLATFORM_COPY)
    return folder


def cleanup_old(app_dir):
    """Remove the `.clark-old-*` and `.clark-update-*` folders in the app folder (clark's own, never anything else). The
    server calls it at start when there is no marker and the health check passed. Returns the names removed."""
    gone = []
    for e in sorted(os.scandir(app_dir), key=lambda x: x.name):
        if e.is_dir(follow_symlinks=False) and e.name.startswith((OLD_PREFIX, STAGING_PREFIX)):
            shutil.rmtree(e.path, ignore_errors=True)
            gone.append(e.name)
    return gone


def read_result(data_dir):
    """What the last run or finish ended with: {status, from, to, stamp, message, step, at}, or None."""
    try:
        return read_json(updates_dir(data_dir) / RESULT_NAME)
    except (OSError, ValueError):
        return None


# --- the data's way back (#280) ---------------------------------------------------------------------------------------

class Refused(Exception):
    """The data could not be put back, and was left as it is. `key` picks the reason a person reads (REASONS)."""

    def __init__(self, key, text=""):
        self.key = key
        super().__init__(text or key)


REASONS = {
    "running": "the new version was still running",
    "busy": "another program was using it",
    "no_copy": "the copy of your data kept from before the update couldn't be found",
    "bad_copy": "the copy of your data kept from before the update didn't pass its checks",
    "mismatch": "the copy of your data kept from before the update belongs to a different version",
    "stopped": "something stopped it part way",
    "unreadable": "your data could not be read after the update, so it was left exactly as it is",
    "unchecked": "the copy that was put back didn't pass its final check, so it was taken out again",
}


def read_db_state(path, readonly=False):
    """{"schema": int, "db_id": str or None} from the database's meta table, or None when there is no file, it can't be read or it
    has no usable version. Changes nothing (query_only). `readonly` opens the file with no power to write at all (a backup copy)."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():   # a link is never followed: it reads as no database
        return None
    try:
        if readonly:
            con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
        else:
            con = sqlite3.connect(str(path), timeout=5)
            con.execute("PRAGMA query_only = ON")
    except sqlite3.Error:
        return None
    try:
        return meta_state(con)
    finally:
        con.close()


def meta_state(con):
    """read_db_state's answer from a connection that is already open (the restore reads the file it holds through its own probe)."""
    try:
        meta = {k: v for k, v in con.execute("SELECT k, v FROM meta")}
    except sqlite3.Error:
        return None
    version = str(meta.get("schema_version", ""))
    return {"schema": int(version), "db_id": meta.get("db_id")} if version.isdigit() else None


def _ident(name):
    """A table name from the file's own catalogue, double-quoted: the one place a name is put into a statement here, so no
    statement is assembled by formatting (the rule that only the store builds SQL from names; the names are read from the file
    being checked, never from a request)."""
    return '"' + name.replace('"', '""') + '"'


def table_stats(con):
    """{table: (rows, highest rowid)} for every table of the file: what is compared to tell whether anything was added or changed."""
    stats = {}
    for (name,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
        count = con.execute("SELECT count(*) FROM " + _ident(name)).fetchone()[0]
        try:
            top = con.execute("SELECT max(rowid) FROM " + _ident(name)).fetchone()[0]
        except sqlite3.OperationalError:            # a table without a rowid
            top = None
        stats[name] = (count, top)
    return stats


def content_digest(con):
    """A hash of every row of every table (in rowid order), to tell whether two files with the same layout hold the same data."""
    h = hashlib.sha256()
    names = [n for (n,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall()]
    for name in sorted(names):
        h.update(name.encode("utf-8") + b"\0")
        try:
            rows = con.execute("SELECT * FROM " + _ident(name) + " ORDER BY rowid")
        except sqlite3.OperationalError:         # a table without a rowid
            rows = con.execute("SELECT * FROM " + _ident(name))
        for row in rows:
            h.update(repr(row).encode("utf-8") + b"\n")
    return h.hexdigest()


def check_copy_file(path, schema, db_id):
    """Open `path` read-only and check it is the whole database to put back (backup.check_copy's checks, plus the schema and the
    identity this update recorded). Returns its table_stats. Refused("bad_copy") when it is damaged, Refused("mismatch") when it is
    another database or another version."""
    try:
        con = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    except (sqlite3.Error, OSError) as e:
        raise Refused("bad_copy", f"{type(e).__name__}") from e
    try:
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or con.execute("PRAGMA foreign_key_check").fetchall():
            raise Refused("bad_copy", "the check found damage")
        meta = {k: v for k, v in con.execute("SELECT k, v FROM meta")}
        if str(meta.get("schema_version", "")) != str(schema) or (db_id and meta.get("db_id") != db_id):
            raise Refused("mismatch", "the copy is another version or another database")
        return table_stats(con)
    except sqlite3.Error as e:
        raise Refused("bad_copy", f"{type(e).__name__}") from e
    finally:
        con.close()


def migrate_copies(backups, started_at):
    """The `migrate` copies in the backups folder made since the update began, newest first: [Path]. Only exact names, ordinary files
    that aren't links (backup.valid_name's rule), never one an earlier update took."""
    found = []
    try:
        names = os.listdir(backups)
    except OSError:
        return found
    for name in names:
        m = MIGRATE_COPY.fullmatch(name)
        path = Path(backups) / name
        try:
            st = os.lstat(path)
        except OSError:
            continue
        if m and stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_mtime >= (started_at or 0) - COPY_SLACK:
            found.append((m.group(1), int(m.group(2) or 1), path))
    return [p for _, _, p in sorted(found, reverse=True)]


def take_restore_lock(db):
    """backup._take_restore_lock: the restore lock, exclusively and without waiting; the open file (keep it open), or None where
    there is no fcntl. Refused("busy") when a restore or a reader holds it."""
    if fcntl is None:
        return None
    try:
        held = open(str(db) + LOCK_SUFFIX, "ab")
    except OSError:
        return None
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        held.close()
        raise Refused("busy", "the restore lock is held")
    return held


def probe_not_in_use(db):
    """store.in_use: open the database with no wait and take its lock for ourselves, so nothing else can open it until the
    returned connection is closed. Refused("busy") when something has it open. A file that is not a database passes."""
    try:
        probe = sqlite3.connect(str(db), timeout=0, isolation_level=None)
        probe.execute("PRAGMA query_only = ON")          # it only holds the lock and reads: it can never write
    except sqlite3.Error as e:
        raise Refused("busy", "can't be opened") from e
    try:
        probe.execute("PRAGMA locking_mode = EXCLUSIVE")
        probe.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return probe
    except sqlite3.OperationalError as e:
        probe.close()
        raise Refused("busy", "locked or can't be opened") from e
    except sqlite3.DatabaseError:
        return probe


def new_aside(backups, now=None):
    """backup._new_aside: a new, private `replaced-<UTC>` folder (a number after it if that name is taken)."""
    base = "replaced-" + stamp_of(now)
    n = 1
    while True:
        aside = Path(backups) / (base if n == 1 else f"{base}-{n}")
        try:
            os.mkdir(aside, 0o700)
            return aside
        except FileExistsError:
            n += 1


def put_back_database(db, copy, schema, db_id, live_stats, say=None):
    """Put the database `copy` back over `db`, which must not be in use. The rules are backup._restore_path's: the copy is written
    beside the database as `<db>.restoring` and checked BEFORE anything is moved; the database and its -wal, -shm and -journal then
    move, whole and together, into `backups/replaced-<UTC>/` (kept, never deleted); the copy goes in with one os.replace; a note
    (`<db>.restoring.json`) is there between the first move and the last, so a stop in between is finished by the old version's own
    start (backup.finish_restore) or by this function. The restored file is then opened read-only and checked again, and if it fails
    that check it is taken out and the aside put back. Returns (the aside folder, whether the replaced database held anything the
    copy does not). Raises Refused; the database is then where it was."""
    db, backups = Path(db), Path(db).parent / BACKUPS
    restoring = db.with_name(db.name + RESTORING)
    marker = db.with_name(db.name + RESTORE_MARKER)
    for stale in (restoring, marker):
        stale.unlink(missing_ok=True)
    try:
        fd = os.open(str(restoring), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as dst, open(copy, "rb") as src:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        copy_stats = check_copy_file(restoring, schema, db_id)      # checked as written, before anything is moved
        aside = new_aside(backups)
    except Refused:
        restoring.unlink(missing_ok=True)
        raise
    except OSError as e:
        restoring.unlink(missing_ok=True)
        raise Refused("stopped", f"{type(e).__name__}: {e}") from e
    changed = any(live_stats.get(t) != v for t, v in copy_stats.items()) if live_stats is not None else True
    moved = []
    try:
        write_json(marker, {"aside": aside.name})
        for side in SIDES:
            source = Path(str(db) + side)
            if os.path.lexists(source):
                os.rename(source, aside / source.name)
                moved.append(source)
        os.replace(restoring, db)
    except OSError as e:
        if db.exists() and not restoring.exists() and moved:
            pass                                 # the copy is in and the old one is aside: finished
        else:                                    # put back whatever was moved; the database is where it was
            for source in moved:
                with_suppressed(os.rename, aside / source.name, source)
            restoring.unlink(missing_ok=True)
            marker.unlink(missing_ok=True)
            with_suppressed(aside.rmdir)
            raise Refused("stopped", f"{type(e).__name__}: {e}") from e
    marker.unlink(missing_ok=True)
    try:                                         # the final check, on the file now in place
        state = read_db_state(db, readonly=True)
        if state is None or state["schema"] != schema or (db_id and state["db_id"] != db_id):
            raise Refused("unchecked", "the restored file reports another version")
        con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
        try:
            if con.execute("PRAGMA quick_check").fetchone()[0] != "ok" or table_stats(con) != copy_stats:
                raise Refused("unchecked", "the restored file differs from the copy")
        finally:
            con.close()
    except (Refused, sqlite3.Error) as e:        # take the restored file out again and put the replaced one back
        failed = aside / (db.name + ".failed")
        with_suppressed(os.rename, db, failed)
        for source in moved:
            with_suppressed(os.rename, aside / source.name, source)
        if isinstance(e, Refused):
            raise
        raise Refused("unchecked", f"{type(e).__name__}") from e
    return aside, changed


def with_suppressed(action, *args):
    try:
        action(*args)
    except OSError:
        pass


def finish_put_back(db):
    """backup.finish_restore for this file: a put-back that stopped between the first move and the last (the note is there and the
    database is not) is finished by moving the checked copy into place. True if it did. Nothing else is ever touched."""
    db = Path(db)
    restoring, marker = db.with_name(db.name + RESTORING), db.with_name(db.name + RESTORE_MARKER)
    if db.exists() or not marker.exists() or not restoring.is_file():
        return False
    try:
        aside = db.parent / BACKUPS / read_json(marker)["aside"]
        for side in SIDES[1:]:                   # a left-over sidecar beside the restored copy would be replayed into it
            stray = Path(str(db) + side)
            if os.path.lexists(stray) and aside.is_dir():
                os.rename(stray, aside / stray.name)
        os.replace(restoring, db)
        marker.unlink(missing_ok=True)
    except (OSError, ValueError, KeyError):
        return False
    return True


# --- the helper -------------------------------------------------------------------------------------------------------

class Run:
    """One run of the helper, or of --finish: the marker, the log, the seams and the fault hook."""

    def __init__(self, marker_file, seams=None, fault=None, trace=None, home=None):
        self.marker_file = Path(marker_file)
        self.m = read_json(self.marker_file)
        self.m["entries"] = [e for e in self.m.get("entries", []) if not protected_name(str(e.get("name", "")))]   # never act on the person's own folders, whatever the marker says
        self.seams = seams or Seams()
        self.fault = fault
        self.trace = trace
        self.home = home
        self.app = Path(self.m["app_dir"])
        self.data = Path(self.m["data_dir"])
        self.staging = Path(self.m["staging"])
        self.old = Path(self.m["old_dir"])
        self.log_file = updates_dir(self.data) / LOG_NAME

    def save(self, **changes):
        self.m.update(changes)
        write_json(self.marker_file, self.m)

    def log(self, step, ok, seconds, detail=""):
        try:
            line = " ".join(["%s" % time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), self.m["stamp"],
                             f"{self.m['from']}->{self.m['to']}", step, "ok" if ok else "failed", f"{seconds:.2f}s"])
            if detail:
                line += " " + tilde(detail, self.home).replace("\n", " ")[:300]
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            if self.log_file.is_symlink():
                return                       # a planted link would be written through: no line is better than that
            if self.log_file.exists() and self.log_file.stat().st_size > LOG_LIMIT:
                self.log_file.write_bytes(b"")
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except (OSError, ValueError, KeyError):
            pass                             # the log never stops an update

    def step(self, name, action, after=True):
        """Run one named step. The fault hook (tests only) is called just before it and, when `after`, just after it and
        before the marker notes it done, which is the window where a crash leaves a rename that nothing recorded."""
        if self.trace is not None:
            self.trace.append(name)
        began = self.seams.clock()
        try:
            if self.fault:
                self.fault(name)
            action()
            if after:
                if self.trace is not None:
                    self.trace.append(name + "+")
                if self.fault:
                    self.fault(name + "+")
            if after:
                self.m["done"].append(name)
                self.save()
        except Exception as e:
            self.log(name, False, self.seams.clock() - began, f"{type(e).__name__}: {e}")
            raise
        self.log(name, True, self.seams.clock() - began)

    def log_line(self):
        return tilde(self.log_file, self.home)

    def message(self, key, why=""):
        return MESSAGES[key].format(**{"to": self.m["to"], "from_": self.m["from"], "log": self.log_line(), "why": why}).rstrip()

    def result(self, status, message, step=""):
        doc = {"status": status, "from": self.m["from"], "to": self.m["to"], "stamp": self.m["stamp"], "message": message,
               "step": step, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        found = self.m.get("data_restore")
        if isinstance(found, dict):
            doc["data"] = found.get("status")             # "restored" or "pending": the page can tell the two apart
        try:
            write_json(updates_dir(self.data) / RESULT_NAME, doc)
        except OSError:
            pass
        return doc

    # --- forward steps ---

    def at(self, name):
        return self.app / name

    def s_ready(self):
        self.save(phase="ready", helper_pid=os.getpid(), helper_ident=self.seams.identity(os.getpid()))

    def s_wait_server(self):
        end = self.seams.clock() + WAIT_CLOSE_SECONDS
        while not (self.seams.process_gone(self.m.get("server_pid")) and self.seams.port_free(self.m.get("port"))):
            if self.seams.clock() > end:
                raise StepError("close", "the old server did not stop in time")
            self.seams.sleep(0.2)

    def s_verify_staged(self):
        if sha256_of(self.staging / MANIFEST) != self.m["manifest_sha"]:
            raise StepError("damaged", "the staged record changed")
        wanted = set(self.m["new_files"]) | {MANIFEST}
        names = [e["name"] for e in self.m["entries"] if e["in_new"]]
        have = set()
        for n in names:
            have.update(files_under(self.staging, n))
        if have != wanted:
            raise StepError("damaged", "staged files differ from the list: " + ", ".join(sorted(have ^ wanted)[:5]))
        for rel, row in self.m["new_files"].items():
            if sha256_of(self.staging / rel) != row["sha256"]:
                raise StepError("damaged", f"hash of staged {rel} differs")

    def carried(self):
        """The person's own files inside folders that are about to be replaced: [name]."""
        shipped = set(self.m["shipped"])
        found = []
        for e in self.m["entries"]:
            if e["had_old"]:
                found += [r for r in files_under(self.old, e["name"]) if r not in shipped]
        return found

    def s_prepare(self):
        for e in self.m["entries"]:
            if e["in_new"] and self.seams.is_link(self.staging / e["name"]):
                raise StepError("unsafe", "a link in the staged files")
        for folder, dirs, names in os.walk(self.staging, followlinks=False):
            for n in dirs + names:
                if self.seams.is_link(Path(folder, n)):
                    raise StepError("unsafe", "a link in the staged files")
        for rel, row in self.m["new_files"].items():
            if row.get("mode") == "755":
                self.seams.make_executable(self.staging / rel)
        shipped = set(self.m["shipped"])
        need = SPACE_MARGIN + sum(os.path.getsize(self.app / r) for e in self.m["entries"] if e["had_old"]
                                  for r in files_under(self.app, e["name"]) if r not in shipped)
        if self.seams.free_space(self.app) < need:
            raise StepError("space", f"{need} bytes are needed")
        self.old.mkdir(parents=True, exist_ok=False)

    def move(self, source, dest):
        rename_with_retry(source, dest, self.seams)

    def swap_old(self, name):
        def go():
            self.move(self.at(name), self.old / name)
        return go

    def swap_new(self, name):
        def go():
            self.move(self.staging / name, self.at(name))
        return go

    def s_carry(self):
        for rel in self.carried():
            dest = self.app / rel
            if not os.path.lexists(dest):
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.old / rel, dest)

    def s_verify_installed(self):
        for rel, row in self.m["new_files"].items():
            if not (self.app / rel).is_file() or sha256_of(self.app / rel) != row["sha256"]:
                raise StepError("damaged", f"installed {rel} differs from the list")
        if sha256_of(self.app / MANIFEST) != self.m["manifest_sha"]:
            raise StepError("damaged", "the installed record differs")

    def s_health(self):
        self.seams.check_install(self.app)

    def live_digest(self):
        """content_digest of the live database as it is now (the old server is stopped), or None when it can't be read."""
        db = self.data / DB_NAME
        if db.is_symlink() or not db.is_file():
            return None
        try:
            con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
            try:
                return content_digest(con)
            finally:
                con.close()
        except (sqlite3.Error, OSError):
            return None

    def s_start_new(self):
        if "digest_before_start" not in self.m:          # taken once: a run again after the new version wrote must not take it afresh
            self.save(digest_before_start=self.live_digest())
        self.save(phase="started")
        pid = self.seams.start_server(self.app, self.data, self.m["port"], self.data / "server.log")
        self.save(new_pid=pid, new_ident=self.seams.identity(pid))
        end = self.seams.clock() + WAIT_START_SECONDS
        while not self.seams.server_answers(self.m["port"], self.m["mark_header"], self.m["mark"]):
            if self.seams.clock() > end:
                raise StepError("no_start", "the new version did not answer")
            self.seams.sleep(0.5)

    def s_commit(self):
        self.result("installed", self.message("installed"))
        self.marker_file.unlink()

    def forward(self):
        steps = [("ready", self.s_ready), ("wait_server", self.s_wait_server), ("verify_staged", self.s_verify_staged),
                 ("prepare", self.s_prepare)]
        for e in self.m["entries"]:
            if e["had_old"]:
                steps.append((f"swap:old:{e['name']}", self.swap_old(e["name"])))
            if e["in_new"]:
                steps.append((f"swap:new:{e['name']}", self.swap_new(e["name"])))
        steps += [("carry", self.s_carry), ("verify_installed", self.s_verify_installed), ("health", self.s_health),
                  ("start_new", self.s_start_new)]
        for name, action in steps:
            self.step(name, action)
        self.step("commit", self.s_commit, after=False)       # the marker is gone when it ends: that is the point of no return
        shutil.rmtree(self.staging, ignore_errors=True)       # every entry was renamed out of it; what is left is clark's own

    # --- the way back ---

    def back_entry(self, entry):
        """Put one top-level entry back from what is on disk. Safe to run again."""
        name = entry["name"]
        here, kept, staged = self.at(name), self.old / name, self.staging / name
        if os.path.lexists(kept):                    # the old one was set aside
            if os.path.lexists(here):                # and the new one is in its place: send it back to staging
                if os.path.lexists(staged):
                    raise StepError("damaged", f"{name} is in two places")
                self.move(here, staged)
            self.move(kept, here)
        elif not entry["had_old"] and os.path.lexists(here) and not os.path.lexists(staged):
            self.move(here, staged)                  # an entry only the new version has

    def r_stop_new(self):
        if self.m.get("new_pid"):
            self.seams.stop_process(self.m["new_pid"], self.m.get("new_ident"))

    def r_restore_data(self):
        """Put the database back as it was before the update, if the new version migrated it (#280). It runs after the new server
        was stopped and before the old one is started, because the old version refuses data in a newer layout. A migration is one
        transaction, so stopping the new server in the middle of one leaves either the old layout or the new, and this step
        works from whichever it finds; that is what makes stopping a slow migration safe. Does nothing when the put-back is already
        recorded (data_restore restored), or when the layout is still the one recorded at the start (no migration ran), so running it again is harmless. It never
        raises for a refusal: the old files are put back anyway and the reason is kept for the person (data_restore)."""
        before = self.m.get("schema_before")
        db = self.data / DB_NAME
        if not isinstance(before, int):
            return                                       # there was no readable database at the start: nothing to compare with
        done = self.m.get("data_restore")
        if isinstance(done, dict) and done.get("status") == "restored":
            return                                       # #992: the put-back already happened (saved by an earlier run): never again
        if db.is_symlink():                              # never read or replaced through a link: leave it, and offer the Undo
            self.keep_pending(Refused("stopped", "the database is a link"), None, None)
            return
        if finish_put_back(db):                          # an earlier run stopped between its first move and its last
            self.save(data_restore=self.restored(db, before, None, True))
            return
        live = read_db_state(db)
        if live is None and db.is_file():                # unreadable after the new version ran: leave it, and offer the Undo
            try:
                found = self.find_copy(before)
            except Refused:
                found = None
            self.keep_pending(Refused("unreadable", "the database could not be read after the update"), None, found)
            return
        if live is None or (live["schema"] <= before and not self.m.get("new_pid")):
            return                                       # no new version was started, or the data is already back (or no file)
        copy = None
        try:
            if not self.seams.process_gone(self.m.get("new_pid")):
                raise Refused("running", "the new server is still running")
            held = take_restore_lock(db)
            try:
                probe = probe_not_in_use(db)
                try:
                    live = meta_state(probe)             # looked at again with the file held (through the probe: it holds the lock)
                    if live is None:
                        raise Refused("unreadable", "the database could not be read with the file held")
                    if live["schema"] <= before and not self.m.get("new_pid"):
                        return
                    if self.m.get("db_id_before") and live["db_id"] != self.m["db_id_before"]:
                        raise Refused("mismatch", "the data belongs to another database")
                    if live["schema"] > before:
                        copy = self.find_copy(before)                # the new version migrated: its own safety copy
                    else:                                            # #479: a start that did not migrate may still have written
                        copy = self.same_layout_copy(probe)
                        if copy is None:
                            return                                   # nothing differs from before the update (or no set to compare)
                    stats = table_stats(probe) if probe is not None else None
                    aside, changed = put_back_database(db, copy, before, self.m.get("db_id_before"), stats)
                finally:
                    if probe is not None:
                        probe.close()
            finally:
                if held is not None:
                    held.close()
        except Refused as e:
            self.keep_pending(e, live["schema"] if live else None, copy)
            return
        except (OSError, sqlite3.Error) as e:
            self.keep_pending(Refused("stopped", f"{type(e).__name__}: {e}"), live["schema"] if live else None, copy)
            return
        self.save(data_restore=self.restored(db, before, aside, changed))

    def same_layout_copy(self, probe):
        """The update's own pre-update copy (the backup set's database) when the live data, still at the old layout, differs in any row
        from what it held just before the new version was started (digest_before_start): the new version wrote something. None when
        they hold the same rows (an edit made after the copy was taken is the person's: it stays), when that digest was not taken, or
        when there is no such copy."""
        before_start = self.m.get("digest_before_start")
        if not before_start or content_digest(probe) == before_start:
            return None
        folder = self.m.get("backup_dir")
        copy = Path(folder) / "clark.db" if folder else None
        if copy is None or copy.is_symlink() or not copy.is_file():
            return None
        try:
            if read_json(Path(folder) / "update.json").get("kind") == "undo":
                return None                      # an Undo's set holds the NEWER layout (the data before Undo was pressed), not what to go back to
        except (OSError, ValueError, AttributeError):
            return None                          # a set whose record can't be read is not trusted as the thing to put back
        # The copy was taken when the update began; the new version wrote, so the data goes back to it, and whatever the live file
        # held is kept whole in backups/replaced-<stamp>.
        check_copy_file(copy, self.m.get("schema_before"), self.m.get("db_id_before"))
        if self.holds_the_rows_of(probe, copy):
            return None                          # #992: an earlier run already put it back (stopped before it was recorded): never twice
        return copy

    def holds_the_rows_of(self, probe, copy):
        """True when the live data (through `probe`) has exactly the rows of `copy`. A copy that can't be read is not 'the same'."""
        try:
            other = sqlite3.connect(f"{Path(copy).resolve().as_uri()}?mode=ro", uri=True, timeout=5)
        except (sqlite3.Error, OSError):
            return False
        try:
            return content_digest(other) == content_digest(probe)
        except sqlite3.Error:
            return False
        finally:
            other.close()

    def find_copy(self, before):
        """The safety copy the new version's migration took: the newest `migrate` copy made since this update began that passes
        check_copy_file for the recorded layout and database. Refused("no_copy") when there is none; the reason of the newest copy
        that was found and failed its checks otherwise."""
        copies = migrate_copies(self.data / BACKUPS, self.m.get("started_at"))
        if not copies:
            raise Refused("no_copy", "no migrate copy since the update began")
        problem = None
        for path in copies:
            try:
                check_copy_file(path, before, self.m.get("db_id_before"))
                return path
            except Refused as e:
                problem = problem or e
        raise problem

    def restored(self, db, before, aside, changed):
        return {"status": "restored", "aside": aside.name if aside else None, "changed": bool(changed), "schema": before}

    def keep_pending(self, error, live_schema, copy):
        """The data was left as it is: remember the plain reason, and record on the update's backup set that putting the data back
        is waiting, with the copy that was found (or none), so Settings offers Undo update (update_install.last_update)."""
        self.log("rollback:data", False, 0, f"{error.key}: {error}")
        self.save(data_restore={"status": "pending", "reason": REASONS.get(error.key, REASONS["stopped"]), "key": error.key})
        folder = self.m.get("backup_dir")
        record_file = Path(folder) / "update.json" if folder else None
        try:
            record = read_json(record_file)
            record["migration"] = {"backup": copy.name if copy else None, "from": self.m["schema_before"], "to": live_schema}
            record["data_restore_pending"] = {"reason": REASONS.get(error.key, REASONS["stopped"])}
            write_json(record_file, record)
        except (OSError, ValueError, TypeError, AttributeError):
            self.log("keep_pending", False, 0, "the pending update state could not be saved")   # fixed words: no path, no error text

    def data_words(self, message):
        """The sentence for a way back that touched the data (or tried to), else `message` unchanged."""
        found = self.m.get("data_restore")
        if not isinstance(found, dict):
            return message
        if found.get("status") == "restored":
            where = f"the folder {found['aside']} of clark's backups" if found.get("aside") else "clark's backups folder"
            why = (f"Changes made in the last few seconds are kept in {where}, in case you need them." if found.get("changed")
                   else f"Nothing had been added or changed since the update. The newer data file is kept in {where}.")
            return self.message("rolled_back_data", why)
        return self.message("data_pending", found.get("reason", REASONS["stopped"]))

    def r_verify(self):
        names = [e["name"] for e in self.m["entries"]]
        now = hash_tree(self.app, names)
        if now != self.m["before"]:
            odd = sorted(set(now) ^ set(self.m["before"]) | {r for r in now if r in self.m["before"] and now[r] != self.m["before"][r]})
            raise StepError("not_restored", "the old files do not match: " + ", ".join(odd[:5]))

    def r_cleanup(self):
        if self.staging.exists():
            shutil.rmtree(self.staging)
        if self.old.exists():
            try:
                self.old.rmdir()                     # only when empty: anything left in it is kept
            except OSError:
                pass

    def backward(self):
        self.save(phase="rolling_back")
        self.step("rollback:stop_new", self.r_stop_new)
        self.step("rollback:data", self.r_restore_data)        # after the new server has stopped, before the old one starts
        for e in reversed(self.m["entries"]):
            self.step(f"rollback:{e['name']}", lambda e=e: self.back_entry(e))
        self.step("rollback:verify", self.r_verify)
        self.step("rollback:cleanup", self.r_cleanup)


def failure_key(error):
    if isinstance(error, StepError):
        return error.key
    if isinstance(error, OSError) and (error.errno in LOCKED or isinstance(error, PermissionError)):
        return "held"
    return "generic"


def explain(run, key):
    """The plain sentences for a stopped update whose old version was put back."""
    if key in ("close", "held", "space", "unsafe", "damaged"):
        return run.message(key)
    return run.message("rolled_back", run.message("no_start") if key == "no_start" else run.message("generic"))


def run_update(marker_file, seams=None, fault=None, trace=None, restart=True, home=None):
    """Do the update described by the marker, or put everything back. Returns (exit code, the result dict)."""
    run = Run(marker_file, seams, fault, trace, home)
    try:
        run.forward()
        return OK, read_result(run.data)
    except Exception as e:
        key, text = failure_key(e), f"{type(e).__name__}: {e}"
    return rollback_and_report(run, key, text, restart)


def rollback_and_report(run, key, text, restart=True, finished=False):
    step = run.m["done"][-1] if run.m["done"] else ""
    try:
        run.backward()
    except Exception as e:                           # the way back failed too: keep everything and say so
        run.log("rollback", False, 0, f"{type(e).__name__}: {e}")
        return NOT_RESTORED, run.result("not_restored", run.message("not_restored"), step)
    try:
        run.marker_file.unlink()
    except OSError:
        pass
    message = run.data_words(run.message("finished") if finished else explain(run, key))
    result = run.result("rolled_back", message, step)
    run.log("rolled_back", True, 0, text)
    if restart:
        try:
            run.seams.start_server(run.app, run.data, run.m["port"], run.data / "server.log")
        except Exception as e:                       # the old version is back; the launcher can start it
            run.log("restart_old", False, 0, f"{type(e).__name__}: {e}")
    return ROLLED_BACK, result


def finish(data_dir, seams=None, fault=None, trace=None, home=None):
    """For the launcher, before it asks /health: complete or roll back an unfinished update, always back, never forward.
    Returns (exit code, the result dict or None). Running it again does nothing more."""
    marker_file = marker_path(data_dir)
    if not marker_file.exists():
        return OK, None
    try:
        run = Run(marker_file, seams, fault, trace, home)
    except (OSError, ValueError):
        return NOT_RESTORED, {"status": "not_restored", "message": MESSAGES["not_restored"].format(log=tilde(updates_dir(data_dir) / LOG_NAME, home))}
    try:                                         # the marker names the folders the helper moves: it must be this data folder's own
        same = Path(run.m["data_dir"]).resolve() == Path(data_dir).resolve()
    except (OSError, KeyError, TypeError, ValueError, RuntimeError):
        same = False
    if not same:
        return NOT_RESTORED, {"status": "not_restored", "message": MESSAGES["not_restored"].format(log=tilde(updates_dir(data_dir) / LOG_NAME, home))}
    pid = run.m.get("helper_pid")
    if pid and pid != os.getpid() and run.seams.helper_running(pid, run.m.get("helper_ident"), run.m.get("started_at")):
        return BUSY, {"status": "busy", "message": MESSAGES["busy"]}
    started = run.m.get("started_at")
    if run.m.get("phase") == "staged" and not pid and isinstance(started, (int, float)) and 0 <= time.time() - started < STAGED_GRACE:
        return BUSY, {"status": "busy", "message": MESSAGES["busy"]}      # the hand-over is only just starting: not a stopped update
    return rollback_and_report(run, "finished", "finished after a stop", restart=False, finished=True)


def main(argv=None, seams=None, say=print):
    p = argparse.ArgumentParser(prog="update_helper.py", description="Install or finish a clark update.")
    p.add_argument("--marker", help="run the update this marker describes")
    p.add_argument("--finish", action="store_true", help="finish or undo an update that stopped part way")
    p.add_argument("--data", help="the data folder (with --finish)")
    args = p.parse_args(argv)
    if args.finish:
        if not args.data:
            p.error("--finish needs --data")
        code, result = finish(args.data, seams)
        say(result["message"] if result else MESSAGES["nothing"])
        return code
    if not args.marker:
        p.error("give --marker or --finish")
    code, result = run_update(args.marker, seams)
    say(result["message"] if result else "")
    return code


if __name__ == "__main__":
    sys.exit(main())
