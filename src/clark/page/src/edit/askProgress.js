// Row 1419 (slice 1, Classic only): the ticked list of an ask. The server says which of clark's own four stages are done; the page never ticks one on its own.
// Pure functions and one poller, so the page tests run the real code under node.
import { named, STEP_START, STEP_READING, STEP_WRITING, STEP_CHECKING, STEP_USING, READING_TOOLS, STAGE_PASSAGES, STAGE_FOLDERS, STAGE_SENDING, STAGE_CHECKING, STATE_WAITING, STATE_WORKING, STATE_DONE } from "./askWords.js";

export const STAGES = ["passages", "folders", "sending", "checking"];
export const SHOW_MS = 1000;     // a stage is shown in progress only after it has been the one being worked on for about a second (ruled 24-11 00:28)
export const POLL_MS = 500;

const nameOf = (id, count, who) => (id === "passages" ? STAGE_PASSAGES(count) : id === "folders" ? STAGE_FOLDERS : id === "sending" ? named(STAGE_SENDING, who) : STAGE_CHECKING);

/** The four lines of the list. `done` is the server's list ([{stage, count?}]); `sinceMs` is how long the stage now being worked on has been the one. A stage is done
 *  only when the server listed it; the next one is in progress only after SHOW_MS (a quicker one goes from waiting straight to done, no flicker); the rest wait. */
export function view(done, sinceMs, who) {
  const got = new Map((Array.isArray(done) ? done : []).filter((d) => d && STAGES.includes(d.stage)).map((d) => [d.stage, d]));
  const current = STAGES.find((id) => !got.has(id));
  // the passages line is not drawn until its count is known (ruled 01:50), so "Reading folders" shows once, as line 2; order stays the ticket's
  return STAGES.filter((id) => id !== "passages" || (got.has(id) && Number.isInteger(got.get(id).count) && got.get(id).count >= 0)).map((id) => {
    const d = got.get(id);
    const state = d ? STATE_DONE : id === current && id !== "passages" && sinceMs >= SHOW_MS ? STATE_WORKING : STATE_WAITING;
    return { id, name: nameOf(id, d && d.count, who), state };
  });
}

/** What a screen reader is told when the list changes: the name and the state word of the stage last done, or the one now in progress. */
export function announce(rows) {
  const inWork = rows.find((r) => r.state === STATE_WORKING);
  const last = [...rows].reverse().find((r) => r.state === STATE_DONE);
  const r = inWork || last;
  return r ? `${r.name}, ${r.state}` : "";
}

/** Polls `read()` (a promise of the server's list, or null) every `every` ms and hands each answer to `onList`; `stop()` ends it for good, so an answer that
 *  arrives after the stop is dropped. `timers` is a seam for tests; its defaults are wrapped, because a native timer called as a method of a plain object throws "Illegal invocation" in a browser. */
export function watch(read, onList, every = POLL_MS, timers = { setInterval: (...a) => setInterval(...a), clearInterval: (...a) => clearInterval(...a) }) {
  let ended = false;
  const id = timers.setInterval(async () => {
    if (ended) return;
    const got = await read();
    if (!ended && Array.isArray(got)) onList(got);
  }, every);
  return () => { ended = true; timers.clearInterval(id); };
}

const stepWords = (s) => {
  if (!s || typeof s !== "object") return "";
  if (s.kind === "init") return STEP_START;
  if (s.kind === "text") return STEP_WRITING;
  if (s.kind === "result") return STEP_CHECKING;
  if (s.kind === "tool" && typeof s.tool === "string" && s.tool) return READING_TOOLS.includes(s.tool) ? STEP_READING : STEP_USING(s.tool);
  return "";
};

/** Row 1745: the lines of the steps the server says the provider is on, made from those steps alone (no clock). A step is done when the next one has started,
 *  and the last one when the answer has landed (`landed`); a step the server did not report is not a line. Neighbours with the same words are one line. */
export function stepRows(steps, landed = false) {
  const names = (Array.isArray(steps) ? steps : []).map(stepWords).filter(Boolean).filter((n, i, a) => n !== a[i - 1]);
  return names.map((name, i) => ({ id: i, name, state: i < names.length - 1 || landed ? STATE_DONE : STATE_WORKING }));
}
