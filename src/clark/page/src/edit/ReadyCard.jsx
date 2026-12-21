// Row 1626 (AP15, AP8 to AP10): the one card a failed readiness check leaves (row 2397: one banner under the top bar, ReadyBanner below). The reason and the one action
// are the server's words (fix_offered.py); a change from the last good check is named in words. A pass leaves nothing, except in Settings: a broken shortcut that needs no
// action is said once there, with an optional removal that asks first, and several Claudes found make a picker. Classic only. Check again is the check of Settings (one real small request).
// Row 2397 (views 4 to 6 of the accepted mock-up): the card is the mock-up's tinted banner (red for a failure, amber for the shortcut that needs no action) with a primary Check again
// and Copy the report (the same words, handler and report as the Claude tile of Settings); the 30 second failure carries the mock-up's title and body.
import { useState } from "preact/hooks";
import { classicTheme } from "../components/Contents.jsx";
import { ready, loadReady } from "./readyStore.js";
import { aiVerifySend, aiPlaceSend } from "./publishApi.js";

const copy = (text) => { try { navigator.clipboard.writeText(text).catch(() => {}); } catch (e) { /* no clipboard here: nothing is copied */ } };

export const COPY_REPORT_LABEL = "Copy the report";      // row 1626, the words of the ticket (the same label as the Claude tile of Settings)
export const NO_ACTION_LINE = "No action needed.";     // row 2397, view 4
export const SLOW_BODY = "Everything carried on without it. Your report and work items are not affected.";      // row 2397, view 6 (the mock-up's words)

const SLOW_TITLE = (card) => `${labelOf(card)} did not answer in 30 seconds`;
const labelOf = (card) => { const m = /^ask clark cannot use (.+) yet$/.exec(card.title || ""); return m ? m[1] : "Claude"; };

function Action({ card, fix }) {
  const [said, setSaid] = useState("");
  const action = fix && fix.action;
  if (!action || action.kind !== "copy") return null;
  return <button type="button" class="btn sm" data-ready-copy onClick={() => { copy(action.text); setSaid("Copied."); }}>{said || action.label}</button>;
}

function Again({ card }) {
  return <button type="button" class="btn sm pri" data-ready-again onClick={async () => { await aiVerifySend(card.provider); loadReady(); }}>{card.action}</button>;
}

function Report({ card }) {
  const [said, setSaid] = useState("");
  if (typeof card.report !== "string" || !card.report) return null;
  return <button type="button" class="btn sm" data-ready-report onClick={() => { copy(card.report); setSaid("Copied."); }}>{said || COPY_REPORT_LABEL}</button>;
}

const NOTE_TITLE = "Claude is working, one thing to know";

function Note({ note }) {
  const [asking, setAsking] = useState("");
  const [done, setDone] = useState(false);
  if (done || !note) return null;
  const opt = note.optional;
  const ask = async () => { const r = await aiPlaceSend({ action: "remove", place: opt.place, confirm: false }); setAsking(r.body && r.body.message ? r.body.message : "Remove the broken shortcut?"); };
  const remove = async () => { await aiPlaceSend({ action: "remove", place: opt.place, confirm: true }); setDone(true); loadReady(); };
  return (
    <section class="ready-card ready-note-card ready-warn" data-ready-note aria-label="Shortcut">
      <h3>{NOTE_TITLE}</h3>
      <p>{note.reason} {NO_ACTION_LINE}</p>
      {opt && !asking ? <p class="ready-actions"><button type="button" class="btn sm" data-ready-remove onClick={ask}>{opt.label}</button></p> : null}
      {asking ? <p class="ready-actions" data-ready-sure>{asking} <button type="button" class="btn sm" data-ready-remove-yes onClick={remove}>Remove</button> <button type="button" class="btn sm" onClick={() => setAsking("")}>Keep it</button></p> : null}
    </section>
  );
}

function Picker({ places, chosen }) {
  if (!places || places.length < 2) return null;
  const now = chosen || places[0].pattern;
  const pick = async (pattern) => { if (pattern === now) return; await aiPlaceSend({ action: "choose", pattern }); loadReady(); };
  return (
    <div class="ready-picker" role="radiogroup" aria-labelledby="ready-picker-label" data-ready-picker>
      <span id="ready-picker-label" class="ready-picker-label">Claude used by ask clark</span>
      {places.map((p) => <button type="button" role="radio" class="btn sm" key={p.pattern} data-pattern={p.pattern} aria-checked={p.pattern === now ? "true" : "false"} onClick={() => pick(p.pattern)}>{p.label}</button>)}
    </div>
  );
}

// Row 2397 (AP1): the failure card and the shortcut note are one banner the width of the page, directly under the top bar (App.jsx mounts it beside the strip), not a card inside ask clark
// or Settings. The note (a pass with a word to say) shows while Settings is open, as before; the picker of several Claudes stays in Settings, ask clark (ReadyCard).
export function ReadyBanner({ settings }) {
  const v = ready.value, card = v && v.card;
  if (!classicTheme() || !v) return null;
  const fix = card && card.fix && card.fix.case !== "none" ? card.fix : null;
  const slow = !!(fix && fix.case === "request_failed" && fix.class === "slow");      // the 30 second limit (view 6)
  return card ? (
    <section class="ready-card ready-bad" data-ready-card data-where="page" aria-label={slow ? SLOW_TITLE(card) : card.title}>
      <h3>{slow ? SLOW_TITLE(card) : card.title}</h3>
      <p>{slow ? SLOW_BODY : fix ? fix.reason : card.reason}</p>
      {card.change ? <p class="ready-change" data-ready-change>{card.change}</p> : null}
      <p class="ready-actions"><Action card={card} fix={fix} /><Again card={card} /><Report card={card} /></p>
    </section>
  ) : settings ? <Note note={v.note} /> : null;
}

export function ReadyCard({ where }) {
  const v = ready.value;
  if (!classicTheme() || !v) return null;
  return where === "settings" ? <Picker places={v.places} chosen={v.chosen} /> : null;
}
