// Row 1626 (AP15, AP8 to AP10): the one card a failed readiness check leaves, at the top of ask clark and at the top of Settings, ask clark. The reason and the one action
// are the server's words (fix_offered.py); a change from the last good check is named in words. A pass leaves nothing, except in Settings: a broken shortcut that needs no
// action is said once there, with an optional removal that asks first, and several Claudes found make a picker. Classic only. Check again is the check of Settings (one real small request).
import { useState } from "preact/hooks";
import { classicTheme } from "../components/Contents.jsx";
import { ready, loadReady } from "./readyStore.js";
import { aiVerifySend, aiPlaceSend } from "./publishApi.js";

const copy = (text) => { try { navigator.clipboard.writeText(text).catch(() => {}); } catch (e) { /* no clipboard here: nothing is copied */ } };

function Action({ card, fix }) {
  const [said, setSaid] = useState("");
  const action = fix && fix.action;
  if (!action) return null;
  if (action.kind === "copy") return <button type="button" class="btn sm" data-ready-copy onClick={() => { copy(action.text); setSaid("Copied."); }}>{said || action.label}</button>;
  return <button type="button" class="btn sm" data-ready-again onClick={async () => { await aiVerifySend(card.provider); loadReady(); }}>{action.label}</button>;
}

function Note({ note }) {
  const [asking, setAsking] = useState("");
  const [done, setDone] = useState(false);
  if (done || !note) return null;
  const opt = note.optional;
  const ask = async () => { const r = await aiPlaceSend({ action: "remove", place: opt.place, confirm: false }); setAsking(r.body && r.body.message ? r.body.message : "Remove the broken shortcut?"); };
  const remove = async () => { await aiPlaceSend({ action: "remove", place: opt.place, confirm: true }); setDone(true); loadReady(); };
  return (
    <section class="ready-card ready-note-card" data-ready-note aria-label="Shortcut">
      <p>{note.reason}</p>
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

export function ReadyCard({ where }) {
  const v = ready.value, card = v && v.card;
  if (!classicTheme() || !v) return null;
  const settingsPage = where === "settings";
  const fix = card && card.fix && card.fix.case !== "none" ? card.fix : null;
  return (
    <>
      {card ? (
        <section class="ready-card" data-ready-card data-where={where} aria-label={card.title}>
          <h3>{card.title}</h3>
          <p>{fix ? fix.reason : card.reason}</p>
          {card.change ? <p class="ready-change" data-ready-change>{card.change}</p> : null}
          <p class="ready-actions"><Action card={card} fix={fix || { action: { kind: "check_again", label: card.action } }} /></p>
        </section>
      ) : null}
      {settingsPage && !card ? <Note note={v.note} /> : null}
      {settingsPage ? <Picker places={v.places} chosen={v.chosen} /> : null}
    </>
  );
}
