"""The CI scan (0.2.1): what a pull request or a push to the public copy changes, checked before it merges.

    python3 dev/tools/ci_scan.py --repo PR_CHECKOUT --base BASE_SHA [--head HEAD] [--fork]

Reuses dev/tools/publish_public.py (the same secret patterns, listed-word guard, size limit, file-mode and path rules that
guard publishing), over only the files `BASE..HEAD` changes. It reads a git checkout and nothing else: no network, no secrets,
no write. It prints counts, kinds and file numbers, never a matched word or secret; a path is printed only if it is itself
clear (a path that holds a listed word is shown as its number alone). Exit 0: pass. Exit 1: refused. Exit 2: could not scan
(a failure to scan is a refusal, never a pass).

In CI this file is run from the BASE branch's checkout, so a pull request cannot change THIS FILE's rules for its own run.
That is not the whole defence: a pull request can also edit the workflow that calls it. Branch rules must therefore require a
maintainer's review for changes to .github/** (CODEOWNERS or a ruleset), and the check "Scan" must be required.
`--fork` (a pull request from a fork) turns changes to the workflows or to the scan itself, deleted or moved files included,
from a notice into a refusal. CI_SCAN_IDENTITY=warn turns the commit-address rule into a notice.
"""
import argparse
import hashlib
import os
import re
import sys
import zlib

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import publish_public as pp  # noqa: E402

# Signatures no text file starts with; and ones plain text can start with ("MZ ratio"), so they count only with a NUL byte.
MAGIC = ((b"PK\x03\x04", "a zip or Office file"), (b"PK\x05\x06", "a zip"), (b"\x1f\x8b", "a gzip file"),
         (b"7z\xbc\xaf", "a 7z archive"), (b"Rar!\x1a\x07", "a RAR archive"), (b"\x7fELF", "a program"),
         (b"\xcf\xfa\xed\xfe", "a program"), (b"\xca\xfe\xba\xbe", "a program"), (b"\xfe\xed\xfa", "a program"),
         (b"%PDF", "a PDF"), (b"\xfd7zXZ", "an xz file")) + tuple((b"BZh%d1AY&SY" % n, "a bzip2 file") for n in range(1, 10))
MAGIC_WITH_NUL = ((b"MZ", "a program"), (b"BZh", "a bzip2 file"), (b"Rar!", "a RAR archive"))
ARCHIVE_SUFFIXES = (".zip", ".gz", ".tgz", ".tar", ".bz2", ".xz", ".7z", ".rar", ".jar", ".whl", ".egg", ".docx", ".xlsx",
                    ".pptx", ".exe", ".dll", ".so", ".dylib", ".pyc", ".pyd", ".class", ".bin", ".dmg", ".pkg", ".app")
PROTECTED = (".github/", "dev/tools/ci_scan.py", "dev/tools/publish_public.py", "tests/test_ci_scan.py", "tests/test_workflow.py",
             "tests/test_no_real_names.py", "tests/test_publish_public.py", "tests/test_publish_public_slow.py")       # the rules a change could loosen
NOREPLY = re.compile(r"^(?:\d+\+)?[A-Za-z0-9-]+(?:\[bot\])?@users\.noreply\.github\.com$|^noreply@github\.com$")      # the optional [bot] is a GitHub app's no-reply form (row 1758)
TRAILER_OK = re.compile(NOREPLY.pattern + r"|^noreply@anthropic\.com$")      # also fine in a message: the Co-Authored-By trailer
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
RISKY_CONTEXT = re.compile(r"\$\{\{[^}]*(?:github\.head_ref|\.title|\.body|\.head\.ref|\.head\.label|\.message|\.email|"
                           r"\.author\.name|\.name\b[^}]*pull_request|\.ref\b)[^}]*\}\}")
SAFE_LINE = re.compile(r"^\s*(?:-\s+)?(?:if|name|run-name|group|[A-Z][A-Z0-9_]*):")        # an expression or an env value, never shell
USES = re.compile(r"^\s*-?\s*uses:\s*(\S+)")
# Row Argos: ONE workflow may read ONE named secret, in one step's env, and nothing else (no other secret, no write, no id-token).
ALLOWED_SECRET = {".github/workflows/screenshots.yml": "ARGOS_TOKEN"}
# Row 1709 D6b (owner ruling 27-11 ~22:50): ONE job of ONE workflow may hold `contents: write` and nothing else that writes: the nightly's shard-times job,
# which pushes one new branch. Accepted shape (row 1932): an unquoted job name, the first line of the job a plain key, and exactly the two lines `    permissions:` / `      contents: write`
# with nothing else in the permissions block, blank lines included, directly inside that job's block.
ALLOWED_WRITE = {".github/workflows/tests.yml": "shard-times"}


def without_job_write(code, job):
    """code with the job's one `permissions:` / `contents: write` pair removed when that pair is exactly the job's permissions block
    (nothing else in the permissions block, blank lines included) and the only one in the file; otherwise code unchanged, so any `write` is still found and refused.
    Accepted shape (row 1932): an unquoted job name, the first line of the job a plain key (no anchor, alias or merge key), and one such job in the file;
    a quoted name is the same key to YAML but stays refused (Q1), and a quoted twin of the job counts as a second job."""
    lines = code.splitlines()
    named = [i for i, ln in enumerate(lines) if re.fullmatch(r"  (['\"]?)%s\1:\s*" % re.escape(job), ln)]      # plain or quoted: both count
    start = [i for i in named if lines[i] == "  %s:" % job]                                                      # only the plain one may get the exception
    if len(named) != 1 or len(start) != 1:
        return code
    end = next((i for i in range(start[0] + 1, len(lines)) if lines[i].strip() and len(lines[i]) - len(lines[i].lstrip()) <= 2), len(lines))
    first = next((ln for ln in lines[start[0] + 1:end] if ln.strip()), "")
    if not re.fullmatch(r"    [A-Za-z_][\w-]*:(\s.*)?", first):
        return code                                    # first line of the job is not a plain key: it could be an anchor or a merge key that copies the write
    for i in range(start[0] + 1, end - 1):
        after = next((ln for ln in lines[i + 2:end] if ln.strip()), "")        # a blank line does not end the block: look at the next non-empty line
        if lines[i] == "    permissions:" and lines[i + 1] == "      contents: write" and len(after) - len(after.lstrip()) <= 4:
            return "\n".join(lines[:i] + lines[i + 2:])
    return code


def secret_in_step_env(code, name):
    """True only for the exact 8-space 'env:' line directly followed by the 10-space token line (a step's env, never a workflow or
    job env, also in a 4-space-indented workflow: the nearest line above 'env:' that is indented less than 8 must be a step item,
    exactly 6 spaces then '- '), and only when that line is not inside a run: | style block. The caller strips comments first."""
    lines = code.splitlines()
    want = re.compile(r"^          %s: \$\{\{ secrets\.%s \}\}[ \t]*$" % (name, name))
    block = None                                       # indent of the key that opened a block scalar
    for i, ln in enumerate(lines):
        if block is not None and (not ln.strip() or len(ln) - len(ln.lstrip()) > block):
            continue
        block = None
        m = re.match(r"^(\s*)(?:-\s+)?[\w-]+:\s*[|>][-+0-9]*\s*$", ln)
        if m:
            block = len(m.group(1))
        if want.match(ln) and i and lines[i - 1].rstrip() == "        env:" and step_item_above(lines, i - 1):
            return True
    return False


def step_item_above(lines, k):
    for ln in reversed(lines[:k]):
        if ln.strip() and len(ln) - len(ln.lstrip()) < 8:
            return ln.startswith("      - ") and not ln.startswith("       ")
    return False


# A picture or font is allowed only if it is well formed for its own extension and ENDS where its format says it ends, so a
# picture cannot carry an archive or a program after its end. (A comment segment inside it is still read by the content scans.)
# The chunk types the repo's own pictures use, and the safe ancillary ones. Anything else is refused: eXIf, the text chunks
# (tEXt, zTXt, iTXt: anything could be hidden in them) and any private or unknown chunk can carry data a reader never sees.
# Each type also has the size its format gives it, so a listed chunk cannot carry a payload it has no room for: the fixed ones are
# exact, the rest have a ceiling. (IDAT is the picture itself, so only the 5 MB file limit bounds it; iCCP holds a colour profile.)
PNG_CHUNK_SIZES = {b"IHDR": (13, 13), b"PLTE": (3, 768), b"IDAT": (0, pp.MAX_BYTES), b"IEND": (0, 0), b"tRNS": (0, 256),
                   b"gAMA": (4, 4), b"cHRM": (32, 32), b"sRGB": (1, 1), b"iCCP": (0, 65536), b"pHYs": (9, 9), b"bKGD": (1, 6)}
PNG_CHUNKS = frozenset(PNG_CHUNK_SIZES)


def _png_ok(d):
    i = 8
    if d[:8] != b"\x89PNG\r\n\x1a\n":
        return False
    while i + 12 <= len(d):
        size, kind = int.from_bytes(d[i:i + 4], "big"), d[i + 4:i + 8]
        if kind not in PNG_CHUNKS:                # not on the list, so a picture carrying one is refused
            return False
        if not PNG_CHUNK_SIZES[kind][0] <= size <= PNG_CHUNK_SIZES[kind][1] or (kind == b"PLTE" and size % 3):
            return False                          # a size its type cannot have
        if i + 12 + size > len(d) or zlib.crc32(d[i + 4:i + 8 + size]) != int.from_bytes(d[i + 8 + size:i + 12 + size], "big"):
            return False                          # a chunk whose check value is wrong
        i += 12 + size
        if kind == b"IEND":
            return size == 0 and i == len(d)
    return False


_JPEG_IN_DATA = frozenset([0x00, 0xFF] + list(range(0xD0, 0xD8)))     # after FF, inside image data: a stuffed 0, a fill, a restart


def _jpeg_ok(d):
    i, n = 2, len(d)
    if d[:3] != b"\xff\xd8\xff":
        return False
    while i + 2 <= n:
        if d[i] != 0xFF:
            return False
        marker = d[i + 1]
        if marker == 0xFF:                                  # a fill byte
            i += 1
        elif marker == 0xD9:                                # the end of the image: nothing may follow
            return i + 2 == n
        elif marker == 0x01 or 0xD0 <= marker <= 0xD8:      # a marker with no length
            i += 2
        elif i + 4 > n:
            return False
        else:
            i += 2 + int.from_bytes(d[i + 2:i + 4], "big")
            if marker == 0xDA:                              # the image data runs to the next real marker
                while i + 1 < n and not (d[i] == 0xFF and d[i + 1] not in _JPEG_IN_DATA):
                    i += 1
    return False


def _gif_blocks(d, i):
    """The index after the data sub-blocks that start at i, or -1."""
    while i < len(d):
        size = d[i]
        i += 1 + size
        if size == 0:
            return i
    return -1


def _gif_ok(d):
    if d[:6] not in (b"GIF87a", b"GIF89a") or len(d) < 14:
        return False
    i = 13 + (3 << ((d[10] & 7) + 1) if d[10] & 0x80 else 0)
    while 0 <= i < len(d):
        if d[i] == 0x3B:                                    # the trailer: nothing may follow
            return i + 1 == len(d)
        if d[i] == 0x21:
            i = _gif_blocks(d, i + 2)
        elif d[i] == 0x2C and i + 10 <= len(d):
            i = _gif_blocks(d, i + 11 + (3 << ((d[i + 9] & 7) + 1) if d[i + 9] & 0x80 else 0))
        else:
            return False
    return False


MAX_PADDING = 3                                   # a format may round its length up; more than this is data, not padding


def _ends_at(d, length):
    """The file ends at `length`, give or take a few zero bytes of padding (which some writers add)."""
    return length <= len(d) <= length + MAX_PADDING and not d[length:].strip(b"\0")


def _webp_ok(d):
    return d[:4] == b"RIFF" and d[8:12] == b"WEBP" and _ends_at(d, int.from_bytes(d[4:8], "little") + 8)


def _woff_ok(magic, meta_at):
    """A font ends where its length says. Its metadata block and private block (offsets at meta_at and meta_at + 12) must be
    absent: bytes there are inside the declared length, so the length check alone would not see them."""
    def check(d):
        return (d[:4] == magic and len(d) >= meta_at + 16 and _ends_at(d, int.from_bytes(d[8:12], "big"))
                and not int.from_bytes(d[meta_at:meta_at + 4], "big") and not int.from_bytes(d[meta_at + 12:meta_at + 16], "big"))
    return check


def _ico_ok(d):
    count = int.from_bytes(d[4:6], "little")
    if d[:4] != b"\0\0\1\0" or count == 0 or 6 + 16 * count > len(d):
        return False
    ends = [int.from_bytes(d[18 + 16 * k:22 + 16 * k], "little") + int.from_bytes(d[14 + 16 * k:18 + 16 * k], "little")
            for k in range(count)]                      # each entry: its offset plus its size
    return max(ends) == len(d)


# The one exception to "a PDF is refused" (issue 722, the owner's decision): the three client-facing files of the folder
# 'meet clark'. A file is let through ONLY if its path is a key here, it is a plain file (mode 100644), AND its size and SHA-256
# are exactly these; anything else under that folder (a fourth file, a renamed one, a changed byte, another letter case, a link,
# the name as a file) is refused. What is skipped for such a file: the "program or unlisted binary" refusal, and ONE string in
# the listed-word scan, the PDF language key (it spells the same as a listed word and is in every PDF Chrome writes). Every
# other scan still reads it: size limit, secrets, the listed-word scan of all other bytes and of its path, picture shape (the PNG).
# The pins are of the CURRENT files. When the files are regenerated, re-pin them here, in a reviewed change to this protected file.
ALLOWED_PUBLIC_DIR = "meet clark"
ALLOWED_PUBLIC_FILES = {
    "meet clark/clark-getting-started.pdf": ("007349fb61ddbcf6c455051d273a2d02b11cd55ca71e0c32f74e8d4312c11a36", 673039),
    "meet clark/clark-overview.pdf": ("59767dad3442ec28b561ebd4502a76cb936170c757308ca0eee9206e3135b7a2", 356840),
    "meet clark/clark-overview.png": ("1555b04fc39634dd52636c8832da99fbbfc49daea5c55cd5a8fd38b8a4991632", 843013),
}
# The NEXT pins: the files of the next regeneration. A pin table is read from the BASE branch by the scan, so a change that swaps the
# files cannot pass until the base already knows their pins. A file is let through if it equals the CURRENT or the NEXT pin of its path.
# Sequence: add the next pins here (this table), merge; then swap the files and the tables together, emptying this one.
NEXT_PUBLIC_FILES = {}
PDF_LANG_KEY = b"/La" + b"ng (en-GB)"            # the only bytes taken out of a pinned PDF before the listed-word scan


def in_allowed_dir(path):
    """The path is the folder's name or below it, in any letter case or Unicode form (so 'Meet Clark/x' is caught too)."""
    folded = pp.unicodedata.normalize("NFC", path).casefold()
    return folded == ALLOWED_PUBLIC_DIR or folded.startswith(ALLOWED_PUBLIC_DIR + "/")


def pinned_ok(mode, path, size, data):
    """True only for a plain file at an exact pinned path whose size and SHA-256 are the current pin or the next pin of that path."""
    if mode != "100644" or len(data) != size:
        return False
    digest = hashlib.sha256(data).hexdigest()
    return any(pin and size == pin[1] and digest == pin[0] for pin in (ALLOWED_PUBLIC_FILES.get(path), NEXT_PUBLIC_FILES.get(path)))


# Third-party code bundled unchanged (#891, pypdf): four of its files hold listed words (its authors, its licence, a glyph table), so the
# listed-word scan does not read the CONTENT of those files, and only those. A file is skipped ONLY if it is a plain file (mode 100644)
# whose exact path is a key here AND whose SHA-256 is that value (the same hashes vendor/manifest.json holds); a changed byte, the same
# bytes at another path, an executable file, or any other file under vendor/pypdf/ is scanned in full. The path is still read, and the
# size limit, links, archives and programs, secrets and the commit checks all still apply. Add or change a pin only in a reviewed change
# to this protected file, after running the scan without it to see which file hits.
VENDORED_PINS = {
    "vendor/pypdf/LICENSE": "a97ac230e5f33ef10a5367a850eb01f91f1a0b064e34742c7794d2294557f524",
    "vendor/pypdf/_codecs/adobe_glyphs.py": "69ac4e46ea50409ee46cb0c76e35a280b67aa60f06f7fe5ea832a2349c72923e",
    "vendor/pypdf/constants.py": "579bd3b09defab4b63ac63f7effb4713ade10722c8c7799b8566aa80917c3624",
    "vendor/pypdf/pagerange.py": "0209c3144e2959cf34d1800cfec3dc1afcb6f747f70f93588abaf6e478753b46",
}


def vendored(mode, path, data):
    return mode == "100644" and VENDORED_PINS.get(path) == hashlib.sha256(data).hexdigest()


PICTURES = {".png": _png_ok, ".jpg": _jpeg_ok, ".jpeg": _jpeg_ok, ".gif": _gif_ok, ".webp": _webp_ok, ".ico": _ico_ok,
            ".woff": _woff_ok(b"wOFF", 24), ".woff2": _woff_ok(b"wOF2", 28)}     # edit here, in a reviewed change


class Scan:
    def __init__(self, repo, base, head, fork):
        self.repo, self.base, self.head, self.fork = repo, base, head, fork
        self.env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        self.report = pp.Report()
        self.entries, self.blobs, self.deleted = [], [], []
        self.whole = set()                                  # paths in HEAD moved from a path with a per-file allowance: read in full
        self.old = {}                                       # path in HEAD -> sha of the same file (or its moved-from file) in BASE

    def git(self, *args):
        proc = pp.git(["-C", self.repo] + list(args), env=self.env)
        if proc.returncode != 0:
            raise RuntimeError("git %s failed" % args[0])
        return proc.stdout

    def load(self):
        changed, i = [], 0
        if self.base == "ALL":                      # a baseline of the whole tree, for a maintainer: --base ALL
            changed = [(e.mode, e.sha, e.path) for e in pp.list_tree(self.repo, self.head, self.env)]
            raw = []
        else:
            raw = self.git("diff", "--raw", "-z", "--no-renames", "--no-abbrev", self.base, self.head).split(b"\0")
        while i + 1 < len(raw) and raw[i].startswith(b":"):
            meta, path = raw[i].split(), raw[i + 1].decode("utf-8", "surrogateescape")
            i += 2
            if len(meta) < 5:
                raise RuntimeError("git diff output not understood")
            if meta[4].startswith(b"D"):
                self.deleted.append(path)                   # a moved file shows as a deletion and an addition
            else:
                changed.append((meta[1].decode(), meta[3].decode(), path))
        if self.base != "ALL" and (i != len(raw) - 1 or raw[-1] != b""):
            raise RuntimeError("git diff output not fully read")
        if self.base != "ALL":                      # rename detection is used ONLY to find what a moved file's lines were before
            moved = self.git("-c", "diff.renames=true", "diff", "--raw", "-z", "-M", "--no-abbrev", self.base, self.head).split(b"\0")
            j = 0
            while j + 1 < len(moved) and moved[j].startswith(b":"):
                meta = moved[j].split()
                if len(meta) < 5:
                    raise RuntimeError("git diff output not understood")
                paths = 2 if meta[4][:1] in (b"R", b"C") else 1
                if j + paths >= len(moved):
                    raise RuntimeError("git diff output not fully read")
                new_path = moved[j + paths].decode("utf-8", "surrogateescape")
                if not meta[4].startswith(b"D") and set(meta[2]) != {48} and meta[0] != b":160000":      # a submodule's old id is a commit, not a file: no diff of it
                    self.old[new_path] = meta[2].decode()
                src = moved[j + 1].decode("utf-8", "surrogateescape")
                if paths == 2 and (src in pp.GUARD_ALLOWED or src in VENDORED_PINS):
                    self.whole.add(new_path)        # its per-file allowance or pin does not travel: the new path is read in full
                j += 1 + paths
        changed.sort(key=lambda c: c[2])
        shas = [c[1] for c in changed]
        sizes = {}
        for e in pp.list_tree(self.repo, self.head, self.env):
            sizes[e.path] = e.size
        self.entries = [pp.Entry(n, mode, sha, sizes.get(path, -1), path) for n, (mode, sha, path) in enumerate(changed, 1)]
        # Only files within the size limit are read. One over it is already refused by the size check below, and reading it
        # would pull its whole content into memory for nothing.
        regular = [e for e in self.entries if e.mode in pp.FILE_MODES and 0 <= e.size <= pp.MAX_BYTES]
        data = dict(zip((e.path for e in regular), pp.read_blobs(self.repo, regular, self.env) if regular else []))
        self.blobs = [data.get(e.path, b"") for e in self.entries]
        self.tree = pp.list_tree(self.repo, self.head, self.env)

    def added(self, e, data):
        """What the listed-word scan reads of a changed file: only the lines HEAD adds to it (a removed line or a context line never counts;
        a moved file counts its added lines; a new file, a binary file, a zip, a file with NULs and a file with a pinned per-file allowance count in full)."""
        old = self.old.get(e.path)
        if e.path in pp.GUARD_ALLOWED or e.path in self.whole or e.path in VENDORED_PINS:      # its allowance is a per-FILE count (one use), so the whole file is read, not the added lines
            return data
        if not old or not data or b"\0" in data or data[:2] == b"PK":
            return data
        diff = self.git("diff", "-U0", "--no-color", "--text", "--no-ext-diff", "--no-textconv", old, e.sha)
        lines, hunk = [], False
        for ln in diff.split(b"\n"):
            if ln.startswith(b"@@"):
                hunk = True
            elif hunk and ln.startswith(b"+"):
                lines.append(ln[1:])
        return b"\n".join(lines)

    @staticmethod
    def clear(path):
        return not pp.guard_kinds("", path.encode("utf-8", "surrogateescape")) and not pp.unsafe_path(path)

    def label(self, e):
        """'file #3 (docs/a.md)', or 'file #3' when its path holds a listed word or is unsafe."""
        return "file #%d (%s)" % (e.index, e.path) if self.clear(e.path) else "file #%d" % e.index

    def add(self, name, problems, note=None):
        self.report.add(name, pp.REFUSED if problems else pp.PASS, *(problems or [note]))

    def checks(self):
        by_number = {e.index: e for e in self.entries}
        text = [(e, d) for e, d in zip(self.entries, self.blobs) if e.mode in pp.FILE_MODES]
        self.report.add("files changed", pp.PASS, "%d added or changed, %d deleted" % (len(self.entries), len(self.deleted)))
        self.add("plain files only (no links or submodules), safe paths",
                 ["%s is a link or submodule" % self.label(e) for e in self.entries if e.mode not in pp.FILE_MODES]
                 + ["file #%d has an unsafe path" % e.index for e in self.entries if pp.unsafe_path(e.path)])
        self.add("no file over 5 MB", ["%s is over 5 MB" % self.label(e) for e in self.entries if e.size > pp.MAX_BYTES or e.size < 0])
        tree = [e for e in self.tree if e.mode in pp.FILE_MODES]
        folded = {}
        for e in tree:
            folded.setdefault(pp.unicodedata.normalize("NFC", e.path).casefold(), []).append(e)
        self.add("no two paths differ only by letter case",
                 ["a changed path clashes in letter case with another" for e in self.entries
                  if len(folded.get(pp.unicodedata.normalize("NFC", e.path).casefold(), ())) > 1][:1])
        self.add("no private-only paths (notes, branding, assistant settings)",
                 ["%s is in a folder kept private" % self.label(e) for e in self.entries if pp.is_excluded(e.path)])
        pinned = {e.index for e, d in text if pinned_ok(e.mode, e.path, e.size, d)}
        self.add("the folder 'meet clark' holds only its pinned files, byte for byte",
                 ["%s is in the folder 'meet clark', which holds only its listed files with their exact contents" % self.label(e)
                  for e, d in zip(self.entries, self.blobs) if in_allowed_dir(e.path) and e.index not in pinned])
        bad = []
        for e, data in text:
            ext = os.path.splitext(e.path)[1].lower()
            if e.index in pinned:                     # not a program or archive: it is the pinned file. A picture's shape is still checked.
                if ext in PICTURES and not PICTURES[ext](data):
                    bad.append("%s has a picture or font name but is not a well-formed one, or has data after its end" % self.label(e))
                continue
            binary = b"\0" in data[:8000] and not (data[:2] in (b"\xff\xfe", b"\xfe\xff"))
            kind = next((k for m, k in MAGIC if data.startswith(m)), None)
            if not kind and (binary or ext in ARCHIVE_SUFFIXES):          # short signatures count only with a NUL or a name
                kind = next((k for m, k in MAGIC_WITH_NUL if data.startswith(m)), None)
            if kind or ext in ARCHIVE_SUFFIXES or (binary and ext not in PICTURES):
                bad.append("%s is %s" % (self.label(e), kind or "a binary or archive file that is not on the allow-list"))
            elif ext in PICTURES and not PICTURES[ext](data):
                bad.append("%s has a picture or font name but is not a well-formed one, or has data after its end" % self.label(e))
        self.add("no archives, programs or unlisted binaries", bad)
        # A file over 5 MB is already refused above; its content is not read (the rules take time in proportion to its size).
        kept = [(e, d) for e, d in zip(self.entries, self.blobs) if 0 <= e.size <= pp.MAX_BYTES]
        scanned = ([e for e, _ in kept], [d for _, d in kept])
        self.add("no secrets", pp.secret_findings(*scanned))
        listed = [d.replace(PDF_LANG_KEY, b"") if e.index in pinned and e.path.endswith(".pdf") else d for e, d in kept]
        listed = [b"" if vendored(e.mode, e.path, raw) else d for (e, raw), d in zip(kept, listed)]      # its path is still read by the scan
        listed = [self.added(e, d) for (e, _), d in zip(kept, listed)]      # only the lines the change adds
        self.add("no listed words (people, private repos, hosting)", pp.guard_findings(scanned[0], listed))
        self.identity()
        self.workflows(text, by_number)

    def identity(self):
        """Every commit BASE..HEAD, merges included, is checked: addresses, then listed words in names, addresses, message."""
        if self.base == "ALL":
            out, expected = b"", 0
        else:
            span = "%s..%s" % (self.base, self.head)
            out = self.git("log", "--no-show-signature", "--format=%H%x00%an%x00%ae%x00%cn%x00%ce%x00%B%x00%x01", span)
            expected = int(self.git("rev-list", "--count", span))
        bad, n = [], 0
        # A record ends with NUL then \x01, so a \x01 inside a message hides nothing; the record count must then equal git's own.
        for rec in out.decode("utf-8", "replace").split("\0\x01"):
            rec = rec.lstrip("\n")
            if not rec:
                continue
            parts = rec.split("\0", 5)
            if len(parts) < 6 or not re.fullmatch(r"[0-9a-f]{40}", parts[0]):
                raise RuntimeError("git log output not understood")
            n += 1
            _, an, ae, cn, ce, body = parts
            wrong = sorted({x for x in [ae, ce] if not NOREPLY.match(x)} | {x for x in EMAIL.findall(body) if not TRAILER_OK.match(x)})
            if wrong:
                bad.append("commit #%d holds %d address(es) that are not GitHub no-reply addresses" % (n, len(wrong)))
            # A team branch name (team-<name>-NNN) in a message is allowed (#501: "Merge main into <branch>" is an ordinary message);
            # the bare name, a persona name or a full name beside it is still refused. Names and addresses get no such allowance.
            plain = pp._TEAM_BRANCH.sub(lambda m: m.group(1) + m.group(2) + "a", body)
            if any(pp.guard_kinds("", s.encode("utf-8", "surrogateescape")) for s in (an, ae, cn, ce, plain)):
                bad.append("commit #%d holds a listed word in a name, an address or a message" % n)
        if n != expected:
            raise RuntimeError("commit count differs from git's")
        if os.environ.get("CI_SCAN_IDENTITY") == "warn" and bad and all("address" in b for b in bad):
            self.report.add("commits use no-reply addresses", pp.SKIPPED, *["notice: " + b for b in bad])
        else:
            self.add("commits use no-reply addresses, no listed words", bad, "%d commit(s) checked" % n)

    def workflows(self, text, by_number):
        def guarded(path):
            return any(path == p or (p.endswith("/") and path.startswith(p)) for p in PROTECTED)
        # Deleted and moved files count too: a pull request that removes a guard must be read as closely as one that edits it.
        touched = [self.label(e) for e in self.entries if guarded(e.path)] + [
            "a deleted file (%s)" % d if self.clear(d) else "a deleted file" for d in self.deleted if guarded(d)]
        notes = ["%s is part of the workflows or the rules that guard this repository: a maintainer must read it" % t for t in touched]
        bad = []
        for e, data in text:
            if not e.path.startswith(".github/") or not e.path.endswith((".yml", ".yaml")):
                continue
            src = data.decode("utf-8", "replace")
            code = "\n".join(re.sub(r"\s+#\s.*$", "", ln) for ln in src.splitlines() if not ln.lstrip().startswith("#"))
            tag = e.index
            if re.search(r"pull_request_target|workflow_run", code):
                bad.append("file #%d: uses a trigger that runs with this repository's token on outside code" % tag)
            scanned = without_job_write(code, ALLOWED_WRITE[e.path]) if e.path in ALLOWED_WRITE else code
            if re.search(r"secrets:\s|\bwrite\b|write-all|id-token", scanned):
                bad.append("file #%d: uses a secret or write access" % tag)
            named = re.findall(r"secrets\.(\w+)", code)
            allowed = ALLOWED_SECRET.get(e.path)
            bare = len(re.findall(r"\bsecrets\b", code))     # also toJSON(secrets) and secrets['X']: in the allowed file only the one named use may exist
            if (named or (allowed and bare)) and not (allowed and bare == 1 and secret_in_step_env(code, allowed)):
                bad.append("file #%d: uses a secret or write access" % tag)
            if re.search(r"^\s*(?:self-hosted|runs-on:.*self-hosted)", code, re.M):
                bad.append("file #%d: runs on a self-hosted machine" % tag)
            for ln in code.splitlines():
                m = USES.match(ln)
                if m and not m.group(1).startswith("./") and not re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", m.group(1)):
                    bad.append("file #%d: an action is not pinned to a full commit SHA" % tag)
                if RISKY_CONTEXT.search(ln) and not SAFE_LINE.match(ln):
                    bad.append("file #%d: outside text is put straight into a command line" % tag)
        bad = list(dict.fromkeys(bad))
        if self.fork:
            self.add("workflows and guard rules unchanged by a fork", notes + bad)
        else:
            self.add("workflow files follow the rules", bad)
            if notes:
                self.report.add("workflows and guard rules changed", pp.SKIPPED, *["notice: " + n for n in notes])


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", default=".")
    ap.add_argument("--base", required=True)
    ap.add_argument("--head", default="HEAD")
    ap.add_argument("--fork", action="store_true", default=os.environ.get("CI_SCAN_FORK") == "1")
    args = ap.parse_args(argv)
    scan = Scan(args.repo, args.base, args.head, args.fork)
    try:
        scan.load()
        scan.checks()
    except Exception as exc:  # noqa: BLE001  a failure to scan is a refusal, never a pass
        print("CI scan could not run: %s" % type(exc).__name__)
        return 2
    print("\n".join(scan.report.lines()))
    print("CI scan: %s" % ("passed" if scan.report.ok else "REFUSED"))
    return 0 if scan.report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
