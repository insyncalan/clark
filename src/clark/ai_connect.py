"""ai connect (#54, #446, #52): the logic of Settings › AI. GET /api/providers, and POST /api/providers/connect, /disconnect and /model. server.py only
routes to it. There is no key and no password anywhere in this: a provider is the person's own signed-in command, so what is kept in settings.json is
ordinary words only (which providers clark may use, the model chosen, the smaller models the person said "use it anyway" to).

CONNECT AND DISCONNECT are about clark's use of the command, never the sign-in. clark can't sign a person in, and it must not sign them out: the same
sign-in serves their other work. Connect checks the sign-in and says what to do when there is none. Disconnect stops clark using it, ends a question
already running on it, and says the sign-in stays. Claude counts as connected from the start when the person is signed in, as it did before this card
existed. ChatGPT is off until the person connects it: what they ask would go to a second company, so that is their choice to make.

THE MODEL (FR-65). The list shows connected providers only, with each one's recommended model marked. The model chosen decides the provider. With none
chosen: Claude's recommended model when Claude is connected, otherwise ChatGPT's. A smaller model asks first (409 `weaker`); the person's "use it anyway"
(`accept: true`) is remembered. clark never moves to another provider by itself.

Every answer is (status, {ok, ...}); a refusal has a stable `code` and a plain `message`, and never repeats what it was given. The log holds the provider
and what happened, nothing else.
"""
import logging
import threading
import time

from clark import ai_codex, ai_providers, ask, ask_claude, ask_words, fix_offered, platform, readiness, ready_splash, settings

LOG = logging.getLogger("clark.ai_connect")
CLAUDE, CHATGPT = ask_claude.PROVIDER, ai_codex.PROVIDER
RECOMMENDED = {CLAUDE: "sonnet", CHATGPT: ai_codex.RECOMMENDED}     # the owner, 04-11-2026: the default for Claude is always Sonnet; ChatGPT's is the one that compares with it
SMALLER = ("haiku", *ai_codex.SMALLER)              # ask first; the others are simply offered
LABELS = {**{m: f"Claude {ask_claude.MODEL_NAMES[m]}" for m in ask_claude.MODELS}, **ai_codex.MODEL_NAMES}
SPLASH_AT = ("first_start", "start", "upgrade", "stopped_working")     # row 1626: the runs the splash covers the window for (Check again, doctor and the Docker script have their own screen)
RUNS_AT = ("first_start", "start", "upgrade", "check_again", "stopped_working", "doctor", "docker_diagnose")     # row 1626: where the readiness check runs; not on the published page, not in a quick-look window, not while asking is off
OFF_WORDS = "Nothing is connected in Settings. Connect Claude or ChatGPT there to use this."
CARD_INTRO = ("Connect Claude or ChatGPT for ask clark: the passages it sends leave this computer, go to the one you choose and count against that plan. "
              "No password or key is kept.")
PROFILE_LINE = "Your profile name is sent to the model with each question."     # row 1331: shown only while a profile name is saved (no name, nothing sent)
CONNECTED = "Connected. Asking can use its models."          # row 1294 (A8): turning a model on connects it; the words are the approved ones
CONNECTED_OTHER = CONNECTED
NOT_SIGNED_IN = {CHATGPT: "ChatGPT is not signed in on this computer. Sign in to the Codex command, then turn it on again."}     # row 1294: the switch goes back off and says this; Claude says what its own check found
SIZE_LINE = "Size of one question: about {tokens:,} tokens ({chars:,} characters of passages)."      # row 1293: the live readout; the help line carries "each model has its own limit"
SIZE_HELP = ("The most that one question sends to the model, counted in tokens (about 4 characters each). A higher number reads more of a big project "
             "and costs more. Each model has its own limit and the lower one applies.")
SIZE_SAVED = "Size of one question is saved."
CHARS_PER_TOKEN = settings.ASK_SIZE_CHARS_PER_TOKEN                       # the usual rough figure for English; the page says "about"
QUESTION_CHARS = ask.BUDGET               # row 1294: the page states the size that really cuts a question (ask.BUDGET), so page and code cannot differ; 1,200,000 characters is 300,000 tokens at 4 characters each (the A8 cut), and ask.MAX_REQUEST = BUDGET + 30000 caps the whole request
TEST_QUESTION = "Reply with the one word ready."
TEST_FAILED = "{label} did not answer."
# ---- row 1492: Check again. Connected only after ONE real answered request; a failure is ONE fixed sentence with ONE next step. The words are the approved ones (NEW-WORDS).
VERIFY_LIMIT = 30.0                       # AP3: seconds for the whole Connect (the checks and the one request); a real question has 120
UNCHECKED = "Signed in, not checked yet"
STEPS = {"command": "Checking the command…", "signin": "Checking you are signed in…", "ask": "Asking for one word…"}
CHECKED = "Connected. {label} answered in {seconds} seconds. Checked {at}."
V_NOT_INSTALLED = "{label} is not installed on this computer. Install it, then press Check again."
V_NOT_SIGNED_IN = {CLAUDE: "Claude is not signed in. Open Terminal, type claude, sign in, then press Check again.",
                   CHATGPT: "ChatGPT is not signed in. Open Terminal, type codex login, sign in with ChatGPT, then press Check again."}
V_WRONG_KIND = "{label} is signed in in a way clark can't use. Sign in with your {label} subscription, then press Check again."
V_EXPIRED = "Your {label} sign-in has run out. Sign in again in Terminal, then press Check again."
V_NO_NETWORK = "{label} could not be reached. Check your internet connection, then press Check again."
V_TOO_SLOW = "{label} did not answer in 30 seconds. Press Check again."      # row 1626, ruled 30-11 23:30: the mock-up wording replaces "within 30 seconds"
V_CANCELLED = "Cancelled. {label} is not connected."
V_CHECK_SLOW = "The check took too long. Press Check again."
V_BUSY = ask_claude.BUSY                  # AP12: busy is told as busy, with the words the Ask panel already uses
V_LIMIT = {CLAUDE: ask_claude.LIMIT_REACHED, CHATGPT: ai_codex.LIMIT_REACHED}
V_UNKNOWN = TEST_FAILED
TEST_NOTHING = "Turn on Claude or ChatGPT first, then test the connection."
DISCONNECTED = "Disconnected. You're still signed in to {name} on this computer, but clark won't use it."
USING = "Asking will use {model}."
WEAKER = "{model} is smaller than the recommended model, so its answers may be less careful. Use it anyway?"
BAD = "That could not be read. Reload the page and try again."
NO_PROVIDER = "That isn't something clark can connect."
NOT_CONNECTED = "Connect it first."


REASON_CODES = ("dangling_link", "not_native", "flags_missing", "signed_out", "api_key", "slow", "expired", "no_network", "cancelled", "busy", "limit", "no_answer", "not_installed", "not_ready")
REASON_ALIASES = {'not_signed_in': 'signed_out', 'wrong_kind': 'api_key'}


def log_reason(name, code):
    """The Normal-level line for a check that did not pass: the provider and a FIXED reason code, written in the message itself (the log
    bridge shows any text argument as a length only). A code not in REASON_CODES is written as `other`; no sentence, path or output is in it."""
    code = REASON_ALIASES.get(code, code)
    if code == "other" or code not in REASON_CODES:
        LOG.info("ai: %s checked, other", name)
    elif code == "dangling_link":
        LOG.info("ai: %s checked, dangling_link", name)
    elif code == "not_native":
        LOG.info("ai: %s checked, not_native", name)
    elif code == "flags_missing":
        LOG.info("ai: %s checked, flags_missing", name)
    elif code == "signed_out":
        LOG.info("ai: %s checked, signed_out", name)
    elif code == "api_key":
        LOG.info("ai: %s checked, api_key", name)
    elif code == "slow":
        LOG.info("ai: %s checked, slow", name)
    elif code == "expired":
        LOG.info("ai: %s checked, expired", name)
    elif code == "no_network":
        LOG.info("ai: %s checked, no_network", name)
    elif code == "cancelled":
        LOG.info("ai: %s checked, cancelled", name)
    elif code == "busy":
        LOG.info("ai: %s checked, busy", name)
    elif code == "limit":
        LOG.info("ai: %s checked, limit", name)
    elif code == "no_answer":
        LOG.info("ai: %s checked, no_answer", name)
    elif code == "not_installed":
        LOG.info("ai: %s checked, not_installed", name)
    elif code == "not_ready":
        LOG.info("ai: %s checked, not_ready", name)
    else:
        LOG.info("ai: %s checked, other", name)


def log_passed_over(name, why):
    """The Debug-level line for a place the search passed over: the provider and the fixed code of the check that place failed."""
    if why == "dangling_link":
        LOG.debug("ai: %s passed over a place, dangling_link", name)
    elif why == "not_native":
        LOG.debug("ai: %s passed over a place, not_native", name)
    elif why == "flags_missing":
        LOG.debug("ai: %s passed over a place, flags_missing", name)
    else:
        LOG.debug("ai: %s passed over a place, other", name)


def log_check(name, provider):
    """The Debug-level line for a Connect that failed: which check the provider's command failed, in fixed plain words. Nothing from
    the command, the computer or the person is in it (no path, no output, no name), so one line is always one line. Written for any
    provider that says which check failed (failed_check), and for no other."""
    try:
        code = provider.failed_check()
    except Exception:  # noqa: BLE001
        return
    if code == "not_found":
        LOG.debug("ai: connect failed, the command was not found")
    elif code == "not_mac":
        LOG.debug("ai: connect failed, the command is not a Mac program")
    elif code == "owner":
        LOG.debug("ai: connect failed, the command has the wrong owner or can be changed by others")
    elif code == "unreadable":
        LOG.debug("ai: connect failed, the command could not be read")
    elif code == "version_flags":
        LOG.debug("ai: connect failed, the command's version or options are not supported")
    elif code == "untested":
        LOG.debug("ai: connect failed, the command's version has not been tested with clark")
    elif code == "no_login":
        LOG.debug("ai: connect failed, the command is not signed in with the account clark can use")
    elif code == "api_key":
        LOG.debug("ai: connect failed, the command is signed in with an API key")
    elif code == "login_unreadable":
        LOG.debug("ai: connect failed, the sign-in check gave no usable answer")
    elif code == "container":
        LOG.debug("ai: connect failed, clark is running in a container")
    elif code == "not_mac_os":
        LOG.debug("ai: connect failed, this computer is not a Mac")
    elif code == "slow":
        LOG.debug("ai: connect failed, a check took too long")
    elif code == "odd_home":
        LOG.debug("ai: connect failed, the home folder is not where macOS keeps it")
    elif code is not None:
        LOG.debug("ai: connect failed, a check did not pass")


class Pinned(ask.Provider):
    """One provider asked with one model, for the connection test: the same call a question makes, with the model clark recommends for it."""

    def __init__(self, provider, model, status=None):
        self.provider, self.model, self.known = provider, model, status

    def status(self):
        """The status already read for this check (row 1492, AP11: one status check per provider); read anew only when none was given."""
        return self.known if self.known is not None else self.provider.status()

    def ask(self, request):
        return self.provider.ask(request, self.model, prefer=True)


def fail(status, code, message):
    return status, {"ok": False, "code": code, "message": message}


class AiConnect:
    """`data_dir` holds settings.json. `claude` and `chatgpt` are the providers (ai_providers.Subscription); each one's status says whether the person is
    signed in."""

    def __init__(self, data_dir, claude, chatgpt):
        self.data_dir = data_dir
        self.owner = object()                # row 1492: the owner of the check's own requests, so Cancel and the deadline stop only those
        self.providers = {CLAUDE: claude, CHATGPT: chatgpt}
        self.lock = threading.Lock()         # a choice is read and saved as one step, so two at once can't lose one
        self.guard = threading.Lock()        # row 1492: the checks running now and what they have shown, in memory only
        self.running = {}                    # provider name -> the Event a Cancel sets
        self.steps = {}                      # provider name -> the step a running check is on
        self.checked = {}                    # provider name -> {"seconds", "at"}: the last check that was answered, since clark started; never saved
        self.lines = {}                      # row 1626: provider name -> the 5 lines of the last check's report
        self.codes = {}                      # row 1626 (AP12): provider name -> the FIXED reason code of the last check ("ok" when it passed); never text, never saved
        self.reports = {}                    # row 1626: provider name -> the copy text of the last check's report, since clark started; never saved
        self.splash = ready_splash.Splash()  # row 1626: what the splash shows while a start run goes on, and the one card a failure leaves
        self._apply_place()

    def readiness_codes(self):
        """Row 1626 (AP12): [(provider name, fixed code)] of the last readiness check, one per provider that was checked, in the order of self.providers. Codes only."""
        return [(n, REASON_ALIASES.get(self.codes[n], self.codes[n])) for n in self.providers if n in self.codes]

    def provider_of(self, model):
        return next((name for name, p in self.providers.items() if model in p.models()), None)

    def is_on(self, name, saved=None):
        saved = settings.ai_read(self.data_dir) if saved is None else saved
        return saved["chatgpt_on"] if name == CHATGPT else not saved["claude_off"]

    # ----- what the provider chain reads, for every question -----
    def pick(self):
        """(provider, model, prefer) for the next question, or None when nothing is connected. `prefer`: the model is only the default."""
        saved = settings.ai_read(self.data_dir)
        owner = self.provider_of(saved["model"])
        ok = saved["model"] not in SMALLER or saved["model"] in saved["accepted"]     # a smaller model nobody said yes to (a hand-edited file) isn't a choice
        if owner is not None and ok and self.is_on(owner, saved):
            return self.providers[owner], saved["model"], False
        for name in (CLAUDE, CHATGPT):
            if self.is_on(name, saved):
                return self.providers[name], RECOMMENDED[name], True
        return None

    # ----- the card -----
    def view(self, message=""):
        saved = settings.ai_read(self.data_dir)
        tiles, models = {}, []
        for name, provider in self.providers.items():
            st = ask.answer_status(provider)
            connected = st["connected"] and self.is_on(name, saved)
            if not st["connected"]:
                self.checked.pop(name, None)           # row 1492: signed out, so its last check no longer stands (signing in again reads "not checked yet")
            done = self.checked.get(name) if connected else None
            tiles[name] = {"connected": connected, "signed_in": st["connected"], "why": "" if st["connected"] else st["why"],
                           "checked": done is not None, "checked_line": CHECKED.format(label=provider.label, **done) if done else "", "report": self.reports.get(name, "")}
            if connected:
                models += [{"id": m, "label": LABELS[m], "provider": name, "recommended": m == RECOMMENDED[name]} for m in provider.models()]
        tokens = settings.ask_size(self.data_dir)
        offered = [m["id"] for m in models]
        picked = self.pick()
        model = picked[1] if picked is not None and picked[1] in offered else (offered[0] if offered else "")
        return {"ok": True, **tiles, "model": model, "models": models, "active": picked[0].label if picked is not None else "", "intro": CARD_INTRO, "profile_line": PROFILE_LINE if settings.profile(self.data_dir)["name"] else "", "size": SIZE_LINE.format(tokens=tokens, chars=tokens * CHARS_PER_TOKEN), "size_value": tokens, "size_default": settings.ASK_SIZE_DEFAULT,
                "size_range": list(settings.ASK_SIZE_RANGE), "size_step": settings.ASK_SIZE_STEP, "size_help": SIZE_HELP, "message": message, "docker": platform.container_mode(),
                "places": self._found_places(), "chosen": saved["claude_place"]}

    def get(self, *_ignored):
        return 200, self.view()

    @staticmethod
    def named(body):
        return body["provider"] if isinstance(body, dict) and set(body) == {"provider"} and isinstance(body["provider"], str) else None

    def connect(self, body):
        name = self.named(body)
        if name is None:
            return fail(400, "bad_request", BAD)
        if name not in self.providers:
            return fail(400, "no_provider", NO_PROVIDER)
        st = ask.answer_status(self.providers[name])
        if not st["connected"]:
            log_check(name, self.providers[name])
            return fail(409, "not_signed_in", NOT_SIGNED_IN[name] if name in NOT_SIGNED_IN and self.failed_code(self.providers[name]) in ("no_login", None) and st["why"] != platform.needs_mac_words() else st["why"])     # row 1492 (AP5): a check that is not "not signed in" keeps its own sentence
        return self._turn_on(name)

    def _turn_on(self, name):
        with self.lock:
            saved = settings.ai_read(self.data_dir)
            before = self.pick()
            changes = {"claude_off": False} if name == CLAUDE else {"chatgpt_on": True}
            alone = before is None or not ask.answer_status(before[0])["connected"]     # nothing else can answer: this one does, without a second step
            if alone and self.provider_of(saved["model"]) != name:
                changes["model"] = RECOMMENDED[name]
            words = CONNECTED.format(model=LABELS[changes["model"]]) if "model" in changes else (
                CONNECTED.format(model=LABELS[before[1]]) if before[0] is self.providers[name] else CONNECTED_OTHER)
            return self._save(changes, words, f"{name} connected")

    @staticmethod
    def failed_code(provider):
        try:
            return provider.failed_check()
        except Exception:  # noqa: BLE001
            return None

    def disconnect(self, body):
        name = self.named(body)
        if name is None:
            return fail(400, "bad_request", BAD)
        if name not in self.providers:
            return fail(400, "no_provider", NO_PROVIDER)
        with self.lock:
            changes = {"claude_off": True} if name == CLAUDE else {"chatgpt_on": False}
            if self.provider_of(settings.ai_read(self.data_dir)["model"]) == name:
                changes["model"] = ""                # a model of this provider goes with it, so nothing moves back without being chosen
            got = self._save(changes, DISCONNECTED.format(name=self.providers[name].label), f"{name} disconnected")
        if got[0] == 200:
            self.providers[name].stop()              # a question running on it ends: Disconnect means now
            self.checked.pop(name, None)             # row 1492: turned off, so its last check no longer stands
        return got

    def choose(self, body):
        if not isinstance(body, dict) or "model" not in body or not set(body) <= {"model", "accept"} or body.get("accept", True) is not True:
            return fail(400, "bad_request", BAD)
        model = body["model"]
        owner = self.provider_of(model) if isinstance(model, str) else None
        if owner is None:
            return fail(400, "bad_model", ask_claude.MODEL_REFUSED)
        if not self.view()[owner]["connected"]:
            return fail(409, "not_connected", NOT_CONNECTED)
        with self.lock:
            accepted = settings.ai_read(self.data_dir)["accepted"]
            changes = {"model": model}
            if model in SMALLER and model not in accepted:
                if "accept" not in body:
                    return fail(409, "weaker", WEAKER.format(model=LABELS[model]))
                changes["accepted"] = sorted({*accepted, model})
            return self._save(changes, USING.format(model=LABELS[model]), "model chosen")

    def size(self, body):
        """POST /api/providers/size {size}: Size of one question in tokens, a whole number from 10,000 to 500,000. Anything else is refused in the
        approved sentence and the saved value stays (never clamped)."""
        value = body.get("size") if isinstance(body, dict) and set(body) == {"size"} else None
        if not (isinstance(value, int) and not isinstance(value, bool) and settings.ASK_SIZE_RANGE[0] <= value <= settings.ASK_SIZE_RANGE[1]):
            return fail(400, "bad_size", settings.ASK_SIZE_BAD)
        with self.lock:
            return self._save({"size": value}, SIZE_SAVED, "size saved")

    def test(self, body, clock=time.monotonic):
        """Test the connection (row 1294, A8): one short question to each model that is on, and how long each took. It asks the model clark would use
        for that provider and keeps nothing: no question, answer or key is stored or logged. Only the log line says which provider answered."""
        if not isinstance(body, dict) or body:
            return fail(400, "bad_request", BAD)
        results = []
        saved = settings.ai_read(self.data_dir)
        for name, provider in self.providers.items():
            st = ask.answer_status(provider)             # row 1492 (AP11): ONE status check per provider; the question below uses it
            if not (st["connected"] and self.is_on(name, saved)):
                continue
            started = clock()
            got = ask.ask_provider(Pinned(provider, RECOMMENDED[name], st), ask.Request(text=TEST_QUESTION, question=""))
            took = round(clock() - started, 1)
            answered = isinstance(got, ask.Reply)
            LOG.info("ai: %s tested, %s", name, "answered" if answered else "no answer")
            results.append({"provider": name, "label": provider.label, "answered": answered, "seconds": took,
                            "message": "" if answered else (got.message if isinstance(got, ask.Failure) else TEST_FAILED.format(label=provider.label))})
        if not results:
            return fail(409, "nothing_on", TEST_NOTHING)
        return 200, {"ok": True, "results": results}

    # ----- row 1492: Check again -----
    def progress(self, *_ignored):
        """GET /api/providers/progress: the step each running check is on, so the tile can show the steps with their words. Nothing else."""
        with self.guard:
            return 200, {"ok": True, "steps": dict(self.steps)}

    def cancel(self, body):
        """POST /api/providers/cancel {provider}: ends that provider's running check (and the one request in it). The answer to the check itself says "Cancelled"."""
        name = self.named(body)
        if name is None:
            return fail(400, "bad_request", BAD)
        if name not in self.providers:
            return fail(400, "no_provider", NO_PROVIDER)
        with self.guard:
            event = self.running.get(name)
        if event is not None:
            event.set()
            self.providers[name].stop(self.owner)    # only the check's own request: a question running on it is not ended
        return 200, {"ok": True}

    def reason(self, name, provider, st):
        """(code, the one fixed sentence) for a status that is not signed in. Kinds clark has no sentence for (a version not tested, an odd home folder, a command that is not native) keep their own."""
        label, code = provider.label, self.failed_code(provider)
        if code == "not_found":
            return "not_installed", V_NOT_INSTALLED.format(label=label)
        if code == "api_key" or (code == "no_login" and name == CLAUDE and st["why"].startswith(ask_claude.OTHER_LOGIN)):
            return "wrong_kind", V_WRONG_KIND.format(label=label)
        if code == "no_login":
            return "not_signed_in", V_NOT_SIGNED_IN[name]
        if code == "slow":
            return "slow", V_CHECK_SLOW
        return "not_ready", st["why"]

    def refusal(self, name, provider, got, event):
        """(code, sentence) for a request that was not answered."""
        label = provider.label
        message = got.message if isinstance(got, ask.Failure) else ""
        why = getattr(got, "reason", "")
        if event.is_set() or message == ask.STOPPED:
            return "cancelled", V_CANCELLED.format(label=label)
        if message.startswith(V_BUSY):
            return "busy", V_BUSY
        if isinstance(got, ask_claude.LimitReached) or message.startswith(V_LIMIT[name]):
            return "limit", V_LIMIT[name]
        if why == "expired":
            return "expired", V_EXPIRED.format(label=label)
        if why == "network":
            return "no_network", V_NO_NETWORK.format(label=label)
        if why == "slow" or message in (ask_claude.TOO_SLOW, ai_codex.TOO_SLOW):
            return "slow", V_TOO_SLOW.format(label=label)
        return "no_answer", V_UNKNOWN.format(label=label)

    def step(self, name, step):
        with self.guard:
            self.steps[name] = step
        self.splash.step(step)

    def check(self, name, provider, event, out):
        """The work of one check, in its own thread so the whole Connect has one deadline: the command, the sign-in, then ONE small request. Fills `out`."""
        command = getattr(getattr(provider, "command", None), "command", None)
        if callable(command):
            self.step(name, "command")
            path, _why = command()
            out["passed_over"] = list(getattr(provider.command, "passed_over", []) or [])
            if path is None:
                out["fail"] = self.reason(name, provider, {"why": _why})
                return
            out["found"] = str(path)
            self.splash.step("safe")                      # row 1626: the search checks the place, owner, version and flags in one go; the splash shows it as its own step
        else:
            out["found"] = provider.label                 # a provider with no command to find (a fake): nothing to name
        if event.is_set() or out.get("abandoned"):
            return
        self.step(name, "signin")
        st = ask.answer_status(provider)                 # one status check
        if not st["connected"]:
            out["fail"] = self.reason(name, provider, st)
            out["sign"] = (False, out["fail"][1])
            return
        out["sign"] = (True, "")
        if event.is_set() or out.get("abandoned"):
            return
        self.step(name, "ask")
        started = time.monotonic()
        got = ask.ask_provider(Pinned(provider, RECOMMENDED[name], st), ask.Request(text=TEST_QUESTION, question="", cancel=event, owner=self.owner))
        out["seconds"] = round(time.monotonic() - started, 1)
        if isinstance(got, ask.Reply):
            out["answered"] = True
            out["request"] = (True, f"{provider.label} answered in {out['seconds']} seconds.")
        else:
            out["fail"] = self.refusal(name, provider, got, event)
            out["request"] = (False, out["fail"][1])

    def verify(self, body, limit=None):
        """POST /api/providers/verify {provider}: Connected is shown only after ONE real small request was answered with the sign-in (AP1). Turning a provider on is saved only
        after that answer. One deadline for the whole check (AP3). A failure is one fixed sentence (AP4). Nothing of the question or the answer is kept or logged (AP13)."""
        limit = VERIFY_LIMIT if limit is None else limit
        name = self.named(body)
        if name is None:
            return fail(400, "bad_request", BAD)
        if name not in self.providers:
            return fail(400, "no_provider", NO_PROVIDER)
        if platform.container_mode():
            return fail(409, "docker", ask_words.DOCKER)
        provider = self.providers[name]
        with self.guard:
            if name in self.running:
                return fail(409, "busy", V_BUSY)
            event = self.running[name] = threading.Event()
        out, done = {}, threading.Event()

        def work():
            try:
                self.check(name, provider, event, out)
            except Exception:  # noqa: BLE001  nothing of what failed is kept
                out["fail"] = ("no_answer", V_UNKNOWN.format(label=provider.label))
            finally:
                done.set()
        threading.Thread(target=work, daemon=True).start()
        finished = done.wait(limit)
        with self.guard:
            if not finished:
                out["abandoned"] = True
            self.running.pop(name, None)
            self.steps.pop(name, None)
        if not finished:
            provider.stop(self.owner)                    # the check's own request ends (not a question running on it): the check has had its time
            code, words = ("cancelled", V_CANCELLED.format(label=provider.label)) if event.is_set() else ("slow", V_TOO_SLOW.format(label=provider.label))
        elif event.is_set() and "answered" not in out:
            code, words = "cancelled", V_CANCELLED.format(label=provider.label)
        elif "fail" in out:
            code, words = out["fail"]
        else:
            code = None
        lines = readiness.build(provider.label, out.get("found"), out.get("passed_over", []), out.get("sign", (False, words if code else "")), out.get("request"), not platform.container_mode())
        self.lines[name] = lines
        self.reports[name] = readiness.copy_text(lines)
        self.codes[name] = "ok" if code is None else (code if REASON_ALIASES.get(code, code) in REASON_CODES else "other")
        places = tuple(getattr(getattr(provider, "command", None), "places", ()) or ())
        lacking = getattr(getattr(provider, "command", None), "flag_lacking", None) or {}
        flag = next((lacking[p] for p, why in out.get("passed_over", []) if why == "flags_missing" and p in lacking), "")
        fix = fix_offered.offer(provider.label, name, code, out.get("found"), out.get("passed_over", []), places, missing_flag=flag)
        self.splash.result(name, provider.label, code, words if code else "", out.get("found"), self.reports[name], fix)
        if code is None:
            self._remember_pass()
        for _place, why in out.get("passed_over", []):
            log_passed_over(name, why)
        if code is not None:
            log_reason(name, code)
            status, body = fail(409, code, words)
            return status, {**body, "report": self.reports[name]}
        self.checked[name] = {"seconds": out["seconds"], "at": time.strftime("%H:%M")}
        LOG.info("ai: %s checked, answered", name)
        return self._turn_on(name)

    def _remember_pass(self):
        """Row 2289: a passed check is kept in settings.json (ai_ready_passed) so a later start, also after clark restarts, shows the strip. Only a pass counts; a failure writes nothing."""
        try:
            if not settings.ai_read(self.data_dir)["ready_passed"]:
                settings.ai_write(self.data_dir, {"ready_passed": True})
        except (OSError, ValueError):
            LOG.info("ai: the readiness pass could not be kept")

    def start_check(self, where, asking_on=True):
        """Row 1626: the readiness check of the provider asking uses, with its one small request, at `where` (RUNS_AT). The 5 lines of its report, or None when it does not
        run here (another place, asking off, nothing on). In Docker no check runs and the one Mac-only line shows."""
        if where not in RUNS_AT or not asking_on:
            return None
        if platform.container_mode():
            return [readiness.Line(readiness.TITLES[4], False, platform.needs_mac_words())]
        picked = self.pick()
        name = next((n for n, p in self.providers.items() if picked is not None and p is picked[0]), None)
        if name is None:
            return None
        if where in SPLASH_AT:
            self.splash.begin(self.providers[name].label, settings.ai_read(self.data_dir)["ready_passed"])      # row 2289: a check passed before = the strip
        try:
            self.verify({"provider": name})
        finally:
            self.splash.finish(False)                     # a run that ended without an answer (busy, an error) is over; a finished one is left as it is
        return self.lines.get(name)

    def ready(self, *_ignored):
        """GET /api/providers/ready (row 1626): what the splash and the failure card show now (ready_splash.Splash.view). Reads memory only; never waits for a check."""
        return 200, {"ok": True, **self.splash.view(), "places": self._found_places(), "chosen": settings.ai_read(self.data_dir)["claude_place"]}

    # ----- row 1626 (AP8, AP10): the optional removal of a broken shortcut, and the choice of one Claude among several -----
    def _command(self):
        return getattr(self.providers[CLAUDE], "command", None)

    def _found_places(self):
        """The Claudes found now, for the picker: [{"pattern", "version", "label"}]. Looks only (no command is run); more than one makes a picker."""
        command = self._command()
        places = getattr(command, "places", None)
        if not places:
            return []
        try:
            found = [(str(real), None) for _place, real, _code in ask_claude.candidates(places, getattr(command, "roots", None)) if real is not None]
        except OSError:
            return []
        return fix_offered.listing(found)

    def _apply_place(self):
        """The chosen place pattern, read from settings at start, is tried first (it passes the same native checks as any place)."""
        command, chosen = self._command(), settings.ai_read(self.data_dir)["claude_place"]
        places = getattr(command, "places", None)
        if places is not None and chosen.startswith(("/", "~/")) and ".." not in chosen:
            command.places = (chosen, *[p for p in places if p != chosen])

    def choose_place(self, body):
        """POST /api/providers/place {provider: "claude", pattern}: only a pattern the search itself found now is accepted, and it is kept as the pattern (no version folder)."""
        pattern = body.get("pattern") if isinstance(body, dict) else None
        if not isinstance(pattern, str) or pattern not in [e["pattern"] for e in self._found_places()]:
            return fail(400, "bad_request", BAD)
        status, answer = self._save({"claude_place": pattern}, "", "claude place chosen")
        if status == 200:
            self._apply_place()
        return status, answer

    def remove_link(self, body):
        """POST /api/providers/place {provider: "claude", action: "remove", place, confirm}: removes one broken shortcut among the fixed places, only after the person's click."""
        place = body.get("place") if isinstance(body, dict) else None
        result, words = fix_offered.remove_broken(place, getattr(self._command(), "places", ()), body.get("confirm") is True)
        return (200, {"ok": True, "result": result, "message": words}) if result in ("removed", "asks") else fail(400, "refused", words)

    def place(self, body):
        if not isinstance(body, dict) or body.get("provider") != CLAUDE or body.get("action") not in ("choose", "remove"):
            return fail(400, "bad_request", BAD)
        return self.choose_place(body) if body["action"] == "choose" else self.remove_link(body)

    def _save(self, changes, message, what):
        try:
            settings.ai_write(self.data_dir, changes)
        except (ValueError, OSError):
            return fail(409, "unreadable", settings.AI_UNREADABLE)
        LOG.info("ai: %s", what)
        return 200, self.view(message)


def chain(data_dir, claude=None, chatgpt=None):
    """(AiConnect, the provider ask clark uses): both subscriptions, with the choice in Settings › AI applied to every question."""
    claude = claude if claude is not None else ai_providers.ClaudeSubscription()
    chatgpt = chatgpt if chatgpt is not None else ai_providers.ChatGPTSubscription()
    connect = AiConnect(data_dir, claude, chatgpt)
    return connect, ai_providers.Chosen((claude, chatgpt), connect.pick, OFF_WORDS)
