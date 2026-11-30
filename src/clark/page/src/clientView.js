// The published file's extra Work items parts (#69; BRD FR-90a): search, and the client's remembered choices, as plain functions with
// no clock and no network. The filters themselves are the editor's (filters.js, switched to the published rules with setPublished),
// and Group by is the editor's too (logic/board.js). Everything here works on the rows the file holds, so an option, a count or a
// remembered choice is only ever built from rows the client may see. It mirrors src/clark/client_filters.py (the reference model).
import { fieldList, valueOf, initial, setFilter, MODES, TYPES } from "./filters.js";
import { GROUPS } from "./logic/board.js";
import { richWords } from "./logic/richWords.js";

export const STORAGE_PREFIX = "clark.work.";           // the published page's own key: the editor's is "clark.work.v1" and is never read here
export const STORAGE_VERSION = 1;
export const DEFAULT_GROUP = "workstream";

/** What the search reads, by id: the id, the words, the owner, the latest update, the client message and the use case, case-folded. */
export function searchIndex(data) {
  const map = {};
  const add = (r, words, who) => { map[r.id] = [r.id, words, who, richWords(r.latest_update), richWords(r.client_message), r.use_case].filter(Boolean).join(" ").toLowerCase(); };
  for (const r of (data && data.actions) || []) add(r, r.description, r.owner);
  for (const r of (data && data.raid) || []) add(r, r.description, r.owner);
  for (const r of (data && data.decisions) || []) add(r, r.decision, r.made_by);
  return map;
}

/** The rows whose text holds every word typed (case does not matter); no words keeps every row. */
export function searchRows(rows, index, q) {
  const words = String(q == null ? "" : q).toLowerCase().split(/\s+/).filter(Boolean);
  return words.length ? rows.filter((r) => words.every((w) => (index[r.id] || "").includes(w))) : rows;
}

const isStr = (x) => typeof x === "string";
const isObj = (x) => !!x && typeof x === "object" && !Array.isArray(x);

/** A stored choice made safe: only known keys and values, and only values some row in the file has now (so a stale choice can never
 *  empty the list with no chip to clear). Never throws, whatever it is given. Gives {mode, type, filters, not, group}. */
export function normalise(st, rows, today) {
  const out = { ...initial(), group: DEFAULT_GROUP };
  if (!isObj(st)) return out;
  if (isStr(st.type) && TYPES.some((t) => t[0] === st.type)) out.type = st.type;
  if (isStr(st.mode) && MODES.some((m) => m[0] === st.mode)) out.mode = st.mode;
  if (isStr(st.group) && GROUPS.some((g) => g.id === st.group)) out.group = st.group;
  const filters = isObj(st.filters) ? st.filters : {}, not = isObj(st.not) ? st.not : {};
  let s = { mode: out.mode, type: out.type, filters: {}, not: {} };
  for (const f of fieldList()) {
    const vals = Array.isArray(filters[f]) ? filters[f] : [];
    const has = new Set(rows.map((r) => valueOf(r, f, today)));      // a Due bucket no row is in any more is dropped too, as every other value
    const keep = vals.filter((v) => isStr(v) && has.has(v));
    if (keep.length) s = setFilter(s, f, keep, not[f] === true);
  }
  return { ...s, group: out.group };
}

// A project coded "v1" would share the editor's key: for it nothing is kept (null).
export function storageKey(code) { const k = STORAGE_PREFIX + code; return k === STORAGE_PREFIX + "v1" ? null : k; }

/** The text to keep: Open / Closed / All, type, filters and Group by. The search words are not kept. */
export function remember(st, group) {
  return JSON.stringify({ v: STORAGE_VERSION, type: st.type, mode: st.mode, filters: st.filters, not: st.not, group });
}

/** Step 2 of row 1535: a kept choice from an older version is carried forward, one version at a time, by the step for its version in `steps`
 * (a function from that version's object to the next one's); a version with no step is carried as it is, and normalise keeps what it knows.
 * Nothing from an older version is dropped. A newer version (after a roll back) is not ours to read: null. */
export const MIGRATIONS = {};
export function migrate(p, current = STORAGE_VERSION, steps = MIGRATIONS) {
  if (!isObj(p) || !Number.isInteger(p.v) || p.v > current || p.v < 0) return null;
  let o = p;
  while (o.v < current) { const step = steps[o.v]; o = { ...(step ? step(o) : o), v: o.v + 1 }; }
  return o;
}

/** The choices from kept text, made safe by normalise; anything unreadable or from a newer version gives null. */
export function recall(text, rows, today) {
  let p;
  try { p = JSON.parse(text); } catch (e) { return null; }
  p = migrate(p);
  return p ? normalise(p, rows, today) : null;
}

/** True when the kept text is from a newer version than this page: it is left alone (a roll back keeps what the newer release wrote). */
const newer = (text) => { try { const p = JSON.parse(text); return isObj(p) && Number.isInteger(p.v) && p.v > STORAGE_VERSION; } catch (e) { return false; } };

// localStorage can be blocked (a private window, a policy) or full: both are silent, and the page works without it.
export function save(code, text) { try { const k = storageKey(code); if (k && !newer(window.localStorage.getItem(k))) window.localStorage.setItem(k, text); } catch (e) { /* not kept */ } }
export function load(code) { try { const k = storageKey(code); return k ? window.localStorage.getItem(k) : null; } catch (e) { return null; } }
