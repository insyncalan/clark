// Row 1451 AP6, gallery Edit only: a JPEG that already fits (at most `most` bytes and `widest` px wide) is kept as a JPEG, as a data:image/jpeg address.
// The server refuses a JPEG that still carries camera details (Exif, XMP, GPS), so the page drops them itself: every APP1..APP15 and COM segment is cut out
// and everything else (SOI, JFIF, tables, frame, scan, entropy data, EOI) is sent byte for byte. A photo whose Exif Orientation is not 1, a file that is not a
// well-formed JPEG, and anything that does not fit resolves to null and the caller takes the PNG way (shrink.js), which redraws it with the right turn.
// The width is checked as drawn and as stored (a turned photo), so a photo that is wide in either way goes the PNG way. Never throws.

// The Orientation value (1 when none) of an Exif block `b` (bytes of the APP1 payload), or null when it cannot be read.
function exifOrientation(b) {
  if (b.length < 14 || b[0] !== 0x45 || b[1] !== 0x78 || b[2] !== 0x69 || b[3] !== 0x66 || b[4] !== 0 || b[5] !== 0) return 1;   // "Exif\0\0": other APP1 (XMP) has none
  const t = b.subarray(6), le = t[0] === 0x49 && t[1] === 0x49;
  if (!le && !(t[0] === 0x4D && t[1] === 0x4D)) return null;
  const dv = new DataView(t.buffer, t.byteOffset, t.byteLength);
  const u16 = (o) => dv.getUint16(o, le), u32 = (o) => dv.getUint32(o, le);
  if (t.length < 8) return null;
  const ifd = u32(4);
  if (ifd + 2 > t.length) return null;
  const n = u16(ifd);
  for (let i = 0; i < n; i++) {
    const e = ifd + 2 + i * 12;
    if (e + 12 > t.length) return null;
    if (u16(e) === 0x0112) return u16(e + 8);
  }
  return 1;
}

// The JPEG bytes without APP1..APP15 and COM, or null when the turn is not 1 or the file is not a well-formed JPEG.
export function stripJpeg(bytes) {
  const n = bytes.length;
  if (n < 4 || bytes[0] !== 0xFF || bytes[1] !== 0xD8) return null;
  const keep = [bytes.subarray(0, 2)];
  let i = 2;
  while (i < n) {
    if (bytes[i] !== 0xFF) return null;
    while (i < n && bytes[i] === 0xFF) i++;            // fill bytes
    if (i >= n) return null;
    const m = bytes[i++];
    if (m === 0xD9) return null;                       // EOI before any scan
    if (m === 0x01 || (m >= 0xD0 && m <= 0xD8)) { keep.push(Uint8Array.of(0xFF, m)); continue; }   // no length
    if (i + 2 > n) return null;
    const len = (bytes[i] << 8) | bytes[i + 1];
    if (len < 2 || i + len > n) return null;
    const seg = bytes.subarray(i - 2, i + len);
    if (m >= 0xE1 && m <= 0xEF) {
      if (m === 0xE1) { const o = exifOrientation(bytes.subarray(i + 2, i + len)); if (o === null || o !== 1) return null; }
    } else if (m !== 0xFE) keep.push(seg);
    i += len;
    if (m === 0xDA) {                                  // scan: entropy data up to and including EOI, untouched
      let j = i;
      while (j + 1 < n) {
        if (bytes[j] === 0xFF && bytes[j + 1] === 0xD9) {
          keep.push(bytes.subarray(i, j + 2));
          const out = new Uint8Array(keep.reduce((s, p) => s + p.length, 0));
          let o = 0; for (const p of keep) { out.set(p, o); o += p.length; }
          return out;
        }
        j++;
      }
      return null;                                     // truncated: no EOI
    }
  }
  return null;
}

export async function keepJpeg(file, { most, widest }) {
  try {
    if (!file || file.type !== "image/jpeg" || !(file.size <= most)) return null;
    for (const imageOrientation of ["from-image", "none"]) {
      const bmp = await createImageBitmap(file, { imageOrientation });
      const ok = bmp.width > 0 && bmp.height > 0 && bmp.width <= widest;
      if (bmp.close) bmp.close();
      if (!ok) return null;
    }
    const bytes = stripJpeg(new Uint8Array(await file.arrayBuffer()));
    if (!bytes) return null;
    const data = await new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = () => rej(r.error); r.readAsDataURL(new Blob([bytes], { type: "image/jpeg" })); });
    return typeof data === "string" && data.startsWith("data:image/jpeg;base64,") ? { ok: true, data } : null;
  } catch (e) { return null; }
}
