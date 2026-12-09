// Row 1299 AP17, AP19, AP20, AP21 (Classic only): the Defaults page of Settings (the page and its two groups, then the stored defaults, Used by lines and backup folder), the group "Defaults for new and existing projects": Brand, Not reviewed after (days) and
// Copy my backups to. Brand and Not reviewed after each carry a "Used by N of M projects; K override it" line (ruling 21-11 H7); Copy my backups to is one
// input for this computer (settings.json backup_copy_folder, ruling 21-11 H3) with no Used by line and no override tag. Edit parts only.
import { useEffect, useState } from "preact/hooks";
import { zoneFetch } from "../api.js";
import { token, data } from "../stores/report.js";
import { SettingRow } from "./SettingRow.jsx";
import { CopyFolder } from "./Safety.jsx";
import { listBackups, setCopyFolder } from "./safetyApi.js";
import { daysOf, REFUSED } from "./ReviewDays.jsx";
import { brandWords } from "./ProjectsOverview.jsx";
import { defaultOf } from "./settingsDefaults.js";

export const GROUP = "Defaults for new and existing projects";
export const GROUP_TWO = "When something differs";
export const BACKUP_HELP = "One place for every project's backups";
export const NOT_STORED = "Not saved yet: this setting starts working in a later version.";
export const NOT_SAVED = "This default is shown here and cannot be changed from this page yet.";

/** "Used by N of M projects; K override it": N follow the default, K override it ("Used by 1 of 1 project", "1 overrides it", "none override it"). */
export function usedBy(total, overriding) {
  const n = total - overriding;
  const tail = overriding === 0 ? "none override it" : overriding === 1 ? "1 overrides it" : `${overriding} override it`;
  return `Used by ${n} of ${total} ${total === 1 ? "project" : "projects"}; ${tail}`;
}

/** The rows [{brand_override, review_override}] the lines count: the overview's own, or, until it answers (or when it cannot), the open project alone, so the line is drawn at once. */
export function rowsOf(body, project) {
  if (body && Array.isArray(body.projects)) return body.projects;
  if (!project) return null;
  return [{ brand_override: !!project.brand && project.brand !== "generic", review_override: Number.isInteger(project.review_after_days) && project.review_after_days !== defaultOf("review-days") }];
}

const get = (path) => zoneFetch(path, { headers: { "X-Clark-Token": token() }, cache: "no-store" }).then((r) => r.json().then((b) => (r.ok && b && (b.ok || Array.isArray(b.projects)) ? b : null))).catch(() => null);

export function Defaults() {
  const [overview, setOverview] = useState(null);
  const [backups, setBackups] = useState(null);
  const [typed, setTyped] = useState(null);
  const [said, setSaid] = useState("");
  const [overrides, setOverrides] = useState(true);       // AP17: the page draws the switch, on by default; AP7: it shows or hides the amber override tag; nothing stores it yet
  useEffect(() => {
    let live = true;
    get("/api/projects-overview").then((b) => { if (live) setOverview(b); });
    listBackups().then((r) => { if (live && r.status === 200 && r.body && r.body.ok === true) setBackups(r.body); });
    return () => { live = false; };
  }, []);
  const rows = rowsOf(overview, data.value && data.value.project);
  const line = (key) => {
    if (!rows) return null;
    const k = rows.filter((r) => r[key + "_override"]).length;
    const tag = overrides && k > 0;                  // AP7: the amber override tag marks the value that projects override, only while "Show overrides in the Projects overview" is on
    return <span class={tag ? "set-used-by set-amber-tag" : "set-used-by"} data-used-by={key} data-override-tag={tag ? "" : undefined}>{usedBy(rows.length, k)}</span>;
  };
  const days = overview && Number.isInteger(overview.default_review_days) ? overview.default_review_days : defaultOf("review-days");
  const brand = overview && overview.default_brand ? brandWords(overview.default_brand) : brandWords("generic");
  const shown = typed === null ? String(days) : typed;
  const check = (box) => {
    const text = box.value;                          // the box itself, not the last drawn state: a blur straight after typing has not been drawn yet
    if (text === String(days)) { setTyped(null); return; }
    if (daysOf(text) === null) { setTyped(null); setSaid(REFUSED); return; }
    setSaid("");
    setTyped(null);                                  // nothing is written from here yet: the box shows the number in use
    setSaid(NOT_SAVED);
  };
  return (
    <>
    <section class="frame setting" id="defaults" aria-labelledby="defaults-one-h">
      <h2 id="defaults-one-h" tabIndex={-1}>{GROUP}</h2>
      <SettingRow name="Brand" help={line("brand")}>
        <span id="defaults-brand" data-default-brand>{brand}</span>
      </SettingRow>
      <SettingRow id="defaults-review-days" name="Not reviewed after (days)" helpId="defaults-review-days-line" data-review-days
        help={<>A whole number from 1 to 365. {line("review")} <span class="muted">{NOT_STORED}</span></>}
        bad={<p class={said === REFUSED ? "fld-bad" : "muted"} role={said === REFUSED ? "alert" : "status"} data-review-days-bad={said === REFUSED ? "" : undefined}>{said}</p>}>
        <input id="defaults-review-days" class="defaults-days" type="text" inputMode="numeric" value={shown} aria-describedby="defaults-review-days-line" aria-invalid={said === REFUSED ? "true" : undefined}
          onInput={(e) => setTyped(e.currentTarget.value)} onBlur={(e) => check(e.currentTarget)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); check(e.currentTarget); } else if (e.key === "Escape") { setTyped(null); setSaid(""); } }} />
      </SettingRow>
      <SettingRow id="defaults-safety-copy-box" name="Copy my backups to" help={BACKUP_HELP} helpId="defaults-copy-line" data-setting-row>
        <CopyFolder idBase="defaults-safety" key={backups ? "read" : "waiting"} list={backups || {}} api={{ setCopyFolder }} saved={(folder) => setBackups((l) => ({ ...(l || {}), copy_folder: folder, copy_warning: null }))} row />
      </SettingRow>
    </section>
    <section class="frame setting" id="defaults-differs" aria-labelledby="defaults-two-h">
      <h2 id="defaults-two-h" tabIndex={-1}>{GROUP_TWO}</h2>
      <SettingRow id="defaults-overrides" name="Show overrides in the Projects overview" helpId="defaults-overrides-line" help={<>The amber override tag next to a value <span class="muted">{NOT_STORED}</span></>}>
        <button type="button" id="defaults-overrides" class="switch" role="switch" aria-checked={overrides ? "true" : "false"} aria-describedby="defaults-overrides-line" onClick={() => setOverrides(!overrides)} />
      </SettingRow>
    </section>
    </>
  );
}
