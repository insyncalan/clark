// Row 1626 AP19: the clock of the connection splash, with no page in it. One check, four steps. The rules (spec section 3 and the
// rulings 29-11): nothing is drawn before 0.5 s; a splash that is drawn stays at least 0.7 s after it was drawn (so the earliest
// removal is 1.2 s after the start); at 30 s the check ends as a failure with the shipped "did not answer within 30 seconds" words.
// Skip CANCELS the check (ruled 29-11): the splash goes, the timers stop, view().cancelled is true, and a later step, pass or failure is discarded: no card ever.
// The timers and the clock are handed in, so a test can run 30 s in no time.
import { DID_NOT_CONNECT, TOO_SLOW, secondsText } from "../edit/readinessWords.js";

export const SHOW_AFTER_MS = 500;
export const HOLD_MS = 700;
export const LIMIT_MS = 30000;
export const STEP_IDS = ["find", "safe", "signin", "ask"];

export function createCheck({ label, now, setTimer, clearTimer, onView, limitMs = LIMIT_MS }) {
  const t0 = now();
  const rows = STEP_IDS.map((id) => ({ id, state: "wait", seconds: "" }));
  let drawn = false, drawnAt = 0, ended = false, skipped = false, cancelled = false, card = null, at = t0, working = -1;
  const timers = [];
  const later = (ms, f) => { const h = setTimer(f, ms); timers.push(h); return h; };
  const view = () => ({ drawn: drawn && !skipped, ended, cancelled, rows: rows.map((r) => ({ ...r })), card });
  const emit = () => onView(view());
  const settle = () => { if (working >= 0 && rows[working].state === "work") { rows[working].state = "done"; rows[working].seconds = secondsText(now() - at); } };
  const finish = (reason, extra = {}) => {                           // the check is over; the splash may still be held for its 0.7 s
    if (ended) return;
    ended = true;
    timers.splice(0).forEach((h) => clearTimer(h));
    const close = () => { drawn = false; if (reason) card = { heading: DID_NOT_CONNECT(label), reason, change: extra.change || "", report: extra.report || "" }; emit(); };
    if (!drawn || skipped) { close(); return; }
    const left = drawnAt + HOLD_MS - now();
    if (left <= 0) close(); else { emit(); later(left, close); }
  };
  later(SHOW_AFTER_MS, () => { if (ended) return; drawn = true; drawnAt = now(); emit(); });
  later(limitMs, () => api.fail(TOO_SLOW(label)));
  const api = {
    view,
    step(id) {                                           // this step starts now; the one before it is done with its seconds
      const i = STEP_IDS.indexOf(id);
      if (ended || cancelled || i < 0) return;
      settle();
      for (let k = 0; k < i; k++) if (rows[k].state === "wait") rows[k].state = "done";
      rows[i].state = "work";
      working = i; at = now();
      emit();
    },
    pass() { if (ended || cancelled) return; settle(); rows.forEach((r) => { if (r.state !== "bad") r.state = "done"; }); finish(null); },
    fail(reason, extra = {}) {          // extra: change (the line from the last good check, when there is one) and report (the text Copy the report copies)
      if (ended || cancelled) return; if (working >= 0 && rows[working].state === "work") rows[working].state = "bad"; finish(String(reason), extra); },
    skip() { if (cancelled) return; cancelled = true; skipped = true; drawn = false; ended = true; timers.splice(0).forEach((h) => clearTimer(h)); emit(); },
  };
  return api;
}
