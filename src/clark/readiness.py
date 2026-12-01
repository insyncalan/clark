"""Row 1626: the readiness report for ask clark, one shape for Claude and for ChatGPT (Codex). Five lines in this order: the command (where it was found and
every place passed over, with its fixed reason code), safe to use, signed in, one small request answered (with its seconds), Mac only. Each line is OK or says
what is wrong. The copy of the report holds no email, key, token or path with a user name. Pure text: nothing here runs a command or reads a file."""
import re
from collections import namedtuple

TITLES = ("Command", "Safe to use", "Signed in", "Small request", "Mac only")
Line = namedtuple("Line", "title ok text")
NOT_FOUND = "No working {label} was found in the places clark looks."
NOT_CHECKED = "Not checked yet."
MAC_OK = "Asking runs on a Mac."
MAC_ONLY = "Asking runs on a Mac only."
PRIVATE_PATH = re.compile(r"(/Users|/home)/[^/\s]+")
EMAIL = re.compile(r"[^\s@]+@[^\s@]+")
SECRET = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{8,}|gh[opsu]_[A-Za-z0-9]{20,}|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_.-]+|[A-Za-z0-9_-]{40,})")


def build(label, found, passed_over, signed_in, request, mac=True):
    """The 5 lines. found: the path used or None. passed_over: [(place, code)]. signed_in: (ok, words). request: (ok, words) or None when it was not asked.
    A step after a failed one is not OK: it was not reached."""
    over = "".join(f" Passed over {place}: {code}." for place, code in passed_over)
    command = Line(TITLES[0], found is not None, (f"Found at {found}." if found else NOT_FOUND.format(label=label)) + over)
    safe = Line(TITLES[1], command.ok, "It is a program made for this Mac and passed the version and flag check." if command.ok else NOT_CHECKED)
    if not safe.ok:
        sign = Line(TITLES[2], False, NOT_CHECKED)
    else:
        sign = Line(TITLES[2], bool(signed_in[0]), signed_in[1] or f"Signed in to {label}.")
    if request is None or not sign.ok:
        ask = Line(TITLES[3], False, NOT_CHECKED)
    else:
        ask = Line(TITLES[3], bool(request[0]), request[1])
    return [command, safe, sign, ask, Line(TITLES[4], bool(mac), MAC_OK if mac else MAC_ONLY)]


def scrub(text):
    """The text with emails, keys, tokens and the user name in a path taken out."""
    text = PRIVATE_PATH.sub(lambda m: m.group(1) + "/~", text)
    return SECRET.sub("(removed)", EMAIL.sub("(removed)", text))


def copy_text(lines):
    """What the Copy the report button puts on the clipboard: one line per step, scrubbed."""
    return "\n".join(scrub(f"{line.title}: {'OK' if line.ok else 'Not OK'}. {line.text}") for line in lines)
