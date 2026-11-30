"""Row 1295: where the slash commands of ask clark are kept: the store, one small JSON per slash command in an `ask-commands` folder of clark's own data folder
(ruled 20-11: JSON in the store). Unguarded; ask_commands_service.py routes to it. The rules are those of page/src/logic/askShortcuts.js, in the same words.

A file is `<name>.json` holding {name, menu, text, scope, result} (a person's own version of a built-in also has "replaces": that name; an
AI-written one has "ai": true). read() skips a file it cannot trust and lists it, so one damaged file never hides the rest. write() checks
every rule first, then writes to a side file and renames it over the real one, so a stop half way leaves the old file whole.
Row 1453: the old file of every change, rename, remove and reset is kept in `ask-commands/.history/<project code, or none>/<name>-<YYYYMMDD-HHMMSS UTC>[-n].json`
(a hard link or copy is made before the rename, so the old bytes are never lost), the last HISTORY_KEEP per command. read() never lists them.
"""
import json
import os
import re
import shutil
import time
from pathlib import Path

FOLDER = "ask-commands"
MAX_SHORTCUTS = 20
NAME_MIN, NAME_MAX, MENU_MAX, TEXT_MAX = 2, 24, 70, 1000
SCOPES = ("anywhere", "item", "section", "usecase")
RESULTS = ("answer", "changes", "draft")
LOCKED = ("history", "new")
FIELDS = ("name", "menu", "text", "scope", "result")
FILE_LIMIT = 8 * 1024          # a valid file is at most about 1,200 characters; anything bigger is not one of ours
NAME_RE = re.compile(r"[a-z][a-z0-9-]*")
HISTORY = ".history"
HISTORY_KEEP = 10
PROJECT_RE = re.compile(r"[A-Z][A-Z0-9]{2,6}")


class Refused(Exception):
    """A change that breaks a rule; str() is the sentence to show. Nothing was written."""


def name_problem(name, taken=(), self_name="", builtins=()):
    n = name if isinstance(name, str) else ""
    if len(n) < NAME_MIN:
        return "The name needs at least %d characters." % NAME_MIN
    if len(n) > NAME_MAX:
        return "The name can be at most %d characters." % NAME_MAX
    if n != n.lower():
        return "Use lower case letters only in the name."
    if re.search(r"\s", n):
        return "The name cannot have spaces. Use a hyphen instead."
    if not re.match(r"[a-z]", n):
        return "The name must start with a letter."
    if not NAME_RE.fullmatch(n):
        return "The name can have only lower case letters, numbers and hyphens."
    if n == self_name:
        return ""
    if n in builtins:
        return "That name is used by a built-in slash command. Choose another."
    if n in taken:
        return "You already have a slash command with that name."
    return ""


def field_problems(rec, taken=(), self_name="", builtins=()):
    """{field: [plain-words problems]} for a record's fields; a field with no problem is not in it. `rec` is a dict."""
    out = {}
    if not rec.get("replaces"):
        p = name_problem(rec.get("name"), taken, self_name, builtins)
        if p:
            out["name"] = [p]
    menu, text = rec.get("menu"), rec.get("text")
    menu = menu if isinstance(menu, str) else ""
    text = text if isinstance(text, str) else ""
    if len(menu) > MENU_MAX:
        out.setdefault("menu", []).append("The line in the menu can be at most %d characters." % MENU_MAX)
    if not menu.strip():
        out.setdefault("menu", []).append("Say what it does in the menu, in a few words.")
    if len(text) > TEXT_MAX:
        out.setdefault("text", []).append("The instructions can be at most %s characters." % format(TEXT_MAX, ","))
    if not text.strip():
        out.setdefault("text", []).append("Say what it should do, in plain words.")
    if rec.get("scope") not in SCOPES:
        out["scope"] = ["Choose where it appears."]
    if rec.get("result") not in RESULTS:
        out["result"] = ["Choose what you get."]
    return out


def problems(rec, taken=(), self_name="", builtins=()):
    """Every plain-words problem with a record's fields (empty list when it can be saved)."""
    if not isinstance(rec, dict):
        return ["That slash command could not be read."]
    return [m for ms in field_problems(rec, taken, self_name, builtins).values() for m in ms]


def readable_lines(path):
    """Row 1435: the lines of a damaged file that can be read. A line is one field of the JSON record, written as `"field": value`. The file is read as JSON; a field is kept
    when it passes the same per-field checks read() makes (`field_problems`, the file name is the record's name, `replaces` is the name of an unlocked built-in or absent);
    unknown fields and a JSON that is not an object count as left out. Returns (kept_lines, left_out), or None when the file is not JSON at all."""
    p = Path(path)
    try:
        if p.is_symlink() or p.stat().st_size > FILE_LIMIT:
            return None
        rec = json.loads(p.read_text(encoding="utf-8"))
    except ValueError:                                  # json.JSONDecodeError and UnicodeDecodeError
        return None
    if not isinstance(rec, dict):
        return [], 1
    bad = set(field_problems(rec, (), rec.get("name"), ()))
    if rec.get("name") != p.stem:
        bad.add("name")
    if rec.get("replaces") is not None and (rec.get("replaces") != rec.get("name") or rec.get("name") in LOCKED):
        bad.add("replaces")
    keep = [k for k in FIELDS + ("replaces", "ai") if k in rec and k not in bad]
    return ['%s: %s' % (json.dumps(k), json.dumps(rec[k], ensure_ascii=False)) for k in keep], len(rec) - len(keep)


class AskCommands:
    """`root` is the folder that holds `ask-commands` (clark's own data folder); `builtins` the names of the built-in slash commands."""

    def __init__(self, root, builtins=LOCKED, sub=""):
        """`sub` is a project's code: its commands are in a folder of their own inside `ask-commands` (the same names there win in that project)."""
        self.folder = Path(root) / FOLDER / sub
        self.sub = sub
        self.builtins = tuple(builtins)

    def _file(self, name):
        if name_problem(name, (), name):           # a name that passes is only a-z, 0-9 and hyphen: no path can be built from it
            raise Refused("That is not a name a slash command can have.")
        return self.folder / (name + ".json")

    def _history_dir(self, make=True):
        """The folder of this scope's old versions (made when needed). A project code that is not a code, or a link in the way, is refused."""
        if self.sub and not PROJECT_RE.fullmatch(self.sub):
            raise Refused("That slash command could not be saved. Nothing was changed.")
        base = self.folder.parent if self.sub else self.folder
        base = base / HISTORY
        d = base / self.sub if self.sub else base
        for p in (base, d):
            if p.is_symlink():
                raise Refused("That slash command could not be saved. Nothing was changed.")
        if make:
            d.mkdir(parents=True, exist_ok=True)
        elif not d.is_dir():
            return None
        if not str(d.resolve()).startswith(str((base.parent).resolve()) + os.sep):
            raise Refused("That slash command could not be saved. Nothing was changed.")
        return d

    def _archive(self, name):
        """Keeps the current file of `name` in the history (hard link, else a copy made under a `.part` name and linked into place). Nothing is pruned here: the caller calls _prune(name) once its change has happened."""
        src = self._file(name)
        if src.is_symlink() or not src.is_file():
            return None
        part = None
        try:
            d = self._history_dir()
            stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(time.time()))
            n = 0
            dest = None
            while dest is None:
                cand = d / ("%s-%s%s.json" % (name, stamp, "-%d" % n if n else ""))
                try:
                    os.link(src, cand)
                    dest = cand
                except FileExistsError:
                    n += 1
                except OSError:
                    break
            if dest is None:
                part = d / (cand.name + ".part")
                with open(src, "rb") as fh, open(part, "wb") as out:
                    shutil.copyfileobj(fh, out)
                while dest is None:
                    cand = d / ("%s-%s%s.json" % (name, stamp, "-%d" % n if n else ""))
                    try:
                        os.link(part, cand)
                    except FileExistsError:
                        n += 1
                        continue
                    except OSError:
                        if cand.exists():
                            n += 1
                            continue
                        os.rename(part, cand)
                    dest = cand
            return dest
        except OSError:
            raise Refused("That slash command could not be saved. Nothing was changed.")
        finally:
            if part is not None:
                part.unlink(missing_ok=True)

    def _prune(self, name):
        """Drops the versions of `name` beyond the last HISTORY_KEEP. Called only after the change itself has happened. A `.part` file is never a version."""
        try:
            d = self._history_dir(make=False)
            if d is None:
                return
            mine = re.compile(r"%s-(\d{8}-\d{6})(?:-(\d+))?\.json" % re.escape(name))
            kept = sorted((m.group(1), int(m.group(2) or 0), f) for f in d.iterdir() if (m := mine.fullmatch(f.name)) and f.is_file())
            for _, _, f in kept[:-HISTORY_KEEP]:
                f.unlink(missing_ok=True)
        except (OSError, Refused):
            pass

    def _undo_archive(self, dest):
        """A change that did not happen leaves no history entry behind (and no empty history folder)."""
        if dest is None:
            return
        dest.unlink(missing_ok=True)
        for d in ((dest.parent, dest.parent.parent) if self.sub else (dest.parent,)):
            try:
                d.rmdir()
            except OSError:
                break

    def read(self):
        """(records, damaged): the good records sorted by name, and the file names that were skipped."""
        good, damaged = [], []
        if not self.folder.is_dir():
            return good, damaged
        for f in sorted(self.folder.glob("*.json")):
            try:
                if f.is_symlink() or f.stat().st_size > FILE_LIMIT:
                    raise ValueError("size or link")
                rec = json.loads(f.read_text(encoding="utf-8"))
                keep = {k: rec[k] for k in FIELDS + ("replaces", "ai") if isinstance(rec, dict) and k in rec}
                if not isinstance(rec, dict) or problems(keep, (), keep.get("name"), self.builtins) \
                        or keep["name"] != f.stem or (keep.get("replaces") not in (None, keep["name"])):
                    raise ValueError("rules")
                if keep.get("replaces") and keep["name"] in LOCKED:
                    raise ValueError("locked")
                good.append(keep)
            except (OSError, ValueError, KeyError):         # json.JSONDecodeError and UnicodeDecodeError are ValueErrors
                damaged.append(f.name)
        return good, damaged

    def fix(self, fname):
        """Row 1435: the local fix of a file that does not read (no AI, nothing sent). The file's bytes are saved first as `<name>.old` (cmd.json becomes cmd.old, which the *.json glob of read() never matches), then the file is
        rewritten with the lines `readable_lines` keeps. Returns (kept, left_out). Any failure raises Refused and leaves the file as it was."""
        if fname not in self.read()[1]:
            raise Refused("fix")
        target = self.folder / fname
        try:
            if target.is_symlink():
                raise Refused("fix")
            got = readable_lines(target)
            if got is None:
                raise Refused("fix")
            kept, left_out = got
            if target.with_suffix(".old").exists() or target.with_suffix(".old").is_symlink():
                raise Refused("fix")                 # a kept original is never overwritten: a second press finds it there and changes nothing
            old = target.read_bytes()
            self._swap(target.with_suffix(".old"), old)
            self._swap(target, ("{\n" + ",\n".join(" " + k for k in kept) + "\n}\n" if kept else "{}\n").encode("utf-8"))
        except OSError:
            raise Refused("fix")
        return len(kept), left_out

    def unfix(self, fname):
        """Undo of fix(): the `.old` copy comes back as the file, byte for byte, and the copy is removed."""
        copy = (self.folder / fname).with_suffix(".old")
        try:
            if not fname.endswith(".json") or not copy.is_file() or copy.is_symlink():
                raise Refused("fix")
            self._swap(self.folder / fname, copy.read_bytes())
            copy.unlink()
        except OSError:
            raise Refused("fix")

    def _swap(self, target, data):
        """Writes `data` to a side file and renames it over `target`, so a stop half way leaves the old file whole."""
        side = target.with_name(target.name + ".part")
        try:
            side.write_bytes(data)
            os.replace(side, target)
        except OSError:
            side.unlink(missing_ok=True)
            raise

    def write(self, rec, was=None):
        """Saves one slash command. `was` is the name it had when opened (a rename removes the old file after the new one is whole).
        A record with "replaces" is the person's version of a built-in; a locked built-in cannot be saved."""
        if not isinstance(rec, dict):
            raise Refused("That slash command could not be read.")
        keep = {k: rec[k] for k in FIELDS + ("replaces", "ai") if k in rec}
        rep = keep.get("replaces")
        if rep is not None:
            if rep in LOCKED:
                raise Refused("/%s is an action, not a question, so it cannot be edited." % rep)
            if rep not in self.builtins:
                raise Refused("No built-in slash command has that name.")
            keep["name"] = rep
            keep.pop("ai", None)
        elif not keep.get("ai"):
            keep.pop("ai", None)
        mine, _ = self.read()
        own = [m for m in mine if not m.get("replaces") and m["name"] != (was or keep.get("name"))]
        p = problems(keep, [m["name"] for m in own], "", self.builtins)
        if p:
            raise Refused(p[0])
        if rep is None and len(own) >= MAX_SHORTCUTS:
            raise Refused("You can keep %d slash commands in a project. Remove one to add another." % MAX_SHORTCUTS)
        target = self._file(keep["name"])
        self.folder.mkdir(parents=True, exist_ok=True)
        side = target.with_name(target.name + ".part")
        kept = kept_was = None
        renamed = bool(was and was != keep["name"] and rep is None)
        fresh = not target.exists()
        if renamed and not fresh:
            raise Refused("You already have a slash command with that name.")
        try:
            side.write_text(json.dumps(keep, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            kept = self._archive(keep["name"])
            if renamed:
                kept_was = self._archive(was)
            os.replace(side, target)
            if renamed:
                try:
                    self._file(was).unlink(missing_ok=True)
                except OSError:
                    if fresh:
                        target.unlink(missing_ok=True)
                    raise
        except (OSError, Refused) as e:
            side.unlink(missing_ok=True)
            self._undo_archive(kept_was)
            self._undo_archive(kept)
            raise e if isinstance(e, Refused) else Refused("That slash command could not be saved. Nothing was changed.")
        self._prune(keep["name"])
        if renamed:
            self._prune(was)
        return keep

    def _drop(self, name):
        """Archives the file of `name`, removes it, then prunes; a file that cannot be removed leaves no history entry."""
        kept = self._archive(name)
        try:
            self._file(name).unlink(missing_ok=True)
        except OSError:
            self._undo_archive(kept)
            raise Refused("That slash command could not be saved. Nothing was changed.")
        self._prune(name)

    def remove(self, name):
        """Removes one of the person's own slash commands."""
        mine, _ = self.read()
        if not any(m["name"] == name and not m.get("replaces") for m in mine):
            raise Refused("Only your own slash commands can be removed.")
        self._drop(name)

    def reset(self, name):
        """Drops the person's version of a built-in; the built-in's own text comes back."""
        mine, _ = self.read()
        if any(m["name"] == name and m.get("replaces") for m in mine):
            self._drop(name)
