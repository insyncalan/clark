"""Row 1722: a writer for small made-up Outlook .msg files (an OLE compound file, version 3, 512-byte sectors), for the reader tests. Made-up data only."""
import struct

FREE, END, FATSECT, DIFSECT = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD, 0xFFFFFFFC
SIG = bytes.fromhex("D0CF11E0A1B11AE1")


def u(text):
    return text.encode("utf-16-le")


def prop_stream(entries, header=32):
    """A properties stream: `entries` is [(tag, type, value8bytes)]."""
    out = b"\x00" * header
    for tag, kind, value in entries:
        out += struct.pack("<HHI", kind, tag, 6) + value.ljust(8, b"\x00")
    return out


def filetime(year, month, day, hour=9, minute=0):
    import calendar
    secs = calendar.timegm((year, month, day, hour, minute, 0)) + 11644473600
    return struct.pack("<Q", secs * 10_000_000)


def mail(subject="Plan review", body="zqmsgbody the plan is on track", sender=("Ann", "ann@example.test"), to=(("Bob", "bob@example.test"),),
         cc=(("Cy", "cy@example.test"),), html=None, ansi=None, attach=(), date=(2026, 11, 30), extra=None):
    """The streams of a mail as a tree: {name: bytes | {name: ...}}."""
    root = {}
    if subject is not None:
        root["__substg1.0_0037001F"] = u(subject)
    if body is not None:
        root["__substg1.0_1000001F"] = u(body)
    if ansi is not None:
        root["__substg1.0_1000001E"] = ansi
    if html is not None:
        root["__substg1.0_10130102"] = html if isinstance(html, bytes) else html.encode("utf-8")
    if sender:
        root["__substg1.0_0C1A001F"] = u(sender[0])
        root["__substg1.0_0C1F001F"] = u(sender[1])
    root["__properties_version1.0"] = prop_stream([(0x0039, 0x0040, filetime(*date))] if date else [])
    n = 0
    for kind, people in ((1, to), (2, cc)):
        for name, addr in people:
            root[f"__recip_version1.0_#{n:08X}"] = {
                "__substg1.0_3001001F": u(name), "__substg1.0_39FE001F": u(addr),
                "__properties_version1.0": prop_stream([(0x0C15, 0x0003, struct.pack("<I", kind))], header=8)}
            n += 1
    for i, (name, data) in enumerate(attach):
        root[f"__attach_version1.0_#{i:08X}"] = {"__substg1.0_3707001F": u(name), "__substg1.0_37010102": data,
                                                 "__properties_version1.0": prop_stream([], header=8)}
    root.update(extra or {})
    return root


def build(tree, shift=9, mini_shift=6, pad=b"\x00", header_fats=109, per_block=None, difat_tail=False, dir_entries=0, balanced=False, cutoff=4096):
    """Write the OLE compound file for `tree` (a root storage as a dict). Defaults make a version 3 file (512-byte sectors, 64-byte mini sectors).
    shift 12 makes a version 4 file (4096-byte sectors, the header sector is 4096 bytes too). `pad` fills the unused end of a stream's last
    sector. `header_fats` FAT sectors are named in the header, the rest in DIFAT blocks of `per_block` entries (at the tail of the block when
    `difat_tail`). `dir_entries` pads the directory with unused entries to that count. `balanced` links siblings as a search tree (left and right)."""
    ss, mss, epf = 1 << shift, 1 << mini_shift, (1 << shift) // 4
    entries = []                                     # [name, type, data|None, child, right, left]

    def add(name, kind, data):
        entries.append([name, kind, data, FREE, FREE, FREE])
        return len(entries) - 1

    def link(ids):
        """The root of a search tree over `ids` (the middle one on top), its left and right set."""
        if not ids:
            return FREE
        mid = len(ids) // 2
        entries[ids[mid]][5], entries[ids[mid]][4] = link(ids[:mid]), link(ids[mid + 1:])
        return ids[mid]

    def walk(me, kids):
        ids = [add(n, 1 if isinstance(v, dict) else 2, None if isinstance(v, dict) else v) for n, v in kids.items()]
        if balanced:
            entries[me][3] = link(ids)
        else:
            for a, b in zip(ids, ids[1:]):
                entries[a][4] = b
            if ids:
                entries[me][3] = ids[0]
        for i, (n, v) in zip(ids, kids.items()):
            if isinstance(v, dict):
                walk(i, v)
    walk(add("Root Entry", 5, None), tree)
    sectors, fat = [], []                            # sector data, FAT entries (by sector)

    def alloc(data, fill=b"\x00"):
        count = max(1, -(-len(data) // ss)) if data else 0
        first = len(sectors)
        for k in range(count):
            sectors.append(data[k * ss:(k + 1) * ss].ljust(ss, fill))
            fat.append(first + k + 1 if k + 1 < count else END)
        return first if count else END
    mini, minifat, starts = b"", [], {}
    for i, e in enumerate(entries):
        if e[1] == 2 and e[2] is not None:
            if len(e[2]) < cutoff:
                starts[i] = len(minifat) if e[2] else END
                n = -(-len(e[2]) // mss)
                for k in range(n):
                    minifat.append(len(minifat) + 1 if k + 1 < n else END)
                mini += e[2].ljust(n * mss, pad)
            else:
                starts[i] = alloc(e[2], pad)
    mini_start = alloc(mini)
    mf = b"".join(struct.pack("<I", x) for x in minifat)
    minifat_start = alloc(mf)
    dirdata = b""
    for i, (name, kind, data, child, right, left) in enumerate(entries):
        raw = name.encode("utf-16-le")
        size = len(mini) if kind == 5 else len(data) if data is not None else 0
        start = mini_start if kind == 5 else starts.get(i, END)
        dirdata += (raw.ljust(64, b"\x00") + struct.pack("<HBBIII", len(raw) + 2, kind, 1, left, right, child)
                    + b"\x00" * 36 + struct.pack("<IQ", start, size))      # clsid 16, state 4, times 16, then start sector and size
    dir_start = alloc(dirdata.ljust(dir_entries * 128, b"\x00"))
    per_block = per_block or epf - 1
    n_data, n_fat = len(sectors), 1
    while True:
        extra = max(0, n_fat - header_fats)
        n_difat = -(-extra // per_block)
        if n_data + n_fat + n_difat <= n_fat * epf:
            break
        n_fat += 1
    fat_ids = [n_data + k for k in range(n_fat)]
    difat_ids = [n_data + n_fat + k for k in range(n_difat)]
    fat += [FATSECT] * n_fat + [DIFSECT] * n_difat
    fat += [FREE] * (n_fat * epf - len(fat))
    for k in range(n_fat):
        sectors.append(b"".join(struct.pack("<I", x) for x in fat[k * epf:(k + 1) * epf]))
    rest = fat_ids[header_fats:]
    for k in range(n_difat):
        chunk = rest[k * per_block:(k + 1) * per_block]
        slots = [FREE] * (epf - 1 - len(chunk)) + chunk if difat_tail else chunk + [FREE] * (epf - 1 - len(chunk))
        sectors.append(b"".join(struct.pack("<I", x) for x in slots + [difat_ids[k + 1] if k + 1 < n_difat else END]))
    difat = (fat_ids[:header_fats] + [FREE] * 109)[:109]
    header = (SIG + b"\x00" * 16 + struct.pack("<HHHHH", 0x3E, 4 if shift == 12 else 3, 0xFFFE, shift, mini_shift) + b"\x00" * 6
              + struct.pack("<IIIIIIIII", 0, n_fat, dir_start, 0, cutoff, minifat_start if minifat else END, -(-len(mf) // ss) if mf else 0,
                            difat_ids[0] if difat_ids else END, n_difat)
              + b"".join(struct.pack("<I", x) for x in difat))
    return header.ljust(max(512, ss), b"\x00") + b"".join(sectors)
