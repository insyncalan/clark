"""The Projects overview's read (row 1299, slice S3): the logic of GET /api/projects-overview. Unguarded and read only; server.py only routes to it.

One row for each live (not archived) project with the values the overview table shows: Asking, Brand, Read folders, Review days, Client folder and
Last backup, each as it is in the store, and which of the three things worth a look the project has. `overview_rows` is the pure part (no file, no
clock, no store); `ProjectsOverview.read` gathers the values and hands them to it. It writes nothing: the store is opened to read and closed.

Where a value lives today. Asking is one switch for this computer (app_settings.ask_enabled), so every row shows the same answer. Read folders are
the project's own (source_folders) plus the ones for all projects. Brand and Review days are the project's own; a value is an override when it
differs from the default (brand "generic", Review days from install_defaults). The client folder is the project's publish_client. Last backup is the
newest backup of this computer (backups are not per project), as whole days; none at all is flagged too (no_backup).

Answer: (200, {ok, projects: [{code, name, asking, brand, brand_override, folders, review_days, review_override, client_folder, last_backup_days,
attention: [code, ...]}], attention_count, default_brand, default_review_days}) or (status, {ok: False, code, message}). `attention_count` is the number
of projects with at least one thing to look at. The page words everything; this module sends codes and numbers.
The Asking cell shows the project's own ask_off: amber Off when it is set, else the computer-wide switch (Romanoff's ruling).
"""
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

from clark import ask_folders, backup, platform, timefmt
from clark.store import CODE_RE, REVIEW_DAYS_RANGE, Invalid, columns, open_store, review_days_for

BRAND_DEFAULT = "generic"       # projects.brand's default (schema.sql)
BULK_MARK = "Bulk bar"          # the src_ref this route writes its steps with; Undo takes only a step carrying it
BACKUP_OLD_DAYS = 1             # a last backup older than this many whole days is something to look at (the mock-up's rule: more than one day)
NO_CLIENT_FOLDER, BACKUP_OLD, NO_BACKUP, ASKING_NO_FOLDERS = "no_client_folder", "backup_old", "no_backup", "asking_no_folders"
LIMIT = 500                     # as GET /api/projects
PROJECT_CODE = re.compile(r"[A-Z][A-Z0-9]{2,6}")

CODE_FULL = re.compile(CODE_RE)
MOST_CODES = 200                # the most projects one bulk change takes
ACTIONS = ("asking", "days", "defaults", "copy")
MESSAGES = {
    "busy": "The saved data could not be opened just now. Wait a moment and try again.",
    "bad_request": "That request could not be read. Nothing was changed.",
    "bad_project": "One of those projects is not here. Nothing was changed.",
    "bad_value": "That value is not one clark can use. Nothing was changed.",
    "no_undo": "There is nothing to undo there. Nothing was changed.",
    "not_ready": "This computer's saved data can't keep that setting yet. Nothing was changed.",
    "cant_save": "That could not be saved. Wait a moment and try again. Nothing was changed.",
}


def days_since(stamp, now, local=None):
    """Whole calendar days (on the user's own clock) from `stamp`, a backup's time, to `now`, an aware time; 0 when it is today or later.
    `local` turns the stamp into the user's own time by the zone's rules for that date (daylight saving); without it `now`'s own offset is used.
    None when `stamp` is not a time clark stores."""
    try:
        then = timefmt.parse(stamp)
        then = local(then) if local else then.astimezone(now.tzinfo or timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None
    return max(0, (now.date() - then.date()).days)


def attention_for(row):
    """The codes of what is worth a look in one overview row, in a fixed order."""
    out = []
    if not row["client_folder"]:
        out.append(NO_CLIENT_FOLDER)
    days = row["last_backup_days"]
    if days is None:
        out.append(NO_BACKUP)
    elif days > BACKUP_OLD_DAYS:
        out.append(BACKUP_OLD)
    if row["asking"] and row["folders"] == 0:
        out.append(ASKING_NO_FOLDERS)
    return out


def effective_folders(own, shared):
    """How many folders asking reads for a project: the ones for all projects first, then its own, the same path once, at most MAX_FOLDERS
    (the rule of AskService.folders_for)."""
    out = []
    for p in [*shared, *own]:
        if p not in out:
            out.append(p)
    return min(len(out), ask_folders.MAX_FOLDERS)


def overview_rows(projects, folder_counts, shared, asking, default_days, backup_days):
    """The overview's rows, one for each project row in `projects` (dicts from the store), in the order given, at most LIMIT.
    A row that is not a dict, or whose code is not a project code, is left out. `folder_counts` maps a code to the paths of the folders that project
    has of its own, `shared` is the paths of the folders all projects share, `asking` is this computer's switch, `default_days` the Review days default,
    `backup_days` the whole days since the newest backup (None: none)."""
    out = []
    for p in projects:
        if len(out) >= LIMIT:
            break
        if not isinstance(p, dict) or not isinstance(p.get("code"), str) or not PROJECT_CODE.fullmatch(p["code"]):
            continue
        name, brand, client = p.get("name"), p.get("brand"), p.get("publish_client")
        brand = brand if isinstance(brand, str) and brand else BRAND_DEFAULT
        days = review_days_for(p)
        row = {"code": p["code"], "name": name if isinstance(name, str) and name.strip() else p["code"], "asking": asking is True, "ask_off": bool(p.get("ask_off")),
               "brand": brand, "brand_override": brand != BRAND_DEFAULT,
               "folders": effective_folders(folder_counts.get(p["code"], []), shared),
               "review_days": days, "review_override": days != default_days,
               "client_folder": client.strip() if isinstance(client, str) else "", "last_backup_days": backup_days}
        row["attention"] = attention_for(row)
        out.append(row)
    return out


class ProjectsOverview:
    """`db_path` is the database; `onedrive_roots` as the launcher's; `backups` is the folder of backups (beside the database unless given);
    `now` and `local` are seams for tests (a function giving an aware time; a function giving a time in the user's zone). Without `now`, the
    system's own rules for each date are used, so a backup from the other side of a daylight-saving change keeps its own day."""

    def __init__(self, db_path, onedrive_roots=None, *, backups=None, now=None, local=None, by_user=None):
        self.db_path = Path(db_path)
        self.backups = Path(backups) if backups is not None else self.db_path.parent / "backups"
        self.onedrive_roots = list(onedrive_roots or [])
        self.now = now or (lambda: datetime.now().astimezone())
        self.local = local or (None if now else (lambda t: t.astimezone()))
        self.by_user = by_user or platform.login_name
        self.lock = threading.Lock()

    def fail(self, code):
        return {"ok": False, "code": code, "message": MESSAGES[code]}

    def newest_backup_days(self, now):
        try:
            found = backup.entries(self.backups)
        except (OSError, ValueError):
            return None
        return days_since(max(e.stamp for e in found), now, self.local) if found else None

    def read(self):
        with self.lock:
            try:
                store = open_store(self.db_path, onedrive_roots=self.onedrive_roots)
            except Invalid:
                return 409, self.fail("busy")
            try:
                projects = store.read("projects", archived=False)
                counts = {}
                for r in store.read("source_folders"):
                    counts.setdefault(r["project"], []).append(r["path"])
                asking = store.ask_enabled()
                row = store.con.execute("SELECT review_days FROM install_defaults WHERE id = 1").fetchone()
                default_days = row[0] if row else review_days_for(None)         # a deleted defaults row reads as the default
            finally:
                store.close()
        now = self.now()
        rows = overview_rows(sorted(projects, key=lambda p: p["code"]), counts, ask_folders.shared_folders(self.db_path.parent), asking,
                             default_days, self.newest_backup_days(now))
        return 200, {"ok": True, "projects": rows, "attention_count": sum(1 for r in rows if r["attention"]),
                     "default_brand": BRAND_DEFAULT, "default_review_days": default_days}


    # ----- bulk change (row 1706 AP16): tick rows, Apply, Copy from, one Undo -----
    def shape(self, body):
        """(kind, codes, value) for a body this module takes, or (None, code, None) with the refusal's code. Takes only
        {"undo": step} or {"codes": [...], "action": one of ACTIONS} with "on" (asking), "days" (days) or "from" (copy)."""
        if not isinstance(body, dict):
            return None, "bad_request", None
        if set(body) == {"undo"}:
            ok = type(body["undo"]) is int and 1 <= body["undo"] < 2 ** 63
            return ("undo", [], body["undo"]) if ok else (None, "no_undo", None)
        action = body.get("action")
        extra = {"asking": "on", "days": "days", "copy": "from"}.get(action)
        if action not in ACTIONS or set(body) != {"codes", "action"} | ({extra} if extra else set()):
            return None, "bad_request", None
        codes = body["codes"]
        if (not isinstance(codes, list) or not 1 <= len(codes) <= MOST_CODES or len(set(codes)) != len(codes)
                or not all(type(c) is str and CODE_FULL.fullmatch(c) for c in codes)):
            return None, "bad_project", None
        value = body[extra] if extra else None
        if action == "asking" and type(value) is not bool:
            return None, "bad_value", None
        if action == "days" and (type(value) is not int or not REVIEW_DAYS_RANGE[0] <= value <= REVIEW_DAYS_RANGE[1]):
            return None, "bad_value", None
        if action == "copy" and (type(value) is not str or not CODE_FULL.fullmatch(value) or value in codes):
            return None, "bad_project", None
        return action, codes, value

    def answer(self, step, n):
        body = {"ok": True, "changed": n, "message": f"Changed {n} project{'' if n == 1 else 's'}."}
        if step:
            body["apply_id"] = step
        return 200, body

    def change(self, body):
        """POST /api/projects-overview: a bulk change to the ticked projects as ONE store step (one Undo), or the Undo of one. Actions: asking (the
        project's own ask switch, projects.ask_off), days (Review days), defaults (Review days and Brand back to the defaults, asking on) and copy
        (the 4 values of another project: asking, brand, Review days and its read folders). A refusal changes nothing."""
        kind, codes, value = self.shape(body)
        if kind is None:
            return 400, self.fail(codes)
        with self.lock:
            try:
                store = open_store(self.db_path, onedrive_roots=self.onedrive_roots)
            except Invalid:
                return 409, self.fail("busy")
            try:
                if "ask_off" not in columns(store.con, "projects"):
                    return 409, self.fail("not_ready")
                if kind == "undo":
                    rows = store.step_rows(value)
                    marks = {r[0] for r in store.con.execute("SELECT src_ref FROM item_events WHERE apply_id = ?", (value,))}
                    if (not rows or marks != {BULK_MARK}      # only a step this bar wrote: "dashboard" is every in-app edit's route
                            or not all(r["table"] in ("projects", "source_folders") and r["via"] == "dashboard" for r in rows)):
                        return 409, self.fail("no_undo")
                    try:
                        done = store.undo(value, self.by_user(), place="menu")
                    except Invalid:
                        return 409, self.fail("no_undo")
                    return (200, {"ok": True, "message": "Undone."}) if done.get("reversed") else (409, self.fail("no_undo"))
                live = {p["code"]: p for p in store.read("projects", archived=False)}
                if not all(c in live for c in codes) or (kind == "copy" and value not in live):
                    return 404, self.fail("bad_project")
                row = store.con.execute("SELECT review_days FROM install_defaults WHERE id = 1").fetchone()
                default_days = row[0] if row else review_days_for(None)
                source = live.get(value)
                own = {c: [dict(r) for r in store.read("source_folders", c)] for c in ([*codes, value] if kind == "copy" else [])}

                def make(st):
                    for c in codes:
                        if kind == "asking":
                            st.update("projects", c, {"ask_off": 0 if value else 1})
                        elif kind == "days":
                            st.update("projects", c, {"review_after_days": value})
                        elif kind == "defaults":
                            st.update("projects", c, {"review_after_days": default_days, "brand": BRAND_DEFAULT, "ask_off": 0})
                        else:
                            st.update("projects", c, {"review_after_days": review_days_for(source), "brand": source.get("brand") or BRAND_DEFAULT,
                                                      "ask_off": 1 if source.get("ask_off") else 0})
                            want = {r["path"]: r for r in own[value]}
                            for r in own[c]:
                                if r["path"] not in want:
                                    st.cancel("source_folders", f"{c}|{r['path']}")
                            have = {r["path"] for r in own[c]}
                            for r in own[value]:
                                if r["path"] not in have:
                                    st.create("source_folders", {"project": c, "path": r["path"], "sort_order": r["sort_order"],
                                                                 "excluded": r.get("excluded", "[]"), "accepted": r.get("accepted", 0)})
                try:
                    with store.step("dashboard", self.by_user(), place="menu", src_ref=BULK_MARK) as st:
                        make(st)
                        step = st.peek_apply_id()
                except Invalid:
                    return 409, self.fail("cant_save")
                return self.answer(step, len(codes))
            finally:
                store.close()
