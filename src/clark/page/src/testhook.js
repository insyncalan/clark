// The browser tests' way into the page (#63, #42): window.clarkPage. Only the test build (main-test.jsx) imports this file, so
// neither the served page nor a published file carries it. `tools` is what Edit adds; Help (#82) is among them.
import { workSelection } from "./stores/selection.js";
import { switchTabs, settingsProjectData, settingsRead, data, show, openPeek, closePeek, setProject, setFilters, setQuery, peek, project, f } from "./stores/report.js";
import { markChanged, changed, useClock } from "./stores/changed.js";
import { change, toast } from "./stores/changes.js";
import { startReadiness, readiness, clock } from "./edit/readinessStore.js";
import { welcomeHeld } from "./stores/profile.js";
import { openImport, openExport } from "./edit/wordState.js";
import { closeAfter, CLOSE_MS } from "./edit/publishState.js";
import { openContext, toggleContext, closeContext, contextOpen, useContextText } from "./help/helpStore.js";

// The finished Publish dialog closes by itself after CLOSE_MS (#437). In the test build it stays open until a test asks, so the many
// tests that read the finished dialog never race its timer; a test that wants the close sets a time with publishCloseMs(ms).
export function install(tools) {
  // #174: the first-run welcome would greet every test that starts on a fresh store; it is held back here unless the test set
  // window.__clarkWelcome before the page loaded (test_welcome.py). The served page has no such hold.
  welcomeHeld.value = !window.__clarkWelcome;
  closeAfter.ms = null;
  // The Help peek (#645): the tests' stand-in for contextText (useText) lives here, in the test build, never in the served page.
  const peekHelp = Object.freeze({ open: openContext, toggle: toggleContext, close: closeContext, isOpen: () => contextOpen.value, useText: useContextText });
  const help = tools && tools.help ? { help: Object.freeze({ open: tools.help.open, close: tools.help.close, isOpen: tools.help.isOpen, peek: peekHelp }) } : {};
  window.clarkPage = Object.freeze({ show, setQuery, openPeek, closePeek, setProject, setFilters, filters: () => f.value, peek: () => peek.value, project: () => project.value, selected: () => workSelection.ids.value.slice(),
    refreshed: () => tools.notices.refreshed(),            // row 1046: the tests raise the "Database refreshed" toast as clark will
    pushNotices: (list) => tools.notices.push(list),      // row 1046: the tests push notices as clark will
    switchTabs: (on) => { switchTabs.value = !!on; },      // row 1299 AP11: the project tabs' switch is off in the served page; the tests of a tab click turn it on
    data: () => data.value, settingsProjectData: () => settingsProjectData(), settingsRead: () => settingsRead.value,      // row 1299 AP11: the tests read what the project cards are given
    changeFor: (code, req, done) => change(req, done, { code }), toast: () => toast.value,      // a change for a Settings tab's project, as a card makes it
    readiness: Object.freeze({ start: startReadiness, view: () => readiness.value, clock }),      // row 1626 AP19: the tests run a check as the runs row will
    markChanged, changed: () => changed.value.slice(), useClock,
    openWordExport: () => openExport(),      // row 1281: the profile menu has no Export to Word; Settings › Data and the Publish box are the ways in
    openWordImport: () => openImport(),      // row 1063: the profile menu no longer has Import from Word; the box and route stay
    publishCloseMs: (ms) => { if (ms !== undefined) closeAfter.ms = ms; return { now: closeAfter.ms, page: CLOSE_MS }; },
    withoutBoard: () => { tools.Board = undefined; data.value = { ...data.value }; },      // row 1084: the filter line drawn as it is where there is no board
    changeData: (fn) => { data.value = fn(data.value); },      // #970: a test adds or removes a work item as the data being read again does
    showHealth: (health, reason) => { data.value = { ...data.value, project: { ...data.value.project, health, health_reason: reason } }; }, ...help });
}
