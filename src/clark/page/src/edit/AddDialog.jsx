// The Add a section box (Edit only, #96): choose a template, say where it goes, add it. Opened by the window event
// `clark:add-section` (edit/addDialog.js). It is a modal dialog: focus starts in the search box and stays inside until it closes, Esc
// closes it, and focus goes back to what opened it. Everything outside it is `inert` while it is open. Every word from the catalogue is
// a text node.
import { useEffect, useRef, useState } from "preact/hooks";
import { mode, data } from "../stores/report.js";
import { openHelp } from "../help/helpStore.js";
import { ADD_SECTION_EVENT } from "./addDialog.js";
import { inertBehind } from "./modalLayers.js";
import { addFromTemplate } from "./actions.js";
import { Icon } from "../components/Icon.jsx";
import { metricsOffered } from "../templates/figures.js";
import { classicTheme } from "../components/Contents.jsx";
import { KINDS, RECENT, MESSAGES, SKETCHES, CLASSIC_SKETCHES, list, counts, find, available, besideState, remember, fitWords, fitList, noMatch } from "../logic/templates.js";

// The template's sketch (#783, the prototype's thumbnail): shapes only, hidden from a screen reader, which hears the name and words.
function Sketch({ id, big }) {
  const b = classicTheme() ? CLASSIC_SKETCHES[id] : null;       // row 1272: Classic draws look B for the Callout, Cards keeps its sketch
  const s = b || SKETCHES[id];
  if (!s) return null;
  return <div class={`ad-sk${big ? " big" : ""}${b ? ` sk-${id}-b` : ""}`} style={s[0]} aria-hidden="true">{s[1].map((st, i) => <i key={i} style={st} />)}</div>;
}

const STORE_KEY = "clark.recentTemplates";
const readRecent = () => { try { const v = JSON.parse(localStorage.getItem(STORE_KEY) || "[]"); return Array.isArray(v) ? remember(v.filter((x) => typeof x === "string"), "") : []; } catch (e) { return []; } };
const writeRecent = (v) => { try { localStorage.setItem(STORE_KEY, JSON.stringify(v)); } catch (e) { /* no storage: the box works without it */ } };

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

// Row 1337: a live figure is promised only while a section it counts is there (as Edit offers, figures.js metricsOffered); a new project has none.
function holdsOf(t) {
  const none = t.kind === "figures" && !metricsOffered(data.value).length;
  return none ? t.holds.map((h) => (h === "Figure · live" ? "Figure · typed" : h)) : t.holds;
}

export function AddDialog() {
  const [open, setOpen] = useState(null);                           // null, or { after, opener }
  useEffect(() => {
    const on = (e) => {
      if (mode.value !== "edit") return;                              // View has no box: leave the request unclaimed
      e.preventDefault();                                             // claim it, so the sender does not say it is unavailable
      setOpen({ after: e.detail && e.detail.after !== undefined ? e.detail.after : null, opener: (e.detail && e.detail.opener) || null });
    };
    document.addEventListener(ADD_SECTION_EVENT, on);
    return () => document.removeEventListener(ADD_SECTION_EVENT, on);
  }, []);
  if (mode.value !== "edit" || !open) return null;
  return <Box key="box" after={open.after} opener={open.opener} onClose={() => setOpen(null)} />;
}

function Box({ after, opener, onClose }) {
  const sections = ((data.value && data.value.report_sections) || []).filter((s) => s.type !== "needs");      // item 1174: as the Dashboard draws them
  const [query, setQuery] = useState("");
  const [recent] = useState(readRecent);
  const [kind, setKind] = useState("all");
  const [chosen, setChosen] = useState("");
  const [beside, setBeside] = useState(false);
  const root = useRef(null), search = useRef(null);

  const shown = list({ query, kind, recent, sections });
  const n = counts({ query, recent, sections });
  const current = find(chosen) && shown.some((t) => t.id === chosen) ? find(chosen) : (shown.find(available) || shown[0] || null);
  const okBeside = besideState(sections, after, current);
  const sideOn = beside && okBeside.ok;
  const canPlace = available(current);
  // #380: the live line is in the markup EMPTY and its words are set once the box is on the page. A live region that arrives
  // already filled is usually not read out; one that is there first and then changes is.
  const sayNow = current ? `${current.name}. ${current.description}` : "";
  const [said, setSaid] = useState("");
  useEffect(() => { setSaid(sayNow); }, [sayNow]);

  // Where focus goes when the box closes: what opened it, or the handle of the section it was below.
  const giveBack = () => {
    let el = opener && opener.isConnected ? opener : null;
    if (!el && after) el = document.querySelector(`.secs > .sec[data-id="${CSS.escape(after)}"] [data-drag]`);
    if (el && el.focus) el.focus();
  };
  const close = () => { onClose(); setTimeout(giveBack, 0); };

  useEffect(() => {
    if (search.current) search.current.focus();
    return inertBehind(root.current);                               // everything outside the box is inert while it is open (modalLayers.js, #425)
  }, []);

  // A click on text that cannot take focus lands on the box itself (tabindex -1), never on the page behind; if focus still
  // falls to the page, it comes back to the box. A click on the backdrop closes the box.
  const onFocusOut = (e) => {
    if (e.relatedTarget) return;
    setTimeout(() => {
      const r = root.current;
      if (r && r.isConnected && (!document.activeElement || document.activeElement === document.body)) (search.current || r).focus();
    }, 0);
  };
  const onScrimDown = (e) => { if (e.target === e.currentTarget) close(); };

  const onKeyDown = (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); return; }
    if (e.key === "Enter" && !e.isComposing && e.target.matches && e.target.matches('input[type="search"], input[type="radio"]')) {
      e.preventDefault();                                          // Enter in the search box or on a template places it, the same as the button
      if (canPlace && root.current) root.current.requestSubmit();
      return;
    }
    if (e.key === "ArrowDown" && e.target === search.current) {
      const r = root.current && (root.current.querySelector('input[name="template"]:checked') || root.current.querySelector('input[name="template"]'));
      if (r) { e.preventDefault(); r.focus(); }
      return;
    }
    if (e.key !== "Tab" || !root.current) return;
    const all = Array.from(root.current.querySelectorAll(FOCUSABLE));
    if (!all.length) return;
    const first = all[0], last = all[all.length - 1];
    if (!root.current.contains(document.activeElement) || document.activeElement === root.current) { e.preventDefault(); (e.shiftKey ? last : first).focus(); }
    else if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };

  // Help opens over the page, so the box closes first and Help opens at the entry (Esc in Help comes back to the page).
  const help = (place) => {
    close();
    setTimeout(() => openHelp(place), 0);        // straight from the help store: the served page has no test hook (#42)
  };

  const submit = async (e) => {
    e.preventDefault();
    if (!canPlace) return;
    const id = current.id;
    onClose();
    const reply = await addFromTemplate(id, after, sideOn);
    if (reply) writeRecent(remember(recent, id)); else giveBack();   // the box is already closed: only the stored list changes
  };

  const kinds = [{ id: "all", name: "All templates" }, ...(recent.length ? [{ id: RECENT, name: "Recently used" }] : []), ...KINDS];

  return (
    <div class="ad-scrim" data-edit-only onKeyDown={onKeyDown} onPointerDown={onScrimDown}>
      <form class="ad ad-add" role="dialog" aria-modal="true" aria-labelledby="ad-title" tabindex="-1" ref={root} onSubmit={submit} onFocusOut={onFocusOut}>
        <div class="ad-head">
          <h2 id="ad-title">Add a section</h2>
          <label class="ad-q"><span class="sr">Search templates</span>
            <input ref={search} type="search" placeholder="Search templates" autocomplete="off" value={query}
              onInput={(e) => setQuery(e.currentTarget.value)} />
          </label>
          <button type="button" class="pkp-btn ad-x" data-close aria-label="Close" title="Close" onClick={close}><Icon name="x" /></button>
        </div>
        <div class="ad-main">
          <nav class="ad-kinds" aria-label="Kinds of template">
            {kinds.map((k) => (
              <button type="button" class="ad-kind" key={k.id} data-kind={k.id} aria-pressed={kind === k.id ? "true" : "false"} onClick={() => setKind(k.id)}>
                <span>{k.name}</span><span class="ad-n">{n[k.id]}</span>
              </button>
            ))}
          </nav>
          <fieldset class="ad-where">
            <legend class="ad-lbl">Where it goes</legend>
            <label><input type="radio" name="where" value="row" checked={!sideOn} onChange={() => setBeside(false)} /> On its own row</label>
            <label class={okBeside.ok ? "" : "off"}><input type="radio" name="where" value="beside" checked={sideOn} disabled={!okBeside.ok}
              aria-describedby="ad-w-why" onChange={() => setBeside(true)} /> {okBeside.ok ? `Beside “${okBeside.with}” (half width)` : "Beside the section above (half width)"}</label>
            <p class="muted ad-why" id="ad-w-why">{okBeside.ok ? "" : okBeside.message}</p>
          </fieldset>
          <fieldset class="ad-list">
            <legend class="sr">Templates</legend>
            {shown.length === 0 ? <p class="muted ad-none" role="status">{noMatch({ query, kind })}</p> : null}
            {shown.map((t) => {
              const ok = available(t);
              return (
                <label class={`ad-tpl${ok ? "" : " off"}`} key={t.id} data-template={t.id}>
                  <input type="radio" name="template" value={t.id} checked={!!current && current.id === t.id}
                    aria-disabled={ok ? undefined : "true"} aria-describedby={ok ? `ad-d-${t.id}` : `ad-d-${t.id} ad-l-${t.id}`} onChange={() => setChosen(t.id)} />
                  <Sketch id={t.id} />
                  <span class="ad-tn">{t.name}</span>
                  {/* the widths as chips (#783); a screen reader hears them once, as one phrase */}
                  <span class="ad-fit" aria-hidden="true">{fitList(t).map((f) => <em key={f}>{f}</em>)}</span>
                  <span class="sr">{fitWords(t)}</span>
                  <span class="ad-td sr" id={`ad-d-${t.id}`}>{t.description}</span>
                  {ok ? null : <span class="ad-td ad-later" id={`ad-l-${t.id}`}>{MESSAGES.later}</span>}
                </label>
              );
            })}
          </fieldset>
          {/* One live line outside the keyed preview: the preview remounts on each move (to restart its fade), and a live region
              that arrives already filled is usually not read out, so the name and description are announced from here. It is
              drawn empty first and filled by `said` after the box mounts (#380). */}
          <p class="sr-only" aria-live="polite" data-ad-say>{said}</p>
          <section class="ad-prev" aria-label="About this template" key={current ? current.id : "none"}>
            {current ? (
              <>
                <h3>{current.name}</h3>
                <Sketch id={current.id} big />
                <p>{current.description}</p>
                {current.more ? <p class="ad-more">{current.more}</p> : null}
                <p class="ad-lbl">Holds</p>
                <ul class="ad-els">{holdsOf(current).map((h, i) => <li key={i}>{h}</li>)}</ul>
                <p class="muted">{fitWords(current)}</p>
                <button type="button" class="ad-help" data-help="ref-section-templates" onClick={() => help("ref-section-templates")}>See every template explained in Help</button>
                {canPlace ? null : <p class="muted ad-later-prev" id="ad-later-prev">{MESSAGES.later}</p>}
              </>
            ) : <p class="muted">Choose a template.</p>}
          </section>
        </div>
        <div class="ad-foot">
          <span class="ad-helpbox">
            <button type="button" class="ad-help" data-help="howto-add-a-section-from-a-template" onClick={() => help("howto-add-a-section-from-a-template")}>About section templates</button>
          </span>
          <button type="button" class="pk-btn" data-cancel onClick={close}>Cancel</button>
          <button type="submit" class="pk-btn pri" data-place disabled={!canPlace} aria-describedby={canPlace ? undefined : "ad-later-prev"}>Add section</button>
        </div>
      </form>
    </div>
  );
}
