import { zoneFetch } from "../api.js";
// The page's one way to ask for an AI suggestion (#72). Two clients with the same methods: the STUB (canned replies, no network, for
// tests) and realAiClient below (one fetch to the server's route, a stop signal, one fixed error line for any failure):
//   status()                     -> "ready" | "off" | "not_signed_in" | "busy"   (the card does not ask unless it is "ready")
//   live(request, signal)        -> Promise of {answer, count}: the slash editor's test on the picked work items (read only; the server sends back no change);
//                                   rejects with the server's own line when it gives one
//   suggest(request, signal)     -> Promise of {html, notes: [string], changes: [{op: "same"|"del"|"add", text}]}; rejects on a
//                                   failure, and with an AbortError when the signal stops it
// request is {option, place, text, instruction}: the chosen text, the option and Ask…'s one line, and nothing else.

const escape = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

// A word by word comparison for the stub's canned reply (the server's word_diff does this for the real one).
export function wordChanges(from, to) {
  const a = String(from).split(/\s+/).filter(Boolean), b = String(to).split(/\s+/).filter(Boolean);
  const n = a.length, m = b.length;
  const t = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) t[i][j] = a[i] === b[j] ? t[i + 1][j + 1] + 1 : Math.max(t[i + 1][j], t[i][j + 1]);
  const out = [];
  const put = (op, text) => { const last = out[out.length - 1]; if (last && last.op === op) last.text += " " + text; else out.push({ op, text }); };
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (a[i] === b[j]) { put("same", a[i]); i++; j++; }
    else if (t[i + 1][j] >= t[i][j + 1]) put("del", a[i++]);
    else put("add", b[j++]);
  }
  while (i < n) put("del", a[i++]);
  while (j < m) put("add", b[j++]);
  return out;
}

// A stub whose answers are set by `opts`, read on every call so a test can change them: state (the status), fail (reject), hold (wait for
// release()), reply (a function from the request to the answer; the default shortens the text to its first six words).
export function stubAiClient(opts = {}) {
  let gate = null, open = null;
  const client = {
    opts,
    calls: [],
    status: () => opts.state || "ready",
    release() { if (open) open(); },
    live(request) {
      client.calls.push(request);
      if (opts.fail) return Promise.reject(new Error("canned failure"));
      return Promise.resolve({ answer: opts.answer || "", count: (request.items || []).length + (request.sections || []).length });
    },
    suggest(request, signal) {
      client.calls.push(request);
      return new Promise((resolve, reject) => {
        const stop = () => reject(Object.assign(new Error("stopped"), { name: "AbortError" }));
        if (signal && signal.aborted) return stop();
        if (signal) signal.addEventListener("abort", stop, { once: true });
        const finish = () => {
          if (opts.fail) return reject(new Error("canned failure"));
          const text = String(request.text || "");
          const words = text.split(/\s+/).filter(Boolean);
          const made = opts.reply ? opts.reply(request) : { text: words.slice(0, 6).join(" ") + (words.length > 6 ? "." : "") };
          const html = made.html || "<p>" + escape(made.text) + "</p>";
          resolve({ html, notes: made.notes || [], changes: made.changes || wordChanges(text, made.text !== undefined ? made.text : text) });
        };
        if (opts.hold) { gate = new Promise((r) => { open = r; }); gate.then(finish); } else setTimeout(finish, opts.delay || 0);
      });
    },
  };
  return client;
}

// ---------------------------------------------------------------------------------------------------------------- the real client
export const AI_FAILED_LINE = "No suggestion came back. Try again.";
const STATES = ["ready", "off", "not_signed_in", "busy"];

// The server's three routes: GET /api/ai/status, POST /api/ai/suggest and POST /api/ai/stop. `token` gives the page's token for the
// X-Clark-Token header (passed in, so this file reads nothing of the page's own state); `fetchFn` is a seam for tests. Nothing is kept
// in the browser. The same two methods as the stub, plus refresh() (ask the server for the state and its plain line; resolves to the
// state) and line() (that line, "" until the server has answered). Until it has answered, or if it cannot be reached, AI reads as off
// (nothing is sent on a guess). A failure of any kind rejects with one Error holding the fixed line; the card has its own words.
export function realAiClient({ token, fetchFn } = {}) {
  const send = (method, path, body, signal) => (fetchFn || zoneFetch)(path, {
    method, signal, cache: "no-store",
    headers: Object.assign({ "X-Clark-Token": token ? token() : "" }, body === undefined ? {} : { "Content-Type": "application/json" }),
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let state = "off", words = "", gone = false;
  return {
    status: () => state,
    missing: () => gone,                       // true once the status route answered 404: the AI service is not in this version
    line: () => words,
    async refresh() {
      try {
        const r = await send("GET", "/api/ai/status");
        gone = r.status === 404;
        const b = await r.json().catch(() => null);
        if (r.status === 200 && b && b.ok === true && STATES.includes(b.state)) { state = b.state; words = typeof b.line === "string" ? b.line : ""; }
        else { state = "off"; words = ""; }
      } catch (e) { state = "off"; words = ""; gone = false; }
      return state;
    },
    // The live test (row 1425, AP1 and AP2): POST /api/ai/live with {project, text, items}. A run that was stopped or did not answer is a 200 with ok:false and
    // the server's own line, which is kept; any other failure is the fixed line. The reply's `changes` is never read: a live run is read only.
    async live(request, signal) {
      const stopped = () => Object.assign(new Error("stopped"), { name: "AbortError" });
      if (signal && signal.aborted) throw stopped();
      const ctl = new AbortController();
      const onAbort = () => { ctl.abort(); send("POST", "/api/ai/stop", {}).catch(() => {}); };
      if (signal) signal.addEventListener("abort", onAbort, { once: true });
      try {
        const r = await send("POST", "/api/ai/live", { project: request.project, text: request.text, items: request.items, ...(request.sections && request.sections.length ? { sections: request.sections } : {}) }, ctl.signal);
        const b = await r.json().catch(() => null);
        if (signal && signal.aborted) throw stopped();
        if (r.status === 200 && b && b.ok === true && typeof b.answer === "string" && Number.isInteger(b.count)) return { answer: b.answer, count: b.count };
        if (b && (b.code === "off" || b.code === "not_signed_in")) state = b.code;
        throw new Error(b && b.ok === false && typeof b.message === "string" && b.message ? b.message : AI_FAILED_LINE);
      } catch (e) {
        if (e && e.name === "AbortError") throw stopped();
        throw e instanceof Error && e.message ? e : new Error(AI_FAILED_LINE);
      } finally {
        if (signal) signal.removeEventListener("abort", onAbort);
      }
    },
    async suggest(request, signal) {
      const stopped = () => Object.assign(new Error("stopped"), { name: "AbortError" });
      if (signal && signal.aborted) throw stopped();
      const ctl = new AbortController();
      const onAbort = () => { ctl.abort(); send("POST", "/api/ai/stop", {}).catch(() => {}); };      // the stop route ends the run on the server
      if (signal) signal.addEventListener("abort", onAbort, { once: true });
      try {
        const body = { option: request.option, place: request.place, text: request.text, instruction: request.instruction || "" };
        const r = await send("POST", "/api/ai/suggest", body, ctl.signal);
        const b = await r.json().catch(() => null);
        if (signal && signal.aborted) throw stopped();
        if (r.status === 200 && b && b.ok === true && typeof b.html === "string") {
          return { html: b.html, notes: Array.isArray(b.notes) ? b.notes.filter((n) => typeof n === "string") : [], changes: Array.isArray(b.changes) ? b.changes : [] };
        }
        if (b && (b.code === "off" || b.code === "not_signed_in")) state = b.code;
        throw new Error(AI_FAILED_LINE);
      } catch (e) {
        if (e && e.name === "AbortError") throw stopped();
        throw new Error(AI_FAILED_LINE);
      } finally {
        if (signal) signal.removeEventListener("abort", onAbort);
      }
    },
  };
}
