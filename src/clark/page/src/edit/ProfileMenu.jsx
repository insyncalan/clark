// The profile circle and its menu (#77, #147), Edit parts only: what the page can do. Publish opens the dialog (#43). Preview opens
// the page as it would be published in a new tab, and Export downloads the project's workbook; both ask the server (publishApi.js)
// and neither publishes or saves a file. Export to Word and Import from Word (#48) open their own boxes (Word.jsx); Import from Word is not in this menu (row 1063). Settings is a page opened from this menu (row 976: no top-bar tab), Help is the Help page. The tooltip lists the entries that carry a short
// word (`tip`), so it follows the entries; Help has none, as its "?" key is its own way in. The accessible name is just "Your menu".
// Appearance (Light, Dark, System) is in the Cards menu (#179) and not in the Classic one (row 1627; Cards is frozen, the owner 19-11); the top line is the name and email from Settings › Personal (#180).
import { useEffect } from "preact/hooks";
import { Menu } from "../components/Menu.jsx";
import { data, tabs, show, showSettings, project, mode, view, status } from "../stores/report.js";
import { openInNewTab } from "../router.js";
import { openHelp, openContext } from "../help/helpStore.js";
import { openPublish, lastLine } from "./Publish.jsx";
import { BarToast } from "./BarToast.jsx";
import { latest } from "./publishState.js";
import { note, say, closeNote, noteTimer } from "./menuNote.js";
import { holdOn } from "../stores/toastClock.js";
import { previewRequest, exportRequest, words } from "./publishApi.js";
import { showPublished } from "./PublishedReports.jsx";
import { appearance, setAppearance, MODES } from "../stores/appearance.js";
import { profile, loadProfile, wantName } from "../stores/profile.js";
import { openExport } from "./wordState.js";
import { classicTheme } from "../components/Contents.jsx";
import { version, loadVersion } from "../stores/version.js";
import { toast } from "../stores/changes.js";
import { ToastCard, ToastBar, startHeld, keepFocus } from "./ToastCard.jsx";
import { actionIcon } from "../menuIcons.js";
import { Welcome } from "./Welcome.jsx";
import { narrowHeader } from "./narrowHeader.js";
import { openPalette } from "./Palette.jsx";
import { askOn } from "./askState.js";
import { closePanel, openPanel, panelOpen } from "./askPanelState.js";

export const MENU_NAME = "Your menu";
const LOOK_WORDS = { light: "Light", dark: "Dark", system: "System" };
const TIP_ORDER = ["preview", "export", "publish"];      // row 1281, Classic only: the tooltip names Preview, Export, Publish in the ticket order; the Cards theme keeps the menu's own order
export const menuTip = (items) => `${MENU_NAME}: ${(classicTheme() ? TIP_ORDER.map((id) => items.find((i) => i.id === id && i.tip)).filter(Boolean) : items.filter((i) => i.tip)).map((i) => i.tip).join(", ")}`;

// What Preview, Export or Publish did, in words (menuNote.js). The change toast is for Edit only, and this menu is in View too.
export { note };

// The note itself. There is one live region on the page: in Edit it is the change toast's (Toast.jsx shows this note in it, so
// the two never sit on top of each other), and in View, where there is no change toast, the menu has its own, which also draws About you's own toasts (aboutYouToast.js).
export function MenuNote() {
  const n = note.value;
  return n ? (
    <div class={`toast ${n.kind}`} key={n.id} data-kind={n.kind} role={n.kind === "problem" ? "alert" : undefined} ref={startHeld(noteTimer)} {...holdOn(noteTimer)}>
      <span class="toast-text">{n.text}</span>
      <button type="button" class="toast-btn" data-dismiss aria-label="Dismiss this message" onClick={() => { keepFocus(); closeNote(); }}>Close</button>
      <ToastBar kind={n.kind} />
    </div>
  ) : null;
}

const isAnswer = (r) => r.body && typeof r.body.message === "string" && typeof r.body.code === "string";

// The new tab is opened first and pointed at the page by the router (openInNewTab), which is the one place that sets an address.
export async function preview() {
  let r = null;
  const opened = await openInNewTab(async () => {
    r = await previewRequest(project.value);
    return r.status === 200 && r.body && typeof r.body.url === "string" ? r.body.url : null;
  });
  if (opened) { say("note", r.body.message); return; }
  say("problem", r && r.status === 200 ? "The preview could not be opened. Allow pop-ups for this page, then try again." : words(r, "preview"));
}

const exporting = new Set();                         // one export at a time for a project: a second click on it while one runs does nothing (#181)

// Row 1737: `also` (codes of other projects) goes in the same workbook, named by `which`. Returns false when nothing was saved, else how many
// projects are in the saved file (1 + the codes of `also` the server did not leave out; a number, so it is true).
export async function exportExcel(which, also) {
  const code = which || project.value;
  if (exporting.has(code)) return false;                 // true only when the file was saved (Data's "Saved N of M" counts it)
  exporting.add(code);
  let r;
  try { r = await exportRequest(code, also); } finally { exporting.delete(code); }
  if (r.status !== 200 || !r.blob) {
    say("problem", isAnswer(r) && [400, 404, 409].includes(r.status) ? r.body.message : words(r, "export"));
    return false;
  }
  // A download anchor on a blob: this saves a file, it does not navigate (only router.js touches history or the address).
  const url = URL.createObjectURL(r.blob), a = document.createElement("a");
  a.href = url; a.download = r.name || `${code}.xlsx`; a.hidden = true;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10000);
  say("done", `Your browser has saved “${a.download}”.${r.warning ? " " + r.warning : ""}`);
  return 1 + (also || []).length - (r.skipped || []).length;
}

export function ProfileMenu() {
  useEffect(() => { loadProfile(); if (classicTheme()) loadVersion(); }, []);
  // Row 786: with no project open the circle is still there, with the entries that need no project (Settings, Appearance, Help); Publish and the rest wait for the report, or Publish would open without the project's client folder
  const open = !!data.value;
  if (!open && status.value !== "none") return null;      // while the report loads (or failed) there is still no circle, as before
  const pub = { id: "publish", name: "Publish…", tip: "Publish", icon: actionIcon("publish") }, pre = { id: "preview", name: "Preview the page in a new tab", tip: "Preview", icon: actionIcon("preview") };
  const exc = { id: "export", name: "Export to Excel", tip: "Export", icon: actionIcon("exportExcel") }, wrd = { id: "word-export", name: "Export to Word", icon: actionIcon("exportWord") };
  const classic = classicTheme();
  const items = open ? (classic ? [pre, exc, pub] : [pub, pre, exc, wrd]) : [];      // row 1281, Classic only: Preview, Export to Excel, Publish… (Export to Word is in Settings › Data and the Publish box); the Cards theme keeps its order, its Word entry and its tooltip
  if (open && tabs.value.includes("published")) items.push({ id: "published", name: "Published reports", icon: actionIcon("published") });
  if (tabs.value.includes("settings")) items.push({ id: "settings", name: "Settings", icon: actionIcon("settings") });      // row 1092: after Published reports, before the Appearance group, always (no short word, so the tooltip is as it was)
  items.push({ id: "help", name: "Help", icon: actionIcon("help"), ...(classic && version.value ? { aside: `clark ver. ${version.value}` } : {}) });      // row 1281, Classic only: the running version, right-aligned on the Help line
  // Who you are (#180), the top line: the name in bold with the email under it, or only the name; with neither, a link that opens
  // Settings › Profile and puts the cursor in the name box. Only what was typed in Settings: clark never makes up an email.
  const me = profile.value;
  const named = !!(me.name || me.email);
  const tip = menuTip(items);
  const last = lastLine(latest.value);
  // The last-published note is hidden from the bar in a narrow window, so the menu says it too; a separator sets the settings apart.
  // Appearance (#179; its group is called Appearance in the menu and in Settings): the same three choices as Settings › Personal, in the same order, below the separator that divides the actions
  // (Publish, Preview, Export) from the settings entries; the one in use is marked. One signal feeds both places.
  // Row 1627 (the owner 25-11), Classic only: the group is gone (it was row 1281's pill line), so one separator sets the actions apart from Help; the
  // Cards theme keeps its three rows exactly as they were (frozen, the owner 19-11).
  const look = classic ? [] : [{ id: "look-lab", lab: "Appearance", row: classic }, ...MODES.map((m) => ({ id: `look-${m}`, name: LOOK_WORDS[m], ...(classic ? {} : { icon: actionIcon("look" + m[0].toUpperCase() + m.slice(1)) }), checked: appearance.value === m }))];
  const actions = items.filter((i) => ["publish", "preview", "export", "word-export", "published", "settings"].includes(i.id)), rest = items.filter((i) => !actions.includes(i));
  const who = named ? { id: "who", head: { name: me.name || me.email, line: me.name ? me.email : "", title: [me.name, me.email].filter(Boolean).join("\n") } }
    : { id: "who", name: "Add your name in Settings", link: true, icon: actionIcon("profile") };
  // item 1177: at 900 px and narrower the header has no search or ask clark button; they are the first two entries here (ask clark only while asking is on)
  const near = narrowHeader.value ? [{ id: "search", name: "Go to or do", icon: actionIcon("search") }, ...(askOn.value ? [{ id: "ask", name: "ask clark", icon: actionIcon("ask") }] : [])] : [];
  const shown = [...(named ? [who, ...near] : [...near, who]), ...actions, { id: "sep", sep: true }, ...look, ...(look.length && rest.length ? [{ id: "sep", sep: true }] : []), ...rest, ...(last ? [{ id: "sep", sep: true }] : []), ...(last ? [{ id: "note", lab: last }] : [])];   // a separator sets the settings entries apart from the look group
  const pick = (id) => {
    if (id === "search") openPalette();
    else if (id === "ask") { if (panelOpen.value) closePanel(); else openPanel(); }
    else if (id === "publish") openPublish();
    else if (id === "preview") preview();
    else if (id === "export") exportExcel();
    else if (id === "published") showPublished();
    else if (id === "word-export") openExport();
    else if (id === "who") { wantName.value = true; showSettings("profile"); }
    else if (id.startsWith("look-")) setAppearance(id.slice(5));
    else if (id === "settings") show("settings");
    else if (id === "help") { const b = document.getElementById("profile-btn"); if (b) b.focus(); if (!openContext()) openHelp(); }       // row 896: the same peek as the ? key, with the open page's articles; the full Help is its foot link
  };
  return (
    <>
      <Menu id="profile-btn" btnCls="me" icon="user" label="" chevron={false} ariaLabel={MENU_NAME} tip={tip} menuId="profile-menu" menuLabel={MENU_NAME} items={shown} onPick={pick} onOpen={classic ? loadVersion : undefined} />
      {open ? <Welcome /> : null}{/* #174: the first-run name prompt, asked once (Welcome.jsx) */}
      {mode.value !== "edit" && view.value === "dashboard" ? <div class="toasts" role="status" aria-live="polite">{toast.value && toast.value.own ? <ToastCard t={toast.value} /> : <BarToast />}<MenuNote /></div> : null}      {/* the Dashboard in View: About you's own toast, with Undo, too (item 429), and one made in View (item 439) */}
    </>
  );
}
