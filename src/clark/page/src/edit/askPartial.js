// Row 1419 (slice 2, Classic only): the partial text of an answer while it arrives. Pure functions, so the page tests run the real code under node.
// The server sends the reply as one JSON object per line: {"partial": text} for each piece and last {"final": the ordinary body, "status": n}.
// The partial text is only drawn as the last assistant turn; the final answer replaces it. Nothing here offers a change or trusts a citation.

export const MAX_PARTIAL = 60000;           // what is held and drawn of a partial answer, in characters
const MARK = /^\s*(CITE|CHANGE|DRAFT)\s*:/i;
const HIDDEN = /[\p{Cf}\p{Co}]/u;           // an invisible character: a line holding one could be a marker in disguise, so it is not drawn

/** The text to draw for the partial text so far: whole lines only (a line is held back until its end is seen), no CITE, CHANGE or DRAFT line
 *  and no line with an invisible character in it. Anything that is not text is "". */
export function partialView(text) {
  if (typeof text !== "string") return "";
  const end = text.lastIndexOf("\n");
  if (end < 0) return "";
  const lines = text.slice(0, end + 1).split("\n");
  lines.pop();
  const kept = lines.filter((l) => !MARK.test(l) && !HIDDEN.test(l));
  return (kept.length ? kept.join("\n") + "\n" : "").slice(0, MAX_PARTIAL);
}

/** Reads the reply to the ask. A streamed reply (application/x-ndjson) hands each piece to `onPiece` as its line ends and gives back {status, body} of the final line;
 *  a stream that ends with no final line is {status: 0, body: null}. Any other reply is the one JSON body, as always. */
export async function readReply(r, onPiece) {
  const type = (r.headers && r.headers.get && r.headers.get("Content-Type")) || "";
  if (!/^application\/x-ndjson/i.test(type) || !r.body || !r.body.getReader) return { status: r.status, body: await r.json().catch(() => null) };
  const reader = r.body.getReader(), decoder = new TextDecoder();
  let held = "", out = { status: 0, body: null };
  const one = (line) => {
    let o = null;
    try { o = JSON.parse(line); } catch (e) { return; }
    if (!o || typeof o !== "object") return;
    if (typeof o.partial === "string") onPiece(o.partial);
    else if ("final" in o && Number.isInteger(o.status)) out = { status: o.status, body: o.final && typeof o.final === "object" ? o.final : null };
  };
  for (;;) {
    const got = await reader.read();
    if (got.done) break;
    held += decoder.decode(got.value, { stream: true });
    const parts = held.split("\n");
    held = parts.pop();
    parts.forEach(one);
  }
  held += decoder.decode();
  if (held.trim()) one(held);
  return out;
}
