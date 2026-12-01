// Settings › Essentials (row 1115, S3): the first card of the long scroll and the first chip, holding the nine settings most people come for, each on the
// shared setting row (SettingRow.jsx): Your name, Alias, Appearance, Spacing, Motion, Single-key slash commands, Backups, Publishing folder, ask clark (a link to the All projects tab).
// The originals stay in their own cards. Each control here is the same control (the same state, the same save), drawn again: its ids and data hooks
// start with "ess-" so the page never holds one twice. Edit parts only (a published file has no Settings).
import { useEffect, useRef, useState } from "preact/hooks";
import { data, showSettings } from "../stores/report.js";
import { density } from "../stores/density.js";
import { motionOn, setMotion } from "../stores/motionPref.js";
import { profile, loadProfile, setProfile } from "../stores/profile.js";
import { announce } from "./aboutYouToast.js";
import { SettingRow } from "./SettingRow.jsx";
import { DENSITIES, ALIAS_WORDS, AppearancePick, KeysSwitch, pickDensity } from "./Personal.jsx";
import { CopyFolder } from "./Safety.jsx";
import { listBackups, setCopyFolder } from "./safetyApi.js";
import { LocalFolderPick } from "./ClientFolder.jsx";
import { showAskTab, ALL } from "./AskSettings.jsx";
import { announceSwitch, leaveSwitch } from "./switchToast.js";

// Your name: saved when the box is left or on Enter, as in About you; a refusal stands under the box and the box keeps what was typed.
function NameRow() {
  const [typed, setTyped] = useState(profile.value.name);
  const [said, setSaid] = useState("");
  const dirty = useRef(false), box = useRef(null);
  useEffect(() => { loadProfile(); }, []);
  useEffect(() => { if (!dirty.current) setTyped(profile.value.name); }, [profile.value.name]);
  async function save() {
    if (!dirty.current) return;
    const sent = box.current ? box.current.value : typed;      // the box as it is now, not as it was last drawn
    const r = await setProfile(sent, undefined, undefined);
    if (!r.newest) return;
    if (r.ok) {
      dirty.current = false;
      setTyped(r.name);
      setSaid("");
      announce(r, (v) => setTyped(v.name));
    } else setSaid(r.message || "");
  }
  return (
    <SettingRow id="ess-name" name="Your name" bad={said ? <small class="fld-bad" id="ess-name-bad" role="alert">{said}</small> : null}>
      <input id="ess-name" ref={box} type="text" value={typed} autocomplete="name" placeholder="Your full name" aria-invalid={said ? "true" : undefined} aria-describedby={said ? "ess-name-bad" : undefined}
        onInput={(e) => { dirty.current = true; setTyped(e.currentTarget.value); }} onBlur={save} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); save(); } }} />
    </SettingRow>
  );
}

// Alias (row 1876): one or more short names for you, comma separated ("Pat, PX"), saved as in About you's Alias box (same key, same limit); empty is fine.
function AliasRow() {
  const [typed, setTyped] = useState(profile.value.alias || "");
  const [said, setSaid] = useState("");
  const dirty = useRef(false), box = useRef(null);
  useEffect(() => { loadProfile(); }, []);
  useEffect(() => { if (!dirty.current) setTyped(profile.value.alias || ""); }, [profile.value.alias]);
  async function save() {
    if (!dirty.current) return;
    const sent = box.current ? box.current.value : typed;
    const r = await setProfile(undefined, undefined, sent);
    if (!r.newest) return;
    if (r.ok) {
      dirty.current = false;
      setTyped(r.alias || "");
      setSaid("");
      announce(r, (v) => setTyped(v.alias || ""), true);
    } else setSaid(r.message || "");
  }
  return (
    <SettingRow id="ess-alias" name={ALIAS_WORDS.label} data-ess-alias style="grid-template-columns: minmax(0, 1fr) minmax(0, 24rem)">
      <div style="width: 100%; min-width: 0">
        <input id="ess-alias" ref={box} type="text" value={typed} autocomplete="nickname" placeholder={ALIAS_WORDS.placeholder} aria-invalid={said ? "true" : undefined} aria-describedby={said ? "ess-alias-bad" : undefined}
          onInput={(e) => { dirty.current = true; setTyped(e.currentTarget.value); }} onBlur={save} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); save(); } }} />
        {said ? <small class="fld-bad" id="ess-alias-bad" role="alert" style="display: block; margin-top: var(--space-1)">{said}</small> : null}
      </div>
    </SettingRow>
  );
}

function SpacingRow() {
  return (
    <SettingRow id="ess-spacing-first" name="Spacing">
      <div class="seg" role="radiogroup" aria-label="Spacing" data-ess-density>
        {DENSITIES.map(([id, name], i) => (
          <button key={id} type="button" role="radio" id={i === 0 ? "ess-spacing-first" : undefined} data-ess-density-pick={id} aria-checked={density.value === id ? "true" : "false"} onClick={() => pickDensity(id)}>{name}</button>
        ))}
      </div>
    </SettingRow>
  );
}

// The Motion switch applies at once and says so in the same quiet toast as Spacing and Appearance ("Motion: Off."), with one Undo (item 1168).
function flipMotion() {
  const now = !motionOn.value, word = (on) => `Motion: ${on ? "On" : "Off"}.`;
  setMotion(now);
  announceSwitch(word(now), () => { setMotion(!now); return { ok: true }; }, word(!now));
}

function MotionRow() {
  return (
    <SettingRow id="ess-motion" name="Motion">
      <button type="button" id="ess-motion" class="switch" role="switch" data-ess-motion aria-checked={motionOn.value ? "true" : "false"} onClick={flipMotion}></button>
    </SettingRow>
  );
}

// Backups: the copy-folder box, with the backups' own status line as the help line (the server's words).
function BackupsRow() {
  const [list, setList] = useState(null);
  useEffect(() => {
    let live = true;
    listBackups().then((r) => { if (live && r.status === 200 && r.body && r.body.ok === true && Array.isArray(r.body.backups)) setList(r.body); });
    return () => { live = false; };
  }, []);
  if (!list) return <SettingRow id="ess-safety-copy-box" name="Backups"><span class="muted" /></SettingRow>;
  return (
    <SettingRow id="ess-safety-copy-box" name="Backups" help={list.status} helpId="ess-backups-line" data-ess-backups>
      <CopyFolder list={list} api={{ setCopyFolder }} saved={(folder) => setList((l) => ({ ...l, copy_folder: folder, copy_warning: null }))} row />
    </SettingRow>
  );
}

// Row 1294: the ask clark settings are one page with an All projects tab, so Essentials keeps no switch of its own: one row that opens that tab
// (the words are the approved A8 ones).
function AskRow() {
  function open() {
    showAskTab(ALL);
    showSettings("claude");
  }
  return (
    <SettingRow id="ess-ask" name="ask clark" help="Connections, model, folders, instructions and slash commands for every project" helpId="ess-ask-line">
      <button type="button" id="ess-ask" class="ess-link" data-ess-ask-open aria-describedby="ess-ask-line" onClick={open}>Open All projects</button>
    </SettingRow>
  );
}

export function Essentials() {
  const open = !!data.value;      // the Publishing folder is a project's setting: with no project open its row is left out, as the Publishing card is
  useEffect(() => leaveSwitch, []);
  return (
    <section class="frame setting essentials" id="essentials" aria-labelledby="essentials-h">
      <h2 id="essentials-h" tabIndex={-1}>Essentials</h2>
      <NameRow />
      <AliasRow />
      <SettingRow id="ess-appearance-first" name="Appearance"><AppearancePick pick="data-ess-theme-pick" first="ess-appearance-first" /></SettingRow>
      <SpacingRow />
      <MotionRow />
      <SettingRow id="ess-keys" name="Single-key slash commands"><KeysSwitch id="ess-keys" describedby="" data-ess-keys /></SettingRow>
      <BackupsRow />
      {open ? <SettingRow id="ess-local-folder" name="Publishing folder"><LocalFolderPick /></SettingRow> : null}
      <AskRow />
    </section>
  );
}
