"""Row 1769 (step 3 of 1535): the person's browser preferences, kept in the data folder too (preferences.json beside settings.json).

The registry of every preference is src/clark/preferences.py; this module is the one place that reads and writes the file registered there.
"""
import json
import re
import threading
from pathlib import Path

# `<data folder>/preferences.json`, beside settings.json: {"version": 1, "imported": bool, "values": {"clark.<key>": "<the text the browser holds>"}}.
# One object by key: "per project" is carried by the key (clark.work.v1 holds the projects), there is no file per project. The browser stays the
# fast copy; the page is given this file as it opens, writes each change through POST /api/preferences, and offers what its own browser holds once
# (the import). A value is the browser's own text, kept as it is: a key this release does not know is kept. A published page's reader keys
# (`clark.reader.`) stay in the reader's browser. Nothing here is logged, sent anywhere or published. No size is limited here.
FILE = "preferences.json"
VERSION = 1
KEY = re.compile(r"clark\.[A-Za-z0-9_.\-]+")
NOT_KEPT = ("clark.reader.",)
LOCK = threading.RLock()


def kept(key):
    """True for a key that goes into the data folder: a `clark.` key, not a reader's."""
    return isinstance(key, str) and KEY.fullmatch(key) is not None and not key.startswith(NOT_KEPT)


def _clean(values):
    return {k: v for k, v in values.items() if kept(k) and isinstance(v, str)} if isinstance(values, dict) else {}


def _load(data_dir):
    """The file as a dict, None when there is no file, and False when there is one that cannot be read as ours (a link, a folder, not text, not a JSON object)."""
    path = Path(data_dir) / FILE
    if not (path.is_symlink() or path.exists()):
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8")) if not path.is_symlink() and path.is_file() else False
    except (OSError, ValueError, RecursionError):
        return False
    if not isinstance(doc, dict) or (isinstance(doc.get("version"), int) and doc["version"] > VERSION):
        return False                # not ours, or written by a newer release: never replaced
    return doc


def read(data_dir):
    """{"imported": bool, "values": {...}} from the data folder; an empty one when the file is missing or cannot be read (it is not touched then)."""
    doc = _load(data_dir)
    if not doc:
        return {"imported": False, "values": {}}
    return {"imported": doc.get("imported") is True, "values": _clean(doc.get("values"))}


class Preferences:
    """The seam of GET and POST /api/preferences (server.py): (status, body) for each."""

    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)

    @property
    def path(self):
        return self.data_dir / FILE

    def get(self):
        return 200, {"ok": True, **read(self.data_dir)}

    def values(self):
        """What the page is given as it opens: {"imported", "values"}."""
        return read(self.data_dir)

    def save(self, req):
        """{"set": {key: text}, "remove": [key], "import": {key: text}, "reset": true}, each part optional. `set` and `remove` are changes the
        person made; `import` is the browser's old values, taken only while the file has never been imported and never over a value the file
        holds (so a second import changes nothing); `reset` empties the file and says it was imported, so old browser values are not taken
        back. A key or value that is not allowed is skipped, never an error. A file that cannot be read is never replaced: 400 and nothing
        is written. (200, {"ok": true, "imported", "values"}) or (400, ...)."""
        from clark import platform
        allowed = {"set", "remove", "import", "reset"}
        if (not isinstance(req, dict) or not set(req) <= allowed or not req
                or not all(isinstance(req.get(k, {}), dict) for k in ("set", "import"))
                or not isinstance(req.get("remove", []), list) or not isinstance(req.get("reset", False), bool)):
            return 400, {"ok": False, "message": "That could not be read. Nothing was saved.", "code": "bad_request"}
        with LOCK:
            if _load(self.data_dir) is False:
                return 400, {"ok": False, "message": "Your preferences file could not be read, so nothing was changed. Nothing was lost.", "code": "unreadable"}
            whole = _load(self.data_dir) or {}                 # the file as it is: what this release does not read is written back as it was
            doc = read(self.data_dir)
            values = dict(whole["values"]) if isinstance(whole.get("values"), dict) else {}
            imported = doc["imported"]
            if req.get("reset"):
                values, imported = {}, True
            offered = _clean(req.get("import"))
            if offered and not imported:
                values = {**offered, **values}
                imported = True
            if "set" in req:
                values.update(_clean(req["set"]))
            for k in req.get("remove", []):
                if kept(k):
                    values.pop(k, None)
            if _clean(values) != doc["values"] or imported != doc["imported"]:
                try:
                    platform.write_file(self.path, json.dumps({**whole, "version": VERSION, "imported": imported, "values": values}, indent=1, sort_keys=True) + "\n")
                except OSError:
                    return 500, {"ok": False, "message": "Your preferences could not be saved. Nothing was lost.", "code": "not_saved"}
            return 200, {"ok": True, "imported": imported, "values": _clean(values)}
