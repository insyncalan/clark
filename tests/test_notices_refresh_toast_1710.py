"""Row 2383 (split from row 1710 AP5): the Informed "Database refreshed" toast is raised when the 5-minute notices reread (src/clark/page/src/edit/noticesState.js)
gets a good answer whose notice ids differ from the ids the page holds, and at no other time: not at editor start, not on a bad answer, not on the same ids.
A fake fetch gives the answers; the page's own interval is caught and fired by hand, so one fire is one reread.

Run: python3 dev/run_tests.py test_notices_refresh_toast_1710
Quick tier: no browser. Bundled by the pinned esbuild and run in node (skipped when node is not on the machine). Fixture data is made up.
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _paths import ROOT, SRC, TOOLS

sys.path.insert(0, str(TOOLS))
import build_page  # noqa: E402
import esbuild  # noqa: E402

ENTRY = ROOT / "tests" / "fixtures" / "notices_refresh_node.js"
PAGE_SRC = SRC / "clark" / "page" / "src"
_BUNDLE = {}

SHIM = "globalThis.addEventListener = () => {};\nglobalThis.removeEventListener = () => {};\n"      # the page files listen for pagehide; node has no window

PROBE = r"""
const answers = %s;
globalThis.fetch = async () => {
  const a = answers.shift();
  if (a === "throw") throw new Error("offline");
  return { status: a.status, json: async () => a.body };
};
let tick = null;
globalThis.setInterval = (fn) => { tick = fn; return 1; };
globalThis.clearInterval = () => { tick = null; };
const out = { start: null, steps: [] };
const settle = () => new Promise((r) => setTimeout(r, 0));
const toast = () => { const on = NS.refreshed.value; NS.refreshed.value = false; return on; };      // read the toast, then put it away for the next step
(async () => {
  NS.startNotices();
  await settle();
  out.start = { toast: toast(), held: NS.pushed.value.map((n) => n.id) };
  for (const _ of answers.slice()) {
    tick();
    await settle();
    out.steps.push({ toast: toast(), held: NS.pushed.value.map((n) => n.id) });
  }
  NS.stopNotices();
  process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));      // the toast's own 8 seconds must not keep node waiting
})();
"""


def bundle():
    if "code" not in _BUNDLE:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "nr.js"
            done = esbuild.run(["--bundle", "--format=iife", "--global-name=NS", "--target=es2020", "--charset=utf8", "--tsconfig-raw={}",
                                *build_page.preact_flags(), f"--alias:@src={PAGE_SRC}", str(ENTRY), f"--outfile={out}"],
                               cwd=tmp, capture_output=True, text=True)
            assert done.returncode == 0, done.stderr
            _BUNDLE["code"] = out.read_text(encoding="utf-8")
    return _BUNDLE["code"]


def run(answers):
    node = shutil.which("node")
    if not node:
        raise unittest.SkipTest("no node")
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "probe.js"
        script.write_text(SHIM + bundle() + ";\n" + PROBE % json.dumps(answers), encoding="utf-8")
        done = subprocess.run([node, str(script)], capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout.strip().splitlines()[-1])


def ok(*ids, **extra):
    notes = [{"id": i, "title": "T " + i, "body": "One sentence.", "date": "2999-01-01"} for i in ids]
    return {"status": 200, "body": {"ok": True, "notices": notes, **extra}}


class Refresh(unittest.TestCase):
    def test_a_changed_reread_draws_one_toast(self):
        got = run([ok("a"), ok("a", "b"), ok("c")])
        self.assertFalse(got["start"]["toast"], "the first read at start draws nothing")
        self.assertEqual([s["toast"] for s in got["steps"]], [True, True], "each changed reread draws one toast")
        self.assertEqual(got["steps"][-1]["held"], ["c"], "the bell holds what the reread gave")

    def test_start_bad_and_same_answers_draw_no_toast(self):
        got = run([ok("a"), ok("a"), {"status": 500, "body": {"ok": True, "notices": []}}, {"status": 200, "body": {"ok": False, "notices": []}},
                   ok("z", why="away"), "throw", {"status": 200, "body": {"ok": True, "notices": "no"}}, ok("a")])
        self.assertFalse(got["start"]["toast"])
        self.assertEqual([s["toast"] for s in got["steps"]], [False] * 7, "same ids and every kind of bad answer draw nothing")
        self.assertEqual(got["steps"][-1]["held"], ["a"], "a bad answer changed nothing")


if __name__ == "__main__":
    unittest.main()
