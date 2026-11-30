"""Row 1626, the fix offered (AP8 to AP11): what a failed or surprising readiness check tells the person to do, as words and ONE action. Pure text and one narrow removal.

Six cases: a broken shortcut with a working Claude elsewhere (no action; an optional, asked-first removal of that one link), a broken shortcut and no other Claude, not
installed, too old or a missing flag, not signed in (an API key, a sign-in that ran out), and signed in but the small request failed (offline, slow or refused, with one
next step). Every action is a Copy of a command or link, Check again, or the asked-first removal of a broken link: none needs an administrator's password, installs
anything (clark never downloads or installs Claude) or loosens a safety rule. A chosen Claude is kept as a place pattern with no version folder. Nothing here runs a command."""
import os
import re

from clark import readiness

INSTALL_LINK = "https://claude.com/claude-code"
UPDATE_COMMAND = "claude update"
SHORTCUT_OK = "The {label} shortcut at {link} points to a folder that has gone. clark found a working {label} in VS Code (version {version}) and is using it."
SHORTCUT_BROKEN = "{label}'s shortcut is broken and no other {label} was found. Install it with: {link}"
NOT_INSTALLED = "{label} is not installed on this computer. Install it with: {link}. Places clark looked: {places}."
TOO_OLD = "Bring {label} up to date: {command}. This version of {label} does not have the flag {flag} that clark needs."
TOO_OLD_PLAIN = "Bring {label} up to date: {command}. This version of {label} is too old or is missing a flag clark needs."
EXPIRES = " It ran out on {date}."
CLASSES = {"no_network": "offline", "slow": "slow", "limit": "refused", "busy": "refused", "no_answer": "refused", "cancelled": "refused"}
NEXT = {"offline": "Check your internet connection, then press Check again.", "slow": "Wait a moment, then press Check again.", "refused": "Wait a moment, then press Check again. If it keeps happening, open Terminal, type claude and read what it says."}
REQUEST_FAILED = "{label} is signed in but the small test request failed ({klass}). {next}"
REMOVE_LABEL = "Remove the broken shortcut"
SIGNED_OUT = ("not_signed_in", "wrong_kind", "expired")
VERSION_FOLDER = re.compile(r"\d+\.\d+\.\d+")
HOME = os.path.expanduser("~")


def tilde(path):
    """A path with the home folder written as ~, and any other user name taken out (the words are shown and copied)."""
    path = str(path)
    if HOME and path.startswith(HOME + "/"):
        path = "~" + path[len(HOME):]
    return readiness.PRIVATE_PATH.sub(lambda m: m.group(1) + "/~", path)


def version_in(path):
    m = VERSION_FOLDER.search(str(path or ""))
    return m.group(0) if m else ""


def offer(label, name, code, found, passed_over, places, expires="", missing_flag=""):
    """The one reason and the one action for a check that ended with `code` (None for a pass) where `found` is the command used (or None) and `passed_over` is
    [(place, reason code)]. {"case", "class", "reason", "action": {"kind","label","text"} or None, "optional": {"kind","label","asks"} or None}."""
    broken = [place for place, why in passed_over if why == "dangling_link"]
    base = {"class": "", "optional": None}
    if code is None:
        if broken and found:
            link = tilde(broken[0])
            return {**base, "case": "shortcut_ok", "reason": SHORTCUT_OK.format(link=link, label=label, version=version_in(found) or "found"),
                    "action": None, "optional": {"kind": "remove_link", "label": REMOVE_LABEL, "asks": True, "place": link}}
        return {**base, "case": "none", "reason": "", "action": None}
    if code == "not_installed" and broken:
        return {**base, "case": "shortcut_broken", "reason": SHORTCUT_BROKEN.format(label=label, link=INSTALL_LINK), "action": {"kind": "copy", "label": "Copy the link", "text": INSTALL_LINK}}
    if code == "not_installed":
        shown = ", ".join(tilde(p) for p in places) or "the usual places"
        return {**base, "case": "not_installed", "reason": NOT_INSTALLED.format(label=label, link=INSTALL_LINK, places=shown), "action": {"kind": "copy", "label": "Copy the link", "text": INSTALL_LINK}}
    if any(why in ("flags_missing", "version", "version_flags") for _p, why in passed_over) or (code == "not_ready" and missing_flag):
        words = TOO_OLD.format(label=label, command=UPDATE_COMMAND, flag=missing_flag) if missing_flag else TOO_OLD_PLAIN.format(label=label, command=UPDATE_COMMAND)
        return {**base, "case": "too_old", "reason": words, "action": {"kind": "copy", "label": "Copy the command", "text": UPDATE_COMMAND}}
    if code in SIGNED_OUT:
        if code == "expired":
            words = f"Your {label} sign-in has run out." + (EXPIRES.format(date=expires) if expires else "") + " Sign in again in Terminal, then press Check again."
        elif code == "wrong_kind":
            words = f"{label} is signed in in a way clark can't use. Sign in with your {label} subscription, then press Check again."
        else:
            words = f"{label} is not signed in. Open Terminal, type claude, sign in, then press Check again."
        return {**base, "case": "signed_out", "reason": words, "action": {"kind": "check_again", "label": "Check again"}}
    klass = CLASSES.get(code, "refused")
    return {**base, "case": "request_failed", "class": klass, "reason": REQUEST_FAILED.format(label=label, klass=klass, next=NEXT[klass]), "action": {"kind": "check_again", "label": "Check again"}}


def remove_broken(place, places, confirmed):
    """("removed" | "asks" | "refused", words). Removes ONE thing: a symbolic link, named exactly as one of the fixed places, that points at nothing. Without the person's
    click (`confirmed`) nothing is removed and the answer asks. A working file, a folder, a path that is not a listed place, a link that works: refused, untouched."""
    listed = {os.path.expanduser(p) for p in places if "*" not in p}
    if not isinstance(place, str) or os.path.expanduser(place) not in listed:
        return "refused", "That is not one of the places clark looks."
    path = os.path.expanduser(place)
    if not os.path.islink(path) or os.path.exists(path):
        return "refused", "That shortcut is not broken, so nothing was removed."
    if not confirmed:
        return "asks", f"Remove the broken shortcut {tilde(path)}? Nothing else is touched."
    try:
        os.unlink(path)
    except OSError:
        return "refused", "The broken shortcut could not be removed. Nothing was changed."
    return "removed", "The broken shortcut was removed."


def place_pattern(path, home=HOME):
    """The place pattern of a found command: the home folder written as ~ and a version number in a folder name replaced by a star, so an upgrade does not break it."""
    path = str(path)
    if home and path.startswith(home + "/"):
        path = "~" + path[len(home):]
    return VERSION_FOLDER.sub("*", path)


def listing(found, home=HOME):
    """The picker's list: [{"pattern", "version", "label"}] for each Claude found, [(path, version or None)], without repeats, in the order found."""
    out, seen = [], set()
    for path, version in found:
        pattern = place_pattern(path, home)
        if pattern in seen:
            continue
        seen.add(pattern)
        shown = version or version_in(path)
        out.append({"pattern": pattern, "version": shown, "label": f"{tilde(pattern)} ({shown})" if shown else tilde(pattern)})
    return out
