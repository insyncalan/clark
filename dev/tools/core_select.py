"""Build tests/core_manifest.txt: the core test set, at most 10,000 TEST ids (never more).

    python3 dev/tools/core_select.py --write     # rewrite tests/core_manifest.txt (needs the git history, takes minutes)
    python3 dev/tools/core_select.py --table     # print the per-area table (markdown) for the pull request
    python3 dev/tools/core_select.py --check     # exit 1 if the manifest is not what --write would give (slow: reads history)
    add --everyday to any of the three for the everyday set (tests/everyday_set.txt, under 2,500 ids; see select_everyday)

Around each feature area (the first word after test_ in the file name) keep: the basic path (a few tests of the feature's own
files), the edge cases next to it, the break cases (hostile, refuse, malformed), and the test that pins each defect fix (a test
whose lines were written by a fix commit). A test whose body is the same as an earlier one in its area is dropped. An edge test whose
body AND data match another core test in any area is dropped too (see copy_key): the twin stays, and the twin in the file with the most
tests is the one kept. The files that
read every tracked file (test_no_real_names and the other ls-files readers) are pinned whole. Nothing is deleted: the nightly and
the release cut run every test; dropping --core is the rollback.

Tier order when over the cap: pin and fix are never cut; edge is cut first, then break; basic is never cut. Too many of the
never-cut ones is an error (TooMany), not a silent cut. One manifest line is: tier TAB test id TAB ref (fix: the commit; pin: pin;
else -).
"""
import argparse
import ast
import builtins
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
EVERYDAY_CAP = 2499     # Alan 06-12 ~19:43: the everyday set is under 2,500 ids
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


class T(collections.namedtuple("T", "file id area ticket hash line end hostile key", defaults=(None,))):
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


BUILTINS = set(dir(builtins))
DEPTH = 4


def _md5(text):
    return hashlib.md5(text.encode()).hexdigest()


class _Mod:
    """One test file read for copy_key: its module-level definitions and its classes."""

    def __init__(self, tests_dir, name):
        self.dir, self.name = tests_dir, name
        path = Path(tests_dir) / f"{name}.py"
        self.text = path.read_text(encoding="utf-8")
        self.tree = ast.parse(self.text)
        self.classes = {n.name: n for n in ast.walk(self.tree) if isinstance(n, ast.ClassDef)}
        self.defs = collections.defaultdict(list)       # module-level name -> definitions (nodes)
        for n in self.tree.body:
            if isinstance(n, (ast.FunctionDef, ast.ClassDef)):
                self.defs[n.name].append(n)
            elif isinstance(n, (ast.Assign, ast.AnnAssign)):
                for tg in (n.targets if isinstance(n, ast.Assign) else [n.target]):
                    for x in ast.walk(tg):
                        if isinstance(x, ast.Name):
                            self.defs[x.id].append(n)
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                for a in n.names:
                    self.defs[(a.asname or a.name).split(".")[0]].append(n)


class Copies:
    """copy_key for the tests of one folder: what a test body reads, so that two bodies count as one test only when both the code and
    the data are the same. Names are resolved from the files themselves, never run."""

    def __init__(self, tests_dir):
        self.dir = str(tests_dir)
        self.mods, self.memo = {}, {}

    def mod(self, name):
        if name not in self.mods:
            ok = (Path(self.dir) / f"{name}.py").is_file()
            self.mods[name] = _Mod(self.dir, name) if ok else None
        return self.mods[name]

    def refs(self, node, skip=()):
        """(global names, self attributes) a function or assignment reads that it does not bind itself."""
        local, names, attrs = set(skip), set(), set()
        for x in ast.walk(node):
            if isinstance(x, ast.arg):
                local.add(x.arg)
            elif isinstance(x, ast.Name) and isinstance(x.ctx, (ast.Store, ast.Del)):
                local.add(x.id)
        for x in ast.walk(node):
            if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load) and x.id not in local and x.id not in BUILTINS:
                names.add(x.id)
            elif isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and x.value.id in ("self", "cls"):
                attrs.add(x.attr)
        return names, attrs

    def name_sig(self, mod, name, depth):
        """What a module-level name is: the dumps of its definitions (and what they read), an import followed into another test file."""
        key = (mod.name, name, depth)
        if key in self.memo:
            return self.memo[key]
        self.memo[key] = ("cycle", name)
        out = []
        for d in mod.defs.get(name, []):
            if isinstance(d, ast.ImportFrom) and d.module and d.level == 0 and self.mod(d.module):
                real = next(a.name for a in d.names if (a.asname or a.name) == name)
                out.append(self.name_sig(self.mod(d.module), real, depth))
            elif isinstance(d, (ast.Import, ast.ImportFrom)):
                out.append(("import", getattr(d, "module", None), name))
            else:
                out.append(self.node_sig(mod, d, None, depth))
        sig = _md5(repr(out)) if out else "unresolved " + name
        self.memo[key] = sig
        return sig

    def node_sig(self, mod, node, cls, depth):
        k = ("node", id(node), id(cls), depth)
        if k not in self.memo:
            dump = ast.dump(node)
            if depth <= 0 or isinstance(node, ast.ClassDef):
                self.memo[k] = _md5(dump)
            else:
                names, attrs = self.refs(node)
                parts = [self.name_sig(mod, n, depth - 1) for n in sorted(names)]
                parts += [self.attr_sig(mod, cls, a, depth - 1) for a in sorted(attrs)] if cls is not None else []
                self.memo[k] = _md5(dump + repr(parts))
        return self.memo[k]

    def members(self, cls):
        """attr -> the nodes that give a class that attribute: a method, a class attribute, or a `self.attr = ...` anywhere in it."""
        k = ("members", id(cls))
        if k not in self.memo:
            out = collections.defaultdict(list)
            for n in cls.body:
                if isinstance(n, ast.FunctionDef):
                    out[n.name].append(n)
                elif isinstance(n, ast.Assign):
                    for t in n.targets:
                        if isinstance(t, ast.Name):
                            out[t.id].append(n)
            for x in ast.walk(cls):
                if isinstance(x, ast.Assign):
                    for t in x.targets:
                        if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self":
                            out[t.attr].append(x)
            self.memo[k] = out
        return self.memo[k]

    def attr_sig(self, mod, cls, attr, depth):
        """What self.attr is for a class: its members of that name, and those of its bases (followed into other test files)."""
        k = ("attr", id(cls), attr, depth)
        if k not in self.memo:
            self.memo[k] = "cycle"
            found = [self.node_sig(mod, n, cls, depth) for n in self.members(cls)[attr]]
            for b in cls.bases:
                base = self.class_of(mod, _base_name(b))
                if base:
                    found.append(self.attr_sig(base[0], base[1], attr, depth))
            self.memo[k] = _md5(repr(found)) if found else "inherited " + attr
        return self.memo[k]

    def class_of(self, mod, name):
        """(module, ClassDef) a base-class name stands for in this file, following an import into another test file."""
        if name in mod.classes:
            return mod, mod.classes[name]
        for d in mod.defs.get(name, []):
            if isinstance(d, ast.ImportFrom) and d.module and d.level == 0 and self.mod(d.module):
                return self.class_of(self.mod(d.module), next(a.name for a in d.names if (a.asname or a.name) == name))
        return None

    def key(self, mod, cls, fn):
        """None for a small body; else the md5 of the normalised body plus the signature of the data it reads."""
        body = list(fn.body)
        if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
            body = body[1:]
        if not body:
            return None
        if len(body) < 2 and len(ast.get_source_segment(mod.text, body[0]) or "") <= 60:
            return None
        code = ast.dump(ast.Module(body=body, type_ignores=[])) + ast.dump(ast.List(elts=fn.decorator_list, ctx=ast.Load())) \
            + ast.dump(fn.args)
        names, attrs = self.refs(ast.Module(body=body, type_ignores=[]), skip={a.arg for a in fn.args.args})
        data = [self.name_sig(mod, n, DEPTH) for n in sorted(names)] + [self.attr_sig(mod, cls, a, DEPTH) for a in sorted(attrs)]
        return hashlib.md5((code + repr(data)).encode()).hexdigest()


@functools.lru_cache(maxsize=None)
def _all(tests_dir):
    out = []
    copies = Copies(tests_dir)
    for p in sorted(Path(tests_dir).glob("test_*.py")):
        text = p.read_text(encoding="utf-8")
        lines = text.splitlines()
        tree = ast.parse(text)
        mod = p.stem
        classes = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)}
        me = copies.mod(mod)

        def walk(body, prefix, cls=None):
            for n in body:
                if isinstance(n, ast.ClassDef):
                    if is_testcase(n, classes):
                        walk(n.body, prefix + [n.name], n)
                elif isinstance(n, ast.FunctionDef) and n.name.startswith("test") and prefix:
                    first = n.body[0].lineno
                    same = "\n".join(x.strip() for x in lines[first - 1:n.end_lineno] if x.strip())
                    digest = hashlib.md5(same.encode()).hexdigest()
                    out.append(T(mod, ".".join([mod] + prefix + [n.name]), area_of(mod), is_ticket(mod), digest,
                                 n.lineno, n.end_lineno, "hostile" in mod, copies.key(me, cls, n) if cls else None))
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


def drop_edge_copies(tests, tier):
    """Edge tests that are a copy (same body, same data, any area) of another core test leave `tier`; the twin stays. A twin of any
    other tier always stays. Among edge twins only, the one in the file with the most tests stays (the later id on a tie)."""
    groups = collections.defaultdict(list)
    size = collections.Counter(t.file for t in tests)
    for t in tests:
        if t.key and t.id in tier:
            groups[t.key].append(t)
    for group in groups.values():
        edges = [t for t in group if tier[t.id] == "edge"]
        if len(group) < 2 or not edges:
            continue
        if len(edges) == len(group):
            keep = max(enumerate(group), key=lambda p: (size[p[1].file], p[0]))[1]
            edges = [t for t in edges if t is not keep]
        for t in edges:
            del tier[t.id]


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
    drop_edge_copies(tests, tier)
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


def select_everyday(rows, cap=EVERYDAY_CAP):
    """The everyday rows out of the core rows (clark-plan G17 T6, signed by Alan 06-12 ~19:43): every pin test; ONE test per fix commit
    (the first of that commit in file order); ONE basic test per test file (its first); then break tests to the cap, taken round the areas
    one at a time so no area crowds the rest; edge is dropped. In THIS set fix and basic are not never-cut; the manifest is unchanged.
    Raises TooMany when the pins and the picks alone pass the cap."""
    area = lambda r: area_of(r.id.split(".")[0])  # noqa: E731
    keep, seen_commit, seen_file = {}, set(), set()
    for r in rows:
        if r.tier == "pin":
            keep[r.id] = r
        elif r.tier == "fix" and r.ref not in seen_commit:
            seen_commit.add(r.ref)
            keep[r.id] = r
        elif r.tier == "basic" and r.id.split(".")[0] not in seen_file:
            seen_file.add(r.id.split(".")[0])
            keep[r.id] = r
    if len(keep) > cap:
        raise TooMany(f"{len(keep)} everyday ids (pin, one per fix commit, one per file) pass the cap of {cap}")
    byarea = collections.defaultdict(list)
    for r in rows:
        if r.tier == "break" and r.id not in keep:
            byarea[area(r)].append(r)
    queues = [byarea[a] for a in sorted(byarea)]
    while len(keep) < cap and any(queues):
        for q in queues:
            if q and len(keep) < cap:
                r = q.pop(0)
                keep[r.id] = r
    return [r for r in rows if r.id in keep]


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


def render_everyday(rows, cap=EVERYDAY_CAP):
    head = [f"# Everyday test set: {len(rows)} test ids, at most {cap}. Built by dev/tools/core_select.py --everyday --write; do not edit by hand.",
            "# pin: all of them; fix: one per fix commit; basic: one per test file; break: round the areas up to the cap; edge: none.",
            "# One line: tier TAB test id TAB ref. Run it with: python3 dev/run_tests.py --everyday. Nothing is deleted: the manifest, the nightly and the release cut are unchanged."]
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
    ap.add_argument("--everyday", action="store_true", help="the everyday set (tests/everyday_set.txt) instead of the core manifest")
    a = ap.parse_args(argv)
    tests, rows = build()
    if a.everyday:
        rows = select_everyday(rows)
        manifest, text, cap = ROOT / "tests" / "everyday_set.txt", render_everyday(rows), EVERYDAY_CAP
    else:
        manifest, text, cap = ROOT / "tests" / "core_manifest.txt", render(rows), CAP
    if a.write:
        manifest.write_text(text, encoding="utf-8")
        print(f"wrote {manifest.relative_to(ROOT)}: {len(rows)} ids, cap {cap}")
    elif a.table:
        print(area_table(tests, rows))
    elif manifest.read_text(encoding="utf-8") != text:
        print(f"tests/{manifest.name} is not what --write gives")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
