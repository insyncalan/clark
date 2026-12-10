// Row 1736 AP1 (Classic only): the Projects overview's bulk actions as plain functions with no DOM and no signals. The bar (ProjectsOverview.jsx) asks these what to say and what to
// send; `api` (projectsBulkApi.js, or a fake in a test) does the sending. Asking (one switch for this computer: one step, answered with `all`, never counted per project; Copy leaves it alone) and, per project,
// Brand, Review days and the read folders. A project that already has a value is left alone: nothing is sent for it and it is not counted. Every step made is kept, so one
// Undo (undoBulk) takes the whole change back, in the order it was made, last first.
export const DAYS = [7, 14, 30, 60];
export const WORDS = {
  asking_on: "Asking on", asking_off: "Asking off", apply: "Apply", defaults: "Use defaults", copy_from: "Copy settings from", copy: "Copy", clear: "Clear", undo: "Undo",
  days: "Review days", hint: "Tick rows to change several at once.",
  asking_all: "Changed for all projects.", asking_hint: "Asking is one switch for all projects on this computer.",
};
export const selectedWords = (n) => `${n} selected`;
export const changedWords = (n) => `Changed ${n} ${n === 1 ? "project" : "projects"}.`;
export const DEFAULT_BRAND = "generic";

const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);

/** Runs `action` on the `selected` codes of `rows` (the overview's rows). Resolves to {changed, steps, all}: how many projects changed (per-project values only), the steps to undo, and `all` when the computer-wide Asking switch changed.
 *  action: {kind: "asking", on} | {kind: "days", days} | {kind: "defaults", days, brand?} | {kind: "copy", from}. */
export async function runBulk(api, action, rows, selected) {
  const by = new Map(rows.map((r) => [r.code, r]));
  const picked = selected.map((c) => by.get(c)).filter(Boolean);
  const steps = [];
  let changed = 0;
  const keep = (kind, code, r) => { if (r && r.step != null) steps.push({ kind, code, step: r.step }); return !!(r && r.step != null); };
  if (action.kind === "asking") {
    let all = false;
    if (picked.some((r) => !!r.asking !== action.on)) all = keep("asking", "", await api.setAsking(action.on));      // one switch for this computer: one step, not a per-project count
    return { changed, steps, all };
  }
  const source = action.kind === "copy" ? by.get(action.from) : null;
  const wantFolders = source ? await api.foldersOf(source.code) : null;
  for (const r of picked) {
    if (source && r.code === source.code) continue;
    const fields = {};
    if (action.kind === "days") { if (r.review_days !== action.days) fields.review_after_days = action.days; }
    else if (action.kind === "defaults") {
      const brand = action.brand || DEFAULT_BRAND;
      if (r.brand !== brand) fields.brand = brand;
      if (r.review_days !== action.days) fields.review_after_days = action.days;
    } else if (source) {
      if (r.brand !== source.brand) fields.brand = source.brand;
      if (r.review_days !== source.review_days) fields.review_after_days = source.review_days;
    }
    let did = false;
    if (Object.keys(fields).length) did = keep("change", r.code, await api.change(r.code, fields)) || did;
    if (source && wantFolders.length) {
      const have = await api.foldersOf(r.code);
      for (const path of wantFolders) if (!have.includes(path)) did = keep("folder", r.code, await api.addFolder(r.code, path)) || did;
    }
    if (did) changed++;
  }
  return { changed, steps, all: false };
}

/** Takes every step of a change back, the last first. */
export async function undoBulk(api, steps) {
  for (const s of [...steps].reverse()) await api.undo(s);
}
