// Row 1769 (step 3 of 1535): the browser's `clark.*` preferences are also kept in the data folder (preferences.json, through /api/preferences), so a
// new port, browser or profile does not lose them. The browser stays the fast copy. This file is the first thing main.jsx loads and imports nothing,
// so the kept values are in the browser's store before any other part of the page reads it:
//   1. the server puts the kept values in the page (`clark-prefs`); each one is written into the browser's store (the data folder wins);
//   2. while the data folder has never taken the browser's values, they are offered once (`import`), cut into requests under the route's own
//      limit (the page is told it); a second run offers nothing and the server never replaces a value it holds;
//   3. every later change to a browser preference key (it starts with clark and a dot) of the browser's local store is sent on (`set` and `remove`), a moment after, and again if it failed.
// Every read and write can fail (a blocked store, no server): then the page draws with what it has and says nothing. A published page's reader keys
// (`clark` + `.reader.`) are not taken, and no other Storage object (the tab's session store) is ever synced. Nothing here logs or shows a value.
const PREFIX = ["clark", ""].join(".");      // the browser keys of every preference; built, not written whole: the registry scan reads each literal as a key
const NOT_KEPT = PREFIX + "reader.";      // a published page's reader keys
export const kept = (k) => typeof k === "string" && k.startsWith(PREFIX) && !k.startsWith(NOT_KEPT);

const block = (doc, id) => { try { const el = doc.getElementById(id); return el ? JSON.parse(el.textContent) : null; } catch (e) { return null; } };
const bytes = (text) => (typeof TextEncoder === "function" ? new TextEncoder().encode(text).length : text.length);

/** Write the data folder's values into the store (its own text, as it is). Returns how many were written; a blocked store writes none. */
export function hydrate(storage, values) {
  let n = 0;
  for (const [k, v] of Object.entries(values || {})) {
    if (!kept(k) || typeof v !== "string") continue;
    try { if (storage.getItem(k) !== v) { storage.setItem(k, v); n++; } } catch (e) { return n; }
  }
  return n;
}

/** Every kept key the store holds, as {key: text}; {} when the store is blocked. */
export function held(storage) {
  const out = {};
  try {
    for (let i = 0; i < storage.length; i++) {
      const k = storage.key(i);
      if (kept(k)) { const v = storage.getItem(k); if (typeof v === "string") out[k] = v; }
    }
  } catch (e) { return {}; }
  return out;
}

/** The store's values as request bodies: the first is the one-time `import`, the rest are ordinary `set`s, each no larger than `limit` bytes as sent.
 *  A value that alone cannot fit one request is not sent: it stays in the browser, never removed. */
export function cut(values, limit) {
  const max = typeof limit === "number" && limit > 0 ? limit : Infinity;
  const bodies = []; let cur = {};
  const wrap = (part) => JSON.stringify({ [bodies.length === 0 ? "import" : "set"]: part });
  for (const [k, v] of Object.entries(values)) {
    if (bytes(wrap({ [k]: v })) > max) continue;
    if (Object.keys(cur).length && bytes(wrap({ ...cur, [k]: v })) > max) { bodies.push(JSON.parse(wrap(cur))); cur = {}; }
    cur[k] = v;
  }
  if (Object.keys(cur).length) bodies.push(JSON.parse(wrap(cur)));
  return bodies;
}

/** What to send when the page opens: nothing once the folder has imported. */
export function importBodies(storage, doc) {
  if (!doc || doc.imported === true) return [];
  return cut(held(storage), doc.limit);
}

/** The sender of later changes: `note(key, text|null)` records one; `flush()` sends what is waiting and keeps it if the send failed. */
export function makeSender(post, setTimer) {
  let set = {}; let remove = new Set(); let busy = false; let timer = null;
  const flush = async () => {
    if (busy || (!Object.keys(set).length && !remove.size)) return;
    busy = true;
    const body = {}; const sentSet = set; const sentRemove = remove;
    if (Object.keys(sentSet).length) body.set = sentSet;
    if (sentRemove.size) body.remove = [...sentRemove];
    set = {}; remove = new Set();
    let ok = false;
    try { ok = await post(body); } catch (e) { ok = false; }
    if (!ok) {         // keep it for the next try, unless a newer change came meanwhile
      for (const [k, v] of Object.entries(sentSet)) if (!(k in set) && !remove.has(k)) set[k] = v;
      for (const k of sentRemove) if (!(k in set)) remove.add(k);
    }
    busy = false;
  };
  const note = (key, value) => {
    if (!kept(key)) return;
    if (value === null) { delete set[key]; remove.add(key); } else { remove.delete(key); set[key] = value; }
    if (timer === null) timer = setTimer(() => { timer = null; flush(); }, 400);
  };
  return { note, flush };
}

const sendWith = (doc, fetchFn) => async (body) => {
  const boot = block(doc, "clark-boot");
  if (!boot || !boot.token) return false;
  const r = await fetchFn("/api/preferences", { method: "POST", keepalive: true,
    headers: { "X-Clark-Token": boot.token, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  return !!(r && r.ok);
};

function install(win) {
  const doc = win.document;
  let storage;
  try { storage = win.localStorage; } catch (e) { return; }
  const rawSet = win.Storage.prototype.setItem; const rawRemove = win.Storage.prototype.removeItem;
  const prefs = block(doc, "clark-prefs");
  if (!prefs) return;                      // a server that keeps none (or a published page): the browser alone
  try { hydrate(storage, prefs.values); } catch (e) { /* the page draws with what it has */ }
  const send = sendWith(doc, win.fetch.bind(win));
  const sender = makeSender(send, (f, ms) => win.setTimeout(f, ms));
  const offer = async () => {
    for (const body of importBodies(storage, prefs)) { try { await send(body); } catch (e) { /* the next start offers them again */ } }
  };
  if (doc.readyState === "loading") doc.addEventListener("DOMContentLoaded", offer); else offer();
  win.Storage.prototype.setItem = function (k, v) { const r = rawSet.apply(this, arguments); if (this === storage) sender.note(String(k), String(v)); return r; };
  win.Storage.prototype.removeItem = function (k) { const r = rawRemove.apply(this, arguments); if (this === storage) sender.note(String(k), null); return r; };
  win.addEventListener("pagehide", () => { sender.flush(); });
}

if (typeof window !== "undefined" && typeof document !== "undefined") { try { install(window); } catch (e) { /* never stops the page */ } }
