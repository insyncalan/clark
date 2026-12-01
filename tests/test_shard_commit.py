"""The nightly's own commit of the refreshed shard times (dev/tools/shard_commit.py): one commit on its own branch with exactly one
file, named after the run, pushed without force. It never touches main and never writes over a branch that exists. The branch is
turned into a pull request by the pipeline's hands (a pull request opened by the workflow's own token starts no checks).
It runs inside a fixture repository with a bare remote (tests/_pr_fixture.py): no network, nothing of the real repository.

Run: python3 dev/run_tests.py test_shard_commit   (quick tier)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _paths import ROOT  # noqa: F401  (puts dev/tools on the path)
from _pr_fixture import PrFixture

TOOL = ROOT / "dev" / "tools" / "shard_commit.py"
FILE = "dev/tools/shard_times.txt"
OLD = "# header\ntest_mod.py 1.0\n"
NEW = "# header\ntest_mod.py 2.5\n"


class Fixture(PrFixture):
    """The fixture repository with dev/tools/shard_times.txt and a bare remote called origin."""
    def __init__(self):
        super().__init__()
        self.remote = Path(tempfile.mkdtemp(prefix="pr-remote-"))
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)], check=True)
        self.write(FILE, OLD)
        self.commit("the shard times")
        self.git("remote", "add", "origin", str(self.remote))
        self.git("push", "-q", "origin", "main")

    def __exit__(self, *exc):
        shutil.rmtree(self.remote, ignore_errors=True)
        return super().__exit__(*exc)

    def run_tool(self, *args):
        r = subprocess.run([sys.executable, str(TOOL), *args], cwd=self.dir, env=self.env, capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def run_tool_spied(self, *args):
        """Run the tool with a git in front of the real one that logs every call; returns (code, output, [argv lines])."""
        shim = Path(tempfile.mkdtemp(prefix="git-spy-"))
        log = shim / "calls.log"
        real = shutil.which("git")
        (shim / "git").write_text('#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s"\nexec "%s" "$@"\n' % (log, real), encoding="utf-8")
        (shim / "git").chmod(0o755)
        try:
            env = dict(self.env, PATH=str(shim) + os.pathsep + self.env.get("PATH", ""))
            r = subprocess.run([sys.executable, str(TOOL), *args], cwd=self.dir, env=env, capture_output=True, text=True)
            calls = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
        finally:
            shutil.rmtree(shim, ignore_errors=True)
        return r.returncode, r.stdout + r.stderr, calls

    def remote_branches(self):
        out = subprocess.run(["git", "-C", str(self.remote), "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads"], capture_output=True, text=True).stdout
        return dict(line.split() for line in out.splitlines())


class CommitTest(unittest.TestCase):
    def test_a_refreshed_file_is_one_commit_of_one_file_on_a_branch_of_the_run_pushed_to_the_remote(self):
        with Fixture() as pr:
            main_before = pr.remote_branches()["main"]
            pr.write(FILE, NEW)
            code, out = pr.run_tool("--run-id", "45936741199", "--push")
            self.assertEqual(code, 0, out)
            result = json.loads(out.strip().splitlines()[-1])
            sha = pr.git("rev-parse", "HEAD")
            self.assertEqual(result, {"result": "done", "run_id": "45936741199", "branch": "shard-times-45936741199", "sha": sha, "pushed": True})
            self.assertEqual(pr.git("rev-parse", "--abbrev-ref", "HEAD"), "shard-times-45936741199")
            self.assertEqual(pr.git("diff", "--name-only", "main", "HEAD").splitlines(), [FILE])
            self.assertEqual(pr.git("rev-parse", "HEAD~1"), pr.git("rev-parse", "main"))
            self.assertEqual(pr.remote_branches(), {"main": main_before, "shard-times-45936741199": sha})
            self.assertIn("45936741199", pr.git("log", "-1", "--format=%B"))
            self.assertEqual(pr.git("log", "-1", "--format=%cn <%ce>"), "github-actions[bot] <41898282+github-actions[bot]@users.noreply.github.com>")      # the committer too, not only the author
            self.assertEqual(pr.git("log", "-1", "--format=%an <%ae>"), "github-actions[bot] <41898282+github-actions[bot]@users.noreply.github.com>")
            self.assertEqual(pr.read(FILE), NEW)

    def test_without_push_it_commits_locally_and_the_remote_stays_as_it_was(self):
        with Fixture() as pr:
            before = pr.remote_branches()
            pr.write(FILE, NEW)
            code, out = pr.run_tool("--run-id", "7")
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out.strip().splitlines()[-1])["pushed"], False)
            self.assertEqual(pr.remote_branches(), before)

    def test_a_file_that_did_not_change_is_noop_with_no_branch_and_nothing_pushed(self):
        with Fixture() as pr:
            before = pr.remote_branches()
            code, out = pr.run_tool("--run-id", "7", "--push")
            self.assertEqual(code, 0, out)
            self.assertEqual(json.loads(out.strip().splitlines()[-1])["result"], "noop")
            self.assertEqual(pr.git("rev-parse", "--abbrev-ref", "HEAD"), "main")
            self.assertEqual(pr.remote_branches(), before)


class RefusalTest(unittest.TestCase):
    """Each refusal is exit 2 'not checked': nothing is committed and nothing is pushed."""
    def refused(self, pr, expect, *args):
        before = pr.remote_branches()
        head = pr.git("rev-parse", "HEAD")
        code, out = pr.run_tool(*args)
        self.assertEqual(code, 2, out)
        self.assertIn("not checked", out.lower())
        self.assertIn(expect, out)
        self.assertEqual(pr.git("rev-parse", "HEAD"), head)
        self.assertEqual(pr.git("rev-parse", "--abbrev-ref", "HEAD"), "main")
        self.assertEqual(pr.remote_branches(), before)

    def test_another_changed_file_means_more_than_the_one_file_and_nothing_is_committed(self):
        with Fixture() as pr:
            pr.write(FILE, NEW)
            pr.write("src/clark/mod.py", "X = 1\n")
            self.refused(pr, "src/clark/mod.py", "--run-id", "7", "--push")

    def test_a_brand_new_untracked_file_beside_the_shard_file_is_refused_too_also_one_with_a_space_in_its_name(self):
        """Read of #2546: only a modified extra file was tested; an untracked one (and a name git quotes) must refuse as well."""
        for name in ("src/clark/brand_new.py", "new file.txt"):
            with Fixture() as pr:
                pr.write(FILE, NEW)
                pr.write(name, "X = 1\n")
                self.assertIn("??", pr.git("status", "--porcelain", "--untracked-files=all"))
                self.refused(pr, name.split("/")[-1].split(".")[0], "--run-id", "7", "--push")

    def test_a_run_id_that_is_not_digits_is_refused_because_it_names_a_branch(self):
        with Fixture() as pr:
            pr.write(FILE, NEW)
            for bad in ("", "12;rm", "../x", "abc", "7 8"):
                self.refused(pr, "run id", "--run-id", bad, "--push")
            code, out = pr.run_tool("--push")
            self.assertEqual(code, 2, out)

    def test_a_file_with_no_time_in_it_is_refused(self):
        with Fixture() as pr:
            for text in ("", "# only a header\n", "garbage\n", "test_mod.py 0\n"):
                pr.write(FILE, text)
                self.refused(pr, "no time", "--run-id", "7", "--push")

    def test_a_missing_file_is_refused(self):
        with Fixture() as pr:
            pr.remove(FILE)
            self.refused(pr, FILE, "--run-id", "7", "--push")


class HostileArgumentTest(unittest.TestCase):
    """Read of #2546: --remote and --file are caller input; neither may reach git unless it is the one expected value."""
    def test_a_remote_that_starts_with_a_dash_is_refused_and_git_is_never_called(self):
        for bad in ("--upload-pack=x", "-x", "--receive-pack=touch pwned", "-", "", "a b", "ori;gin", "origin\n--force"):
            with Fixture() as pr:
                pr.write(FILE, NEW)
                code, out, calls = pr.run_tool_spied("--run-id", "7", "--push", "--remote=" + bad)
                self.assertEqual(code, 2, (bad, out))
                self.assertIn("not checked", out.lower())
                self.assertIn("remote", out)
                self.assertEqual(calls, [], bad)
                self.assertEqual(pr.git("rev-parse", "--abbrev-ref", "HEAD"), "main")

    def test_a_plain_remote_name_and_a_https_or_ssh_url_are_accepted_by_the_check(self):
        import shard_commit
        for ok in ("origin", "upstream-2", "my.remote_1", "https://github.com/o/r.git", "ssh://git@github.com/o/r.git"):
            self.assertTrue(shard_commit.remote_ok(ok), ok)
        for bad in ("--x", "-x", "", "a b", "file:///etc", "../x", "/abs/path", "-o/x", "https://-x/y", "https://h/a b"):
            self.assertFalse(shard_commit.remote_ok(bad), bad)

    def test_a_file_other_than_the_shard_times_file_is_refused_and_git_is_never_called(self):
        for bad in ("src/clark/mod.py", "README.md", "dev/tools/shard_commit.py", "../shard_times.txt", "/etc/passwd",
                    "dev/tools/../../src/x.py", "dev/tools/shard_times.txt/", "-x", "--all", "dev/tools/shard_times.txt2"):
            with Fixture() as pr:
                pr.write(bad if not bad.startswith(("/", ".", "-")) and bad != FILE else "src/ignored.txt", "X = 1\n")
                pr.write(FILE, NEW)
                code, out, calls = pr.run_tool_spied("--run-id", "7", "--file=" + bad)
                self.assertEqual(code, 2, (bad, out))
                self.assertIn("not checked", out.lower())
                self.assertEqual(calls, [], bad)
                self.assertEqual(pr.git("rev-parse", "--abbrev-ref", "HEAD"), "main")

    def test_a_different_tracked_file_that_is_the_only_change_is_not_committed(self):
        with Fixture() as pr:
            pr.write("src/clark/mod.py", "test_mod.py 1.0\n")
            pr.commit("a tracked file")
            pr.write("src/clark/mod.py", "test_mod.py 2.0\n")
            head = pr.git("rev-parse", "HEAD")
            code, out, calls = pr.run_tool_spied("--run-id", "7", "--file", "src/clark/mod.py")
            self.assertEqual(code, 2, out)
            self.assertEqual(pr.git("rev-parse", "HEAD"), head)
            self.assertEqual(calls, [])

    def test_the_push_has_a_double_dash_before_the_remote_and_the_ref(self):
        with Fixture() as pr:
            pr.write(FILE, NEW)
            code, out, calls = pr.run_tool_spied("--run-id", "7", "--push")
            self.assertEqual(code, 0, out)
            pushes = [c.split() for c in calls if c.startswith("push")]
            self.assertEqual(pushes, [["push", "--", "origin", "shard-times-7:refs/heads/shard-times-7"]])


class ExistingBranchTest(unittest.TestCase):
    def test_a_branch_of_that_run_already_on_the_remote_is_never_overwritten_and_never_forced(self):
        with Fixture() as pr:
            pr.write(FILE, NEW)
            self.assertEqual(pr.run_tool("--run-id", "9", "--push")[0], 0)
            first = pr.remote_branches()
            pr.git("checkout", "-q", "main")
            pr.git("branch", "-q", "-D", "shard-times-9")                        # a fresh checkout of the same run (a re-run of the job): no local branch, one on the remote
            pr.git("checkout", "-q", "--", FILE)
            pr.write(FILE, "# header\ntest_mod.py 9.9\n")
            code, out = pr.run_tool("--run-id", "9", "--push")
            self.assertEqual(code, 1, out)
            self.assertIn("refused", out)
            self.assertIn("shard-times-9", out)
            self.assertEqual(pr.remote_branches(), first)
            self.assertNotIn("Traceback", out)

    def test_a_local_branch_of_that_run_is_not_checked_not_a_traceback(self):
        with Fixture() as pr:
            pr.git("branch", "shard-times-9")
            pr.write(FILE, NEW)
            before = pr.remote_branches()
            code, out = pr.run_tool("--run-id", "9", "--push")
            self.assertEqual(code, 2, out)
            self.assertIn("not checked", out.lower())
            self.assertNotIn("Traceback", out)
            self.assertEqual(pr.remote_branches(), before)


if __name__ == "__main__":
    unittest.main()
