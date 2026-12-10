// Settings › Version and updates › Notices (row 1710, part B of 1046): the file or folder the bell reads. One field and one Save; the server's setter checks
// the path and saves it (POST /api/notices {path}), so the words of a refusal are the server's own. An empty field turns notices off. Edit parts only: a published file has no Settings.
import { useEffect, useRef, useState } from "preact/hooks";
import { noticesRead, noticesChange } from "./publishApi.js";
import { loadNotices } from "./noticesState.js";

const FAILED = "Saving did not work. Try again.";
const said = (b) => (b && typeof b.code === "string" && /^[a-z_]+$/.test(b.code) && typeof b.message === "string" && b.message ? b.message : FAILED);

NoticesSettings.chip = "Notices";                           // the Settings chip says the card's heading (components/Views.jsx)
export function NoticesSettings() {
  const [text, setText] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const field = useRef(null);
  const typed = useRef(false);                              // the first read never overwrites what a person has already typed
  useEffect(() => {
    let live = true;
    noticesRead().then((r) => { if (live && !typed.current && r && r.status === 200 && r.body && typeof r.body.path === "string") setText(r.body.path); });
    return () => { live = false; };
  }, []);
  async function save(e) {
    if (e) e.preventDefault();
    if (busy) return;
    setBusy(true);
    setMsg("");
    const r = await noticesChange(field.current ? field.current.value : text);     // what the field holds now, not the last draw
    setBusy(false);
    if (r && r.status === 200 && r.body && r.body.ok === true) { setText(r.body.path); loadNotices(); return; }     // the bell reads from the new place now, not in 5 minutes
    setMsg(said(r && r.body));
  }
  return (
    <section class="frame setting" id="notices-settings">
      <h2 id="notices-settings-h" tabIndex={-1}>Notices</h2>
      <p class="muted" id="notices-help">This file or folder holds your notices. It is only read, never changed. Leave it empty to turn notices off.</p>
      <form class="row" onSubmit={save}>
        <input type="text" id="notices-path" ref={field} name="notices-path" aria-label="Notices" aria-describedby="notices-help" autocomplete="off" spellcheck={false} value={text}
          onInput={(e) => { typed.current = true; setText(e.currentTarget.value); }} />
        <button type="submit" class="btn" id="notices-save" disabled={busy}>Save</button>
      </form>
      <div class="pub-msg" role="status" aria-live="polite">{msg ? <p class="error">{msg}</p> : null}</div>
    </section>
  );
}
