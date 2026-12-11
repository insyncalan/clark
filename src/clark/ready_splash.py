"""Row 1626, the splash and the failure card (AP13 to AP17). What the screen that covers the window while the ask clark readiness check runs shows, and what a failed
check leaves behind: one card. Pure logic with a clock that can be replaced; the page only draws what `view()` says. Nothing here runs a command, reads a file or keeps
anything on disk: the last good check is kept in memory since clark started.

The splash never flashes: it appears only once the check has run SHOW_AFTER seconds, and once it has appeared it stays HOLD seconds. A pass leaves nothing behind; a failure
leaves 1 card (the reason, the action, and the change from the last good check in words). No path with a user name is ever in what is sent to the page."""
import re
import threading
import time

SHOW_AFTER = 0.5            # seconds the check must have run before the splash appears (a check that ends sooner never shows it)
HOLD = 0.6                  # seconds the splash stays once it has appeared, so it does not blink
LIMIT = 30                  # seconds: at this the check carries on as a failure (ai_connect.VERIFY_LIMIT)
STARTING_UP = 5.0           # seconds on the one small request after which the step says it is starting up (the first picture reading on a Mac took 28)
TITLE = "Getting ask clark ready"
LINE = "This checks ask clark works. It sends one short test question."
FOOT = "Takes a few seconds"
FOOT_LIMIT = "Limit: 30 seconds"
SKIPPED = "clark carried on without it. Your report and work items are not affected."
STEPS = (("command", "Looking for {label}"), ("safe", "Checking it is safe to use"), ("signin", "Checking you are signed in"), ("ask", "Asking a test question"))
IDS = tuple(i for i, _ in STEPS)
CARD_TITLE = "ask clark cannot use {label} yet"
ACTION = "Check again"
VERSION_CHANGED = "{label} was version {was} and is now {now}."
POINTS_ELSEWHERE = "The {label} shortcut now points somewhere else."
FOLDER_GONE = "The {label} shortcut points to a folder that has gone."
VERSION = re.compile(r"(?<![\d.])(\d+\.\d+\.\d+)(?![\d.])")


def version_of(found):
    """The version in the name of the place a command was found in (an extension folder is named with it), or None. Never runs the command."""
    m = VERSION.search(str(found or ""))
    return m.group(1) if m else None


def change(label, was, now):
    """The change from the last good check, in one sentence of words, or "" when nothing changed (or there is no last good check)."""
    if not was or was == now:
        return ""
    if not now:
        return FOLDER_GONE.format(label=label)
    a, b = version_of(was), version_of(now)
    if a and b and a != b:
        return VERSION_CHANGED.format(label=label, was=a, now=b)
    return POINTS_ELSEWHERE.format(label=label)


class Splash:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.label = ""
        self.began = self.ended = None       # clock readings of the open (or last) run
        self.at = {}                         # step id -> [entered, left or None]
        self.ok = None
        self.card = None                     # the one card a failure leaves
        self.note = None                     # a pass that has a word to say: the broken shortcut that needs no action (shown in Settings only)
        self.later = False                   # row 2289: a readiness check passed before this run began (the page draws the strip, not the splash)
        self.good = {}                       # provider name -> where the last good check found the command, since clark started

    def begin(self, label, later=False):
        with self.lock:
            self.label, self.began, self.ended, self.at, self.ok = label, self.clock(), None, {}, None
            self.later = bool(later)

    def running(self):
        return self.began is not None and self.ended is None

    def step(self, step):
        with self.lock:
            if not self.running() or step not in IDS:
                return
            now = self.clock()
            for entered in self.at.values():
                if entered[1] is None:
                    entered[1] = now
            self.at[step] = [now, None]

    def finish(self, ok):
        with self.lock:
            if not self.running():
                return
            now = self.clock()
            for entered in self.at.values():
                if entered[1] is None:
                    entered[1] = now
            self.ended, self.ok = now, bool(ok)

    def result(self, name, label, code, words, found, report, fix=None):
        """The end of any check (the start run, Check again in Settings): a pass takes the card away and is remembered as the last good one; a failure leaves the one card."""
        with self.lock:
            if code is None:
                self.good[name] = found
                if self.card is not None and self.card["provider"] == name:
                    self.card = None
                self.note = fix if fix and fix.get("case") == "shortcut_ok" else None
            else:
                was = self.good.get(name)
                self.card = {"provider": name, "title": CARD_TITLE.format(label=label), "reason": words, "change": change(label, was, found), "action": ACTION, "report": report, "fix": fix}
        self.finish(code is None)

    def view(self):
        with self.lock:
            now = self.clock()
            shown = False
            if self.began is not None:
                appears = self.began + SHOW_AFTER
                if self.ended is None:
                    shown = now >= appears
                else:
                    shown = self.ended > appears and now < max(self.ended, appears + HOLD)
            steps, current = [], None
            for i, (sid, text) in enumerate(STEPS):
                entered = self.at.get(sid)
                if self.running() and entered and entered[1] is None:
                    current = i
            reached = max((i for i, (sid, _) in enumerate(STEPS) if sid in self.at), default=-1)
            for i, (sid, text) in enumerate(STEPS):
                entered = self.at.get(sid)
                seconds = round(entered[1] - entered[0], 1) if entered and entered[1] is not None else None
                if current == i:
                    state = "running"
                elif i < reached or (entered and (self.ok or self.ended is None)):
                    state = "done"
                elif entered:
                    state = "failed"
                else:
                    state = "todo"
                note = ""
                if state == "running":
                    note = "starting up" if sid == "ask" and now - entered[0] >= STARTING_UP else "working"
                steps.append({"id": sid, "label": text.format(label=self.label), "state": state, "seconds": seconds, "note": note})
            return {"running": self.running(), "show": shown, "later": self.later, "skip": self.began is not None and self.ended is None, "limit": LIMIT, "title": TITLE, "line": LINE,
                    "foot": FOOT_LIMIT if self.running() and now - self.began >= LIMIT / 2 else FOOT, "skipped_line": SKIPPED, "steps": steps, "card": dict(self.card) if self.card else None, "note": self.note}
