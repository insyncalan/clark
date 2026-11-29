// Row 1626 AP19, Classic only: the connection splash and the failure card (readinessStore.js holds what they show; logic/readinessCheck.js
// holds the clock). The splash is a card over the page with no dimming layer, so the page behind stays usable; it takes no focus. One polite
// region holds the four rows and Skip sits outside it. The card is the one place a failed check is told: at the top of ask clark and of
// Settings, Claude.
import { readiness, skipReadiness } from "./readinessStore.js";
import { classicTheme } from "../components/Contents.jsx";
import { Icon } from "../components/Icon.jsx";
import { CHECK_AGAIN, CHECKING_NOW, STEP_LABELS, TITLE, ONE_LINE, SKIP, COPY_REPORT } from "./readinessWords.js";

const mark = (state) => <span class="rd-mk" aria-hidden="true">{state === "done" ? <span class="pub-tick"><Icon name="check" /></span>
  : state === "work" ? <span class="spin" />
  : state === "bad" ? <span class="rd-bad"><Icon name="x" /></span>
  : <span class="rd-wait" />}</span>;

export function ReadinessSplash() {
  if (!classicTheme()) return null;                      // Cards is frozen: it has none of this
  const r = readiness.value;
  if (!r.drawn) return null;
  return (
    <div class="rd-splash" id="readiness-splash" role="group" aria-label={TITLE || undefined}>
      {TITLE ? <h2 class="rd-title">{TITLE}</h2> : null}
      <div class="rd-rows" role="status" aria-live="polite" aria-atomic="false">
        {r.rows.map((row) => (
          <div class={`rd-row ${row.state}`} data-step={row.id} key={row.id}>
            {mark(row.state)}
            <span class="rd-lbl">{STEP_LABELS[row.id]}</span>
            <span class="rd-secs">{row.state === "work" ? <span class="rd-still">{CHECKING_NOW}</span> : row.seconds}</span>
          </div>
        ))}
      </div>
      {ONE_LINE ? <p class="rd-one">{ONE_LINE}</p> : null}
      <div class="rd-foot"><button type="button" class="btn" data-splash-skip onClick={skipReadiness}>{SKIP}</button></div>
    </div>
  );
}

export function ReadinessCard({ where }) {
  if (!classicTheme()) return null;
  const r = readiness.value;
  if (!r.card) return null;
  return (
    <section class={`rd-card rd-card-${where}`} data-readiness-card={where} role="status">
      <h3 class="rd-card-h"><span class="rd-bad" aria-hidden="true"><Icon name="x" /></span>{r.card.heading}</h3>
      <p class="rd-card-why">{r.card.reason}</p>
      {r.card.change ? <p class="rd-card-chg">{r.card.change}</p> : null}
      <div class="rd-card-act"><button type="button" class="btn pri" data-readiness-again onClick={() => { if (r.retry) r.retry(); }}>{CHECK_AGAIN}</button>
        <button type="button" class="btn" data-readiness-copy onClick={() => { try { navigator.clipboard.writeText(r.card.report || r.card.reason); } catch (e) { /* no clipboard: nothing to copy to */ } }}>{COPY_REPORT}</button></div>
    </section>
  );
}
