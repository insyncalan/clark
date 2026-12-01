// Image gallery (#96), store type "gallery": its Edit part, filled in place. Up to six pictures, each with a caption and a
// description; each saved on its own (one change, one step, one Undo, place "report"); a picture through POST /api/section-image
// (pictureEdit.jsx), made smaller than in the one-picture templates so six fit one section. Taking a picture out takes its caption
// with it. Given { section, tools }. Limits are gallery.py's.
//
// Row 1233 (Classic only; Cards keeps the slot list, Slots below): the tiles. Up to six images in a grid (three across, two at half
// width and at 900 px; one shape for all), each a tile with a frame round the selected one; the dashed "Add an image" tile at the end;
// no image yet: one large dashed area. Add by the file window or by dropping files (up to six at once); a seventh is refused in words.
// The one icon toolbar sits above the grid (Columns, Shape of every image, Selected image, the plus at the right); each image has its move dots
// (top left, drag to reorder) and bin (top right) on hover or when selected, and the selected one its own focus dot. Every step (add, remove,
// move, focus, crop, shape, columns) is one change with one Undo, and its toast says so (stores/changes.js: 5 seconds, with the Undo link).
// The selected image's description and caption sit under the grid, then the count line. A body stays version 1 until an edit needs a
// version 2 field: opening, adding to a version 1 body and publishing never rewrite it. Words and numbers: logic/galleryWords.js.
import { useEffect, useRef, useState } from "preact/hooks";
import { LineField, CaptionField, PictureSlot, PicturesTotal, saveWords, wordsOf, sendPicture } from "./pictureEdit.jsx";
import { shrink, TYPES } from "./shrink.js";
import { pngOf } from "./fullFrame.js";
import { keepJpeg } from "./keepJpeg.js";
import { Crop } from "./FullImageCrop.jsx";
import { useNatural } from "./FullImage.jsx";
import { bodyFields, applyCrop, frameOfBody } from "../../logic/fullImageFrame.js";
import { say } from "../../stores/changes.js";
import { safeImage } from "../../templates/safe.js";
import { SLOTS as ALL, WORDS as W, SHAPES, SHAPE_ORDER, PICTURE_MAX, ORIGINAL_MAX, WIDTH_MAX, V1_LONGEST, V1_MOST, shownSlots, freeSlots } from "../../logic/galleryWords.js";
import { samplePicture } from "../samplePicture.js";
import { startOr, classicLook } from "../startingText.js";
import { picturesOf, stored } from "../../templates/pictures.jsx";
import { SLOTS } from "../../templates/Gallery.jsx";

const WORDS = { added: "Picture added.", removed: "Picture taken out." };
export const LONGEST = 1200;
export const MOST = 400 * 1024;              // gallery.py V1_PICTURE_MAX: this page still sends version 1 bodies (test_gallery_v2_survivors keeps them equal)

function itemsOf(v) {
  return v && v.items && typeof v.items === "object" && !Array.isArray(v.items) ? v.items : {};
}

// A caption or description of one picture: the items object saved whole, with that one field changed.
function ItemField({ section, slot, field, label, value, words, empty }) {
  const Box = field === "caption" ? CaptionField : LineField;          // item 1005: a caption is on the one editor, a description stays one line
  return (
    <Box section={section} field={`${field}-${slot}`} label={label} value={value} max={300} words={words} empty={empty}
      save={(v) => {
        const items = { ...itemsOf(wordsOf(section)) };
        const one = { ...(items[slot] || {}) };
        if (v) one[field] = v; else delete one[field];
        if (Object.keys(one).length) items[slot] = one; else delete items[slot];
        return saveWords(section, { items }, words);
      }} />
  );
}

export function Edit({ section }) {
  return classicLook() ? <Tiles section={section} /> : <Slots section={section} />;
}

// One image's description and caption (the selected tile's), under the grid.
function Fields({ section, slot, n, items }) {
  const it = items[slot] || {};
  return (
    <div class="tpl-gal-fields">
      <ItemField section={section} slot={slot} field="alt" label={<>{W.describe(n)} <span class="quiet">{W.describeHint}</span></>} value={it.alt} words={W.altSaved} />
      {!it.alt ? <p class="tpl-gal-warn" data-alt-note>{W.noDescription}</p> : null}
      <ItemField section={section} slot={slot} field="caption" label={<>{W.caption} <span class="quiet">{W.optional}</span></>} value={it.caption} words={W.captionSaved} />
    </div>
  );
}

const FRAMING = ["fx", "fy", "crop", "fit", "fill"];
const thousand = (n) => Math.max(0, Math.min(1000, Math.round(n)));
// What a body must carry to be version 2 (a version 1 body becomes one when columns, shape or order is sent: row 1620).
const upgrade = (v) => (v.v === 2 ? { v: 2 } : { v: 2, columns: 3 });
const typing = (t) => !!(t && t.closest && (t.closest("input, textarea, select, .tpl-gal-fields") || t.isContentEditable));      // any part of the words boxes counts: Delete there is the box's own

const P = {
  two: <><rect x="2" y="4" width="7" height="12" rx="1" /><rect x="11" y="4" width="7" height="12" rx="1" /></>,
  three: <><rect x="1.5" y="4" width="4.5" height="12" rx="1" /><rect x="7.7" y="4" width="4.5" height="12" rx="1" /><rect x="13.9" y="4" width="4.5" height="12" rx="1" /></>,
  "4:3": <rect x="3" y="5" width="14" height="10.5" rx="1.5" />,
  square: <rect x="4" y="4" width="12" height="12" rx="1.5" />,
  "16:9": <rect x="2" y="6" width="16" height="9" rx="1.5" />,
  whole: <rect x="3" y="5" width="14" height="10" rx="1.5" strokeDasharray="2 2" />,
  crop: <path d="M6 2v12h12M2 6h12v12" />,
  reset: <path d="M4 10a6 6 0 1 0 2-4.5M4 3v4h4" />,
  replace: <path d="M3 8h11l-3-3M17 12H6l3 3" />,
  remove: <path d="M4 6h12M8 6V4h4v2M6 6l1 10h6l1-10" />,
  add: <path d="M10 4v12M4 10h12" />,
};
const Icon = ({ name }) => <svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false" data-icon={name}>{P[name]}</svg>;
const Sep = () => <span class="fi-sep" role="separator" aria-orientation="vertical" />;
function Btn({ icon, name, act, on, onClick, disabled, danger }) {
  return (
    <button type="button" class={`fi-btn${on ? " on" : ""}${danger ? " danger" : ""}`} aria-label={name} data-tip={name} data-act={act || icon}
      aria-pressed={on === undefined ? undefined : on ? "true" : "false"} disabled={disabled} tabIndex={-1} onClick={onClick}>
      <Icon name={icon} />
    </button>
  );
}

// `a`: { columns, shape, canReset, canAdd, busy, ...handlers }. One tab stop; the arrow keys move along the bar.
function Bar({ a }) {
  const bar = useRef(null);
  const live = () => [...bar.current.querySelectorAll("button:not([disabled])")];
  const onKeyDown = (e) => {
    const keys = { ArrowRight: 1, ArrowLeft: -1, Home: "first", End: "last" };
    if (!(e.key in keys)) return;
    const all = live(), at = all.indexOf(document.activeElement);
    if (!all.length) return;
    e.preventDefault();
    const k = keys[e.key];
    const to = k === "first" ? 0 : k === "last" ? all.length - 1 : (at + k + all.length) % all.length;
    all.forEach((b, i) => { b.tabIndex = i === to ? 0 : -1; });
    all[to].focus();
  };
  const onFocusIn = (e) => { if (e.target.tagName === "BUTTON") live().forEach((b) => { b.tabIndex = b === e.target ? 0 : -1; }); };
  useEffect(() => {
    const all = [...bar.current.querySelectorAll("button")];
    if (all.some((b) => b.tabIndex === 0 && !b.disabled)) return;
    const f = all.find((b) => !b.disabled);
    all.forEach((b) => { b.tabIndex = b === f ? 0 : -1; });
  });
  const d = a.busy;
  return (
    <div class="fi-bar tpl-sbs-bar tpl-gal-bar" role="toolbar" aria-label={W.toolbar} aria-orientation="horizontal" ref={bar} onKeyDown={onKeyDown} onFocusIn={onFocusIn}>
      <span class="tpl-sbs-grp" role="group" aria-label={W.groups.columns}>
        <Btn icon="two" act="cols-2" name={W.columnsNames[2]} on={a.columns === 2} disabled={d} onClick={() => a.onColumns(2)} />
        <Btn icon="three" act="cols-3" name={W.columnsNames[3]} on={a.columns === 3} disabled={d} onClick={() => a.onColumns(3)} />
      </span>
      <Sep />
      <span class="tpl-sbs-grp" role="group" aria-label={W.groups.shape}>
        {SHAPE_ORDER.map((s) => <Btn key={s} icon={s} act={`shape-${s}`} name={W.shapeNames[s]} on={a.shape === s} disabled={d} onClick={() => a.onShape(s)} />)}
      </span>
      <Sep />
      <span class="tpl-sbs-grp" role="group" aria-label={W.groups.selected}>
        <Btn icon="crop" name={W.crop} disabled={d} onClick={a.onCrop} />
        <Btn icon="reset" name={W.reset} disabled={d || !a.canReset} onClick={a.onReset} />
        <Btn icon="replace" name={W.replace} disabled={d} onClick={a.onReplace} />
        <Btn icon="remove" name={W.remove} danger disabled={d} onClick={a.onRemove} />
      </span>
      <span class="fi-grow" />
      {a.canAdd ? <Btn icon="add" act="add-bar" name={W.addTile} disabled={d} onClick={a.onAdd} /> : null}
    </div>
  );
}

const Dots = () => <svg viewBox="0 0 13 13" width="13" height="13" fill="currentColor" aria-hidden="true" focusable="false"><circle cx="4" cy="3" r="1.2" /><circle cx="9" cy="3" r="1.2" /><circle cx="4" cy="6.5" r="1.2" /><circle cx="9" cy="6.5" r="1.2" /><circle cx="4" cy="10" r="1.2" /><circle cx="9" cy="10" r="1.2" /></svg>;
const Bin = () => <svg viewBox="0 0 20 20" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">{P.remove}</svg>;

// A stored image's crop as the Crop box starts from it (the whole image when none).
const frameOfItem = (it) => frameOfBody(it || {}).crop;

function Tiles({ section }) {
  const v = stored(section) || {};
  const pics = picturesOf(v), items = itemsOf(v);
  const shown = shownSlots(v, pics);
  const [pick, setPick] = useState("");
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);
  const input = useRef(null), again = useRef(null), root = useRef(null), grab = useRef(null), dotGrab = useRef(false), liveRef = useRef(null), timer = useRef(0);
  const [drag, setDrag] = useState(null);          // { from, over }: the move in progress
  const [cropping, setCropping] = useState("");     // the slot being cropped
  const [live, setLive] = useState(null);           // { slot, fx, fy }: the focus dot while it is dragged or nudged
  const now = shown.includes(pick) ? pick : shown[0];
  const two = v.v === 2;
  const cropUrl = cropping && shown.includes(cropping) ? safeImage(pics["o" + cropping] || pics[cropping]) : "";
  const info = useNatural(cropUrl);
  useEffect(() => () => clearTimeout(timer.current), []);
  const columns = v.v === 2 && v.columns === 2 ? 2 : 3;
  const shape = v.v === 2 && SHAPES[v.shape] ? v.shape : "4:3";
  const itemNow = items[now] || {};
  const canReset = FRAMING.some((k) => itemNow[k] !== undefined);

  // One change for one image's fields: the items object saved whole with that image's fields changed (null takes one out).
  const saveItem = (slot, fields, said, more = {}) => {
    const all = { ...itemsOf(wordsOf(section)) };
    const one = { ...(all[slot] || {}) };
    for (const [k, val] of Object.entries(fields)) { if (val === null || val === undefined) delete one[k]; else one[k] = val; }
    if (Object.keys(one).length) all[slot] = one; else delete all[slot];
    return saveWords(section, { ...upgrade(v), ...more, items: all }, said);
  };
  async function removeImage(slot) {
    if (busy || !slot) return;
    setBusy(true);
    try { await sendPicture(section, slot, null, W.removed); } finally { setBusy(false); }
  }
  async function replaceImage(f) {
    if (!f || busy || !now) return;
    if (!TYPES.includes(f.type)) { say("problem", W.notAnImage); return; }
    if (f.size > PICTURE_MAX) { say("problem", W.tooBig()); return; }
    setBusy(true);
    try {
      const made = await (two ? (await keepJpeg(f, { most: ORIGINAL_MAX, widest: WIDTH_MAX })) || shrink(f, { longest: 8000, widest: WIDTH_MAX, most: ORIGINAL_MAX }) : shrink(f, { longest: V1_LONGEST, most: V1_MOST }));
      if (!made.ok) { say("problem", made.message); return; }
      await sendPicture(section, now, made.data, W.replaced);
    } finally { setBusy(false); }
  }
  async function crop(slot, box) {
    setCropping("");
    setBusy(true);
    try {
      const url = pics["o" + slot] || pics[slot];
      if (box && !url.startsWith("data:image/png")) {          // clark cuts only a PNG: the page sends one first
        const made = await pngOf(url);
        if (!made.ok) { say("problem", made.message || W.notAnImage); return; }
        if (!(await sendPicture(section, slot, made.data, W.cropped))) return;
      }
      await saveItem(slot, { crop: box ? bodyFields(applyCrop({}, box)).crop : null }, W.cropped);
    } finally { setBusy(false); }
  }
  function moveTo(from, to) {
    const list = shown.filter((x) => x !== from);
    list.splice(shown.indexOf(to), 0, from);
    return saveWords(section, { ...upgrade(v), order: [...list, ...ALL.filter((x) => !list.includes(x))] }, W.moved);
  }
  const dotsDown = (e, s) => {
    if (busy || e.button) return;
    e.preventDefault(); e.stopPropagation();
    try { e.currentTarget.setPointerCapture(e.pointerId); } catch (x) { /* no capture: the move still follows the pointer over the page */ }
    const rects = [...root.current.querySelectorAll(".tpl-gal-tile")].map((t) => t.getBoundingClientRect());      // measured once, at the start: no flicker while the tiles move
    grab.current = { from: s, over: s, rects, x: e.clientX, y: e.clientY, moved: false };
  };
  const dotsMove = (e) => {
    const g = grab.current;
    if (!g) return;
    if (!g.moved && Math.abs(e.clientX - g.x) + Math.abs(e.clientY - g.y) < 5) return;
    g.moved = true;
    const at = g.rects.findIndex((r) => e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom);
    if (at >= 0) g.over = shown[at];
    setDrag({ from: g.from, over: g.over });
  };
  const dotsUp = () => {
    const g = grab.current;
    grab.current = null; setDrag(null);
    if (g && g.moved && g.over !== g.from) moveTo(g.from, g.over);
  };
  const dotsCancel = () => { grab.current = null; setDrag(null); };

  // The focus dot of the selected image: live while dragged or nudged, saved when let go or when the keys stop.
  const focusOf = (slot) => { const it = items[slot] || {}; return { slot, fx: Number.isInteger(it.fx) ? it.fx : 500, fy: Number.isInteger(it.fy) ? it.fy : 500 }; };
  const putFocus = (f) => { liveRef.current = null; saveItem(f.slot, { fx: f.fx === 500 ? null : f.fx, fy: f.fy === 500 ? null : f.fy }, W.focusSaved).finally(() => setLive(null)); };
  const dotMove = (e) => {
    if (!dotGrab.current) return;
    const r = e.currentTarget.parentElement.getBoundingClientRect();
    const next = { slot: now, fx: thousand(((e.clientX - r.left) / r.width) * 1000), fy: thousand(((e.clientY - r.top) / r.height) * 1000) };
    liveRef.current = next; setLive(next);
  };
  const nudge = (e) => {
    const d = { ArrowLeft: [-50, 0], ArrowRight: [50, 0], ArrowUp: [0, -50], ArrowDown: [0, 50] }[e.key];
    if (!d || busy) return;
    e.preventDefault();
    const was = liveRef.current || focusOf(now);
    const next = { slot: now, fx: thousand(was.fx + d[0]), fy: thousand(was.fy + d[1]) };
    liveRef.current = next; setLive(next);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => { if (liveRef.current) putFocus(liveRef.current); }, 600);
  };
  // Delete takes the selected image out, unless the person is typing in a box (or is cropping).
  const onKeyDown = (e) => {
    if (e.key !== "Delete" || e.defaultPrevented || typing(e.target) || cropping || !now) return;
    e.preventDefault();
    removeImage(now);
  };

  async function take(list) {
    const files = Array.from(list || []);
    if (!files.length || busy) return;
    const free = freeSlots(pics);
    if (!free.length) { say("problem", W.full); return; }
    setBusy(true);
    let added = 0, last = null, why = "";
    try {
      for (const f of files) {
        if (added >= free.length) break;
        if (f.size > PICTURE_MAX) { why = why || W.tooBig(); say("problem", W.tooBig()); continue; }
        const made = await (two ? (await keepJpeg(f, { most: ORIGINAL_MAX, widest: WIDTH_MAX })) || shrink(f, { longest: 8000, widest: WIDTH_MAX, most: ORIGINAL_MAX }) : shrink(f, { longest: V1_LONGEST, most: V1_MOST }));
        if (!made.ok) { why = why || made.message; say("problem", made.message); continue; }
        const r = await sendPicture(section, free[added], made.data, W.added);
        if (!r) break;
        last = r; added++;
        if (added === 1 && !shown.length) setPick(free[0]);
      }
      if (added && files.length > added) say("done", (why ? why + " " : "") + W.partial(added, files.length, added === free.length), last && last.apply_id);      // the first file's refusal reason stays in the one toast (a later say() replaces the earlier one)
    } finally { setBusy(false); }
  }
  const choose = () => input.current && input.current.click();
  const file = (
    <input ref={input} type="file" multiple accept={TYPES.join(",")} class="tpl-file" tabIndex={-1} aria-hidden="true"
      onChange={(e) => { const f = e.target.files; const got = Array.from(f || []); e.target.value = ""; take(got); }} />
  );
  const drop = {
    onDragOver: (e) => { e.preventDefault(); setOver(true); }, onDragLeave: () => setOver(false),
    onDrop: (e) => { e.preventDefault(); setOver(false); take(e.dataTransfer && e.dataTransfer.files); },
  };
  const grid = `tpl-gal-tiles c${columns} ${SHAPES[shape]}`;
  const bar = {
    columns, shape, canReset, canAdd: shown.length < ALL.length, busy,
    onColumns: (n) => saveWords(section, { ...upgrade(v), columns: n }, W.columnsSaved),
    onShape: (s) => saveWords(section, { ...upgrade(v), shape: s }, W.shapeSaved),
    onCrop: () => setCropping(now),
    onReset: () => saveItem(now, { fx: null, fy: null, crop: null, fit: null, fill: null }, W.resetDone),
    onReplace: () => again.current && again.current.click(),
    onRemove: () => removeImage(now),
    onAdd: choose,
  };
  const replaceInput = (
    <input ref={again} type="file" accept={TYPES.join(",")} class="tpl-file" tabIndex={-1} aria-hidden="true"
      onChange={(e) => { const f = e.target.files && e.target.files[0]; e.target.value = ""; replaceImage(f); }} />
  );
  if (!shown.length) {
    return (
      <div class="tpl-edit tpl-gal-edit">
        <button type="button" class={`tpl-gal-empty${over ? " over" : ""}`} data-act="pick" disabled={busy} onClick={choose} {...drop}>
          <b aria-hidden="true">+</b><span>{busy ? W.making : W.empty}</span>
        </button>
        {file}
      </div>
    );
  }
  return (
    <div class="tpl-edit tpl-gal-edit" ref={root} onKeyDown={onKeyDown}>
      {cropping && info ? (
        <Crop src={cropUrl} info={info} start={frameOfItem(items[cropping])}
          onApply={(b) => crop(cropping, b)} onCancel={() => setCropping("")} onWhole={() => crop(cropping, null)} />
      ) : (
        <>
      <Bar a={bar} />
      <div class={`${grid}${over ? " over" : ""}`} {...drop}>
        {shown.map((s, i) => {
          const on = s === now, cap = (items[s] || {}).caption;
          const dot = on && shape !== "whole" ? (live && live.slot === s ? live : focusOf(s)) : null;
          return (
            <div class={`tpl-gal-tile${on ? " sel" : ""}${drag && drag.from === s ? " dragging" : ""}${drag && drag.over === s && drag.from !== s ? " drop" : ""}`} key={s} data-slot={s} role="button" tabIndex={0} aria-pressed={on} aria-label={W.tile(i + 1)}
              onClick={() => setPick(s)} onKeyDown={(e) => { if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); setPick(s); } }}>
              <div class="tpl-gal-frame">
                <img src={safeImage(pics[s])} alt="" draggable={false} />
                {dot ? (
                  <div class="fi-dot" role="slider" tabIndex={0} aria-label={W.focus} data-focus-dot aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.round(dot.fx / 10)}
                    style={{ left: `${dot.fx / 10}%`, top: `${dot.fy / 10}%` }}
                    onClick={(e) => e.stopPropagation()}
                    onPointerDown={(e) => { if (busy) return; e.preventDefault(); e.stopPropagation(); try { e.currentTarget.setPointerCapture(e.pointerId); } catch (x) { /* no capture */ } dotGrab.current = true; }}
                    onPointerMove={dotMove}
                    onPointerUp={() => { dotGrab.current = false; if (liveRef.current) putFocus(liveRef.current); }}
                    onKeyDown={nudge} />
                ) : null}
              </div>
              <button type="button" class="tpl-gal-move" title={W.moveTitle} aria-label={W.move(i + 1)} data-act="move" disabled={busy}
                onClick={(e) => e.stopPropagation()} onPointerDown={(e) => dotsDown(e, s)} onPointerMove={dotsMove} onPointerUp={dotsUp} onPointerCancel={dotsCancel}><Dots /></button>
              <button type="button" class="tpl-gal-bin" title={W.binTitle} aria-label={W.bin(i + 1)} data-act="bin" disabled={busy}
                onClick={(e) => { e.stopPropagation(); removeImage(s); }}><Bin /></button>
              {!(items[s] || {}).alt ? <span class="tpl-gal-nodesc" title={W.noDescriptionMark} role="img" aria-label={W.noDescriptionMark} data-nodesc>!</span> : null}
              {cap ? <div class="tpl-gal-tcap">{cap}</div> : null}
            </div>
          );
        })}
        {shown.length < ALL.length ? (
          <button type="button" class="tpl-gal-add" data-act="add" aria-label={W.addTile} disabled={busy} onClick={choose}><div><b aria-hidden="true">+</b><span>{W.addTile}</span></div></button>
        ) : null}
      </div>
      <Fields section={section} slot={now} n={shown.indexOf(now) + 1} items={items} />
      <p class="quiet tpl-gal-count" role="status" data-count>{W.count(shown.length)}</p>
      <PicturesTotal />
        </>
      )}
      {file}
      {replaceInput}
    </div>
  );
}

// The 1.0.7 slot list, kept for Cards (frozen).
function Slots({ section }) {
  const v = stored(section) || {};
  const pics = picturesOf(v), items = itemsOf(v);
  const filled = SLOTS.filter((s) => pics[s]);
  const free = SLOTS.find((s) => !pics[s]);
  const shownSlots = free ? [...filled, free] : filled;
  return (
    <div class="tpl-edit tpl-gal-edit">
      {!filled.length ? <p class="quiet tpl-hint">Add two to six pictures. Until there is one, this section stays out of the published page.</p> : null}
      <div class="tpl-gal-grid">
        {shownSlots.map((s, i) => (
          <div class="tpl-gal-one" key={s}>
            <PictureSlot section={section} slot={s} image={pics[s] || ""} label={`Picture ${i + 1}`} longest={LONGEST} most={MOST} words={WORDS} emptyWords={startOr("", "gallery", "empty")} sample={classicLook() && !filled.length} sampleNo={i} />
            {pics[s] ? <ItemField section={section} slot={s} field="caption" label={`Caption ${i + 1}`} value={(items[s] || {}).caption} words="Caption saved." empty={startOr(undefined, "gallery", "caption")} /> : null}
            {pics[s] ? <ItemField section={section} slot={s} field="alt" label={`Describe picture ${i + 1}`} value={(items[s] || {}).alt} words="Description saved." /> : null}
          </div>
        ))}
        {classicLook() && !filled.length ? [1, 2, 3, 4, 5].map((n) => (
          <div class="tpl-gal-one" key={`sample-${n}`}><img src={samplePicture(n)} alt="" class="tpl-pic-sample" data-sample aria-hidden="true" /></div>
        )) : null}
      </div>
      {!free ? <p class="quiet">A gallery holds six pictures. Take one out to add another.</p> : null}
      <PicturesTotal />
    </div>
  );
}
