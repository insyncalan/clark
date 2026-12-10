// Row 1736 AP1: what the Projects overview's bulk bar sends (projectsBulk.js asks for these). A change to a project is the page's ordinary change (kind "projects", one step each,
// for that project's code); a read folder goes by /api/ask-folders (add, and its undo); the asking switch by /api/ask-enabled (one switch for this computer). Each answer is {step}
// when clark kept the change, or null when it refused (nothing then to undo). Never a throw.
import { token } from "../stores/report.js";
import { zoneFetch } from "../api.js";
import { sendChange, sendUndo } from "../api.js";

async function call(method, path, body) {
  try {
    const headers = { "X-Clark-Token": token() };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const r = await zoneFetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), cache: "no-store" });
    const b = await r.json().catch(() => null);
    return r.ok && b && b.ok === true ? b : null;
  } catch (e) {
    return null;
  }
}

export const projectsBulkApi = {
  change: async (code, fields) => {
    const r = await sendChange(code, { kind: "projects", op: "update", changes: fields, place: "menu" });
    return r.ok && r.reply.apply_id ? { step: r.reply.apply_id } : null;
  },
  setAsking: async (on) => { const b = await call("POST", "/api/ask-enabled", { enabled: on }); return b && b.apply_id ? { step: b.apply_id } : null; },
  foldersOf: async (code) => { const b = await call("GET", `/api/ask-folders?project=${encodeURIComponent(code)}`); return b && Array.isArray(b.folders) ? b.folders.filter((p) => typeof p === "string") : []; },
  addFolder: async (code, path) => { const b = await call("POST", "/api/ask-folders", { project: code, action: "add", path }); return b && b.apply_id ? { step: b.apply_id } : null; },
  undo: async (s) => {
    if (s.kind === "change") await sendUndo(s.code, s.step);
    else if (s.kind === "folder") await call("POST", "/api/ask-folders", { project: s.code, action: "undo", apply_id: s.step });
    else await call("POST", "/api/ask-enabled", { undo: s.step });
  },
};
