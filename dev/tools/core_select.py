"""Build tests/core_manifest.txt: the core test set, at most 10,000 TEST ids (never more).

    python3 dev/tools/core_select.py --write     # rewrite tests/core_manifest.txt (needs the git history, takes minutes)
    python3 dev/tools/core_select.py --table     # print the per-area table (markdown) for the pull request
    python3 dev/tools/core_select.py --check     # exit 1 if the manifest is not what --write would give (slow: reads history)

Around each feature area (the first word after test_ in the file name) keep: the basic path (a few tests of the feature's own
files), the edge cases next to it, the break cases (hostile, refuse, malformed), and the test that pins each defect fix (a test
whose lines were written by a fix commit). A test whose body is the same as an earlier one in its area is dropped. The files that
read every tracked file (test_no_real_names and the other ls-files readers) are pinned whole. Nothing is deleted: the nightly and
the release cut run every test; dropping --core is the rollback.

Tier order when over the cap: pin and fix are never cut; edge is cut first, then break; basic is never cut. Too many of the
never-cut ones is an error (TooMany), not a silent cut. One manifest line is: tier TAB test id TAB ref (fix: the commit; pin: pin;
else -).
"""
import argparse
import ast
import collections
import concurrent.futures
import functools
import hashlib
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CAP = 10000
PER_AREA = 3
TIERS = ("pin", "fix", "break", "edge", "basic")

FIX_SUBJECT = re.compile(r"fix|defect|bug|regress|hotfix|repair|crash|no longer", re.I)
NOT_A_FIX = re.compile(r"fixed \d+ ?s|no fixed sleep|\bwait|flak|timing|timeout", re.I)
BREAK_STEMS = ("fail", "error", "stale", "unreadable", "unwritable", "unavailable", "offline", "broken", "abort", "banned", "blocked",
               "timeout", "crash", "retry", "hostile", "refus", "reject", "malicious", "inject", "traversal", "corrupt", "overflow", "oversize", "forged",
               "tamper", "malformed", "invalid", "unsafe", "forbid", "denied", "deny")
BREAK_WORDS = {"bad", "never", "cannot"}
EDGE_STEMS = ("duplicat", "already", "trailing", "leading", "whitespace", "emoji", "alone", "twice", "outside", "beyond", "short",
              "narrow", "edge", "boundar", "limit", "empt", "blank", "missing", "unicode", "exact", "singl")
EDGE_WORDS = {"once", "max", "min", "none", "zero", "long", "first", "last", "null", "huge", "large"}
# Areas read as thin (the area is a file-name word, not a feature): there the broad words count too, and the basic path is wider.
FOCUS = ("update", "updater", "doctor", "workflow", "workflows", "host", "package", "template", "container", "menu", "menus")
FOCUS_BASIC = 8
BROAD_BREAK = {"not", "dont", "doesnt", "wont", "cant", "isnt"}
BROAD_EDGE = {"no", "nothing", "without"}


class TooMany(Exception):
    pass


class T(collections.namedtuple("T", "file id area ticket hash line end hostile")):
    pass


class Row(collections.namedtuple("Row", "tier id ref")):
    pass


def _base_name(node):
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def is_testcase(cls, classes, seen=()):
    """Whether a class is a TestCase, read from the file: a base called ...TestCase, a base in the file that is one, or a base from
    another module (taken as one). A class with no such base (a mixin, `object`) is not: the loader cannot load its tests."""
    for b in cls.bases:
        name = _base_name(b)
        if name.endswith("TestCase"):
            return True
        if name in classes and name not in seen:
            if is_testcase(classes[name], classes, seen + (name,)):
                return True
        elif name and name != "object" and name not in classes:
            return True
    return False


def area_of(module):
    return module[len("test_"):].split("_")[0]


def is_ticket(module):
    return bool(re.search(r"\d{3,}|row|_pr\d", module))


@functools.lru_cache(maxsize=None)
def _all(tests_dir):
    out = []
    for p in sorted(Path(tests_dir).glob("test_*.py")):
        text = p.read_text(encoding="utf-8")
        lines = text.splitlines()
        tree = ast.parse(text)
        mod = p.stem
        classes = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}

        def walk(body, prefix):
            for n in body:
                if isinstance(n, ast.ClassDef):
                    if is_testcase(n, classes):
                        walk(n.body, prefix + [n.name])
                elif isinstance(n, ast.FunctionDef) and n.name.startswith("test") and prefix:
                    first = n.body[0].lineno
                    same = "\n".join(x.strip() for x in lines[first - 1:n.end_lineno] if x.strip())
                    digest = hashlib.md5(same.encode()).hexdigest()
                    out.append(T(mod, ".".join([mod] + prefix + [n.name]), area_of(mod), is_ticket(mod), digest,
                                 n.lineno, n.end_lineno, "hostile" in mod))
        walk(tree.body, [])
    return tuple(out)


def all_tests(tests_dir):
    """Every test id of the test files in tests_dir, in file and line order."""
    return list(_all(str(tests_dir)))


def pin_files(tests_dir):
    """The test files that read every tracked file: test_no_real_names and any file that lists them with git ls-files."""
    names = {"test_no_real_names"}
    for p in Path(tests_dir).glob("test_*.py"):
        if "ls-files" in p.read_text(encoding="utf-8"):
            names.add(p.stem)
    return names & {p.stem for p in Path(tests_dir).glob("test_*.py")}


def _words(test_id):
    return test_id.rsplit(".", 1)[-1].lower().split("_")


def is_break(t):
    w = _words(t.id)
    return t.hostile or any(x.startswith(BREAK_STEMS) for x in w) or bool(set(w) & BREAK_WORDS)


def is_edge(t):
    w = _words(t.id)
    return any(x.startswith(EDGE_STEMS) for x in w) or bool(set(w) & EDGE_WORDS)


def is_broad_break(t):
    return t.area in FOCUS and bool(set(_words(t.id)) & BROAD_BREAK)


def is_broad_edge(t):
    return t.area in FOCUS and bool(set(_words(t.id)) & BROAD_EDGE)


def select(tests, fixes, cap=CAP, per_area=PER_AREA, pins=()):
    """The core rows for these tests; fixes maps test id -> commit. Raises TooMany when pins and fixes alone pass the cap."""
    tier, ref, seen, unique = {}, {}, set(), []
    for t in tests:
        if t.file in pins:
            tier[t.id], ref[t.id] = "pin", "pin"
        elif t.id in fixes:
            tier[t.id], ref[t.id] = "fix", fixes[t.id]
    for t in tests:
        if t.id in tier or (t.area, t.hash) in seen:
            continue
        seen.add((t.area, t.hash))
        unique.append(t)
        if is_break(t) or is_broad_break(t):
            tier[t.id] = "break"
        elif is_edge(t) or is_broad_edge(t):
            tier[t.id] = "edge"
    byarea = collections.defaultdict(list)
    for t in unique:
        if t.id not in tier:
            byarea[t.area].append(t)
    for area, ts in byarea.items():
        feature = [t for t in ts if not t.ticket] or ts
        for t in feature[:max(per_area, FOCUS_BASIC) if area in FOCUS and per_area else per_area]:
            tier[t.id] = "basic"
    for dropping in ("edge", "break"):
        if len(tier) <= cap:
            break
        for t in reversed(tests):
            if len(tier) <= cap:
                break
            if tier.get(t.id) == dropping:
                del tier[t.id]
    if len(tier) > cap:
        raise TooMany(f"{len(tier)} ids that cannot be cut (pin, fix, basic) pass the cap of {cap}")
    return [Row(tier[t.id], t.id, ref.get(t.id, "-")) for t in tests if t.id in tier]


def area_table(tests, rows):
    """Markdown: per area the kept basic, edge, break and fix tests ("none" where an area has none) and its test total."""
    kept = {r.id: r.tier for r in rows}
    count = collections.defaultdict(collections.Counter)
    total = collections.Counter()
    for t in tests:
        total[t.area] += 1
        if t.id in kept:
            count[t.area]["kept"] += 1
            count[t.area]["basic" if kept[t.id] in ("basic", "pin") else kept[t.id]] += 0
            if kept[t.id] in ("basic", "pin"):
                count[t.area]["basic"] += 1
            if kept[t.id] == "fix":
                count[t.area]["fix"] += 1
            if is_edge(t) or is_broad_edge(t):          # by name, whatever tier the test was kept under
                count[t.area]["edge"] += 1
            if is_break(t) or is_broad_break(t):
                count[t.area]["break"] += 1
    cell = lambda n: str(n) if n else "none"  # noqa: E731
    out = ["Edge and break count by test name, whatever tier a test was kept under, so one test can count in two columns.", "",
           "| area | basic | edge | break | fix | kept of total |", "|---|---|---|---|---|---|"]
    for area in sorted(total):
        c = count[area]
        n = c["kept"]
        out.append(f"| {area} | {cell(c['basic'] + c['pin'])} | {cell(c['edge'])} | {cell(c['break'])} | {cell(c['fix'])} | {n} of {total[area]} |")
    return "\n".join(out)


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def fix_refs(tests_dir, tests):
    """Test id -> short commit, for each test with a line written by a fix-style commit (git blame, one pass per file)."""
    fixes = set()
    for ln in _git("log", "--no-merges", "--format=%H|%s", "--", "tests").splitlines():
        h, s = ln.split("|", 1)
        if FIX_SUBJECT.search(s) and not NOT_A_FIX.search(s):
            fixes.add(h)
    by_file = collections.defaultdict(list)
    for t in tests:
        by_file[t.file].append(t)

    def one(mod):
        rel = f"{Path(tests_dir).relative_to(ROOT)}/{mod}.py"
        line_commit = {}
        try:
            blame = _git("blame", "--line-porcelain", "HEAD", "--", rel)
        except subprocess.CalledProcessError:       # a test file that is not committed yet has no fix history
            return {}
        for ln in blame.splitlines():
            m = re.match(r"^([0-9a-f]{40}) \d+ (\d+)", ln)
            if m:
                line_commit[int(m.group(2))] = m.group(1)
        got = {}
        for t in by_file[mod]:
            for n in range(t.line, t.end + 1):
                if line_commit.get(n) in fixes:
                    got[t.id] = line_commit[n][:9]
                    break
        return got

    out = {}
    with concurrent.futures.ThreadPoolExecutor(4) as ex:
        for got in ex.map(one, sorted(by_file)):
            out.update(got)
    return out


def render(rows, cap=CAP):
    head = [f"# Core test set: {len(rows)} test ids, at most {cap}. Built by dev/tools/core_select.py --write; do not edit by hand.",
            "# One line: tier TAB test id TAB ref (fix: the commit that wrote the test; pin: pin; else -). Nothing is deleted:",
            "# the nightly and the release cut run every test."]
    return "\n".join(head + [f"{r.tier}\t{r.id}\t{r.ref}" for r in rows]) + "\n"


def build(tests_dir=ROOT / "tests"):
    tests = all_tests(tests_dir)
    rows = select(tests, fix_refs(tests_dir, tests), pins=pin_files(tests_dir))
    return tests, rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--write", action="store_true")
    g.add_argument("--table", action="store_true")
    g.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    tests, rows = build()
    manifest = ROOT / "tests" / "core_manifest.txt"
    if a.write:
        manifest.write_text(render(rows), encoding="utf-8")
        print(f"wrote {manifest.relative_to(ROOT)}: {len(rows)} ids, cap {CAP}")
    elif a.table:
        print(area_table(tests, rows))
    elif manifest.read_text(encoding="utf-8") != render(rows):
        print("tests/core_manifest.txt is not what --write gives")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
