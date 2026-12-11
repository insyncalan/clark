// The page's state: one signals store (as creaite's src/stores/). The view and the open project are the address, so a
// reload keeps them; the project's data comes from GET /api/data with this run's token (#33, #31's data_for).
// A published file (#39) has its data in an inline block, id="clark-data": then the page is a file (fromFile), reads that block
// and nothing else: no fetch, no token, no Settings tab, and "today" is the date it was published (as_at).
import { signal, computed, batch, effect } from "@preact/signals";
import * as route from "../router.js";
import { rowsOf, todayIso, pinToday } from "../workItems.js";
import { decode, encode, fits, hasReviewDates, setPublished, setReviewDays } from "../filters.js";
import { searchIndex } from "../clientView.js";
import { lineApi } from "./lineSlot.js";
import { ucKey } from "../logic/useCasesList.js";
import { useFileDensity } from "./density.js";
import { leaving, saved, beforeReload, trouble } from "./leave.js";
import { editorOn, tabName } from "../gantt/ganttTab.js";

export const VIEWS = route.VIEWS;
export const TITLES = { dashboard: "Dashboard", work: "Work items", milestones: "Milestones", usecases: "Use cases", get gantt() { return tabName(data.value && data.value.project); }, settings: "Settings" };   // "Use cases" in the editor and in a published file alike (#383)
/** A view's tab name: an added page is named as it was named (row 1252); the others are in TITLES. */
export const titleOf = (v) => (route.isPageView(v) ? ((data.value && data.value.added_pages || []).find((p) => p.id === v.slice(5)) || {}).name || "" : TITLES[v]);
export const addedPage = computed(() => (route.isPageView(view.value) && data.value && data.value.added_pages || []).find((p) => "page:" + p.id === view.value) || null);
export const SHORT_TITLES = {};   // a tab's name for a narrow window, where it has a shorter one; the page keeps the full name (none has one now)

// The address (router.js) holds the page, the project and the open peek, so a reload or a bookmark opens the same ones and
// Back and Forward step through them (#63). Each change of page, project or peek goes through navigate() there.
const start = route.current();

// The brand block is the server's, for the project in the address (#944, GET /?project=<code>). An address for another project than the
// one this page was served for (typed, bookmarked, or a Back) is loaded again for its own; a published file and a non-served page never are.
// What is being typed is saved first, and the page waits for it (saved, leave.js), so a title not yet left is not lost; a message with Undo
// goes with the person to the new page (the hooks in beforeReload, given by the changes store: edit only).
// The page going away for good (Back or Forward to another page load, which is what leaving a project by Back is: each project is its own
// load, and the browser steps to that load without asking this page): a field still being typed in is left, so its save starts now, and api.js
// sends it so that it outlives the page. The reply is not read by a page that has gone, so no message follows it.
addEventListener("pagehide", () => { if (published()) return; leaving.on = true; leaveField(); });
addEventListener("pageshow", () => { leaving.on = false; });
function reloadFor(s, wait = true) {
  try {
    if (published() || !s.project || !/^https?:$/.test(location.protocol) || s.project === (new URLSearchParams(location.search).get("project") || "")) return false;
    const url = "/?project=" + s.project + route.format(s);
    if (!wait) { location.replace(url); return true; }
    const since = trouble.n;
    leaveField();
    // Only a save that worked lets the page go: a refused or slow one keeps the page, its field and the problem, and the address names the open project again.
    saved(undefined, since).then((ok) => {
      if (!ok) { route.navigate(where(), { replace: true }); return; }
      try { beforeReload.forEach((f) => f()); } catch (e) {}
      location.replace(url);
    }, () => location.replace(url));
    return true;
  } catch (e) { return false; }
}
// The address names its project in the hash, which the server never sees: a page served with a brand block of its own cannot stay for another
// project, so it is replaced at once. A page served on Generic reads the project first (load() below): only a project with a brand of its own
// goes to GET /?project=<code>, and a Generic one is one load, not two (row 107: the first load was the one a slow computer's tests polled).
if (typeof document !== "undefined" && document.getElementById && document.getElementById("brand-local")) reloadFor(start, false);
export const project = signal(start.project);
export const view = signal(start.view);
export const item = signal(start.item);              // the open peek: a work item's id, or "" (the peek itself is #42)
export const ms = signal(start.ms);                  // ... or a milestone's id
export const uc = signal(start.uc);                  // the open use case's address key on the Use cases page (its reference as written, else its id), or ""
export const settingsAll = signal(false);   // row 1299 AP11: the ask clark page's leading "All projects" tab is the chosen one
export const settingsProject = signal("");   // row 1299: see chooseSettingsProject
export const settingsPage = signal(start.s || "");   // Settings: the page shown, its slug from the address ("" is Projects), row 1024
export const mv = signal(start.mv);                  // a published file's Milestones block view in the address: "cal" or "" (the Timeline); see setMsView()
const filterText = signal(start.f);                  // the Work items filters' text, opaque to the router (#64a): see setFilters()
export const f = computed(() => filterText.value);   // read-only: a component changes it only through setFilters()
export const peek = computed(() => (item.value ? { kind: "item", id: item.value } : ms.value ? { kind: "milestone", id: ms.value } : null));
// Work items' filters (filters.js) live in the address as `f` and nowhere else: the state is read from the text each time it changes,
// so a reload, Back and Forward bring the filters back with the page. The published file keeps this older bar (#69; the filter line is
// for the app only, #153): `openFilter` is which filter's box is open ("" for none).
export const filterState = computed(() => decode(f.value));
export const openFilter = signal("");
export const filterNote = signal("");                // a plain line when a filter could not be added; "" otherwise
export const refusals = signal(0);                   // counts the refusals, so a ticked box that was not kept is drawn unticked again
export const status = signal(project.value ? "loading" : "none");   // none | loading | ready | missing | failed
export const data = signal(null);
effect(() => setReviewDays(data.value && data.value.project ? data.value.project.review_after_days : undefined));   // #171: the words and rules for "not reviewed" follow the open project's own number (a file has none: 14)
export const message = signal("");
export const publication = signal(0);       // a published file: its publication number (#120), else 0; the footer reads it
export const fromFile = signal(false);       // true when the page is a published file (#39): it never edits and never asks a server
export const mode = signal("view");          // view | edit (#65): memory only, never in the database or the address, so a reload is View
export const dropAt = signal(undefined);     // Edit, while a section is dragged: what to draw (logic/placement.js indicator: { line: "before", ids } | { line: "end" } | { outline, side }), undefined for none
export const dragFrom = signal(undefined);     // Edit, while a section is dragged: its id (edit/drag.js)
export const dragList = signal(undefined);     // Edit, while a section is dragged and a place is shown: the sections as the drop would leave them, so the others make room (edit/drag.js); undefined for the page as it is
export const asAt = signal("");              // view mode: the publish date, YYYY-MM-DD; due dates and Overdue read as at this
export const rebuilt = signal("");           // item 349: the day the Dashboard is shown as at, rebuilt from the change history (YYYY-MM-DD), else "": memory only, never in the address; while set the page is read only
export const SERVED_TABS = VIEWS;   // the served page offers every view; a published file lists its own, from p.tabs
export const tabs = signal(SERVED_TABS);           // the views the tab bar offers; a published file has no Settings, and only the Use Cases it was given
// The tabs the bar offers right now. A published file lists its own (the server decides, #926); the served page adds the Gantt tab only
// when the open project's setting says so, and until a project is read it does not (a reload on #gantt opens it once the setting is known).
export const shownTabs = computed(() => {
  if (fromFile.value) return tabs.value;
  const own = tabs.value.filter((v) => v !== "gantt" || editorOn(data.value && data.value.project));
  const added = ((data.value && data.value.added_pages) || []).filter((p) => p.hidden !== 1).map((p) => "page:" + p.id);      // row 1252: after Gantt, before Settings, in the menu's order (the server sends them so)
  const at = own.indexOf("settings");
  return at < 0 ? [...own, ...added] : [...own.slice(0, at), ...added, ...own.slice(at)];
});
// The served page with the setting off (or turned off after) has no Gantt page: the address opens the first tab, as a reload of it does.
effect(() => { if (view.value === "gantt" && !fromFile.value && status.value === "ready" && !shownTabs.value.includes("gantt")) { view.value = SERVED_TABS[0]; route.navigate({ view: SERVED_TABS[0], project: project.value, item: "", ms: "", f: "" }, { replace: true }); } });
export const moves = signal(0);              // counts Back and Forward (and a typed address): a menu that is open closes on each
export const projects = signal([]);                 // [{code, name}] from GET /api/projects
export const projectsState = signal("loading");     // loading | ready | failed

export const rows = computed(() => (data.value ? rowsOf(data.value) : []));
// The published file's search words (#69): memory only, never kept anywhere. The index is read from the file's own rows, by id.
export const query = signal("");
export const found = computed(() => (data.value ? searchIndex(data.value) : {}));
export function setQuery(text) { query.value = String(text == null ? "" : text); }

// The signed-in person's name for the app's filter line: the page has no source for it yet. Read by filterCtx only.
export const me = signal("");
// The project's own lists, from the data the page already holds: workstream names in the project's order, milestones in their own order with the date each is working to.
export const filterCtx = () => {
  const d = data.value;
  return {
    today: fromFile.value && asAt.value ? asAt.value : todayIso(), me: me.value, quietReady: hasReviewDates(rows.value), archivedReady: !fromFile.value,
    workstreams: d ? (d.workstreams || []).map((w) => w.name).filter(Boolean) : [],
    milestones: d ? (d.milestones || []).map((m) => ({ name: m.name, date: m.forecast_date || m.baseline_date || "" })).filter((m) => m.name) : [],
  };
};

export const counts = computed(() => {
  const d = data.value;
  return d ? { work: d.actions.length + d.raid.length + d.decisions.length, milestones: d.milestones.length } : { work: 0, milestones: 0 };
});

let openedF = null;                                  // null: not known (a reload or a restored tab), so closing rewrites the entry

const where = () => ({ view: view.value, project: project.value, item: item.value, ms: ms.value, f: filterText.value, uc: uc.value, mv: mv.value, s: settingsPage.value });

// Draw the page from an address: the signals follow it, and a project that changed is read again. A published file has one
// project and only its own tabs: an address that names another project or a tab the file does not have (typed, or a Back to it)
// stays on the file's project and opens its first tab, as a reload of that address does.
function apply(s) {
  if (rebuilt.value && (s.project !== project.value || s.view !== "dashboard")) leaveAsAt(s.project === project.value);   // item 349: another page or project is now, not then
  if (fromFile.value) s = { ...s, project: project.value, view: tabs.value.includes(s.view) ? s.view : (tabs.value[0] || s.view), uc: s.view === "usecases" ? s.uc : "" };   // row 1111: a file keeps the use case address on its Use cases tab, no other
  if (s.view !== view.value || s.project !== project.value) { openFilter.value = ""; filterNote.value = ""; }   // a filter change keeps its box open
  batch(() => {                                          // one move: an effect (the client's kept choices) sees the page and its filters together, never a new page with the old page's filters
    view.value = s.view;
    item.value = s.item;
    ms.value = s.ms;
    uc.value = s.uc || "";
    settingsPage.value = s.s || "";
    mv.value = s.mv || "";
    filterText.value = s.f;
  });
  if (s.project !== project.value) {
    settingsProject.value = "";
    settingsData.value = null; settingsRead.value = ""; ++settingsReading;
    settingsAll.value = false;
    project.value = s.project;
    data.value = null;
    status.value = s.project ? "loading" : "none";
    load();
  } else {
    settle();
  }
}

// Whether the loaded data has a work item (`milestone` false) or a milestone with this id.
function known(d, id, milestone) {
  return !!d && (milestone ? d.milestones.some((m) => m.id === id) : [...d.actions, ...d.raid, ...d.decisions].some((r) => r.id === id));
}

// The published file's Calendar or Timeline choice, kept in the address (`mv`) so a reload brings it back; the entry is rewritten, not added.
export function setMsView(v) {
  mv.value = v === "cal" ? "cal" : "";
  route.navigate(where(), { replace: true });
}

// Move to `s` through the router and draw it. Drawn from `s` itself (made well-formed as the router makes it), not from the
// address: if the router could not set the address at all it has not moved, and the page must still change.
function go(s, options) {
  if (route.navigate(s, options)) apply(route.parse(route.format(s)));
}

// A peek whose item or milestone isn't in the project's data (deleted, mistyped, from an old link) opens the page with no
// peek: the entry is rewritten, not added.
function settle() {
  const d = data.value;
  if (!d || status.value !== "ready" || (!item.value && !ms.value)) return;
  if (item.value ? known(d, item.value, false) : known(d, ms.value, true)) return;
  item.value = "";
  ms.value = "";
  route.navigate(where(), { replace: true });
}

// Back and Forward (the trackpad swipe, the mouse buttons, the keyboard) with something still open on the page. What is being typed
// (a section's title) is kept: the field is left first, so it is saved as a click on a tab saves it, to the project it belongs to,
// before the page moves, and the message says so, with Undo. A menu or a drag closes, and nothing is chosen. The
// peek has an entry of its own (closing it is a Back), so the page redraws after this as it would anyway.
function leaveField() {
  const el = document.activeElement;
  const typing = !!el && el !== document.body && (el.isContentEditable || el.tagName === "TEXTAREA" ||
    (el.tagName === "INPUT" && /^(text|search)$/.test(el.type)));
  if (typing && typeof el.blur === "function") el.blur();
}
function leave() {
  leaveField();
  openFilter.value = "";
  dropAt.value = undefined;
  dragFrom.value = undefined;
  dragList.value = undefined;
  moves.value++;
}

let backingAt = -Infinity;                               // when a Back from closePeek was started: a second close before it lands must not step Back again; after 1.5 s it counts as lost (row 894; no timer on the open path, see test_peek OpenTime)
const backing = () => performance.now() - backingAt < 1500;
route.onPop((s) => { if (reloadFor(s)) return; backingAt = -Infinity; leave(); apply(s); });

/** Go to a page: one new entry; an open peek closes, and so do the filters (they belong to one page). */
export function show(next) {
  go({ view: next, project: project.value, item: "", ms: "", f: "" });
}

/** Settings on one of its pages (row 1024): one new entry, as any change of page is. `page` is a slug from router.SETTINGS_PAGES; the first (or none) is plain "#settings". */
export function showSettings(page) {
  go({ view: "settings", project: project.value, item: "", ms: "", f: "", s: page || "" });
}

// Row 1299 (project tabs): the project the Settings tabs have chosen. It lives only on the Settings page: choosing a tab reads nothing again and never changes the address,
// the top bar or the open project. "" means the open project. A different open project (the top bar, Back) puts the tabs back on it.
// Off until the project cards read settingsProjectNow() (the code) and settingsProjectData() (the data) and not the open project (Views.jsx project tabs; the overview's click follows it). Removed in the last step of row 1299 AP11.
// A signal: off in the served page; only the test build turns it on (testhook.js clarkPage.switchTabs), for the tests of a tab click.
export const switchTabs = signal(false);
// settingsProjectNow() is the code the project cards read and save for, settingsProjectData() their data; the open project's own data is not touched.
export const settingsProjectNow = () => settingsProject.value || project.value;
// The tab project's data (GET /api/data, as the open project's is read): { code, data }, or null while it is being read or when it could not be.
// settingsRead says which: "" (nothing to read: the tab is the open project), "loading", "failed". A tab project is never shown the open project's values.
export const settingsData = signal(null);
export const settingsRead = signal("");
let settingsReading = 0;
/** The data the project cards show: the open project's when no other tab is chosen, else the tab project's (null until it has been read). */
export function settingsProjectData() {
  if (!settingsProject.value) return data.value;
  const s = settingsData.value;
  return s && s.code === settingsProject.value ? s.data : null;
}
/** Read the tab project's data (a different project from the open one). Resolves to true when it was read, or when the tab has moved on meanwhile (nothing is wrong then). */
export async function readSettingsData(code) {
  // Equivalent mutant (RULES 24): chooseSettingsProject already sends only a non-empty code that is not the open project, so this guard is a second, unreachable check.
  if (fromFile.value || !code || code === project.value) return false;
  const mine = ++settingsReading;
  settingsRead.value = "loading";
  try {
    const r = await fetch(`/api/data?project=${encodeURIComponent(code)}`, { headers: { "X-Clark-Token": token() }, cache: "no-store" });
    const body = await r.json().catch(() => ({}));
    if (mine !== settingsReading || code !== settingsProject.value) return true;
    if (!r.ok || !body.ok || !body.data) { settingsData.value = null; settingsRead.value = "failed"; return false; }
    settingsData.value = { code, data: body.data };
    settingsRead.value = "";
    return true;
  } catch (e) {
    if (mine !== settingsReading || code !== settingsProject.value) return true;
    settingsData.value = null; settingsRead.value = "failed";
    return false;
  }
}
export function chooseSettingsProject(code) {
  if (!route.isProject(code)) return;
  settingsAll.value = false;
  const was = settingsProject.value;
  settingsProject.value = code === project.value ? "" : code;
  if (settingsProject.value !== was) { ++settingsReading; settingsData.value = null; settingsRead.value = ""; }
  if (settingsProject.value && settingsProject.value !== was) readSettingsData(code);
  if (view.value === "settings") route.retag(code);      // the address keeps the tab's project as p, this entry rewritten (AP11)
}
/** The ask clark page's leading "All projects" tab (row 1299 AP11): the page's Affects line says All projects; the address is not touched. */
export function chooseSettingsAll() { settingsAll.value = true; }

/** Open Work items with a filter state already set (an At a glance tile, #79): one new entry, as any change of page is. */
export function openWork(want) {
  // The app's filter line (installed at start-up, never in a published file) leaves out a word it cannot answer yet and keeps the line.
  const L = fromFile.value ? null : lineApi.current;
  const state = L ? L.usable(want) : want;
  if (L && project.value && fits(state)) L.remember(project.value, state);
  go({ view: "work", project: project.value, item: "", ms: "", f: fits(state) ? encode(state) : "" });
}

/** Open one use case's own page (the Use cases page, Edit's): one new entry. `id` is the use case's database id; the address carries its reference ("1.2") when that is a clean, single key, else its id. */
export function openUseCase(id) {
  const d = data.value, u = d && (d.use_cases || []).find((x) => x.id === id);
  if (!u) return;
  go({ view: "usecases", project: project.value, item: "", ms: "", f: "", uc: ucKey(d, u) });
}

/** The use case page's way back: the list, one new entry (so Back returns to the use case). */
// A use case address that names nothing (another project, a mistyped link; an archived use case is read first, by the Use cases page)
// opens the list: the entry is rewritten, not added.
export function leaveUseCase() {
  if (!uc.value) return;
  uc.value = "";
  route.navigate(where(), { replace: true });
}

export function openUseCases() {
  go({ view: "usecases", project: project.value, item: "", ms: "", f: "", uc: "" });
}

/** Open a work item's or a milestone's peek (`kind` "milestone" or "item"; left out, the project's data says which): one new entry; with a peek already open, this entry is rewritten (Previous, Next, another row). An id the loaded data doesn't have does nothing. */
export const peekEdit = signal("");      // row 1287: the item whose peek a View-mode click on a description opened in full edit; any other open clears it
export function openPeekEdit(id) { openPeek(id, "item"); peekEdit.value = id; }
export function openPeek(id, kind) {
  const d = data.value;
  peekEdit.value = "";
  if (!peek.value) openedF = filterText.value;           // the filters as they were when the peek opened: closing steps Back only if they still are
  const milestone = kind ? kind === "milestone" : known(d, id, true);
  if (d && !known(d, id, milestone)) return;               // with no data loaded there is nothing to check it against: open it
  go({ ...where(), item: milestone ? "" : id, ms: milestone ? id : "" }, { replace: !!peek.value });
}

/** True while a Back started by closePeek has not landed: the peek is as good as closed (row 891). */
export const peekClosing = () => backing();

/** Close the peek: Back if a click opened it (so no entry stays behind), else this entry is rewritten without it. A Back that
 *  goes nowhere (a restored tab whose stack is gone) falls back to the rewrite. */
export function closePeek() {
  if (!peek.value || backing()) return;
  const rewrite = () => { backingAt = -Infinity; go({ ...where(), item: "", ms: "" }, { replace: true }); };
  // Back would also take away a filter changed while the peek was open (that change rewrote this entry), so then the entry is rewritten.
  if (route.peekWasPushed() && openedF === filterText.value && route.back(rewrite)) { backingAt = performance.now(); return; }       // onPop redraws
  rewrite();
}

/** Switch project: one new entry (and any peek and the filters close), so Back returns to the earlier one. */
export function setProject(code) {
  if (!route.isProject(code)) return;
  loadProject({ view: view.value, project: code, item: "", ms: "", f: "" });
}

// A different project is a fresh page load, GET /?project=<code> (#944): the server sends that project's one brand block with the policy's
// hashes of exactly those bytes. The page is asked for first: if it cannot be had, this page stays and moves in place as before (as it does
// for the same project, or an address that cannot be set).
function loadProject(s, replace) {
  if (s.project === project.value || typeof fetch !== "function") { go(s); return; }
  const url = "/?project=" + s.project + route.format(s);
  const since = trouble.n;
  leaveField();                                            // what is being typed is saved first, in its own project, and waited for
  saved(undefined, since).then((ok) => (ok ? fetch(url, { cache: "no-store" }) : null)).then((r) => {
    if (!r) return;                                        // the save failed or ran past the wait: this page stays, as it is
    if (!r.ok) { go(s); return; }
    try { beforeReload.forEach((f) => f()); } catch (e) {}
    location[replace ? "replace" : "assign"](url);          // the auto-open replaces: Back from it leaves, it does not land on the bare address again
  }, () => go(s));
}

/** A filter change (#64a): `text` goes in the address as `f`, exactly as given (the router does not read, decode or encode it; the
 *  caller encodes it, and an untrustworthy text becomes ''). It rewrites the entry, so Back never stops on a filter. */
export function setFilters(text) {
  go({ ...where(), f: text }, { replace: true });
}

/** A filter change from the published file's bar (#69): the state is encoded (filters.js) into `f`. If it would not fit in the
 *  address, nothing changes and a plain line says why. */
export function setFilterState(next) {
  if (!fits(next)) {
    refusals.value++;
    filterNote.value = "That filter would not fit in the page's address, so it was not added. Remove another filter first.";
    return;
  }
  filterNote.value = "";
  setFilters(encode(next));
}

// Leave the open project (its data was removed, as the demo's is): the Dashboard with no project, one new entry; the Gate then says No project open.
export function leaveProject() {
  go({ view: "dashboard", project: "", item: "", ms: "", f: "" });
}

// Open a project chosen from the list: one new entry, so the address takes its code (a reload keeps it) and its data is read.
export function openProject(code) {
  setProject(code);
}

// Open a project on a given page (Settings › Projects: Open): one new entry.
export function openProjectAt(code, next) {
  if (!route.isProject(code)) return;
  loadProject({ view: next, project: code, item: "", ms: "", f: "" });
}

// The published file's data block: null when the page is the editor's, "bad" when the block is there but is not ours.
function published() {
  const el = document.getElementById("clark-data");
  if (!el) return document.documentElement.dataset.mode === "view" ? "bad" : null;
  try {
    const p = JSON.parse(el.textContent);
    return p && p.v === 1 && p.data && p.data.project && Array.isArray(p.tabs) ? p : "bad";
  } catch (e) { return "bad"; }
}

/** True when the page is a published file: it has its data in it and never waits for a server, so it never shows a loading placeholder. */
export function isFile() {
  return published() !== null;
}

/** The added pages of a published file (data.pages, row 1252) in the shape the page reads (data.added_pages): sections as text, each id without the page id the file put in front. */
function filePages(listed) {
  return (Array.isArray(listed) ? listed : []).filter((g) => g && typeof g.id === "string" && Array.isArray(g.sections)).map((g) => ({
    id: g.id, name: String(g.name || ""),
    sections: JSON.stringify(g.sections.filter((s) => s && typeof s.id === "string").map((s) => ({ ...s, id: s.id.startsWith(g.id + "-") ? s.id.slice(g.id.length + 1) : s.id }))),
  }));
}

function openPublished(p) {
  fromFile.value = true;
  setPublished(true);                                     // the client's seven filters, no Client filter, Earlier for a finished item
  mode.value = "view";
  if (p === "bad") { tabs.value = []; status.value = "failed"; message.value = "This report's data could not be read."; return; }
  const pages = filePages(p.data.pages);
  tabs.value = [...VIEWS.filter((v) => p.tabs.includes(v)), ...p.tabs.filter((v) => pages.some((g) => "page:" + g.id === v))];      // row 1252: an added page's tab stays when its page is in the file
  if (!tabs.value.includes(view.value)) view.value = tabs.value[0];
  project.value = p.data.project.code;
  asAt.value = p.as_at || "";
  publication.value = p.publication && Number.isInteger(p.publication.n) && p.publication.n >= 1 ? p.publication.n : 0;
  useFileDensity(p.style);                                // the look it was published with (item 45); a file written before that has the default
  data.value = { ...p.data, added_pages: pages, report_sections: Array.isArray(p.sections) ? p.sections : [] };     // the file holds only the sections that show
  status.value = "ready";
  settle();
}

export function token() {
  try { return JSON.parse(document.getElementById("clark-boot").textContent).token; } catch (e) { return ""; }
}

let reading = 0;                                       // the newest read wins when the project changed meanwhile

// What the page says when clark could not give the data. The page never shows the server's own text, because it might be a
// program's error name or a technical phrase: it looks the server's message up here by the HTTP status, and a message it does not
// know (or none at all) gets the plain fallback for that status. Every line says what to do next. A status of 0 is "no answer".
const READ_FAILED = "This project could not be read. Reload the page. If it happens again, restart clark.";
const STALE = "This page is out of date because clark was restarted after you opened it. Reload the page and try again.";
const BAD_CODE = "Use a project code of 3 to 7 capital letters or digits.";
const NO_PROJECT = "There is no project with that code. Check the code in the address, or choose a project from the list.";
const NOT_ACCEPTED = "That was not accepted. Reload the page.";
// Row 1080: in Docker clark never stops by itself and clark.command is not how it is started, so the page says neither. The page
// knows it is in Docker from data-container="1" on <html> (page.page_html sets it; a published file never has it).
const NOT_ANSWERING = "Nothing is running behind this page. After a while with nothing open, clark stops by itself. Start it again from clark.command.";
export const NOT_ANSWERING_DOCKER = "Nothing is running behind this page. Start clark again the same way you did before.";
const inDocker = () => typeof document !== "undefined" && document.documentElement.dataset.container === "1";
const ALLOWED = {
  400: { fallback: "That could not be read. Reload the page.",
         known: { [BAD_CODE]: BAD_CODE } },
  403: { fallback: NOT_ACCEPTED,
         known: { "Not allowed": NOT_ACCEPTED, [NOT_ACCEPTED]: NOT_ACCEPTED, [STALE]: STALE,
                  "That was not accepted. Reload the page and try again.": NOT_ACCEPTED,       // server.MESSAGES not_allowed
                  "This page is out of date because clark was restarted. Reload the page and try again.": STALE,       // server.STALE_PAGE
                  "The server was restarted since this page was opened. Reload the page (Cmd+R) and try again.": STALE } },
  404: { fallback: "Check the project's code.",
         known: { [NO_PROJECT]: NO_PROJECT,
                  "There is no project with that code.": NO_PROJECT } },
  500: { fallback: "A problem came up reading this project. Reload the page. If it happens again, restart clark.", known: {} },
  0: { fallback: NOT_ANSWERING, known: {} },
};
export function plain(code, body) {
  const row = ALLOWED[code];
  if (!row) return READ_FAILED;
  if (code === 0 && inDocker()) return NOT_ANSWERING_DOCKER;
  const said = body && typeof body.message === "string" ? body.message : "";
  if (code === 403 && body && body.stale === true) return STALE;
  return Object.prototype.hasOwnProperty.call(row.known, said) ? row.known[said] : row.fallback;
}

// What the page says when a change or an undo (api.js) failed, by the same rule as plain(): the status picks the words, and a
// message from the server is used only to pick one of these, never shown. Each says that nothing was changed (or what is
// still true) and what to do next.
export const CHANGE_FAILED = "That change could not be made, and nothing was changed. Reload the page and try again.";
const CHANGE_KNOWN = {
  "Your page is out of date. Reload it, then try again.": "The report has changed since you opened it, and nothing was changed. Reload the page and try again.",
  "That section isn't in this project.": "That section is no longer in this report, and nothing was changed. Reload the page.",
  "That step can't be undone from here.": "That change can't be undone any more. Reload the page to see how the report is now.",
  "That step has been undone already.": "That change has been undone already. Reload the page to see how the report is now.",
  // The eye of the Work items table (#456) cannot show a Sensitive item: clark's refusal of it, in the page's words.
  "A Sensitive item is never published, so it can't be added to the report.": "A Sensitive item is never shown to the client, and nothing was changed. Take the Sensitive label off first.",
  // #80: a work item change clark would not make (clark/changes.py's words; the page says its own)
  "That item isn't in this project.": "That item is no longer in this project, and nothing was changed. Reload the page.",
  "The week ending date must be a real date. The old date was kept. Pick a date and try again.": "That isn't a real day, so the old week ending date was kept. Type another date as DD-MM-YYYY.",
  // changes.NOT_A_DATE, and DOC_NOT_A_DATE for a document's typed date
  "That isn't a date. Pick a day from the calendar.": "That date isn't a real day, and nothing was changed. Pick another date.",
  "That isn't a date. Write it as DD-MM-YYYY (day, month, year), or leave it empty.": "That date isn't right. Nothing was changed. Type it as DD-MM-YYYY, or leave it empty.",
  "That status isn't available for this item.": "That status isn't one this item can have, and nothing was changed.",
  "A decision that is made needs the date it was made.": "A made decision needs the date it was made, and nothing was changed. Pick a date.",
  "A decision that isn't made yet has no date.": "A decision that isn't made yet has no decision date, and nothing was changed.",
  // = changes.MADE_STAYS exactly (capital P; a test keeps them equal)
  "A decision that has been made can't go back to Pending. Record a new decision that replaces it.":
    "A decision that has been made can't go back to Pending, and nothing was changed. Record a new decision that replaces it.",
  "A decision that has been made can't be put back. Record a new decision that replaces it.":
    "That decision has been made, so it was left as it is. Record a new decision that replaces it.",
  "Use plain text, with no line breaks or hidden characters.": "That can only be plain text, with no line breaks or hidden characters. Nothing was changed.",
  "That value isn't one clark can use.": "That value can't be used, and nothing was changed. Try another.",
  "A latest update can be at most 1000 characters. Shorten it and try again.": "A latest update can be 1000 characters at most. Nothing was changed. Shorten it and try again.",
  "That has a hidden character in it. Take it out and try again.": "That update has a hidden character in it, often from copying and pasting. Nothing was changed. Type it again, then press Enter.",
  // the change route's own limit (server.py MESSAGES change_too_large) is the key at the end of this table
  // row 1005: the Text and picture section's text over its limit (section_kinds/textimage.py's words, said as the server says them)
  "The text can be 40,000 characters at most. Shorten it and try again.": "The text can be 40,000 characters at most. Shorten it and try again.",
  // #189: a 'Progress tracker' clark would not save (clark/section_bodies.py's words; the page checks first and says the same)
  "The progress tracker holds an overall figure, the columns shown, and groups of lines.": "That tracker can't be saved, and nothing was changed. Reload the page and try again.",
  "The overall figures are two numbers from 0 to 100, a health word, and a short note, or empty.": "The overall figures could not be saved. Nothing was changed. Use numbers from 0 to 100, then try again.",
  "A line about it can be 100 characters at most. Shorten it and try again.": "That line is too long (100 characters at most). Nothing was changed. Shorten it and try again.",
  "The progress tracker's size is Large, Medium, Small or Compact.": "That size could not be saved. Nothing was changed. Choose Large, Medium, Small or Compact, then try again.",
  "Each extra column is either shown or not.": "That column setting could not be saved. Nothing was changed. Reload the page and try again.",
  "A group holds a name and its lines.": "That group can't be saved, and nothing was changed. Reload the page and try again.",
  "A tracker can have at most 10 groups.": "A tracker can have 10 groups at most, and nothing was changed. Remove one to add another.",
  "Give each group a name.": "Give each group a name. Nothing was changed.",
  "A group name can be 80 characters at most. Shorten it and try again.": "That group name is too long (80 characters at most). Nothing was changed. Shorten it and try again.",
  "A group can have at most 47 lines and a tracker 47 in all.": "A tracker can have 47 lines in all, and nothing was changed. Remove one to add another.",
  "A line holds a number, a description, dates, a status, a weight, what was planned and what was achieved.": "That line can't be saved, and nothing was changed. Reload the page and try again.",
  "Describe each line.": "Describe each line. Nothing was changed.",
  "A line description can be 100 characters at most. Shorten it and try again.": "That description is too long (100 characters at most). Nothing was changed. Shorten it and try again.",
  "A line number can be 10 characters at most. Shorten it and try again.": "That number is too long (10 characters at most). Nothing was changed. Shorten it and try again.",
  "A date must be a real day between 2000 and 2100, or empty.": "That date isn't right. Nothing was changed. Type it as DD-MM-YYYY, or leave it empty.",
  "A line can't end before it starts.": "The end date is before the start date, and nothing was changed. Change one of the dates.",
  "Choose Planned, In progress, Completed or Late.": "Choose Planned, In progress, Completed or Late. Nothing was changed.",
  "Type a percentage from 0 to 100, with one decimal at most.": "Type a percentage from 0 to 100, with one decimal at most. Nothing was changed.",
  "Weight, Planned or Achieved adds up to more than 100% across all the lines. Lower one of the figures and try again.": "Weight, Planned or Achieved adds up to more than 100% across all the lines. Nothing was changed. Lower one of the figures and try again.",
  "A count must be a whole number from 0 to 99999, or empty.": "A count must be a whole number from 0 to 99999, or empty. Nothing was changed.",
  "That content can't hold control or invisible characters.": "Hidden text can't be saved. Use plain letters and numbers. Nothing was changed.",
  "That content is too long to save.": "That is too long to save, and nothing was changed. Make the text shorter, or take some of the list out.",
  // #220: a text section's body clark would not save (clark/changes.py's words)
  "That text is too long to save. Shorten it and try again.": "That text is too long to save, and nothing was changed. Shorten it and try again.",
  // the whole change was over the size clark takes (server.py's words; any kind of section can be that big)
  "That is too big to save. Make the text shorter, or take some of the list out, then try again.": "That is too big to save, and nothing was changed. Make the text shorter, or take some of the list out.",
};
export const sayings = [];      // Edit adds the words of a refusal that is already plain (edit/ganttWords.js): each is (text) => the text, or ""
export function plainChange(code, body) {
  const said = body && typeof body.message === "string" ? body.message : "";
  const known = Object.prototype.hasOwnProperty.call(CHANGE_KNOWN, said) ? CHANGE_KNOWN[said] : "";
  if (code === 400 || code === 409) return known || sayings.map((f) => f(said)).find(Boolean) || CHANGE_FAILED;     // row 926: a Gantt refusal is already plain words
  if (code === 403 || code === 0) return plain(code, body);
  if (code === 404) return "This project could not be found, and nothing was changed. Check the code in the address, then reload the page.";
  if (code === 500) return "A problem came up saving that, and nothing was changed. Try again. If it happens again, restart clark.";
  if (code === 503) return "That could not be saved just now, and nothing was changed. Wait a moment and try again. If it keeps happening, restart clark.";
  return CHANGE_FAILED;
}

const LIST_FAILED = "The list of projects could not be read. Reload the page. If it happens again, restart clark.";
// The list's own words, picked by status like plain(): a refusal or no answer says what plain() says; anything else is LIST_FAILED.
function plainList(code, body) {
  return code === 0 || code === 400 || code === 403 ? plain(code, body) : LIST_FAILED;
}

// The projects to choose from (GET /api/projects) when the address names none. "There are no projects yet" is said only when the
// list was read and is empty: a list that could not be read says so, with Try again.
let listing = 0;                                      // reads of the list in flight (the state starts as "loading" before any read, so the state alone cannot say)
export const projectsInFlight = () => listing > 0;
export async function loadProjects() {
  projectsState.value = "loading";
  listing++;
  try {
    const r = await fetch("/api/projects", { headers: { "X-Clark-Token": token() }, cache: "no-store" });
    const body = await r.json().catch(() => ({}));
    if (!r.ok || !body.ok || !Array.isArray(body.projects)) {
      projects.value = []; projectsState.value = "failed"; message.value = plainList(r.status, body);
      return;
    }
    projects.value = body.projects;
    projectsState.value = "ready";
  } catch (e) {
    projects.value = []; projectsState.value = "failed"; message.value = plain(0);
  } finally { listing--; }
}

// The address of a Generic project's page, as the reload would have left it (/?project=<code> and the same hash), set in place: no navigation.
function nameProject(s) {
  try {
    if (published() || !s.project || !/^https?:$/.test(location.protocol) || s.project === (new URLSearchParams(location.search).get("project") || "")) return;
    route.replaceAddress("/?project=" + s.project + route.format(s));
  } catch (e) {}
}
// A bare address (no project named) on the page's first read: the only project opens by itself; with two or more, the last one used here
// does if it is still there. Otherwise the chooser stays. Later visits to the chooser (the project button, a removed project) never jump.
const LAST = "clark.lastProject";
function lastUsed() { try { return localStorage.getItem(LAST) || ""; } catch (e) { return ""; } }
export function rememberProject(code) { try { if (code) localStorage.setItem(LAST, code); } catch (e) { /* a private window: not remembered */ } }
function forgetProject() { try { localStorage.removeItem(LAST); } catch (e) { /* not remembered anyway */ } }
function autoOpen() {
  const list = projects.value;
  if (projectsState.value !== "ready" || !list.length) return;
  if (view.value === "settings" || view.value === "published") return;          // these pages work without a project: opening one would pull the page away
  const pick = list.length === 1 ? list[0].code : (list.find((p) => p.code === lastUsed()) || {}).code;
  if (!pick) { if (list.length > 1 && lastUsed()) forgetProject(); return; }          // a remembered project that is gone is dropped
  if (!route.isProject(pick)) return;
  loadProject({ view: view.value, project: pick, item: "", ms: "", f: "" }, true);
}
let firstLoad = true;          // only the page's first read may go to another page for its brand: a switch that could not get the page stays put (loadProject)
export async function load() {
  const first = firstLoad; firstLoad = false;
  const p = published();
  if (p) return openPublished(p);          // a published file never asks a server for anything
  const code = project.value;
  const mine = ++reading;
  if (!code) { status.value = "none"; await loadProjects(); if (first && mine === reading) autoOpen(); return; }
  status.value = "loading";
  try {
    const r = await fetch(`/api/data?project=${encodeURIComponent(code)}`, { headers: { "X-Clark-Token": token() } });
    const body = await r.json().catch(() => ({}));
    if (mine !== reading) return;
    if (r.status === 404) { status.value = "missing"; message.value = plain(404, body); return; }
    if (!r.ok || !body.ok) { status.value = "failed"; message.value = plain(r.status, body); return; }
    rememberProject(code);          // only a project that opened is remembered as the last used
    if (first) {
      if (!(body.data && body.data.project && body.data.project.brand === "generic") && reloadFor(where(), false)) return;   // a brand of its own (or none known): the page for it, before anything is drawn
      nameProject(where());          // a Generic project keeps this page; its address names it as the reload would have (no second load)
    }
    data.value = body.data;
    status.value = "ready";
    settle();
  } catch (e) {
    if (mine !== reading) return;
    status.value = "failed";
    message.value = plain(0);
  }
}

/** Read the open project's data again without redrawing the page as loading (#80: after an undo of a work item change, whose
 *  reply carries no items). Resolves to true when the data was read and drawn; false leaves the page as it is. */
export async function reread(code) {
  if (fromFile.value || rebuilt.value || !code || code !== project.value) return false;
  try {
    const r = await fetch(`/api/data?project=${encodeURIComponent(code)}`, { headers: { "X-Clark-Token": token() }, cache: "no-store" });
    const body = await r.json().catch(() => ({}));
    if (!r.ok || !body.ok || !body.data || code !== project.value) return false;
    data.value = body.data;
    settle();
    return true;
  } catch (e) {
    return false;
  }
}

// item 349: the Dashboard as at `day`, from GET /api/as-at's data (edit/asAtApi.js). The page is View, read only, behind the banner
// (components/AsAtBanner.jsx), and "today" is that day. Nothing here is saved; Back to now (or any other page or project) reads now again.
export function showAsAt(day, d) {
  if (fromFile.value || !d || !d.project || d.project.code !== project.value) return false;
  ++reading;                                          // a read of now still on its way is not drawn over this one
  batch(() => {
    pinToday(day);
    mode.value = "view";
    data.value = d;
    rebuilt.value = day;
    status.value = "ready";
  });
  if (view.value !== "dashboard" || item.value || ms.value) show("dashboard");
  return true;
}

function leaveAsAt(reload) {
  pinToday("");
  rebuilt.value = "";
  if (reload) load();
}

/** Back to now: this week's Dashboard, read from clark again. */
export function backToNow() {
  if (rebuilt.value) leaveAsAt(true);
}

// "Try again": a page that clark would not accept has a token from an earlier run, so only a reload of the page helps.
export function tryAgain() {
  if (message.value === STALE || message.value === NOT_ACCEPTED) location.reload(); else load();
}
