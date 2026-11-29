"""slash_live: the live test of a slash command on the open project's work items (row 1425, part 1). Unguarded; ai_service.AiService.live
routes here (POST /api/ai/live).

WHAT GOES: the instruction the person typed and the work items they picked (one passage each), built into the request by ask.build_request,
so it passes the screens a typed question passes: the typed text by ask.check_question, each work item line by ask._secret (a line that
looks like a password or a key is left out, as ask leaves out a passage; if none is left, nothing is sent). The matched text is never echoed
or logged. Nothing else of the project goes. A work item that is not one of this project's, or is archived, is not read.

READ ONLY: the reply is read by ask.ask_provider (the canary and the claims check, as for a question), but its CHANGE lines are dropped: no
change is offered, nothing is held for Apply and nothing is written to the store. The usage count is the one write, and it is the same file
and line as a typed question (ask_usage.AskUsage.record), for an answered run only.

Every answer is (status, {ok, ...}); a refusal has a stable `code` and a plain `message` with no fault text, path or key.
"""
import logging
import re
import sqlite3
from dataclasses import replace

from clark import ask, ask_data, platform, publish

LOG = logging.getLogger("clark.ai")
FIELDS = {"project", "text", "items"}
OPTIONAL = {"sections"}          # row 1610: the ids of the report sections picked (their text, as ask_data.section_passages reads it)
ITEM_ID = re.compile(r"[A-Z][A-Z0-9]{2,6}-[A-Z]{1,3}-\d{1,6}")
BAD = "That request could not be read. Nothing was sent. Reload the page and try again."
NO_ITEMS = "Nothing was sent. None of the picked work items could be read."


def read_body(body):
    """(project, text, items, sections) or None for a body of the wrong shape. At least one work item or one section is picked."""
    if not isinstance(body, dict) or not FIELDS <= set(body) <= FIELDS | OPTIONAL or not isinstance(body["project"], str) or not isinstance(body["text"], str):
        return None
    items, sections = body["items"], body.get("sections", [])
    for picked_ids in (items, sections):
        if not isinstance(picked_ids, list) or not all(isinstance(i, str) and ITEM_ID.fullmatch(i) for i in picked_ids):
            return None
    if not items and not sections:
        return None
    return body["project"], body["text"], tuple(dict.fromkeys(items)), tuple(dict.fromkeys(sections))


def picked(passages, items):
    """One passage per picked work item that the project's data holds, in the order picked: {id: Passage}."""
    found = {}
    for p in passages:
        if p.label == ask_data.LABELS["project"]:
            continue
        for line in p.text.split("\n"):
            ref = line.split(" ", 1)[0]
            if ref in items and ref not in found:
                found[ref] = ask.Passage(p.label, line)
    return [found[i] for i in items if i in found]


def live(ai, body):
    """The live run for AiService `ai`. Returns (status, body)."""
    got = read_body(body)
    if got is None:
        return 400, ai.fail("bad_request")
    code, text, items, sections = got
    svc = ai.ask_service
    if not isinstance(code, str) or not re.fullmatch(r"[A-Z][A-Z0-9]{2,6}", code):
        return 400, ai.fail("bad_request")
    if platform.container_mode():
        return 409, ai.fail("off")
    if not svc.enabled() or svc.project_off(code):
        return 409, ai.fail("off")
    try:
        ask.check_question(text)                    # the screen comes first: no project data is read for a text that holds a secret
    except ask.AskRefused as e:
        LOG.info("live test refused: typed text length=%d", len(text))
        return 400, ai.fail("secret" if str(e) == ask.SECRET else "refused", str(e))
    state = ai.state()
    if state != "ready":
        return 409, ai.fail(state)
    with svc.lock:
        try:
            store = svc.reader()
        except (sqlite3.Error, OSError, TypeError):
            return 409, ai.fail("busy")
        try:
            row = store.read("projects", ref=code)
            if row is None or row.get("archived"):
                return 404, ai.fail("bad_request")
            try:
                data = ask_data.project_data(store, code, " ".join(items), ask.BUDGET, limit=10 ** 6) if items else None
                sdata = ask_data.section_passages(store, code, sections) if sections else None
            except publish.PublishError:
                return 404, ai.fail("bad_request")
        finally:
            store.close()
    chosen = picked(data.passages, items) if data else []
    if sdata:
        chosen += list(sdata.passages)
    left_secret = (data.secret if data else 0) + (sdata.secret if sdata else 0)
    safe = [p for p in chosen if not ask._secret(p.text)]      # a picked line that looks like a key is left out, as ask leaves out a passage
    if not safe:
        LOG.info("live test sent nothing: items=%d read=%d", len(items), len(chosen))
        return 400, ai.fail("secret", None) if len(chosen) > len(safe) or left_secret else ai.fail("bad_request", NO_ITEMS)
    try:
        request = ask.build_request(text, safe, today=data.today if data else "")
    except ask.AskRefused as e:
        return 400, ai.fail("refused", str(e))
    with ai.guard:
        if not ai.run_lock.acquire(blocking=False):
            return 409, ai.fail("busy")
        ai.stopped.clear()
    try:
        if not svc.enabled() or svc.project_off(code):         # the switch again, just before anything leaves
            return 409, ai.fail("off")
        LOG.info("live test project=%s items=%d length=%d", code, len(request.passages), len(text))
        facts = data.facts if data else {}
        reply = ask.ask_provider(ai.provider, replace(request, owner=ai.owner, cancel=ai.stopped), codes=(code,), exists=lambda ref: ref in facts,
                                 facts=lambda ref: facts.get(ref))
        stopped = ai.stopped.is_set()
    finally:
        ai.run_lock.release()
    if isinstance(reply, ask.Failure):                          # a refused or failed run adds nothing to the count
        return 200, {"ok": False, "code": "no_answer", "message": reply.message}
    svc.usage.record(code, getattr(ai.provider, "last_tokens", None), svc.today())      # as a typed question: one answered run
    if stopped:
        return 200, {"ok": False, "code": "no_answer", "message": ask.STOPPED}
    return 200, {"ok": True, "answer": reply.answer, "count": len(request.passages), "changes": []}
