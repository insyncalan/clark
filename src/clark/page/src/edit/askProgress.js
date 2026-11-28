// Row 1419 (slice 1, Classic only): the ticked list of an ask. The server says which of clark's own four stages are done; the page never ticks one on its own.
// Pure functions and one poller, so the page tests run the real code under node.
import { named, STAGE_PASSAGES, STAGE_FOLDERS, STAGE_SENDING, STAGE_CHECKING, STATE_WAITING, STATE_WORKING, STATE_DONE } from "./askWords.js";

export const STAGES = ["passages", "folders", "sending", "checking"];
export const SHOW_MS = 1000;     // a stage is shown in progress only after it has been the one being worked on for about a second (ruled 24-11 00:28)
export const POLL_MS = 500;

const nameOf = (id, count, who) => (id === "passages" ? STAGE_PASSAGES(count) : id === "folders" ? STAGE_FOLDERS : id === "sending" ? named(STAGE_SENDING, who) : STAGE_CHECKING);

/** The four lines of the list. `done` is the server's list ([{stage, count?}]); `sinceMs` is how long the stage now being worked on has been the one. A stage is done
 *  only when the server listed it; the next one is in progress only after SHOW_MS (a quicker one goes from waiting straight to done, no flicker); the rest wait. */
export function view(done, sinceMs, who) {
  const got = new Map((Array.isArray(done) ? done : []).filter((d) => d && STAGES.includes(d.stage)).map((d) => [d.stage, d]));
  const current = STAGES.find((id) => !got.has(id));
  return STAGES.map((id) => {
    const d = got.get(id);
    // the first stage has no count to say until the server sends it, so it stays "waiting" (ruled 01:47)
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
 *  arrives after the stop is dropped. `timers` is a seam for tests. */
export function watch(read, onList, every = POLL_MS, timers = { setInterval, clearInterval }) {
  let ended = false;
  const id = timers.setInterval(async () => {
    if (ended) return;
    const got = await read();
    if (!ended && Array.isArray(got)) onList(got);
  }, every);
  return () => { ended = true; timers.clearInterval(id); };
}
