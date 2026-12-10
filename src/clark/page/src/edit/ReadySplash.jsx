// Row 1626 (AP13 to AP17): the splash. It covers the whole window (the accepted mock-up, ruled 30-11 23:30) while the ask clark readiness check runs, and only
// when the server says to show it: the server holds the 0.5 second no-flash rule and the 30 second limit. Classic only. Four steps, one polite live region, one Skip
// (a real button, so Tab reaches it; it is the first thing in the page after the skip link), a static indicator when motion is reduced. The rest of the page does not wait: this
// reads the server once and again only while a check runs.
import { useEffect } from "preact/hooks";
import { classicTheme } from "../components/Contents.jsx";
import { ready, skipped, loadReady } from "./readyStore.js";

export const SKIP_LABEL = "Skip";
const MARK = { done: "✓", running: "", failed: "!", todo: "" };

export function ReadySplash() {
  useEffect(() => { if (classicTheme()) loadReady(); }, []);
  const v = ready.value;
  if (!classicTheme() || !v || !v.show || v.later || skipped.value) return null;
  return (
    <div class="ready-splash" data-ready-splash role="dialog" aria-modal="false" aria-labelledby="ready-title">
      <div class="ready-panel">
        <h2 id="ready-title">{v.title}</h2>
        <p class="ready-line">{v.line}</p>
        <ol class="ready-steps" data-ready-steps aria-live="polite" aria-atomic="false">
          {v.steps.map((s) => (
            <li key={s.id} data-state={s.state}>
              <span class={s.state === "running" ? "ready-mark ready-spin" : "ready-mark"} aria-hidden="true">{MARK[s.state]}</span>
              <span class="ready-label">{s.label}{s.state === "running" ? <span class="ready-note"> ({s.note})</span> : null}</span>
              <span class="ready-time num">{s.seconds !== null && s.seconds !== undefined ? `${s.seconds.toFixed(1)} s` : ""}</span>
            </li>
          ))}
        </ol>
        <div class="ready-foot">
          <span>{v.foot}</span>
          {v.skip ? <button type="button" class="btn sm" data-ready-skip onClick={() => { skipped.value = true; }}>{SKIP_LABEL}</button> : null}
        </div>
        {skipped.value ? <p class="ready-skipped">{v.skipped_line}</p> : null}
      </div>
    </div>
  );
}
