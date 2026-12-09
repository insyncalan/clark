// Settings › Data (prototype parity A-S11, item 444): Export workbook and Import workbook. Edit parts only: a published file has no
// Settings. Export is the same export as the profile menu's "Export to Excel" (one function, exportExcel, so the two never differ).
// Import opens the two-step box (ImportWorkbook.jsx) and changes the project in ONE step. The box is drawn at the page's top level (boxes.js).
import { exportExcel } from "./ProfileMenu.jsx";
import { useEffect, useState } from "preact/hooks";
import { data, project, projects, projectsState, projectsInFlight, reread, settingsProjectNow, loadProjects } from "../stores/report.js";
import { templateRequest, saveBlob } from "./publishApi.js";
import { say } from "./menuNote.js";
import { Icon } from "../components/Icon.jsx";
import { openBox } from "./boxes.js";
import { openExport, openImport } from "./wordState.js";   // row 831: the same two boxes as the profile menu
import * as L from "../logic/dataCard.js";

// Line 9 of row 1299: the empty template as a button on the card (the import box keeps its own). The template asks about no project.
async function downloadTemplate() {
  const r = await templateRequest();
  if (r.status !== 200 || !r.blob) { say("problem", L.IMPORT.templateFailed); return; }
  say("done", `${L.IMPORT.templateSaved}, “${saveBlob(r.blob, r.name || "import template.xlsx")}”.`);
}

// Row 1299 AP24: the Excel export covers the projects ticked in "Projects included"; the tab project is always ticked. The list shows from 2 projects.
// NOT BUILT (needs the guarded server export): one workbook with a Project column. Until then each ticked project downloads its own workbook.
// The note under the button ("One workbook, a Project column on every sheet") is the ticket's wording; the page still saves one workbook per ticked project.
// A project that fails does not stop the rest; with more than one project and any failure the last message is "Saved N of M".
let runningTicked = false;                          // a second click while a run is going does nothing, so a busy project is never counted as a failure
async function exportTicked(codes) {
  if (runningTicked) return;
  runningTicked = true;
  let saved = 0;
  try {
    for (const c of codes) {
      try { if (await exportExcel(c)) saved++; } catch (e) { /* the next project still runs; the summary below counts it */ }
    }
  } finally { runningTicked = false; }
  if (codes.length > 1 && saved < codes.length) say("problem", L.savedOf(saved, codes.length));
}

export function Data() {
  const [ticked, setTicked] = useState({});
  useEffect(() => { if (projectsState.value !== "ready" && !projectsInFlight()) loadProjects(); }, []);
  const tab = settingsProjectNow(), listed = projects.value || [];
  // The tab project is always in the list and the count, even when the project list does not hold it (so "Export workbook (0)" cannot appear); a list that did not load stays the plain button.
  const all = projectsState.value === "ready" && tab && !listed.some((p) => p.code === tab) ? [{ code: tab, name: data.value ? data.value.project.name : "" }, ...listed] : listed;
  const showList = all.length > 1 && !!data.value;
  const codes = all.map((p) => p.code).filter((c) => c === tab || ticked[c]);
  const n = codes.length;
  if (projectsState.value === "loading") return null;     // the card draws once the project list is read, so the list never pops in after it
  const imported = () => reread(project.value);                         // the project's own page reads what the step changed

  return (
    <section class="frame setting" id="data-card" aria-labelledby="data-card-h">
      <h2 id="data-card-h" tabIndex={-1}>{L.DATA.title}</h2>
      <div class="row">
        <div>
          <button type="button" class="btn gb" id="export-workbook" data-export-workbook disabled={!data.value} aria-describedby={data.value ? undefined : "export-why"} onClick={() => (showList ? exportTicked(codes) : exportExcel())}><Icon name="dl" />{showList ? L.exportCount(n) : L.DATA.export}</button>
          {data.value ? null : <p class="muted dc-note" id="export-why">{L.IMPORT_NEEDS_PROJECT}</p>}
        </div>
        <div>
          <button type="button" class="btn gb" id="import-workbook" data-import-workbook disabled={!data.value} aria-describedby={data.value ? undefined : "import-why"}
            onClick={(e) => openBox("import", { opener: e.currentTarget, project: project.value, projectName: data.value.project.name, onDone: imported })}><Icon name="ul" />{L.DATA.import}</button>
          {data.value ? null : <p class="muted dc-note" id="import-why">{L.IMPORT_NEEDS_PROJECT}</p>}
        </div>
        <div>
          <button type="button" class="btn gb" id="excel-layout" data-excel-layout onClick={(e) => openBox("layout", { opener: e.currentTarget })}><Icon name="doc" />{L.DATA.layout}</button>
        </div>
        <div>
          <button type="button" class="btn gb" id="word-export" data-word-export disabled={!data.value} aria-describedby={data.value ? undefined : "word-export-why"} onClick={(e) => openExport(e.currentTarget)}><Icon name="dl" />{L.DATA.wordExport}</button>
          {data.value ? null : <p class="muted dc-note" id="word-export-why">{L.IMPORT_NEEDS_PROJECT}</p>}
        </div>
        <div>
          <button type="button" class="btn gb" id="word-import" data-word-import disabled={!data.value} aria-describedby={data.value ? undefined : "word-import-why"} onClick={(e) => openImport(e.currentTarget)}><Icon name="ul" />{L.DATA.wordImport}</button>
          {data.value ? null : <p class="muted dc-note" id="word-import-why">{L.IMPORT_NEEDS_PROJECT}</p>}
        </div>
        <div>
          <button type="button" class="btn gb" id="data-template" data-data-template onClick={downloadTemplate}><Icon name="dl" />{L.DATA.template}</button>
        </div>
      </div>
      {showList ? (
        <div id="data-projects-included" class="di">
          <h3>{L.DATA.included}</h3>
          <p class="muted dc-note" id="data-di-for">{L.dataFor(codes)}</p>
          <ul class="di-list">
            {all.map((p) => (
              <li key={p.code} data-di-project={p.code}>
                <label><input type="checkbox" aria-label={`Include ${p.code}`} checked={p.code === tab || !!ticked[p.code]} disabled={p.code === tab}
                  onChange={(e) => setTicked({ ...ticked, [p.code]: e.currentTarget.checked })} /> {p.code} <span class="muted">{p.name}</span></label>
                {p.code === tab ? <span class="muted"> {L.DATA.tabProject}</span> : null}
              </li>
            ))}
          </ul>
          <p class="muted dc-note" id="data-di-note">{L.DATA.oneWorkbook}</p>
        </div>
      ) : null}
      <p class="muted dc-note">{L.DATA.note}</p>
    </section>
  );
}
