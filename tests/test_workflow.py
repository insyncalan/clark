"""#70: the CI workflow (.github/workflows/tests.yml) keeps the rules of the team repo

Run: python3 dev/run_tests.py test_workflow   (quick tier)

Read as text (standard library only, no YAML library): the triggers (pull_request including labeled/unlabeled), read-only
permissions, no secrets and never `pull_request_target`, Ubuntu 24.04. A `plan` job decides the path: an ordinary pull
request is the cheap path (the newest Python only, `--push origin/<base>`); a push to main, a release branch, the `full-ci`
label and a hand-started run are the full matrix (3.x every file, 3.9 on the quick tier, macOS). One "Tests passed" job is
green only if every required job is, accepts a skipped job only when the cheap path intended it, and posts nothing for a
cancelled run.
"""
import re
import subprocess
import sys
import unittest

from _paths import ROOT

WORKFLOW = ROOT / ".github" / "workflows" / "tests.yml"


def code(text):
    """The workflow without its comments (a rule written in a comment doesn't count)."""
    return "\n".join(re.sub(r"\s+#\s.*$", "", ln) for ln in text.splitlines() if not ln.lstrip().startswith("#"))


def block(text, key, indent=0):
    """The lines under `key:` at `indent` spaces, up to the next key at that indent (text, without the key's own line)."""
    lines, out, inside = text.splitlines(), [], False
    for ln in lines:
        if inside:
            if ln.strip() and len(ln) - len(ln.lstrip()) <= indent:
                break
            out.append(ln)
        elif re.match(rf"^{' ' * indent}{re.escape(key)}:", ln):
            inside = True
            out.append(ln.split(":", 1)[1])
    return "\n".join(out)


def jobs(text):
    """{job id: its text}."""
    under = block(text, "jobs")
    ids = re.findall(r"^  ([\w-]+):", under, re.M)
    return {j: block(under, j, 2) for j in ids}


def merge_queue_problems(text):
    """What is wrong with the merge queue wiring in a workflow text (code() form); an empty list means it is pinned."""
    bad = []
    on = block(text, "on")
    if not re.search(r"^  merge_group:", on, re.M):
        bad.append("merge_group is not an event")
    elif not re.search(r"types: \[checks_requested\]", block(on, "merge_group", 2)):
        bad.append("merge_group lacks types: [checks_requested]")
    plan = jobs(text).get("plan", "")
    arm = re.search(r"^\s*merge_group\)(.*?)(?:;;|$)", plan, re.M)
    if not arm:
        bad.append("the plan has no merge_group arm")
    elif re.findall(r"\bFULL=([^\s;]*)", arm.group(1)) != ["1"]:
        bad.append("the merge_group arm does not set FULL=1 and nothing else")
    cancel = re.search(r"cancel-in-progress: (.*)", block(text, "concurrency"))
    if not cancel or "merge_group" in cancel.group(1) or "'pull_request'" not in cancel.group(1):
        bad.append("cancel-in-progress is not limited to pull_request runs")
    return bad


# The browser's names, joined from parts so this file doesn't carry them (they would put it in the browser tier).
MAC_APP = "/Applications/Google" + " Chrome.app/Contents/MacOS/Google" + " Chrome"
ON_PATH = "command -v google-chrome || command -v chrom" + "ium || command -v chrom" + "ium-browser"


class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = code(WORKFLOW.read_text(encoding="utf-8"))
        cls.jobs = jobs(cls.text)

    def test_triggers(self):
        on = block(self.text, "on")
        self.assertIn("workflow_dispatch:", on)
        self.assertRegex(block(on, "macos", 6), r"type: boolean")
        self.assertIn("pull_request:", on)
        self.assertRegex(block(on, "pull_request", 2), r"types: \[opened, synchronize, reopened, labeled, unlabeled\]")
        self.assertNotRegex(on, r"^  push:", "no Tests run on a push to main (Bifrost 2.0 P7)")
        self.assertIn('if [ "${BRANCH#mergify/merge-queue/}" != "$BRANCH" ]; then FULL=1; fi', self.text)      # Mergify's combined run is the full Ubuntu run

    def test_the_merge_queue_trigger_and_its_full_run_plan_are_pinned(self):
        self.assertEqual(merge_queue_problems(self.text), [])

    def test_losing_the_merge_queue_trigger_or_its_full_plan_is_caught(self):
        plan_arm = "merge_group) FULL=1 ;;"
        self.assertIn("merge_group:", self.text)
        self.assertIn(plan_arm, self.text)
        for old, new in (("merge_group:", "merge_groupx:"), (plan_arm, "merge_group) FULL=0 ;;"), (plan_arm, ""),
                         ("types: [checks_requested]", "types: [opened]")):
            self.assertTrue(merge_queue_problems(self.text.replace(old, new, 1)), (old, new))

    def test_the_tests_passed_gate_needs_both_plan_and_tests(self):
        needs = re.search(r"needs: \[([^\]]*)\]", self.jobs["passed"]).group(1)
        self.assertLessEqual({"plan", "tests"}, {n.strip() for n in needs.split(",")})

    def test_a_documents_only_change_still_runs_the_suite(self):
        # tests/test_no_real_names.py reads every tracked file, documents included: skipping the run for a document would
        # let a real name merge with no CI run of the guard. So no trigger may filter by path.
        self.assertNotIn("paths-ignore", self.text)
        self.assertNotRegex(self.text, r"\bpaths:")
        on = block(self.text, "on")
        for event in ("pull_request", "push"):
            self.assertNotRegex(block(on, event, 2), r"paths", event)

    def test_every_action_is_pinned_to_a_full_commit_sha(self):
        raw = WORKFLOW.read_text(encoding="utf-8")
        uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)(.*)$", code(raw), re.M)
        self.assertGreaterEqual(len(uses), 4)
        for ref, rest in uses:
            self.assertRegex(ref, r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$", f"{ref} is not pinned to a 40-hex commit SHA")
        # the tag a SHA stands for is kept as a comment after it (code() drops the comment, so read the raw lines)
        for ln in raw.splitlines():
            if re.match(r"^\s*-?\s*uses:", ln):
                self.assertRegex(ln, r"@[0-9a-f]{40} # v\d+", ln)

    def test_the_plan_matches_the_release_branch_names_the_docs_use(self):
        # docs/handoff/how-to-run-v0.1.md names the release line v0.1-release; the release process names release-X.Y.Z.
        docs = (ROOT / "docs" / "handoff" / "how-to-run-v0.1.md").read_text(encoding="utf-8")
        self.assertIn("v0.1-release", docs)
        plan = self.jobs["plan"]
        self.assertIn("release-*|v*-release*) FULL=1; REL=1 ;;", plan)
        self.assertIn("cut-v*) FULL=1; SMOKE=1; CUT=1 ;;", plan)      # row 1602: a cut branch (cut-v1.3.13) runs the Mac smoke set, reported and never required
        self.assertIn("BRANCH: ${{ github.head_ref || github.ref_name }}", plan)
        self.assertIn("*,full-ci,*) FULL=1; SMOKE=1 ;;", plan)      # a pull request: the Mac smoke set, not the full macOS suite
        self.assertIn("LABELS: ${{ join(github.event.pull_request.labels.*.name, ',') }}", plan)
        self.assertNotRegex(plan, r"(?m)^\s*push\)")                  # no case for a push to main: nothing runs on one (Bifrost 2.0 P7), so a dead case would only mislead
        self.assertIn('workflow_dispatch) FULL=1; if [ "$MACOS_INPUT" = "true" ]; then MACOS=1; fi ;;', plan)
        self.assertNotIn("actions/checkout", plan)               # seconds, nothing from the pull request runs here

    def test_the_plan_sets_full_for_a_guarded_file_and_fails_safe(self):
        plan = self.jobs["plan"]
        self.assertIn("pull-requests: read", plan)
        self.assertNotIn("actions/checkout", plan)
        self.assertNotIn("eval ", plan)
        self.assertIn("GH_TOKEN: ${{ github.token }}", plan)
        self.assertIn("PR_NUMBER: ${{ github.event.pull_request.number }}", plan)
        # #593: a file renamed away from a guarded path is seen too: both the new name and the old one (previous_filename) are listed
        self.assertIn('gh api "repos/$REPO/pulls/$PR_NUMBER/files?per_page=100" --paginate --jq \'.[] | .filename, (.previous_filename // empty)\'', plan)
        for guarded in ("src/clark/store.py", "src/clark/server.py", "src/clark/publish.py", "src/clark/secret_screen.py",
                        "src/clark/updates.py", "src/clark/platform.py", "src/clark/schema.sql", "src/clark/history.py",
                        ".github/*"):
            self.assertIn(guarded, plan)
        # a failed API call is full, not cheap
        self.assertRegex(plan, r"else\s+(?:#[^\n]*\n\s+)?echo \"could not list[^\n]*\n\s+FULL=1\n")
        # the fail-safe never selects macOS (spend needs the owner), and a rate limit is retried a bounded number of times
        tail = plan[plan.index("could not list"):]
        self.assertNotIn("MACOS=1", tail[:tail.index("\n          fi\n")])
        self.assertIn("rate limit|HTTP 429", plan)
        self.assertIn('[ "$ATTEMPT" -lt 4 ]', plan)
        # the filenames are text from the pull request: only through the shell variable, never in a ${{ }} expression
        # (the one expression with "files" in it is the hand-typed workflow_dispatch input, which is not a pull request's text and reaches the plan through env too)
        files_input = "FILES_INPUT: ${{ github.event.inputs.files }}"
        self.assertEqual(plan.count(files_input), 1)
        self.assertNotRegex(plan.replace(files_input, ""), r"\$\{\{[^}]*(filename|files)")

    def test_never_pull_request_target_no_secrets_read_only(self):
        self.assertNotIn("pull_request_target", self.text)          # the header comment says "never"
        self.assertNotIn("secrets.", self.text)
        self.assertNotIn("secrets:", self.text)
        self.assertEqual(block(self.text, "permissions").split(), ["contents:", "read"])
        # the one write: the nightly's shard-times job pushes ONE new branch (dev/tools/shard_commit.py); no other word "write" anywhere in the code
        self.assertNotRegex(code(self.text).replace("      contents: write\n", "", 1), r"\bwrite\b")
        self.assertEqual(code(self.text).count("contents: write"), 1)
        self.assertEqual(code(block(self.jobs["shard-times"], "permissions", 4)).split(), ["contents:", "write"])
        for job, body in self.jobs.items():
            if job not in ("plan", "shard-times"):
                self.assertNotIn("permissions:", body, f"{job} widens the permissions")
        # only the plan job widens, by one read scope (the changed-files API call); every other scope stays absent
        self.assertEqual(code(block(self.jobs["plan"], "permissions", 4)).split(), ["contents:", "read", "pull-requests:", "read"])
        self.assertEqual(self.text.count("pull-requests: read"), 1)
        # every checkout drops the token, except the one of the shard-times job (it pushes with it)
        self.assertEqual(self.text.count("persist-credentials: false"), self.text.count("actions/checkout@") - 1)
        self.assertEqual(self.jobs["shard-times"].count("persist-credentials: true"), 1)
        self.assertNotIn("persist-credentials: false", self.jobs["shard-times"])

    def test_a_newer_pull_request_run_cancels_the_older_and_a_main_or_release_run_never_is(self):
        concurrency = block(self.text, "concurrency")
        self.assertIn("group: tests-${{ github.event_name == 'workflow_dispatch' && github.run_id || github.event_name == 'schedule' && format('nightly-{0}', github.run_id) || github.event.pull_request.number || github.ref }}", concurrency)
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'pull_request' && github.event.action != 'labeled' && github.event.action != 'unlabeled' }}", concurrency)      # spec change: a label event no longer cancels a run in flight
        self.assertNotIn("cancel-in-progress: true", concurrency)

    def test_ubuntu_24_04_newest_python_and_3_9_on_the_quick_tier(self):
        tests, py39 = self.jobs["tests"], self.jobs["tests-py39"]
        for body in (tests, py39, self.jobs["plan"], self.jobs["passed"]):
            self.assertRegex(body, r"runs-on: ubuntu-24\.04\b")
        self.assertNotIn("ubuntu-latest", self.text)
        self.assertIn('python-version: "3.x"', tests)
        self.assertIn('python-version: "3.9"', py39)
        self.assertIn("name: ubuntu-24.04 \u00b7 Python 3.x \u00b7 shard ${{ matrix.shard }}/${{ needs.plan.outputs.count }}", tests)
        self.assertIn("name: ubuntu-24.04 \u00b7 Python 3.9 \u00b7 shard ${{ matrix.shard }}/${{ needs.plan.outputs.count39 }}", py39)
        self.assertIn("SHARDS39='[1,2,3]'; COUNT39=3", self.jobs["plan"])
        self.assertIn("shard: ${{ fromJSON(needs.plan.outputs.shards39) }}", py39)
        # ten shards on the full path and on a wide change (row 1678), three on the cheap path (as one shard it hit the 30-minute cap): the plan decides, the job reads it
        self.assertIn("shard: ${{ fromJSON(needs.plan.outputs.shards) }}", tests)
        self.assertIn("SHARD: ${{ matrix.shard }}", tests)
        self.assertIn("SHARDS: ${{ needs.plan.outputs.count }}", tests)
        self.assertIn("SHARDS='[1,2,3,4,5,6,7,8,9,10]'; COUNT=10", self.jobs["plan"])      # wide, not full: ten (row 1678; was six: "SHARDS='[1,2,3,4,5,6]'; COUNT=6")
        self.assertIn("if [ -n \"$FULL\" ]; then SHARDS='[1,2,3,4,5,6,7,8,9,10]'; COUNT=10; fi", self.jobs["plan"])      # full: ten (row 1678; was four: COUNT=4)
        self.assertNotIn("SHARDS='[1]'", self.jobs["plan"])
        self.assertIn("fail-fast: false", tests)
        self.assertIn('--quick --shard "$SHARD/$SHARDS" --max-fail 8 $FILES', py39)
        self.assertIn("SHARDS: ${{ needs.plan.outputs.count39 }}", py39)

    def test_an_ordinary_pull_request_is_the_cheap_path_and_the_full_suite_runs_elsewhere(self):
        tests = self.jobs["tests"]
        self.assertIn("needs: plan", tests)
        self.assertIn("FULL: ${{ needs.plan.outputs.full }}", tests)
        self.assertIn('if [ "$EVENT" = "pull_request" ] && [ -z "$FULL" ]; then SCOPE="--changed origin/$BASE"; fi', tests)      # the affected tests only (Bifrost 2.0, P12; was --push: the quick tier too)
        self.assertIn('python3 dev/run_tests.py -j "$JOBS" $SCOPE --shard "$SHARD/$SHARDS" --max-fail 8 $FILES', tests)
        # the second Python and macOS exist only on the full path
        self.assertIn("if: ${{ needs.plan.outputs.full == '1' && needs.plan.outputs.py39 == '1' }}", self.jobs["tests-py39"])
        self.assertIn("if: ${{ needs.plan.outputs.macos == '1' }}", self.jobs["macos"])
        # the py39 output must be declared by the plan job and written by its step: without either, the job's `if` is never true,
        # WANT_PY39 is always empty and Python 3.9 would silently never run while the gate stays green
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("py39: ${{ steps.plan.outputs.py39 }}", text)
        self.assertIn('echo "py39=$PY39" >> "$GITHUB_OUTPUT"', text)

    def test_a_pull_request_fetches_the_whole_history_so_the_base_is_there(self):
        self.assertIn("fetch-depth: ${{ github.event_name == 'pull_request' && '0' || '1' }}", self.jobs["tests"])

    def test_the_branch_and_base_reach_the_shell_only_through_env(self):
        for job, body in self.jobs.items():
            for step in re.split(r"\n      - ", body):
                m = re.search(r"\n        run: (.*?)(?=\n        \w[\w-]*:|\Z)", step, re.S)
                if m:
                    self.assertNotIn("${{", m.group(1), f"{job}: an expression inside a run script")
        self.assertIn("BASE: ${{ github.base_ref }}", self.jobs["tests"])

    def test_the_quick_tier_holds_the_no_real_names_and_reuse_record_tests(self):
        # No paths-ignore, and 3.9 runs only the quick tier: so a documents-only change still reaches these two on every run.
        out = subprocess.run([sys.executable, str(ROOT / "dev" / "run_tests.py"), "--quick", "--list"], cwd=ROOT,
                             capture_output=True, text=True, timeout=120).stdout.split()
        self.assertIn("test_no_real_names.py", out)
        self.assertIn("test_app_files.py", out)               # the reuse record's rows (docs/REUSE-FROM-CREAITE.md)

    def test_nine_shards_on_macos_and_the_macos_job_is_required_when_it_runs(self):
        mac = self.jobs["macos"]
        # the nine entries are written by the plan (output macmatrix) and read by the job's matrix; the whole-suite paths still get all nine
        self.assertIn("include: ${{ fromJSON(needs.plan.outputs.macmatrix) }}", mac)
        self.assertNotRegex(mac, r"\{shard: \d+, shards: \d+\}")      # no second, hand-written list beside the plan's
        for env in (dict(EVENT="schedule", BRANCH="main"), dict(EVENT="workflow_dispatch", BRANCH="main", MACOS_INPUT="true")):
            self.assertEqual({(str(e["shard"]), str(e["shards"])) for e in self.mac_matrix(**env)}, {(str(i), "9") for i in range(1, 10)}, env)
        self.assertRegex(mac, r"runs-on: macos-latest")
        self.assertIn('python-version: "3.15.2"', mac)       # T4: one pinned Python on macOS, never the floating 3.x
        self.assertNotIn('python-version: "3.x"', mac)
        self.assertNotIn('python-version: "3.x"', self.jobs["macos-smoke"])
        self.assertNotIn("--quick", mac)
        self.assertNotIn("continue-on-error", mac.replace("continue-on-error: ${{ needs.plan.outputs.advisory == '1' }}", ""))      # advisory only on the nightly run
        self.assertIn('--shard "$SHARD/$SHARDS" --max-fail 8', mac)
        self.assertIn("name: macos-latest \u00b7 Python 3.x \u00b7 shard ${{ matrix.shard }}/${{ matrix.shards }}", mac)
        self.assertIn("fail-fast: false", mac)
        self.assertIn("SHARD: ${{ matrix.shard }}", mac)
        self.assertIn("SHARDS: ${{ matrix.shards }}", mac)
        # T2: the classes are summarised even when the job is cancelled at the cap, and kept as an artifact
        self.assertIn("--summarize", mac)
        self.assertIn("--job-status", mac)
        self.assertIn("if: ${{ always() }}", mac)
        self.assertIn("actions/upload-artifact@", mac)

    def test_the_macos_job_pins_python_3_15_2(self):
        for job in ("macos", "macos-smoke"):
            self.assertIn('python-version: "3.15.2"', self.jobs[job], job)
            self.assertNotIn('python-version: "3.x"', self.jobs[job], job)

    def test_the_macos_job_pins_python_3_15_2_for_shards_1_to_9(self):
        mac = self.jobs["macos"]
        self.assertEqual(sorted(e["shard"] for e in self.mac_matrix(EVENT="schedule", BRANCH="main")), list(range(1, 10)))
        self.assertEqual(mac.count("python-version:"), 1)        # one setup step, so every one of the nine shards runs the pinned Python
        self.assertIn('python-version: "3.15.2"', mac)

    def test_the_tests_passed_gate_line_is_unchanged_by_the_classification(self):
        passed = self.jobs["passed"]
        for word in ("DEFECT", "FLAKE", "SIZING", "summarize", "test-classes", "CLARK_RESULTS"):
            self.assertNotIn(word, passed)                       # the gate reads job results only, never the classes
        self.assertIn('test "$PLAN" = "success"', passed)
        self.assertIn('test "$TESTS" = "success"', passed)
        self.assertIn('name: Tests passed', passed)
        mac = self.jobs["macos"]                                 # the summary steps cannot make the job result differ from the tests' own
        self.assertEqual(mac.count("if: ${{ always() }}"), 2)
        self.assertNotIn("continue-on-error: true", mac)
        self.assertIn('--shard "$SHARD/$SHARDS" --max-fail 8', mac)

    def test_chrome_is_found_as_creaite_finds_it(self):
        for job in ("tests", "tests-py39", "macos"):
            step = self.jobs[job]
            self.assertIn("- name: Find Chrome", step, job)
            self.assertIn(ON_PATH, step, job)
            self.assertIn(MAC_APP, step, job)
            self.assertIn('test -n "$CHROME" || { echo "No Chrome on this runner"; exit 1; }', step, job)
            self.assertIn('>> "$GITHUB_ENV"', step, job)

    def test_one_tests_passed_job_green_only_if_every_required_job_is(self):
        passed = self.jobs["passed"]
        self.assertIn("name: Tests passed", passed)
        needs = re.search(r"needs: \[([^\]]*)\]", passed).group(1)
        self.assertEqual({n.strip() for n in needs.split(",")}, set(self.jobs) - {"passed", "shard-times"})      # the nightly's refreshed times never decide the gate
        self.assertIn("if: ${{ !cancelled() }}", passed)         # a run cancelled by a newer one posts no red gate
        self.assertNotIn("always()", passed)
        for line in ("PLAN: ${{ needs.plan.result }}", "TESTS: ${{ needs.tests.result }}", "PY39: ${{ needs.tests-py39.result }}",
                     "MACOS: ${{ needs.macos.result }}", "WANT_PY39: ${{ needs.plan.outputs.py39 }}",
                     "WANT_MACOS: ${{ needs.plan.outputs.macos }}"):
            self.assertIn(line, passed)
        self.assertIn('test "$PLAN" = "success"', passed)
        self.assertIn('test "$TESTS" = "success"', passed)
        self.assertIn('if [ -n "$WANT_PY39" ]; then test "$PY39" = "success"; else test "$PY39" = "skipped"; fi', passed)
        self.assertIn('if [ -n "$WANT_MACOS" ] && [ -z "$ADVISORY" ]; then test "$MACOS" = "success"; elif [ -z "$WANT_MACOS" ]; then test "$MACOS" = "skipped"; fi', passed)
        self.assertIn('if [ -n "$WANT_SMOKE" ]; then test "$SMOKE" = "success"; else test "$SMOKE" = "skipped"; fi', passed)
        for job, body in self.jobs.items():      # only the full macOS job may be advisory, and only on the plan's say-so
            if job == "macos":
                self.assertIn("continue-on-error: ${{ needs.plan.outputs.advisory == '1' }}", body)
            else:
                self.assertNotIn("continue-on-error", body, job)

    def test_the_nightly_runs_the_full_macos_suite_and_it_is_advisory_and_smoke_is_required(self):
        """the owner, 24-11 (row 1602): "require the Mac smoke set only; run the full suite nightly as advisory". One nightly cron (the second,
        '0 23 * * 0', was Monday 03:00 Dubai: a duplicate full macOS run); the schedule arm sets ADVISORY=1; a push to main asks for the smoke set and not for the shards."""
        wf = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn('- cron: "0 22 * * *"', wf)
        self.assertNotIn('- cron: "0 23 * * 0"', wf)
        self.assertEqual(wf.count("- cron:"), 1)
        self.assertIn("schedule) FULL=1; MACOS=1; ADVISORY=1 ;;", wf)      # the nightly: full macOS, advisory
        self.assertNotRegex(wf, r"(?m)^\s*push\)")                       # no push case (see the plan test); the smoke set comes from the pull request cases
        self.assertNotIn("push) FULL=1; MACOS=1", wf)
        smoke = self.jobs["macos-smoke"]
        self.assertIn("if: ${{ needs.plan.outputs.smoke == '1' }}", smoke)
        self.assertIn("runs-on: macos-latest", smoke)
        for f in ("test_updates", "test_updater", "test_platform", "test_launcher", "test_doctor", "test_package", "test_main"):
            self.assertIn(" " + f + " ", smoke + " ")
        self.assertNotIn("--shard", smoke)

    def plan_outputs(self, **env):
        """Run the plan job's script as bash with these env values (an event that never reads the pull request's files, so no network) and return its outputs."""
        import os
        import tempfile
        plan = self.jobs["plan"]
        body = plan[plan.index("run: |\n") + len("run: |\n"):]
        body = body[:body.index("\n\n")] if "\n\n" in body else body
        script = "\n".join(ln[10:] if ln.startswith(" " * 10) else ln for ln in body.splitlines())
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "out")
            open(out, "w", encoding="utf-8").close()
            base = {"PATH": os.environ["PATH"], "GITHUB_OUTPUT": out, "RUNNER_TEMP": d, "EVENT": "", "BRANCH": "", "BASE_REF": "",
                    "LABELS": "", "MACOS_INPUT": "", "SCHEDULE": "", "REPO": "x/y", "PR_NUMBER": "", "GH_TOKEN": ""}
            base.update(env)
            r = subprocess.run(["bash", "-c", script], env=base, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            return dict(ln.split("=", 1) for ln in open(out, encoding="utf-8").read().splitlines() if "=" in ln)

    def test_macos_smoke_is_required_and_the_full_suite_runs_only_nightly_or_by_hand(self):
        """The plan, run for real: there is no push trigger (P7), so no push case; a pull request into a release line gets the smoke set and no shards; the nightly gets the shards, advisory, and no smoke;
        a hand-started run with macos=true on a release branch gets the shards (advisory since P12-18: a red shard shows, never blocks) in place of the smoke set; an ordinary branch gets neither."""
        cases = (
            (dict(EVENT="schedule", BRANCH="main"), "1", "", "1"),
            (dict(EVENT="pull_request", BRANCH="x", BASE_REF="release-1.3.11"), "", "1", ""),
            (dict(EVENT="workflow_dispatch", BRANCH="release-1.3.11"), "", "1", ""),
            (dict(EVENT="workflow_dispatch", BRANCH="release-1.3.11", MACOS_INPUT="true"), "1", "", "1"),
            (dict(EVENT="workflow_dispatch", BRANCH="team-x", MACOS_INPUT="true"), "1", "", "1"),
            (dict(EVENT="workflow_dispatch", BRANCH="team-x"), "", "", ""),
            (dict(EVENT="merge_group", BRANCH="main"), "", "", ""),
        )
        for env, macos, smoke, advisory in cases:
            out = self.plan_outputs(**env)
            self.assertEqual((out.get("macos", ""), out.get("smoke", ""), out.get("advisory", "")), (macos, smoke, advisory), env)
        self.assertEqual(self.plan_outputs(EVENT="push", BRANCH="main").get("py39", ""), "")      # Python 3.9 stays off a push to main (owner's order 08-11)
        self.assertEqual(self.plan_outputs(EVENT="push", BRANCH="release-1.3.11").get("py39"), "1")

    NINE = [{"shard": i, "shards": 9} for i in range(1, 10)]

    def mac_matrix(self, **env):
        """The macOS matrix the plan writes for these env values: the parsed JSON list of {shard, shards} entries."""
        import json
        return json.loads(self.plan_outputs(**env)["macmatrix"])

    def test_a_hand_started_run_that_names_test_files_uses_one_macos_job(self):
        """The owner, 26-11: 'a named-file run uses one Mac job'. Run 45805635711 named one file with macos=true and started nine macOS jobs,
        eight of them with no file to run. The plan, run for real: test files named gives ONE entry, shard 1/1; the whole suite keeps its nine."""
        hand = dict(EVENT="workflow_dispatch", BRANCH="main", MACOS_INPUT="true")
        for files in ("test_ask_btn_dot_1349.py", "--repeat 10 test_ask_btn_dot_1349.py", "test_layout test_milestones",
                      "  test_layout  ", "test_layout.LayoutTest.test_x", "--quick test_layout --max-fail 3", "-j 1 test_layout"):
            out = self.plan_outputs(FILES_INPUT=files, **hand)
            self.assertEqual(self.mac_matrix(FILES_INPUT=files, **hand), [{"shard": 1, "shards": 1}], files)
            self.assertEqual(out.get("macos"), "1", files)      # still wanted (the job runs); advisory since P12-18, see the test below
        # the whole suite, by hand and in the nightly, keeps the full list
        self.assertEqual(self.mac_matrix(**hand), self.NINE)
        self.assertEqual(self.mac_matrix(EVENT="schedule", BRANCH="main"), self.NINE)
        # not a named test file: nothing typed, blanks, options only, an option's value that has test_ in it, a bare `test_`, a name with no test_ in it,
        # a shell pattern (never expanded). All keep the nine, which is what main did for every input.
        for files in ("", "   ", "--repeat 10", "--quick", "--push origin/test_branch", "--results test_out.json --repeat 2", "test_", "vendor", "*", "-test_x"):
            self.assertEqual(self.mac_matrix(FILES_INPUT=files, **hand), self.NINE, repr(files))

    def test_the_macos_matrix_is_never_empty_and_never_decides_whether_macos_runs(self):
        """An empty matrix would skip the job with nobody asking for it. Every path writes a list of at least one entry, and naming files changes
        neither `macos` (the job's `if`, and the gate's WANT_MACOS) nor any other output."""
        import json
        for env in (dict(EVENT="push", BRANCH="main"), dict(EVENT="merge_group", BRANCH="main"), dict(EVENT="schedule", BRANCH="main"),
                    dict(EVENT="workflow_dispatch", BRANCH="team-x"), dict(EVENT="workflow_dispatch", BRANCH="team-x", MACOS_INPUT="true"),
                    dict(EVENT="workflow_dispatch", BRANCH="release-1.3.11"), dict(EVENT="workflow_dispatch", BRANCH="cut-v1.3.13")):
            plain = self.plan_outputs(**env)
            named = self.plan_outputs(FILES_INPUT="--repeat 10 test_ask_btn_dot_1349.py", **env)
            for out in (plain, named):
                matrix = json.loads(out["macmatrix"])
                self.assertGreaterEqual(len(matrix), 1, env)
                for e in matrix:      # each entry is a real shard of its own count
                    self.assertEqual(set(e), {"shard", "shards"}, env)
                    self.assertTrue(1 <= e["shard"] <= e["shards"], env)
                self.assertEqual(sorted(e["shard"] for e in matrix), list(range(1, matrix[0]["shards"] + 1)), env)      # every shard of the count, once
            self.assertEqual({k: v for k, v in plain.items() if k != "macmatrix"}, {k: v for k, v in named.items() if k != "macmatrix"}, env)
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("macmatrix: ${{ steps.plan.outputs.macmatrix }}", text)      # declared by the plan job, or the job's matrix reads an empty string
        self.assertIn('echo "macmatrix=$MACMATRIX" >> "$GITHUB_OUTPUT"', text)
        self.assertIn("if: ${{ needs.plan.outputs.macos == '1' }}", self.jobs["macos"])      # the job's `if` is the only thing that skips it

    def test_shard_one_of_one_holds_every_named_file_and_the_gate_rule_is_as_it_was(self):
        """The one macOS job runs `--shard 1/1` followed by the typed words as given: shard 1 of 1 is every chosen file, so no named file is dropped
        (on main the file sat in one of nine shards and the other eight ran nothing). The gate reads needs.macos.result exactly as before."""
        run = [sys.executable, str(ROOT / "dev" / "run_tests.py"), "--list"]
        named = ["test_workflow.py", "test_run_tests", "test_ci_scan"]
        whole = subprocess.run(run + named, cwd=ROOT, capture_output=True, text=True, timeout=120).stdout.split("\n")
        one = subprocess.run(run + ["--shard", "1/1"] + named, cwd=ROOT, capture_output=True, text=True, timeout=120).stdout.split("\n")
        self.assertGreaterEqual(len([ln for ln in whole if ln.startswith("test_")]), 3)
        self.assertEqual([ln for ln in one if ln.startswith("test_")], [ln for ln in whole if ln.startswith("test_")])
        mac = self.jobs["macos"]
        self.assertIn("FILES: ${{ github.event.inputs.files }}", mac)
        self.assertIn('python3 dev/run_tests.py -j "$JOBS" --shard "$SHARD/$SHARDS" --max-fail 8 $FILES', mac)      # the typed words, as given, last
        # the gate: a wanted macOS job (nine shards or one) must be success; failure, cancelled and skipped are red; not wanted must be skipped
        self.assertTrue(self.gate_passes(WANT_MACOS="1", MACOS="success"))
        for result in ("failure", "cancelled", "skipped"):
            self.assertFalse(self.gate_passes(WANT_MACOS="1", MACOS=result), result)
        self.assertTrue(self.gate_passes(WANT_MACOS="", MACOS="skipped"))
        for result in ("success", "failure", "cancelled"):
            self.assertFalse(self.gate_passes(WANT_MACOS="", MACOS=result), result)
        for result in ("failure", "cancelled", "skipped", "success"):      # the nightly is advisory, as before
            self.assertTrue(self.gate_passes(WANT_MACOS="1", ADVISORY="1", MACOS=result, EVENT="schedule"), result)
        passed = self.jobs["passed"]
        self.assertIn("MACOS: ${{ needs.macos.result }}", passed)
        self.assertNotIn("macmatrix", passed)      # the gate never reads the matrix, only the one result
        self.assertNotIn("FILES", passed)

    def test_the_plan_knows_every_run_tests_option_that_takes_a_value(self):
        """The plan skips the word after an option that takes a value (`--repeat 10`, `--push origin/test_x`), so a value is never read as a file
        name. Its list is every such option of dev/run_tests.py."""
        src = (ROOT / "dev" / "run_tests.py").read_text(encoding="utf-8")
        takes_value = {m.group(1) for m in re.finditer(r'ap\.add_argument\("(-[\w-]+)"([^\n]*)\)', src) if "action=" not in m.group(2)}
        self.assertIn("--repeat", takes_value)
        self.assertNotIn("--quick", takes_value)
        arm = re.search(r"^\s*(-j\|[^)\s]+)\) PREV=", self.jobs["plan"], re.M)
        self.assertTrue(arm, "the plan has no list of options that take a value")
        self.assertEqual(set(arm.group(1).split("|")), takes_value)

    def gate_passes(self, **env):
        """Run the 'Tests passed' job's script as bash -e (as GitHub runs a step) with these env values and say whether it passes."""
        import os
        passed = self.jobs["passed"]
        body = passed[passed.index("run: |\n") + len("run: |\n"):]
        script = "\n".join(ln[10:] if ln.startswith(" " * 10) else ln for ln in body.splitlines())
        base = {"PATH": os.environ["PATH"], "PLAN": "success", "TESTS": "success", "PY39": "success", "MACOS": "skipped", "SMOKE": "success",
                "WANT_SMOKE": "1", "ADVISORY": "", "CUT": "", "WANT_PY39": "1", "WANT_MACOS": "", "EVENT": "workflow_dispatch"}
        ran = "success" if env.get("EVENT") == "pull_request" else "skipped"      # the named tests and the 3.9 compile check run on a pull request only
        base.update({"NAMED": ran, "COMPILE39": ran})
        base["MANIFEST"] = "success" if env.get("EVENT") in ("pull_request", "merge_group") else "skipped"      # the core manifest check runs on a pull request and in the merge queue
        base.update(env)
        return subprocess.run(["bash", "-e", "-c", script], env=base, capture_output=True, text=True, timeout=60).returncode == 0      # -e: as GitHub runs a step

    def test_a_failed_core_manifest_check_fails_the_gate_on_a_pull_request_but_a_skipped_one_elsewhere_passes(self):
        """The core manifest check runs on a pull request and in the merge queue: there it must be success, and where it does not run it is skipped."""
        self.assertTrue(self.gate_passes(EVENT="pull_request"))
        for result in ("failure", "cancelled", "skipped"):
            self.assertFalse(self.gate_passes(EVENT="pull_request", MANIFEST=result), f"pull request, manifest {result}")
        self.assertTrue(self.gate_passes(EVENT="workflow_dispatch", MANIFEST="skipped"))      # not run outside a pull request and the queue: still green
        self.assertFalse(self.gate_passes(EVENT="workflow_dispatch", MANIFEST="failure"))

    def test_a_cut_runs_the_mac_smoke_set_and_reports_it_but_a_red_smoke_never_stops_it(self):
        """the owner, 26-11 (row 1602, question 74): 'the smoke set runs on every cut and is reported, but never stops it'. A cut-v* branch gets the smoke set
        (and no full macOS shards) and the plan marks it as a cut; the gate then ignores the smoke result. A release-* branch (and a pull request into one) now does the same since P12-18 (G1): the smoke set runs and is reported, never required."""
        cut = self.plan_outputs(EVENT="workflow_dispatch", BRANCH="cut-v1.3.13")
        self.assertEqual((cut.get("smoke"), cut.get("cut"), cut.get("macos", "")), ("1", "1", ""))
        rel = self.plan_outputs(EVENT="workflow_dispatch", BRANCH="release-1.3.11")
        self.assertEqual((rel.get("smoke"), rel.get("cut", ""), rel.get("macos", "")), ("1", "1", ""))
        relpr = self.plan_outputs(EVENT="pull_request", BRANCH="team-x", BASE_REF="release-1.3.11")
        self.assertEqual((relpr.get("smoke"), relpr.get("cut", ""), relpr.get("macos", "")), ("1", "1", ""))
        plain = self.plan_outputs(EVENT="pull_request", BRANCH="team-x", BASE_REF="main")
        self.assertEqual(plain.get("cut", ""), "")      # G1 touches a release line only
        self.assertEqual(self.plan_outputs(EVENT="push", BRANCH="main").get("cut", ""), "")
        for result in ("failure", "cancelled", "success", "skipped"):      # a cut: whatever the smoke did, the gate stays green
            self.assertTrue(self.gate_passes(CUT="1", SMOKE=result), f"cut, smoke {result}")
        self.assertFalse(self.gate_passes(CUT="1", TESTS="failure"))      # the Ubuntu tests still stop a cut
        # a release line (P12-18, G1: the plan sets CUT=1 there): a red smoke leaves the gate green, an Ubuntu failure still fails it
        for result in ("failure", "cancelled", "success", "skipped"):
            self.assertTrue(self.gate_passes(CUT=rel.get("cut", ""), SMOKE=result), f"release line, smoke {result}")
        self.assertFalse(self.gate_passes(CUT=rel.get("cut", ""), SMOKE="failure", TESTS="failure"))
        self.assertFalse(self.gate_passes(CUT=rel.get("cut", ""), TESTS="cancelled"))
        # a line with no CUT (an ordinary pull request wanting the smoke, a push) still requires it
        self.assertTrue(self.gate_passes(SMOKE="success"))
        for result in ("failure", "cancelled", "skipped"):
            self.assertFalse(self.gate_passes(SMOKE=result), f"no CUT, smoke {result}")
        # a pull request with the full-ci label (not a release line) plans no CUT, so its smoke is still required
        fullci = self.plan_outputs(EVENT="pull_request", BRANCH="team-x", BASE_REF="main", LABELS="full-ci")
        self.assertEqual((fullci.get("smoke"), fullci.get("cut", "")), ("1", ""))
        self.assertFalse(self.gate_passes(CUT=fullci.get("cut", ""), SMOKE="failure"))

    def test_a_hand_started_macos_run_is_advisory_a_red_mac_shard_never_blocks(self):
        """P12-18, G2 (the owner, 23-11 and 26-11: 'a macOS failure never blocks'): a hand-started run with macos=true still runs the full Mac shards,
        but the plan marks it advisory, so the macos job is continue-on-error and the gate does not check the shards; an Ubuntu failure still fails it."""
        for branch in ("team-x", "release-1.3.11", "main"):
            out = self.plan_outputs(EVENT="workflow_dispatch", BRANCH=branch, MACOS_INPUT="true")
            self.assertEqual((out.get("macos"), out.get("advisory")), ("1", "1"), branch)
        for env in (dict(EVENT="workflow_dispatch", BRANCH="team-x"), dict(EVENT="workflow_dispatch", BRANCH="team-x", MACOS_INPUT="false"),
                    dict(EVENT="pull_request", BRANCH="team-x", BASE_REF="main"), dict(EVENT="merge_group", BRANCH="main")):
            self.assertEqual(self.plan_outputs(**env).get("advisory", ""), "", env)      # no macos=true: not advisory (and not asked for)
        self.assertIn("continue-on-error: ${{ needs.plan.outputs.advisory == '1' }}", self.jobs["macos"])
        adv = self.plan_outputs(EVENT="workflow_dispatch", BRANCH="team-x", MACOS_INPUT="true")["advisory"]
        for result in ("failure", "cancelled", "success"):
            self.assertTrue(self.gate_passes(WANT_MACOS="1", ADVISORY=adv, MACOS=result, SMOKE="skipped", WANT_SMOKE=""), f"hand macos, shard {result}")
        self.assertFalse(self.gate_passes(WANT_MACOS="1", ADVISORY=adv, MACOS="failure", SMOKE="skipped", WANT_SMOKE="", TESTS="failure"))
        self.assertFalse(self.gate_passes(WANT_MACOS="1", ADVISORY=adv, MACOS="success", SMOKE="skipped", WANT_SMOKE="", PY39="failure"))

    def test_a_pull_request_runs_its_named_tests_the_affected_tests_and_the_3_9_compile_check(self):
        """Bifrost 2.0, P12, box 4: a pull request push runs only the named tests (the test files it adds or changes, a fast job of its own) and
        the affected tests (--changed), plus the Python 3.9 compile check; the gate needs all three on a pull request and none of the two new ones elsewhere."""
        named, compile39 = self.jobs["named"], self.jobs["py39-compile"]
        for body in (named, compile39):
            self.assertIn("if: ${{ github.event_name == 'pull_request' }}", body)
        self.assertIn("""git diff --name-only --no-renames --diff-filter=AM "origin/$BASE...HEAD" -- 'tests/test_*.py'""", named)
        self.assertIn('python3 dev/run_tests.py -j 4 --max-fail 8 "${NAMED[@]}"', named)
        self.assertIn("fetch-depth: 0", named)
        self.assertIn('python-version: "3.9"', compile39)
        self.assertIn("run: python3 dev/tools/pre_ci.py --compile39", compile39)
        self.assertNotIn("run_tests.py", compile39)                                   # a compile check, no tests on 3.9
        self.assertNotIn("--push", self.jobs["tests"])
        self.assertTrue(self.gate_passes(EVENT="pull_request"))
        for one in ("NAMED", "COMPILE39"):
            for result in ("failure", "cancelled", "skipped"):
                self.assertFalse(self.gate_passes(EVENT="pull_request", **{one: result}), f"{one} {result}")
            self.assertFalse(self.gate_passes(**{one: "success"}), f"{one} ran outside a pull request")

    def test_a_moved_test_file_is_one_of_the_named_tests(self):
        """Found in the second read of 5b4fdff4: git reports a moved file as R, so with --diff-filter=AM a renamed test file was not
        listed and never ran. The workflow's own git command runs here on a fixture with a moved test file."""
        from _pr_fixture import PrFixture
        command = re.search(r"< <\((git diff [^)]*)\)", self.jobs["named"]).group(1)
        with PrFixture() as pr:
            pr.git("mv", "tests/test_mod.py", "tests/test_moved.py")
            pr.commit("move a test file")
            pr.git("update-ref", "refs/remotes/origin/main", pr.base)
            out = subprocess.run(["bash", "-c", command], cwd=pr.dir, env=dict(pr.env, BASE="main"), capture_output=True, text=True)
        self.assertEqual((out.returncode, out.stdout.split()), (0, ["tests/test_moved.py"]), out.stderr)

    def test_the_nightly_is_never_cancelled_and_hands_over_refreshed_shard_times_and_flaky_classes(self):
        """Bifrost 2.0, P12, boxes 6 and 7: the nightly has a concurrency group of its own, runs the quarantined files too, and its last job builds
        dev/tools/shard_times.txt from the real times of the shards and uploads it. Every Ubuntu job uploads its DEFECT and FLAKE classes, which
        dev/tools/flaky_quarantine.py counts. One job writes: the last, with `contents: write`, pushes one new branch through dev/tools/shard_commit.py; no other job has a write scope; no secret."""
        self.assertIn("github.event_name == 'schedule' && format('nightly-{0}', github.run_id)", block(self.text, "concurrency"))
        tests, times = self.jobs["tests"], self.jobs["shard-times"]
        self.assertIn('if [ "$EVENT" = "schedule" ]; then SCOPE="--with-quarantined"; fi', tests)
        self.assertIn("CLARK_RESULTS: ${{ runner.temp }}/test-results.json", tests)
        self.assertIn("name: test-classes-ubuntu-${{ matrix.shard }}", tests)
        self.assertIn("name: durations-${{ matrix.shard }}", tests)
        self.assertIn("path: tests/.durations", tests)
        self.assertIn("if: ${{ always() && github.event_name == 'schedule' }}", tests)
        self.assertIn("name: test-classes-named", self.jobs["named"])
        self.assertIn("if: ${{ !cancelled() && github.event_name == 'schedule' }}", times)
        self.assertIn("needs: tests", times)
        self.assertIn("pattern: durations-*", times)
        self.assertIn('run: python3 dev/tools/shard_refresh.py --durations "$DURATIONS"', times)
        self.assertIn("name: shard-times\n          path: dev/tools/shard_times.txt", times)      # the artifact name Bifrost 2.0 (nightly_handover.shard_times_pr) downloads; the file it commits
        # the nightly commits the refreshed file itself, as ONE new branch (never main): the tool does the push, never a command line of the workflow
        self.assertIn('run: python3 dev/tools/shard_commit.py --run-id "$GITHUB_RUN_ID" --push', times)
        self.assertLess(times.index("name: shard-times\n          path: dev/tools/shard_times.txt"), times.index("shard_commit.py"))
        self.assertEqual(code(self.text).count("shard_commit.py"), 1)
        self.assertNotIn("git push", self.text)
        self.assertNotIn("gh pr", self.text)            # no pull request from the workflow: one opened with its token starts no checks
        self.assertNotIn("force", times)
        self.assertEqual(code(self.text).count("contents: write"), 1)
        self.assertEqual(code(block(times, "permissions", 4)).split(), ["contents:", "write"])

    MAC_FILES = ("platform.py", "updates.py", "clark.command", "launch.py", "doctor.py", "release_files.py", "package.py", "__main__.py")

    def test_macos_runs_for_mac_specific_files_not_for_every_guarded_file(self):
        """The owner, 04-11-2026: macOS runs at the release gate, not on every push of a guarded pull request. A guarded file is the full Ubuntu
        matrix (FULL=1) and no macOS; only the Mac-specific code (platform, updates, the launcher and the package files) also asks for macOS.
        Each pattern is judged on its own: a Mac file must be in a SMOKE=1 line (a pull request runs the Mac smoke set, never the full macOS shards), and no other pattern may share one."""
        plan = self.jobs["plan"]
        seen = {}
        for ln in plan.splitlines():
            m = re.match(r"^\s*([A-Za-z0-9_./*|-]+)\)\s+(FULL=1[^#]*)", ln)
            if not m or "/" not in m.group(1):
                continue
            macos = "SMOKE=1" in m.group(2)
            for pattern in m.group(1).split("|"):
                is_mac = pattern.rsplit("/", 1)[-1] in self.MAC_FILES and pattern != "clark/__init__.py"
                self.assertEqual(macos, is_mac, f"{pattern}: macOS only for a Mac-specific file, and a Mac file only on a SMOKE=1 line")
                seen[pattern.rsplit("/", 1)[-1]] = macos
        for name in self.MAC_FILES:
            self.assertTrue(seen.get(name), f"{name} must be in the plan's Mac-specific list")
        self.assertIn(".github/*) FULL=1 ;;", plan)

    def test_a_pull_request_never_requires_the_macos_shards(self):
        """The owner, 22-11 17:58: the macOS shards stop being required on pull requests (the Mac smoke set is their Mac check). the owner, 24-11 (row 1602): a push to main
        gets the smoke set too, and the nightly's full macOS suite is advisory, so no event requires the shards (P12-18: a hand-started run with macos=true runs them as advisory)."""
        plan = self.jobs["plan"]
        pr_part = plan[plan.index('case ",$LABELS," in'):plan.index('PY39=""')]
        self.assertNotIn("MACOS=1", pr_part)          # no pull-request path asks for the macOS shards
        self.assertIn("SMOKE=1", pr_part)
        passed = self.jobs["passed"]
        self.assertIn("EVENT: ${{ github.event_name }}", passed)
        self.assertIn('if [ "$EVENT" = "pull_request" ]; then :; elif [ -n "$WANT_MACOS" ]', passed)
        self.assertIn('if [ -n "$WANT_SMOKE" ]; then test "$SMOKE" = "success"', passed)

    def test_a_pull_request_that_targets_a_release_branch_gets_macos_too(self):
        plan = self.jobs["plan"]
        self.assertIn("BASE_REF: ${{ github.base_ref }}", plan)
        self.assertRegex(plan, r'case "\$BASE_REF" in\s+release-\*\|v\*-release\*\) FULL=1; REL=1 ;;')

    def test_the_macos_job_runs_one_file_at_a_time(self):
        """Row 1625: three Chrome tests at once on the 3-vCPU, 7 GB macOS runner starved each other (the flake), and two at once still stalled
        at the first call of a fresh page under load (runs 46344669381, 45936741199, 45775919525: proc.poll None, 15-minute load 14 to 39)."""
        mac = self.jobs["macos"]
        self.assertIn("JOBS: 1", mac)
        self.assertNotIn("JOBS: 2", mac)
        self.assertNotIn("JOBS: 3", mac)
        self.assertIn('python3 dev/run_tests.py -j "$JOBS" --shard "$SHARD/$SHARDS" --max-fail 8 $FILES', mac)

    def test_the_guarded_list_in_the_plan_job_matches_run_tests_guarded(self):
        """The plan job's case patterns are dev/run_tests.py GUARDED (source files) plus the documented extras and `.github/*`."""
        text = WORKFLOW.read_text(encoding="utf-8")
        plan = block(code(text), "plan", 2)
        listed = set()
        for ln in plan.splitlines():
            m = re.match(r"^\s*([A-Za-z0-9_./*|-]+)\)\s", ln)
            if m and "/" in m.group(1):
                listed.update(m.group(1).split("|"))
        src = (ROOT / "dev" / "run_tests.py").read_text(encoding="utf-8")
        guarded = set(re.findall(r'"([^"]+)"', re.search(r"^GUARDED = \((.*?)\)", src, re.S | re.M).group(1)))
        # .github/* covers the workflow files, so a GUARDED entry under .github/ is handled by that pattern
        sources = {g for g in guarded if not g.startswith(".github/")}
        extras = {"src/clark/publish.py", "src/clark/publish_flow.py", "src/clark/secret_screen.py",
                  "src/clark/platform.py", "src/clark/updates.py", ".github/*",
                  "clark.command", "clark/__main__.py", "clark/launch.py", "clark/doctor.py", "src/clark/launch.py", "src/clark/doctor.py",
                  "src/clark/release_files.py", "dev/tools/package.py",
                  # the WIDE patterns (a stylesheet or the page reaches nearly every test file: six Ubuntu shards, not three), not guarded files
                  "*.css", "src/clark/brand/*", "src/clark/page/*", "src/clark/templates/*",
                  # a changed test file is only counted: eight or more make the pull request WIDE
                  "tests/test_*.py"}
        self.assertTrue(sources, "no source file found in run_tests.GUARDED")
        self.assertIn(".github/*", listed, "the plan job must treat .github/* (the workflows) as guarded")
        missing = sorted(sources - listed)
        self.assertFalse(missing, f"in run_tests.GUARDED but missing from the workflow's plan list: {missing}")
        extra = sorted(listed - sources - extras)
        self.assertFalse(extra, f"in the workflow's plan list but not in GUARDED or the documented extras: {extra}")
        gone = sorted(extras - listed)
        self.assertFalse(gone, f"documented extras missing from the workflow's plan list: {gone}")

    def test_untrusted_text_reaches_the_shell_only_through_the_environment(self):
        for ln in self.text.splitlines():
            if "github.event.inputs" in ln or "github.head_ref" in ln or "github.base_ref" in ln:
                self.assertRegex(ln.strip(), r"^(if:|[A-Z_]+:|run-name:|group:|cancel-in-progress:)", ln)


class Upgrade(unittest.TestCase):
    """Row 1535 step 4, AP2: the upgrade test runs for every release."""

    def test_the_release_gate_runs_the_upgrade_test(self):
        text = code(WORKFLOW.read_text(encoding="utf-8"))
        # a release branch, and a pull request into one, is the full run, never the affected-tests-only run
        self.assertEqual(len(re.findall(r"release-\*\|v\*-release\*\) FULL=1; REL=1", text)), 2)
        self.assertIn('if [ "$EVENT" = "pull_request" ] && [ -z "$FULL" ]; then SCOPE="--changed origin/$BASE"; fi', text)
        self.assertNotIn("--quick", [ln for ln in text.splitlines() if 'run_tests.py -j "$JOBS" $SCOPE --shard' in ln][0])
        # the test file is one the suite runs: it exists, holds the test, and is not on the quarantine list the release run leaves out
        test = ROOT / "tests" / "test_preferences_upgrade_1535.py"
        self.assertIn("def test_every_preference_survives_each_path(self)", test.read_text(encoding="utf-8"))
        quarantine = (ROOT / "dev" / "tools" / "quarantine.txt").read_text(encoding="utf-8").splitlines() if (ROOT / "dev" / "tools" / "quarantine.txt").exists() else []
        self.assertNotIn(test.name, [ln.split("#")[0].strip() for ln in quarantine])
        # and the gate document says so in step 3a, the line the release follows
        self.assertIn("python3 dev/run_tests.py test_preferences_upgrade_1535", (ROOT / "dev" / "RELEASING.md").read_text(encoding="utf-8"))


class WideByTestFiles(unittest.TestCase):
    """A pull request that changes 8 or more tests/test_*.py files runs six Ubuntu shards, not three (PR 1339 timed out three times at
    30 minutes on three). The plan step's own lines are run in bash on a made-up file list."""

    def _wide(self, changed):
        text = WORKFLOW.read_text(encoding="utf-8")
        a = text.index("while IFS= read -r F; do")
        b = text.index('if [ "$NTESTS" -ge 8 ]; then WIDE=1; fi') + len('if [ "$NTESTS" -ge 8 ]; then WIDE=1; fi')
        script = 'FULL=""; MACOS=""; SMOKE=""; ADVISORY=""; REL=""; WIDE=""; NTESTS=0\n' + text[a:b].replace("\n              ", "\n") + '\necho "WIDE=$WIDE FULL=$FULL"\n'
        out = subprocess.run(["bash", "-c", script], input="", capture_output=True, text=True, check=True,
                             env={"PATH": "/usr/bin:/bin", "CHANGED": changed}).stdout
        return out.strip()

    def test_eight_test_files_are_wide_and_seven_are_not(self):
        eight = "\n".join(f"tests/test_x{i}.py" for i in range(8))
        seven = "\n".join(f"tests/test_x{i}.py" for i in range(7))
        self.assertEqual(self._wide(eight), "WIDE=1 FULL=")
        self.assertEqual(self._wide(seven), "WIDE= FULL=")

    def test_other_files_do_not_count_and_the_old_rules_still_hold(self):
        many = "\n".join(f"docs/n{i}.md" for i in range(20))
        self.assertEqual(self._wide(many), "WIDE= FULL=")
        self.assertEqual(self._wide("src/clark/page/x.jsx"), "WIDE=1 FULL=")
        self.assertEqual(self._wide("src/clark/server.py"), "WIDE= FULL=1")
        mixed = "\n".join(f"tests/helper{i}.py" for i in range(9))      # not test_*.py
        self.assertEqual(self._wide(mixed), "WIDE= FULL=")


class Manifest(unittest.TestCase):
    """row 1771: `core_select.py --check` runs before merge, so a pull request that drifts tests/core_manifest.txt is red on the pull request.
    Read from the workflow text; nothing is run."""

    @classmethod
    def setUpClass(cls):
        cls.text = code(WORKFLOW.read_text(encoding="utf-8"))
        cls.jobs = jobs(cls.text)
        cls.name, cls.job = next(((n, b) for n, b in cls.jobs.items() if "core_select.py --check" in b), ("", ""))

    def test_tests_yml_runs_core_select_check(self):
        self.assertTrue(self.job, "no job runs core_select.py --check")
        self.assertEqual(re.findall(r"^\s+run: (.*)$", self.job, re.M), ["python3 dev/tools/core_select.py --check"])

    def test_the_check_step_runs_on_pull_requests(self):
        self.assertIn("github.event_name == 'pull_request'", re.search(r"^    if: (.*)$", self.job, re.M).group(1))
        needs = re.search(r"needs: \[([^\]]*)\]", self.jobs["passed"]).group(1)
        self.assertIn(self.name, [n.strip() for n in needs.split(",")])      # the gate that decides a pull request's result waits for it
        self.assertIn(f"needs.{self.name}.result", self.jobs["passed"])

    def test_the_check_job_has_the_full_history(self):
        self.assertIn("fetch-depth: 0", self.job)      # --check reads git log and git blame

    def test_the_check_step_cannot_be_skipped_or_ignored(self):
        self.assertNotIn("continue-on-error", self.job)
        self.assertNotIn("|| true", self.job)
        self.assertNotIn("|| :", self.job)
        self.assertEqual(re.findall(r"^[ \t]+if: ", self.job, re.M), ["    if: "])      # only the job's own event condition, no step-level `if:`
        self.assertIn("github.event_name == 'pull_request'", re.search(r"^    if: (.*)$", self.job, re.M).group(1))
        self.assertNotIn("!=", re.search(r"^    if: (.*)$", self.job, re.M).group(1))


if __name__ == "__main__":
    unittest.main()
