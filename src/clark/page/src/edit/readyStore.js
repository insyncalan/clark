// Row 1626: the readiness check's splash and failure card, as the server says them (GET /api/providers/ready). One store for the splash, the card at the top of ask clark
// and the card in Settings. While a check runs it is read twice a second; once nothing runs it is not read again until something asks (Check again in Settings reads it once).
import { signal } from "@preact/signals";
import { aiReadyRead } from "./publishApi.js";

export const ready = signal(null);              // the server's view, or null until it has answered
export const skipped = signal(false);           // Skip pressed: the splash stays away for this run (the check carries on)
let timer = null, ran = false;

export async function loadReady() {
  clearTimeout(timer);
  timer = null;
  let r = null;
  try { r = await aiReadyRead(); } catch (e) { r = null; }
  const b = r && r.status === 200 && r.body && r.body.ok === true ? r.body : null;
  if (b) {
    if (ran && !b.running) skipped.value = false;
    ran = !!b.running;
    ready.value = b;
    if (b.running || b.show) timer = setTimeout(loadReady, 400);
  }
  return b;
}
