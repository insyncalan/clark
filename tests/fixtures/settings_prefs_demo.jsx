// Test-only (tests/test_settings_preferences_1535.py): the Settings Backups card with the house question layer, over a fake server, never part of clark's bundle.
import { render } from "preact";
import { Safety } from "@src/edit/Safety.jsx";
import { AskLayer } from "@src/edit/Bulk.jsx";

const T = { replies: {}, calls: [], reloads: 0, memory: {} };
window.T = T;
T.local = { m: {}, get length() { return Object.keys(this.m).length; }, key(i) { return Object.keys(this.m)[i] ?? null; }, getItem(k) { return k in this.m ? this.m[k] : null; }, setItem(k, v) { this.m[k] = String(v); }, removeItem(k) { delete this.m[k]; } };
const fake = { getItem: (k) => (k in T.memory ? T.memory[k] : null), setItem: (k, v) => { T.memory[k] = v; }, removeItem: (k) => { delete T.memory[k]; } };
const answer = (key) => { T.calls.push(key); return Promise.resolve(T.replies[key]); };
const api = { list: () => answer("list"), preview: () => answer("preview"), restore: () => answer("restore"), setCopyFolder: () => answer("copy"), resetPrefs: () => answer("resetPrefs") };
T.mount = () => {
  const root = document.getElementById("root");
  root.innerHTML = '<div id="host" style="padding:16px"></div>';
  render(<><Safety api={api} reload={() => { T.reloads += 1; }} store={fake} local={T.local} /><AskLayer /></>, document.getElementById("host"));
};
