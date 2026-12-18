// The page: the top bar and the open view. `tools` is what Edit adds (edit/index.js); the published page passes none.
import { useLayoutEffect, useRef } from "preact/hooks";
import { isPageView } from "../router.js";
import { addedPage, view, status, tabs, shownTabs, fromFile, isFile, publication, asAt, rebuilt, data, TITLES, titleOf } from "../stores/report.js";
import { classicTheme } from "./Contents.jsx";
import { AsAtBanner } from "./AsAtBanner.jsx";
import { printing } from "../stores/print.js";
import { printTabs, publishedLine } from "../logic/printView.js";
import { plainDate } from "../logic/picker.js";
import { TopBar } from "./TopBar.jsx";
import { Milestones, Settings, Gate, Leaving } from "./Views.jsx";
import { Dashboard } from "./Dashboard.jsx";
import { Peek } from "./Peek.jsx";
import { UseCasesTab } from "./UseCasesTab.jsx";
import { WorkItems } from "./WorkItems.jsx";
import { GanttView } from "../gantt/components/GanttView.jsx";

const AddedPage = ({ tools }) => <Dashboard tools={tools} page={addedPage.value} />;      // row 1252: an added page draws its own sections as the Dashboard does
const PAGES = { dashboard: Dashboard, work: WorkItems, milestones: Milestones, usecases: UseCasesTab, gantt: GanttView, settings: Settings };

// The printed page (item 438): every tab the file has, one after another, each under its own name, with the day it was published at the head.
// Only a published file draws it, and only while the browser is printing (stores/print.js).
function PrintStack({ tools }) {
  const name = data.value && data.value.project && data.value.project.name;
  return (
    <div class="print-stack">
      <div class="print-head"><b>{name}</b> <span>{publishedLine(asAt.value)}</span></div>
      {printTabs(tabs.value).map((v) => {
        const Tab = PAGES[v];
        return <section class="print-tab" key={v}><h2 class="print-tab-title">{titleOf(v)}</h2><Tab tools={tools} /></section>;
      })}
    </div>
  );
}

// Row 876: on a tab change only (the view name changes, never a redraw in place) <main> gets .view-in, which shell.css animates under
// no-preference only; the class comes off when it ends, so the next change starts it again.
function useViewEnter() {
  const was = useRef(view.value);
  useLayoutEffect(() => {
    if (fromFile.value || was.current === view.value) return;      // a published file does not fade on a tab change
    was.current = view.value;
    const el = document.getElementById("main");
    if (!el) return;
    el.classList.remove("view-in");
    void el.offsetWidth;
    el.classList.add("view-in");
    const done = (e) => { if (e.target !== el) return; el.classList.remove("view-in"); el.removeEventListener("animationend", done); };   // not a child's own animation ending
    el.addEventListener("animationend", done);
  }, [view.value]);
}

function skipToMain(e) {
  e.preventDefault();
  const m = document.getElementById("main");
  if (m) m.focus();
}

export function App({ tools: given }) {
  useViewEnter();
  // item 349: the Dashboard as at a day is read only: the page draws it as a published file is drawn, with no Edit part at all (no
  // Edit, Publish, menu, peek tools, Help, palette or ask panel), behind its banner; Back to now gives them back.
  const past = !!rebuilt.value && !fromFile.value;
  const tools = past ? null : given;
  const own = isPageView(view.value) && shownTabs.value.includes(view.value) && addedPage.value ? AddedPage :      // row 1252
     (shownTabs.value.includes(view.value) && PAGES[view.value]) || Dashboard;   // a view the file or editor does not offer falls back to the dashboard
  const Published = view.value === "published" && !fromFile.value && tools && tools.PublishedPage;      // row 1087: the Published reports page is the editor's; a published file never has it
  const Page = Published ? Published : view.value !== "usecases" ? own : fromFile.value ? UseCasesTab : (tools && tools.UseCasesPage) || Dashboard;   // the Use cases page is the editor's; a published file has its own view-only tab
  const CritBanner = !fromFile.value && tools && tools.CriticalBanner && classicTheme() ? tools.CriticalBanner : null;      // row 1046: a critical notice (upgrade required) also shows a banner until it is read; the editor only, Classic only (as the bell)
  const DemoBanner = !fromFile.value && tools && tools.DemoBanner;         // #731: the demo data line (Edit only); a published file has none, nor has any page drawn from one
  const Toast = tools && tools.Toast;
  const RowMenu = tools && tools.RowMenu;               // the right-click menu on a work item (#97); a published file has none
  const Layer = tools && tools.HelpLayer;                // Help (#82) sits over the open page; a published file has none
  const Pal = tools && tools.Palette;                    // the command palette (#198); a published file has none
  const Strip = tools && tools.ReadyStrip;               // row 2289: the loading strip under the top bar on a later start (Edit, Classic only)
  const Banner = tools && tools.ReadyBanner;            // row 2397: the failed check's banner (and Settings' shortcut note) under the top bar, page wide (Edit, Classic only)
  const Splash = tools && tools.ReadySplash;           // row 1626: the readiness splash over the whole window while ask clark is checked (Edit, Classic only); a published file has none
  const Ask = tools && tools.AskPanel;                   // the ask panel (#47a) sits over the open page; a published file has none
  const HPeek = tools && tools.HelpPeek;                 // the Help peek (#645) sits at the right edge over the open page; a published file has none
  const FbTag = tools && tools.FeedbackTag;             // the Feedback tag (#1298) on the right edge in Help and Settings; a published file has none
  const stacked = fromFile.value && printing.value && status.value === "ready";
  // #656: with no project open Settings still opens, for its Projects card (Add project) and its Data card: a first install has no other way to make a project
  const bare = status.value === "none" && view.value === "settings" && !fromFile.value && !!tools && !!tools.Projects;
  const body = bare ? <Settings tools={tools} /> : status.value === "ready" ? <>{past ? <AsAtBanner /> : null}<Page tools={tools} /><Leaving /></> : <Gate tools={tools} />;
  const AddDialog = tools && tools.AddDialog;
  const Boxes = tools && tools.Boxes;                    // the boxes Settings opens (item 444): the project form and Import workbook; a published file has none
  const UcBoxes = tools && tools.ucEdit && tools.ucEdit.Boxes;      // the Dashboard's use case boxes (#455): beside <main>, which they make inert
  const MsLayers = tools && tools.MsLayers;              // the milestone picker and an archived milestone's peek (Edit only)
  return (
    <>
      <a class="skip" href="#main" onClick={skipToMain}>Skip to content</a>      {/* row 862: the first Tab stop; Enter puts focus in <main> and leaves the address (the router's hash) alone */}
      {Splash ? <Splash /> : null}
      <TopBar tools={tools} />
      {Strip ? <Strip /> : null}
      {Banner ? <Banner settings={view.value === "settings"} /> : null}
      {CritBanner ? <CritBanner /> : null}
      {DemoBanner ? <DemoBanner /> : null}
      <main id="main" tabIndex={-1} aria-busy={status.value === "loading" && !isFile() ? "true" : undefined}>{stacked ? <PrintStack tools={tools} /> : Layer ? <Layer>{body}</Layer> : body}</main>
      {publication.value ? <footer class="pubfoot num" id="publication-footer">{asAt.value ? `Published ${plainDate(asAt.value)}. ` : ""}Publication {publication.value}.</footer> : null}
      {Ask ? <Ask /> : null}
      {HPeek && status.value === "ready" ? <HPeek /> : null}
      {status.value === "ready" ? <Peek tools={tools} /> : null}
      {FbTag ? <FbTag /> : null}
      {Toast ? <Toast /> : null}
      {RowMenu ? <RowMenu /> : null}
      {Pal ? <Pal /> : null}
      {AddDialog ? <AddDialog /> : null}
      {Boxes ? <Boxes /> : null}
      {UcBoxes ? <UcBoxes /> : null}
      {MsLayers && status.value === "ready" ? <MsLayers /> : null}
    </>
  );
}
