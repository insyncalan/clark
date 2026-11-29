// Row 1626 AP19: the one connection check the page shows. startReadiness() begins a check and returns its handle (step, pass, fail, skip);
// the splash and the failure card read `readiness`. Whoever runs the check (the runs row) calls step() as each of the four steps starts
// and pass() or fail(reason) at the end; nothing here talks to the server. `retry` is what Check again on the card calls.
import { signal } from "@preact/signals";
import { createCheck } from "../logic/readinessCheck.js";

export const readiness = signal({ drawn: false, ended: false, cancelled: false, rows: [], card: null, retry: null });
export const clock = { now: () => Date.now(), setTimer: (f, ms) => setTimeout(f, ms), clearTimer: (h) => clearTimeout(h), limitMs: undefined };   // the tests swap it
let current = null;

export function startReadiness({ label, retry = null }) {
  if (current) current.skip();
  readiness.value = { drawn: false, ended: false, rows: [], card: null, retry };
  const check = createCheck({ label, now: clock.now, setTimer: clock.setTimer, clearTimer: clock.clearTimer, limitMs: clock.limitMs,
    onView: (v) => { if (current === check) readiness.value = { ...v, retry }; } });
  current = check;
  return check;
}
export const skipReadiness = () => { if (current) current.skip(); };

// The start trigger (ruled 29-11): the first picture reading in a session starts the check, once. A question that carries a picture is a picture
// reading; AskPanel calls this when it sends one. Returns the check's handle the first time and null every time after.
let started = false;
export function startOnFirstPicture(attached, { label, retry = null } = {}) {
  if (started || !Array.isArray(attached) || !attached.some((f) => f && f.kind === "picture")) return null;
  started = true;
  return startReadiness({ label: label || "Claude", retry });
}
