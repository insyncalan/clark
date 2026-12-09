// Row 1299 (S3, read only, Classic only): the Projects overview at the head of the All projects page. One row for each live project with the values
// that matter (GET /api/projects-overview, projects_overview.py), a click on a value opens that setting for that project, a filter for what needs a look.
// Grey is the default, amber is an override or something to fix. Row 1706 AP16: tick rows and a bar changes them in one step (POST /api/projects-overview), with one Undo. The words are the ticket's ruling.
import { useEffect, useRef, useState } from "preact/hooks";
import { zoneFetch } from "../api.js";
import { token, showSettings, chooseSettingsProject, switchTabs } from "../stores/report.js";

export const INTRO = "Every project at a glance. Click a value to open that setting for the project. Grey is the default, amber is an override or something to fix.";
export const TICK = "Tick rows to change several at once.";
export const DAYS = [7, 14, 30, 60];
export const changed = (n) => `Changed ${n} project${n === 1 ? "" : "s"}.`;
export const COLUMNS = ["Project", "Asking", "Brand", "Read folders", "Review days", "Client folder", "Last backup"];
export const NOT_SET = "Not set";
export const looking = (n) => `${n} to look at`;
export const FILTERS = { all: (n) => `All (${n})`, attention: (n) => `Needs attention (${n})` };
export const NO_BACKUP = "No backup yet";
export const NONE_TO_LOOK_AT = "Nothing needs attention.";
export const brandWords = (b) => (b === "generic" ? "clark default" : b);
export const openTitle = (what, code) => `Open ${what} for ${code}`;
const WHAT = { asking: "ask clark", brand: "Brand", folders: "Read folders", review: "Review days", client: "Client folder", backup: "Backups" };
export const backupWords = (d) => (d === null ? NO_BACKUP : d === 0 ? "Today" : d === 1 ? "1 day ago" : `${d} days ago`);
export const issueWords = (row, code) => ({
  no_client_folder: `${row.code} has no client folder`,
  no_backup: `${row.code}: ${NO_BACKUP.toLowerCase()}`,
  backup_old: `${row.code}: last backup ${backupWords(row.last_backup_days)}`,
  asking_no_folders: `${row.code}: asking is on, no folders`,
}[code] || "");
// The page each value opens (a Settings slug): Asking and Read folders are on ask clark, Brand and Client folder on Brand and publishing.
const OPENS = { asking: "claude", brand: "brand", folders: "claude", review: "reports", client: "brand", backup: "backups" };

const fetchOverview = () => zoneFetch("/api/projects-overview", { headers: { "X-Clark-Token": token() }, cache: "no-store" }).then((r) => r.json().then((b) => (r.ok && b.ok ? b : null)));
const postBulk = (req) => zoneFetch("/api/projects-overview", { method: "POST", headers: { "X-Clark-Token": token(), "Content-Type": "application/json" }, body: JSON.stringify(req) }).then((r) => r.json().catch(() => ({ ok: false })));

export function ProjectsOverview({ read = fetchOverview, send = postBulk }) {
  const [body, setBody] = useState(null);
  const [only, setOnly] = useState(false);
  const [ticked, setTicked] = useState([]);
  const [days, setDays] = useState(String(DAYS[0]));
  const [from, setFrom] = useState("");
  const [busy, setBusy] = useState(false);       // a request is in flight: no second Apply, Copy or Undo until it returns
  const line = useRef(null), flying = useRef(false);      // flying guards two clicks in the same tick, before busy has drawn
  const [result, setResult] = useState(null);      // {line, step}: the last change's words and the step its Undo reverses
  const load = () => read().then((b) => setBody(b)).catch(() => {});
  useEffect(() => {
    let live = true;
    read().then((b) => { if (live) setBody(b); }).catch(() => {});
    return () => { live = false; };
  }, []);
  useEffect(() => { if (result && line.current) line.current.focus(); }, [result]);      // the bar or the line it replaced is gone: focus moves to the result line
  if (!body || !body.projects.length) return null;      // no read, or no project: the table below stands alone
  const rows = body.projects, shown = only ? rows.filter((r) => r.attention.length) : rows;
  const issues = rows.flatMap((r) => r.attention.map((a) => issueWords(r, a))).filter(Boolean);
  const open = (code, key) => { showSettings(OPENS[key]); if (switchTabs.value) chooseSettingsProject(code); };      // with the switch off the cards edit the open project, so the page opens and no other project is chosen
  const codes = ticked.filter((c) => shown.some((r) => r.code === c));      // only ticked rows that are shown are counted and sent
  const tick = (c, on) => { setResult(null); setTicked(on ? [...codes, c] : codes.filter((x) => x !== c)); };
  const sources = rows.filter((r) => !codes.includes(r.code));
  const source = sources.some((r) => r.code === from) ? from : sources.length ? sources[0].code : "";
  const filter = (on) => { setOnly(on); setTicked(codes.filter((c) => !on || rows.some((r) => r.code === c && r.attention.length))); };      // ticks of rows the filter hides are dropped
  const run = async (req) => {
    if (flying.current) return;
    flying.current = true;
    setBusy(true);
    const b = await send({ codes, ...req }).catch(() => null);
    setResult(b && b.ok ? { line: changed(b.changed), step: b.apply_id || null } : { line: (b && b.message) || "That could not be saved. Nothing was changed.", step: null });
    if (b && b.ok) setTicked([]);      // the ticks end with the change: the bar goes, the result line and its Undo stay
    await load();
    flying.current = false;
    setBusy(false);
  };
  const undo = async () => {
    if (flying.current) return;
    flying.current = true;
    setBusy(true);
    const b = await send({ undo: result.step }).catch(() => null);
    setResult({ line: b && b.ok ? "Undone." : (b && b.message) || "That could not be undone.", step: null });
    await load();
    flying.current = false;
    setBusy(false);
  };
  const val = (r, key, text, flag) => <td><button type="button" class={`ov-val${flag ? " ov-amber" : ""}`} data-ov={key} title={openTitle(WHAT[key], r.code)} onClick={() => open(r.code, key)}>{text}</button></td>;
  return (
    <section class="frame setting ov" id="projects-overview" aria-label="Projects overview">
      <p class="muted">{INTRO} {TICK}</p>
      {issues.length ? <p class="ov-issues" id="ov-issues">{looking(body.attention_count)}: {issues.join("; ")}</p> : <p class="muted" id="ov-none">{NONE_TO_LOOK_AT}</p>}
      <div class="ov-filters">
        <button type="button" class="btn sm" data-ov-filter="all" aria-pressed={only ? "false" : "true"} onClick={() => filter(false)}>{FILTERS.all(rows.length)}</button>
        <button type="button" class="btn sm" data-ov-filter="attention" aria-pressed={only ? "true" : "false"} onClick={() => filter(true)}>{FILTERS.attention(body.attention_count)}</button>
      </div>
      {codes.length ? (
        <div class="ov-bar" role="group" aria-label="Change the ticked projects">
          <b>{codes.length} selected</b>
          <button type="button" class="btn sm" disabled={busy} onClick={() => run({ action: "asking", on: true })}>Asking on</button>
          <button type="button" class="btn sm" disabled={busy} onClick={() => run({ action: "asking", on: false })}>Asking off</button>
          <label>Review days <select aria-label="Review days" value={days} onChange={(e) => setDays(e.currentTarget.value)}>{DAYS.map((d) => <option value={String(d)}>{d}</option>)}</select></label>
          <button type="button" class="btn sm" disabled={busy} onClick={() => run({ action: "days", days: Number(days) })}>Apply</button>
          <button type="button" class="btn sm" disabled={busy} onClick={() => run({ action: "defaults" })}>Use defaults</button>
          {sources.length ? <label>Copy settings from <select aria-label="Copy settings from" value={source} onChange={(e) => setFrom(e.currentTarget.value)}>{sources.map((r) => <option value={r.code}>{r.code}</option>)}</select></label> : null}
          {sources.length ? <button type="button" class="btn sm" disabled={busy} onClick={() => run({ action: "copy", from: source })}>Copy</button> : null}
          <button type="button" class="btn sm" onClick={() => { setTicked([]); setResult(null); }}>Clear</button>
        </div>
      ) : null}
      {result ? <p class="ov-result" role="status" tabindex="-1" ref={line}>{result.line}{result.step ? <> <button type="button" class="btn sm" disabled={busy} onClick={undo}>Undo</button></> : null}</p> : null}
      <table class="items ov-table" aria-label="Projects overview">
        <thead><tr>{COLUMNS.map((c) => <th key={c} scope="col">{c}</th>)}</tr></thead>
        <tbody>
          {shown.map((r) => (
            <tr key={r.code} data-ov-project={r.code}>
              <td><input type="checkbox" aria-label={`Select ${r.code}`} checked={codes.includes(r.code)} onChange={(e) => tick(r.code, e.currentTarget.checked)} /> <b>{r.name}</b> <span class="muted">{r.code}</span></td>
              {val(r, "asking", r.ask_off || !r.asking ? "Off" : "On", r.ask_off || r.attention.includes("asking_no_folders"))}
              {val(r, "brand", brandWords(r.brand), r.brand_override)}
              {val(r, "folders", String(r.folders), r.attention.includes("asking_no_folders"))}
              {val(r, "review", String(r.review_days), r.review_override)}
              {val(r, "client", r.client_folder || NOT_SET, !r.client_folder)}
              {val(r, "backup", backupWords(r.last_backup_days), r.attention.includes("backup_old") || r.attention.includes("no_backup"))}
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
