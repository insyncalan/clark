// Row 2289 (follow-up of 1626, AP1 to AP6): the loading strip for later starts. When a readiness check has passed on this install before, the server says `later` and
// the check shows this small strip directly under the top bar instead of the full-window splash (ReadySplash.jsx shows only on a first start). It reads the same store, so
// it has the splash's rules: the server holds the 0.5 second no-flash rule and the 30 second limit, Skip is the same real button, the step line is one polite live region,
// and a failure leaves the one card of row 1626 (ReadyCard). ReadySplash, mounted beside it, starts the reading of the store. The page behind it is not covered or blocked. Classic only.
import { classicTheme } from "../components/Contents.jsx";
import { ready, skipped } from "./readyStore.js";
import { SKIP_LABEL } from "./ReadySplash.jsx";

export const STRIP_TITLE = "Checking Claude is ready";

export function ReadyStrip() {
  const v = ready.value;
  if (!classicTheme() || !v || !v.show || !v.later || skipped.value) return null;
  const now = v.steps.find((s) => s.state === "running") || [...v.steps].reverse().find((s) => s.state !== "todo") || v.steps[0];
  return (
    <div class="ready-strip" data-ready-strip aria-label={STRIP_TITLE}>
      <b class="ready-strip-title">{STRIP_TITLE}</b>
      <span class="ready-strip-step" data-ready-strip-step aria-live="polite" aria-atomic="true">{now ? now.label : ""}</span>
      <span class="ready-strip-bar" aria-hidden="true"><i /></span>
      {v.skip ? <button type="button" class="ready-strip-skip" data-ready-skip onClick={() => { skipped.value = true; }}>{SKIP_LABEL}</button> : null}
    </div>
  );
}
