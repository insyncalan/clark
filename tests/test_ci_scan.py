"""The CI scan (0.2.1): dev/tools/ci_scan.py refuses what it must, passes a clean change and never prints a matched word;
.github/workflows/scan.yml keeps the safety rules (read-only, no secrets, pull_request, pinned SHAs, off until switched on).

Run: python3 dev/run_tests.py test_ci_scan   (quick tier)
"""
import contextlib
import hashlib
import io
import os
import re
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

from _paths import ROOT

import ci_scan
import publish_public as pp

WORKFLOW = ROOT / ".github" / "workflows" / "scan.yml"
NOREPLY = "t@users.noreply.github.com"
SECRET = "ghp_" + "a1B2c3D4" * 3
LISTED = pp.reveal("Znuba")                      # a listed first name, built here so this file does not carry it


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def png():
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(b"\0\0")) + _chunk(b"IEND", b""))


def png_with_text(kind=b"tEXt", payload=b"Comment\0hello"):
    """A well-formed PNG that also carries one of the text chunks, where bytes of any kind can be hidden."""
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
            + _chunk(kind, payload) + _chunk(b"IDAT", zlib.compress(b"\0\0")) + _chunk(b"IEND", b""))


def jpeg():
    return (b"\xff\xd8" + b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
            + b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00" + b"\x12\xff\x00\x34\xff\xd0\x56" + b"\xff\xd9")


def gif():
    return (b"GIF89a" + b"\x01\x00\x01\x00\x80\x00\x00" + b"\0" * 6 + b"\x21\xf9\x04\x00\x00\x00\x00\x00"
            + b"\x2c" + b"\0" * 8 + b"\x00" + b"\x02" + b"\x02\x4c\x01\x00" + b";")


def webp():
    body = b"WEBPVP8L" + struct.pack("<I", 2) + b"\0\0"
    return b"RIFF" + struct.pack("<I", len(body)) + body


def woff(magic=b"wOFF", meta=0, priv=0):
    """A header only. The metadata offset sits at byte 24 (WOFF) or 28 (WOFF2); the private offset is 12 bytes after it."""
    size = 44 if magic == b"wOFF" else 48
    head = bytearray(magic + b"\x00\x01\x00\x00" + struct.pack(">I", size) + b"\0" * (size - 12))
    at = size - 20
    head[at:at + 4], head[at + 12:at + 16] = struct.pack(">I", meta), struct.pack(">I", priv)
    return bytes(head)


def ico():
    return b"\0\0\1\0" + struct.pack("<H", 1) + b"\1\1\0\0\1\0\x20\0" + struct.pack("<II", 4, 22) + b"\0\0\0\0"


def zip_ending_like(tail):
    """A tiny zip whose end-of-archive comment is `tail`, so the file as a whole can end with those bytes."""
    return b"PK\x03\x04" + b"\0" * 26 + b"PK\x05\x06" + b"\0" * 16 + struct.pack("<H", len(tail)) + tail


PICTURE_MAKERS = {"a.png": png, "a.jpg": jpeg, "a.jpeg": jpeg, "a.gif": gif, "a.webp": webp, "a.woff": woff,
                  "a.woff2": lambda: woff(b"wOF2"), "a.ico": ico}


class Repo:
    """A scratch git repository with a base commit (README.md and any `files` given); change() commits a change on top of it."""

    def __init__(self, files=None):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = self._tmp.name
        self.git("init", "-q")
        self.write("README.md", "hello\n")
        for name, text in (files or {}).items():
            self.write(name, text)
        self.commit("base")
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args, email=NOREPLY, msg_env=None):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL=email,
                   GIT_CONFIG_NOSYSTEM="1", HOME=self.path)
        out = subprocess.run(["git", "-C", self.path] + list(args), env=env, capture_output=True, text=True, check=True)
        return out.stdout

    def write(self, name, data, mode="w"):
        p = Path(self.path, name)
        p.parent.mkdir(parents=True, exist_ok=True)
        if "b" in mode:
            with open(p, "wb") as f:
                f.write(data)
        else:
            with open(p, "w", encoding="utf-8") as f:
                f.write(data)

    def commit(self, msg, email=NOREPLY):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg, email=email)

    def scan(self, fork=False, head=None):
        out = io.StringIO()
        argv = ["--repo", self.path, "--base", self.base] + (["--head", head] if head else []) + (["--fork"] if fork else [])
        with contextlib.redirect_stdout(out):
            rc = ci_scan.main(argv)
        return rc, out.getvalue()

    def close(self):
        self._tmp.cleanup()


class Scan(unittest.TestCase):
    def repo(self):
        r = Repo()
        self.addCleanup(r.close)
        return r

    def refused(self, r, needle, fork=False, absent=()):
        rc, out = r.scan(fork)
        self.assertEqual(rc, 1, out)
        self.assertIn(needle, out)
        for word in absent:
            self.assertNotIn(word, out, "the scan printed a matched word")
        return out

    def test_a_clean_change_passes(self):
        r = self.repo()
        r.write("docs/a.md", "Plain words.\n")
        r.write("src/x.py", "print('hi')\n")
        r.commit("add")
        rc, out = r.scan()
        self.assertEqual((rc, out.count("REFUSED")), (0, 0), out)
        self.assertIn("2 added or changed", out)

    def test_nothing_changed_passes(self):
        self.assertEqual(self.repo().scan()[0], 0)

    def test_a_secret_is_refused_and_not_printed(self):
        r = self.repo()
        r.write("docs/n.txt", 'token = "%s"\n' % SECRET)
        r.commit("add")
        self.refused(r, "a GitHub token", absent=(SECRET, "a1B2c3D4"))

    def test_a_secret_file_name_is_refused(self):
        r = self.repo()
        r.write(".env", "X=1\n")
        r.commit("add")
        self.refused(r, "a file name that holds secrets")

    def test_a_listed_word_is_refused_and_not_printed_even_in_the_path(self):
        r = self.repo()
        r.write("docs/n.md", "Written by %s.\n" % LISTED)
        r.write("docs/%s.md" % LISTED, "ok\n")
        r.commit("add")
        out = self.refused(r, "a person's name", absent=(LISTED, LISTED.lower()))
        self.assertIn("a listed word in its path", out)

    def test_an_oversize_file_is_refused(self):
        r = self.repo()
        r.write("docs/big.txt", "a" * 2000)
        r.commit("add")
        old, pp.MAX_BYTES = pp.MAX_BYTES, 1000
        try:
            self.refused(r, "is over 5 MB")
        finally:
            pp.MAX_BYTES = old

    def test_a_symlink_is_refused(self):
        r = self.repo()
        os.symlink("/etc/hosts", os.path.join(r.path, "docs-link"))
        r.commit("add")
        self.refused(r, "is a link or submodule")

    def test_archives_programs_and_unlisted_binaries_are_refused(self):
        for name, data in (("a.zip", b"PK\x03\x04rest"), ("b.dat", b"ab\x00cd"), ("c", b"\x7fELF\x00"), ("d.png", b"just text")):
            with self.subTest(name):
                r = self.repo()
                r.write(name, data, "wb")
                r.commit("add")
                self.refused(r, "file #1")

    def test_an_allowed_picture_passes(self):
        r = self.repo()
        r.write("img/a.png", png(), "wb")
        r.commit("add")
        self.assertEqual(r.scan()[0], 0)

    def test_every_allowed_picture_and_font_type_passes_when_well_formed(self):
        for name, make in PICTURE_MAKERS.items():
            with self.subTest(name):
                r = self.repo()
                r.write("img/" + name, make(), "wb")
                r.commit("add")
                rc, out = r.scan()
                self.assertEqual(rc, 0, out)

    def test_a_picture_must_match_its_extension_and_end_where_its_format_ends(self):
        trailing = zip_ending_like(b"")
        bad = {"a.png": [png() + trailing, png() + zip_ending_like(png()[-12:]), jpeg(), b"\x89PNG\r\n\x1a\n" + b"\0" * 8],
               "a.jpg": [jpeg() + trailing, jpeg() + zip_ending_like(b"\xff\xd9"), png(), jpeg()[:-2]],
               "a.gif": [gif() + trailing, gif() + zip_ending_like(b";"), png()],
               "a.webp": [webp() + trailing, png()],
               "a.woff": [woff() + trailing, woff(b"wOF2")],
               "a.woff2": [woff(b"wOF2") + trailing, woff()],
               "a.ico": [ico() + trailing, png()]}
        for name, variants in bad.items():
            for n, data in enumerate(variants):
                with self.subTest("%s #%d" % (name, n)):
                    r = self.repo()
                    r.write("img/" + name, data, "wb")
                    r.commit("add")
                    self.refused(r, "not a well-formed one, or has data after its end")

    def test_a_private_only_path_is_refused(self):
        r = self.repo()
        r.write("comms/note.md", "x\n")
        r.commit("add")
        self.refused(r, "is in a folder kept private")

    def test_a_commit_address_that_is_not_a_noreply_one_is_refused_or_noted(self):
        r = self.repo()
        r.write("a.md", "x\n")
        r.commit("add", email="someone@example.org")
        self.refused(r, "not GitHub no-reply addresses", absent=("someone@example.org",))
        os.environ["CI_SCAN_IDENTITY"] = "warn"
        self.addCleanup(os.environ.pop, "CI_SCAN_IDENTITY", None)
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)
        self.assertIn("notice:", out)

    def test_a_listed_word_in_a_commit_message_is_refused(self):
        r = self.repo()
        r.write("a.md", "x\n")
        r.commit("thanks to %s" % LISTED)
        self.refused(r, "listed word in a name, an address or a message", absent=(LISTED,))

    def test_a_team_branch_name_in_a_commit_message_is_accepted_but_a_bare_name_is_not(self):
        r = self.repo()
        r.write("a.md", "x\n")
        r.commit("Merge main into team-%s-392" % LISTED.lower())
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)
        r = self.repo()
        r.write("a.md", "x\n")
        r.commit("Merge main into team-%s-392, thanks %s" % (LISTED.lower(), LISTED))
        self.refused(r, "listed word in a name, an address or a message", absent=(LISTED,))

    def test_workflow_rules_for_a_changed_workflow(self):
        bad = {"pull_request_target": "on:\n  pull_request_target:\n", "secret": "env:\n  K: ${{ secrets.K }}\n",
               "unpinned": "steps:\n  - uses: actions/checkout@v5\n", "write": "permissions:\n  contents: write\n",
               "injection": "steps:\n  - run: echo ${{ github.event.pull_request.title }}\n"}
        for key, text in bad.items():
            with self.subTest(key):
                r = self.repo()
                r.write(".github/workflows/x.yml", text)
                r.commit("add")
                self.refused(r, "file #1:")

    SHOTS = ".github/workflows/screenshots.yml"
    TOKEN_LINE = "        env:\n          ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}\n"
    SHOTS_BASE = "on:\n  pull_request:\npermissions:\n  contents: read\njobs:\n  a:\n    steps:\n      - run: echo hi\n"

    def shots(self, path, text):
        r = self.repo()
        r.write(path, text)
        r.commit("add")
        return r

    def test_the_one_argos_secret_passes_in_the_one_argos_workflow(self):
        r = self.shots(self.SHOTS, self.SHOTS_BASE + self.TOKEN_LINE)
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)
        self.assertIn("workflow files follow the rules", out)
        self.assertNotIn("REFUSED", out)

    def test_a_bare_secrets_reference_is_refused_in_the_argos_workflow(self):
        for key, extra in {"toJSON of all secrets": "          B: ${{ toJSON(secrets) }}\n",
                           "index form": "          B: ${{ secrets['ARGOS_TOKEN'] }}\n",
                           "index form of another name": "          B: ${{ secrets['OTHER'] }}\n"}.items():
            with self.subTest(key):
                r = self.shots(self.SHOTS, self.SHOTS_BASE + self.TOKEN_LINE + extra)
                self.refused(r, "file #1: uses a secret or write access")
        r = self.shots(self.SHOTS, self.SHOTS_BASE + "        env:\n          B: ${{ toJSON(secrets) }}\n")
        self.refused(r, "file #1: uses a secret or write access")

    # Row 1709 D6b (owner ruling 27-11 ~22:50): ONE job of ONE workflow may hold `contents: write`: the nightly's shard-times job, which pushes one new branch.
    TESTS = ".github/workflows/tests.yml"
    TIMES_BASE = ("on:\n  schedule:\n    - cron: '0 4 * * *'\npermissions:\n  contents: read\njobs:\n  tests:\n    runs-on: ubuntu-24.04\n    steps:\n      - run: echo hi\n"
                  "  shard-times:\n    runs-on: ubuntu-24.04\n    permissions:\n      contents: write\n    steps:\n      - run: echo times\n")

    def test_the_one_shard_times_write_passes_in_the_one_tests_workflow(self):
        r = self.shots(self.TESTS, self.TIMES_BASE)
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)
        self.assertIn("workflow files follow the rules", out)
        self.assertNotIn("REFUSED", out)
        self.assertEqual(ci_scan.ALLOWED_WRITE, {".github/workflows/tests.yml": "shard-times"})

    def test_any_other_write_is_refused_in_the_tests_workflow(self):
        for key, text in {"second job": self.TIMES_BASE + "  other:\n    permissions:\n      contents: write\n    steps:\n      - run: echo x\n",
                          "workflow level": self.TIMES_BASE.replace("permissions:\n  contents: read", "permissions:\n  contents: write"),
                          "in the tests job": self.TIMES_BASE.replace("  tests:\n", "  tests:\n    permissions:\n      contents: write\n"),
                          "other scope in the job": self.TIMES_BASE.replace("      contents: write\n", "      contents: write\n      pull-requests: write\n"),
                          "another scope that writes": self.TIMES_BASE.replace("contents: write", "packages: write"),
                          "a read scope next to it": self.TIMES_BASE.replace("      contents: write\n", "      contents: write\n      issues: read\n"),
                          "an anchor and an alias": self.TIMES_BASE.replace("  shard-times:\n", "  shard-times:\n    &copy\n") + "  other: *copy\n",
                          "a blank line before a read scope": self.TIMES_BASE.replace("      contents: write\n", "      contents: write\n\n      issues: read\n"),
                          "a quoted duplicate of the job": self.TIMES_BASE + "  \"shard-times\":\n    runs-on: ubuntu-24.04\n    steps:\n      - run: echo x\n",
                          "write-all": self.TIMES_BASE.replace("      contents: write\n", "      contents: write\n      actions: write-all\n"),
                          "id-token": self.TIMES_BASE.replace("      contents: write\n", "      contents: write\n      id-token: write\n"),
                          "twice in the job": self.TIMES_BASE.replace("      contents: write\n", "      contents: write\n      contents: write\n"),
                          "a secret next to it": self.TIMES_BASE + "      - env:\n          K: ${{ secrets.K }}\n        run: echo\n"}.items():
            with self.subTest(key):
                r = self.shots(self.TESTS, text)
                self.refused(r, "file #1: uses a secret or write access")

    def test_a_blank_line_before_the_next_key_passes(self):
        r = self.shots(self.TESTS, self.TIMES_BASE.replace("      contents: write\n", "      contents: write\n\n"))
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)
        self.assertNotIn("REFUSED", out)

    def test_a_quoted_shard_times_name_is_refused(self):
        for q in ('"', "'"):
            with self.subTest(q):
                r = self.shots(self.TESTS, self.TIMES_BASE.replace("  shard-times:", "  %sshard-times%s:" % (q, q)))
                self.refused(r, "file #1: uses a secret or write access")

    def test_an_anchor_in_the_shard_times_job_is_refused(self):
        r = self.shots(self.TESTS, self.TIMES_BASE.replace("  shard-times:\n", "  shard-times:\n    &st\n") + "  other: *st\n")
        self.refused(r, "file #1: uses a secret or write access")

    def test_a_tag_before_the_anchor_in_the_shard_times_job_is_refused(self):
        r = self.shots(self.TESTS, self.TIMES_BASE.replace("  shard-times:\n", "  shard-times:\n    !!map &st\n") + "  other: *st\n")
        self.refused(r, "file #1: uses a secret or write access")

    def test_a_scope_after_a_blank_line_is_refused(self):
        r = self.shots(self.TESTS, self.TIMES_BASE.replace("      contents: write\n", "      contents: write\n\n      issues: read\n"))
        self.refused(r, "file #1: uses a secret or write access")

    def test_shell_text_with_a_star_or_an_ampersand_in_the_job_still_passes(self):
        r = self.shots(self.TESTS, self.TIMES_BASE.replace("echo times", "ls *test && echo a &b"))
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)
        self.assertNotIn("REFUSED", out)

    def test_the_exception_text_names_the_accepted_shape(self):
        doc = ci_scan.without_job_write.__doc__
        for words in ("unquoted job name", "first line of the job a plain key", "nothing else in the permissions block, blank lines included"):
            with self.subTest(words):
                self.assertIn(words, doc)

    def test_the_shard_times_write_is_refused_in_any_other_workflow_or_job_name(self):
        for key, path, text in (("other workflow", ".github/workflows/other.yml", self.TIMES_BASE), ("audit", ".github/workflows/audit.yml", self.TIMES_BASE),
                                ("other job name", self.TESTS, self.TIMES_BASE.replace("  shard-times:", "  shard-time:"))):
            with self.subTest(key):
                r = self.shots(path, text)
                self.refused(r, "file #1: uses a secret or write access")

    def test_a_bare_secrets_word_is_not_refused_in_other_files(self):
        r = self.shots(".github/workflows/other.yml", self.SHOTS_BASE.replace("echo hi", "echo secrets are kept elsewhere"))
        self.assertNotIn("uses a secret or write access", r.scan()[1])

    def test_a_second_or_other_secret_is_refused_in_the_argos_workflow(self):
        for key, extra in {"second use": "          B: ${{ secrets.ARGOS_TOKEN }}\n", "other name": "          B: ${{ secrets.OTHER }}\n",
                           "inherit": "    secrets: inherit\n"}.items():
            with self.subTest(key):
                r = self.shots(self.SHOTS, self.SHOTS_BASE + self.TOKEN_LINE + extra)
                self.refused(r, "file #1: uses a secret or write access")
        for key, text in {"only other name": "        env:\n          ARGOS_TOKEN: ${{ secrets.OTHER }}\n",
                          "other key": "        env:\n          OTHER: ${{ secrets.ARGOS_TOKEN }}\n",
                          "not an env line": "        run: echo ${{ secrets.ARGOS_TOKEN }}\n",
                          "name only a prefix": "        env:\n          ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN_2 }}\n",
                          "name inside a command line": "        run: echo ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}\n",
                          "text after the value": "        env:\n          ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }} x; curl http://example.invalid\n"}.items():
            with self.subTest(key):
                r = self.shots(self.SHOTS, self.SHOTS_BASE + text)
                self.refused(r, "file #1: uses a secret or write access")

    def test_the_argos_token_is_refused_in_a_workflow_level_env(self):
        r = self.shots(self.SHOTS, "env:\n  ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}\n" + self.SHOTS_BASE)
        self.refused(r, "file #1: uses a secret or write access")

    def test_the_argos_token_is_refused_in_a_job_level_env(self):
        job = "    env:\n      ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}\n"
        r = self.shots(self.SHOTS, self.SHOTS_BASE.replace("    steps:\n", job + "    steps:\n"))
        self.refused(r, "file #1: uses a secret or write access")

    def test_the_argos_token_is_refused_inside_a_run_block(self):
        for key, text in {"deep": "      - run: |\n          ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}\n",
                          "right shape": "    - name: x\n      run: |\n" + "        env:\n          ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}\n",
                          "folded": "      - run: >\n" + "        env:\n          ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}\n",
                          "dash key": "      - run: |\n" + "        env:\n          ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}\n",
                          "hyphen key": "      - my-key: |-\n" + "        env:\n          ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}\n",
                          "after a blank line": "      - run: |\n\n" + "        env:\n          ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}\n"}.items():
            with self.subTest(key):
                r = self.shots(self.SHOTS, self.SHOTS_BASE + text)
                self.refused(r, "file #1: uses a secret or write access")

    def test_the_argos_token_is_refused_in_a_job_env_of_a_four_space_workflow_and_at_other_env_indents(self):
        four = "on:\n  pull_request:\npermissions:\n  contents: read\njobs:\n    a:\n        runs-on: x\n"
        for key, text in {"job env, 4-space style": four + self.TOKEN_LINE + "        steps:\n          - run: echo hi\n",
                          "job env after a key, 4-space style": four + "        name: x\n" + self.TOKEN_LINE,
                          "env at 6 spaces": self.SHOTS_BASE + "      env:\n          ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}\n",
                          "env at 10 spaces": self.SHOTS_BASE + "          env:\n          ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}\n",
                          "no step item above": "        env:\n          ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}\n",
                          "item at 5 spaces": "     - run: x\n" + self.TOKEN_LINE,
                          "item at 7 spaces above a real item": self.SHOTS_BASE + "       - run: x\n" + self.TOKEN_LINE,
                          "item at 7 spaces": "       - run: x\n" + self.TOKEN_LINE,
                          "dash without a space": "      -run: x\n" + self.TOKEN_LINE}.items():
            with self.subTest(key):
                r = self.shots(self.SHOTS, text)
                self.refused(r, "file #1: uses a secret or write access")

    def test_the_argos_env_may_sit_after_other_step_keys_and_blank_lines(self):
        r = self.shots(self.SHOTS, self.SHOTS_BASE + "      - name: u\n        with:\n          a: b\n\n" + self.TOKEN_LINE)
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)

    def test_the_argos_token_needs_its_env_line_directly_before_it(self):
        tok = "          ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}\n"
        for key, text in {"another key before": "        with:\n" + tok, "env not directly before": "        env:\n        x: y\n" + tok,
                          "env is the last line, token the first": tok + self.SHOTS_BASE + "        env:\n",
                          "no space in the braces": "        env:\n          ARGOS_TOKEN: ${{secrets.ARGOS_TOKEN}}\n"}.items():
            with self.subTest(key):
                r = self.shots(self.SHOTS, self.SHOTS_BASE + text if key != "env is the last line, token the first" else text)
                self.refused(r, "file #1: uses a secret or write access")

    def test_the_argos_token_may_follow_a_run_block_and_end_in_blanks(self):
        for key, text in {"trailing blanks": "        env: \n          ARGOS_TOKEN: ${{ secrets.ARGOS_TOKEN }}  \n",
                          "same step run block before": "        run: |\n          echo hi\n" + self.TOKEN_LINE}.items():
            with self.subTest(key):
                r = self.shots(self.SHOTS, self.SHOTS_BASE + text)
                rc, out = r.scan()
                self.assertEqual(rc, 0, out)

    def test_the_argos_secret_is_refused_in_any_other_workflow_path(self):
        for path in (".github/workflows/x.yml", ".github/workflows/screenshots.yaml", ".github/workflows/sub/screenshots.yml",
                     ".github/workflows/screenshots2.yml", ".github/screenshots.yml"):
            with self.subTest(path):
                r = self.shots(path, self.SHOTS_BASE + self.TOKEN_LINE)
                self.refused(r, "file #1: uses a secret or write access")

    def test_write_access_is_refused_in_the_argos_workflow(self):
        for key, text in {"write": "permissions:\n  contents: write\n", "write-all": "permissions: write-all\n",
                          "id-token": "permissions:\n  id-token: read\n"}.items():
            with self.subTest(key):
                r = self.shots(self.SHOTS, self.SHOTS_BASE + self.TOKEN_LINE + text)
                self.refused(r, "file #1: uses a secret or write access")

    def test_the_other_checks_still_run_on_the_argos_workflow(self):
        for key, text, needle in (("unpinned", "      - uses: actions/checkout@v5\n", "not pinned"),
                                  ("trigger", "on:\n  pull_request_target:\n", "trigger that runs"),
                                  ("self-hosted", "    runs-on: self-hosted\n", "self-hosted"),
                                  ("injection", "      - run: echo ${{ github.event.pull_request.title }}\n", "outside text")):
            with self.subTest(key):
                r = self.shots(self.SHOTS, self.SHOTS_BASE + self.TOKEN_LINE + text)
                self.refused(r, needle)

    def test_the_allowance_is_one_name_for_one_path(self):
        self.assertEqual(ci_scan.ALLOWED_SECRET, {".github/workflows/screenshots.yml": "ARGOS_TOKEN"})

    def test_the_tests_workflow_keeps_no_secret(self):
        tests_yml = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        self.assertNotIn("secrets.", tests_yml)

    def test_a_safe_changed_workflow_is_a_notice_for_a_branch_and_a_refusal_for_a_fork(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        r = self.repo()
        r.write(".github/workflows/t.yml", text)
        r.commit("add")
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)
        self.assertIn("notice:", out)
        self.refused(r, "must read it", fork=True)

    def test_changing_the_scan_itself_is_refused_for_a_fork(self):
        r = self.repo()
        r.write("dev/tools/ci_scan.py", "# changed\n")
        r.commit("add")
        self.assertEqual(r.scan()[0], 0)
        self.refused(r, "must read it", fork=True)

    # --- a protected file that is deleted or moved is still "touched" ---------------------------------------------------

    GUARDED = {".github/workflows/x.yml": "name: x\n", "dev/tools/publish_public.py": "# tool\n",
               "tests/test_no_real_names.py": "# test\n"}

    def test_deleting_a_protected_file_is_a_notice_for_a_branch_and_a_refusal_for_a_fork(self):
        for name in self.GUARDED:
            with self.subTest(name):
                r = Repo(self.GUARDED)
                self.addCleanup(r.close)
                r.git("rm", "-q", name)
                r.commit("remove")
                rc, out = r.scan()
                self.assertEqual(rc, 0, out)
                self.assertIn("notice: a deleted file (%s)" % name, out)
                self.refused(r, "must read it", fork=True)

    def test_moving_a_protected_file_away_is_refused_for_a_fork(self):
        for name in self.GUARDED:
            with self.subTest(name):
                r = Repo(self.GUARDED)
                self.addCleanup(r.close)
                r.git("mv", name, "docs-moved.txt")
                r.commit("move")
                self.assertEqual(r.scan()[0], 0)
                self.refused(r, "a deleted file (%s)" % name, fork=True)

    def test_deleting_an_unprotected_file_is_not_a_guard_change(self):
        r = Repo({"docs/a.md": "x\n"})
        self.addCleanup(r.close)
        r.git("rm", "-q", "docs/a.md")
        r.commit("remove")
        rc, out = r.scan(fork=True)
        self.assertEqual(rc, 0, out)
        self.assertIn("1 deleted", out)

    def test_a_deleted_protected_file_whose_name_holds_a_listed_word_is_not_named(self):
        r = Repo({".github/%s.yml" % LISTED: "name: x\n"})
        self.addCleanup(r.close)
        r.git("rm", "-q", ".github/%s.yml" % LISTED)
        r.commit("remove")
        out = self.refused(r, "a deleted file is part of", fork=True, absent=(LISTED, LISTED.lower()))
        self.assertNotIn("a deleted file (", out)

    # --- commit records ---------------------------------------------------------------------------------------------------

    def test_a_control_character_in_a_message_hides_nothing_after_it(self):
        for key, msg, needle in (("word", "hello\x01 thanks to %s" % LISTED, "listed word in a name, an address or a message"),
                                 ("address", "hello\x01 mail me at someone@example.org", "not GitHub no-reply addresses"),
                                 ("two", "a\x01b\x01c\x01 %s" % LISTED, "listed word")):
            with self.subTest(key):
                r = self.repo()
                r.write("a.md", "x\n")
                r.commit(msg)
                self.refused(r, needle, absent=(LISTED, "someone@example.org"))

    def test_a_message_with_a_control_character_but_nothing_wrong_passes_with_the_right_count(self):
        r = self.repo()
        r.write("a.md", "x\n")
        r.commit("hello\x01 there")
        r.write("b.md", "y\n")
        r.commit("second")
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)
        self.assertIn("2 commit(s) checked", out)

    def test_a_record_count_that_differs_from_gits_is_not_a_pass(self):
        r = self.repo()
        r.write("a.md", "x\n")
        r.commit("add")
        real = ci_scan.Scan.git

        def fewer(self, *args):
            return b"" if args[0] == "log" else real(self, *args)

        with mock.patch.object(ci_scan.Scan, "git", fewer):
            rc, out = r.scan()
        self.assertEqual(rc, 2, out)
        self.assertIn("could not run", out)

    def test_git_output_that_is_not_fully_read_is_not_a_pass(self):
        r = self.repo()
        r.write("a.md", "x\n")
        r.commit("add")
        real = ci_scan.Scan.git

        def extra(self, *args):
            return real(self, *args) + (b"stray\0" if args[0] == "diff" else b"")

        with mock.patch.object(ci_scan.Scan, "git", extra):
            rc, out = r.scan()
        self.assertEqual(rc, 2, out)

    # --- merge commits ----------------------------------------------------------------------------------------------------

    def merged(self, email):
        r = self.repo()
        r.git("checkout", "-q", "-b", "side")
        r.write("side.md", "s\n")
        r.commit("side")
        r.git("checkout", "-q", "-")
        r.write("main.md", "m\n")
        r.commit("main")
        r.git("merge", "--no-ff", "-q", "side", "-m", "Merge side", email=email)
        return r

    def test_a_merge_commit_with_a_private_address_is_refused(self):
        self.refused(self.merged("someone@example.org"), "not GitHub no-reply addresses", absent=("someone@example.org",))

    def test_a_merge_commit_made_by_github_passes_and_is_counted(self):
        rc, out = self.merged("noreply@github.com").scan()
        self.assertEqual(rc, 0, out)
        self.assertIn("3 commit(s) checked", out)

    def merged_by(self, author_email, committer_email="noreply@github.com"):
        """The merge of `merged`, but with an author and a committer that differ, as Mergify's merge commit on main has."""
        r = self.repo()
        r.git("checkout", "-q", "-b", "side")
        r.write("side.md", "s\n")
        r.commit("side")
        r.git("checkout", "-q", "-")
        r.write("main.md", "m\n")
        r.commit("main")
        env = dict(os.environ, GIT_AUTHOR_NAME="a", GIT_AUTHOR_EMAIL=author_email, GIT_COMMITTER_NAME="GitHub", GIT_COMMITTER_EMAIL=committer_email,
                   GIT_CONFIG_NOSYSTEM="1", HOME=r.path)
        subprocess.run(["git", "-C", r.path, "merge", "--no-ff", "-q", "side", "-m", "Merge pull request #1 from x/side"], env=env, capture_output=True, text=True, check=True)
        return r

    def test_a_mergify_merge_commit_is_not_refused_for_its_bot_and_github_addresses(self):
        """Row 1758: author mergify[bot] (its no-reply address), committer GitHub: passes and is counted."""
        rc, out = self.merged_by("37929162+mergify[bot]@users.noreply.github.com").scan()
        self.assertEqual(rc, 0, out)
        self.assertIn("3 commit(s) checked", out)

    def test_a_bot_suffix_on_any_other_address_is_still_refused_and_not_printed(self):
        for bad in ("mergify[bot]@example.org", "37929162+mergify[bot]@users.noreply.github.com.example.org", "mergify[bot]@noreply.github.com"):
            with self.subTest(bad):
                self.refused(self.merged_by(bad), "not GitHub no-reply addresses", absent=(bad,))

    def test_other_brackets_in_a_no_reply_name_are_still_refused(self):
        for bad in ("mergify[bots]@users.noreply.github.com", "mergify[]@users.noreply.github.com", "[bot]@users.noreply.github.com", "a[bot][bot]@users.noreply.github.com"):
            with self.subTest(bad):
                self.refused(self.merged_by(bad), "not GitHub no-reply addresses", absent=(bad,))

    def pull_request(self, branch_email=NOREPLY, merge_email="someone@example.org"):
        """A branch off the base, then a synthetic merge of it into the base authored by someone else, as GitHub makes one."""
        r = self.repo()
        r.git("checkout", "-q", "-b", "pr")
        r.write("a.md", "x\n")
        r.commit("add", email=branch_email)
        pr_head = r.git("rev-parse", "HEAD").strip()
        r.git("checkout", "-q", "--detach", r.base)
        r.git("merge", "--no-ff", "-q", "pr", "-m", "Merge pull request", email=merge_email)
        return r, pr_head

    def test_a_pull_request_is_scanned_at_its_own_head_not_at_the_synthetic_merge(self):
        r, pr_head = self.pull_request()
        self.refused(r, "not GitHub no-reply addresses", absent=("someone@example.org",))      # head = the merge commit: refused
        rc, out = r.scan(head=pr_head)                                                       # head = the pull request's own
        self.assertEqual(rc, 0, out)
        self.assertIn("1 commit(s) checked", out)

    def test_a_bad_address_on_the_pull_requests_own_commit_is_still_refused(self):
        r, pr_head = self.pull_request(branch_email="someone@example.org")
        rc, out = r.scan(head=pr_head)
        self.assertEqual(rc, 1, out)
        self.assertIn("not GitHub no-reply addresses", out)
        self.assertNotIn("someone@example.org", out)

    # --- addresses and trailers ---------------------------------------------------------------------------------------------

    def test_a_listed_word_in_an_address_is_refused_and_not_printed(self):
        r = self.repo()
        r.write("a.md", "x\n")
        r.commit("add", email="%s@users.noreply.github.com" % LISTED.lower())
        self.refused(r, "listed word in a name, an address or a message", absent=(LISTED, LISTED.lower()))

    def test_the_assistant_co_author_trailer_is_allowed_but_no_other_address(self):
        r = self.repo()
        r.write("a.md", "x\n")
        r.commit("add\n\nCo-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>")
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)
        r.write("b.md", "y\n")
        r.commit("more\n\nCo-Authored-By: Someone <someone@example.org>")
        self.refused(r, "not GitHub no-reply addresses", absent=("someone@example.org",))

    # --- magic bytes ------------------------------------------------------------------------------------------------------------

    def test_text_that_merely_starts_like_a_program_or_archive_is_not_refused(self):
        for name, text in (("a.md", "MZ ratio notes\n"), ("b.md", "BZh is a codec name\n"), ("c.md", "Rar! was shouted\n"),
                           ("d.md", "MZ\n")):
            with self.subTest(name):
                r = self.repo()
                r.write(name, text)
                r.commit("add")
                rc, out = r.scan()
                self.assertEqual(rc, 0, out)

    def test_real_program_and_archive_signatures_are_still_refused_with_or_without_a_name(self):
        for name, data in (("a", b"MZ\x90\x00\x03\x00\x00\x00"), ("b", b"BZh91AY&SY\x01\x02"), ("c", b"Rar!\x1a\x07\x00rest"),
                           ("d.bz2", b"BZh91AY&SY"), ("e.exe", b"MZ text only"), ("f", b"\x1f\x8b\x08\x08rest")):
            with self.subTest(name):
                r = self.repo()
                r.write(name, data, "wb")
                r.commit("add")
                self.refused(r, "file #1")

    # --- the 5 MB boundary --------------------------------------------------------------------------------------------------------

    def test_a_file_of_exactly_the_limit_passes_and_one_byte_more_is_refused(self):
        old, pp.MAX_BYTES = pp.MAX_BYTES, 1000
        self.addCleanup(setattr, pp, "MAX_BYTES", old)
        r = self.repo()
        r.write("docs/exact.txt", "a" * 1000)
        r.commit("add")
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)
        r.write("docs/over.txt", "a" * 1001)
        r.commit("add")
        self.refused(r, "is over 5 MB")

    # --- #211: pictures that could carry other data, and padding that is normal ----------------------------------------

    def test_a_picture_carrying_a_text_chunk_is_refused(self):
        for kind, payload in ((b"tEXt", b"Comment\0hello"),
                              (b"zTXt", b"Comment\0\0" + zlib.compress(b"PK\x03\x04 hidden")),
                              (b"iTXt", b"Comment\0\0\0\0\0hello")):
            with self.subTest(kind.decode()):
                r = self.repo()
                r.write("img/a.png", png_with_text(kind, payload), "wb")
                r.commit("add")
                self.refused(r, "not a well-formed one, or has data after its end")

    def test_a_png_with_a_bad_check_value_or_a_chunk_off_the_list_is_refused(self):
        good_crc = _chunk(b"gAMA", b"\0\0\xb1\x8f")
        bad_crc = good_crc[:-1] + bytes([good_crc[-1] ^ 1])
        head = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
        tail = _chunk(b"IDAT", zlib.compress(b"\0\0")) + _chunk(b"IEND", b"")
        bad_idat = _chunk(b"IDAT", zlib.compress(b"\0\0"))
        bad_idat = bad_idat[:-1] + bytes([bad_idat[-1] ^ 1])
        cases = {"bad crc on an allowed chunk": head + bad_crc + tail,
                 "bad crc on IDAT": head + bad_idat + _chunk(b"IEND", b""),
                 "eXIf": png_with_text(b"eXIf", b"MM\0*\0\0\0\x08"),
                 "private chunk": png_with_text(b"prVt", b"secret"),
                 "unknown chunk": png_with_text(b"ZZZZ", b"x"),
                 "chunk longer than the file": head + struct.pack(">I", 999) + b"gAMA" + b"\0" * 16}
        for label, data in cases.items():
            with self.subTest(label):
                r = self.repo()
                r.write("img/a.png", data, "wb")
                r.commit("add")
                self.refused(r, "not a well-formed one, or has data after its end")

    def test_a_chunk_longer_than_the_file_is_stopped_before_its_check_value_is_read(self):
        # Refusing it is not enough to prove the bounds check (the later checks refuse it too), so watch for the CRC being computed.
        head = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0))
        data = head + struct.pack(">I", 4) + b"gAMA" + b"\0" * 4          # says 4, but the 4 check bytes are not there
        crc = mock.Mock(wraps=zlib.crc32)
        with mock.patch.object(ci_scan.zlib, "crc32", crc):
            self.assertFalse(ci_scan._png_ok(data))
        self.assertEqual(crc.call_count, 1, "only the IHDR chunk may be checked; the cut-off one must stop at the bounds check")

    def test_each_png_chunk_type_has_its_own_size_limit(self):
        head = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 3, 0, 0, 0))
        tail = _chunk(b"IDAT", zlib.compress(b"\0\0")) + _chunk(b"IEND", b"")
        wrong = [(b"PLTE", 4), (b"PLTE", 771), (b"tRNS", 257), (b"gAMA", 3), (b"gAMA", 5), (b"cHRM", 31), (b"cHRM", 33),
                 (b"sRGB", 0), (b"sRGB", 2), (b"iCCP", 65537), (b"pHYs", 8), (b"pHYs", 10), (b"bKGD", 0), (b"bKGD", 7)]
        for kind, n in wrong:
            with self.subTest("%s of %d bytes" % (kind.decode(), n)):
                r = self.repo()
                r.write("img/a.png", head + _chunk(kind, b"\0" * n) + tail, "wb")
                r.commit("add")
                self.refused(r, "not a well-formed one, or has data after its end")
        for label, bad in (("IHDR of 12 bytes", _chunk(b"IHDR", b"\0" * 12)), ("IHDR of 14 bytes", _chunk(b"IHDR", b"\0" * 14))):
            with self.subTest(label):
                r = self.repo()
                r.write("img/a.png", b"\x89PNG\r\n\x1a\n" + bad + tail, "wb")
                r.commit("add")
                self.refused(r, "not a well-formed one, or has data after its end")
        with self.subTest("IEND with data"):
            r = self.repo()
            r.write("img/a.png", head + _chunk(b"IDAT", zlib.compress(b"\0\0")) + _chunk(b"IEND", b"\0"), "wb")
            r.commit("add")
            self.refused(r, "not a well-formed one, or has data after its end")

    def test_the_picture_data_chunk_is_held_to_the_file_size_limit(self):
        data = png()
        self.assertTrue(ci_scan._png_ok(data))
        self.assertEqual(ci_scan.PNG_CHUNK_SIZES[b"IDAT"][1], pp.MAX_BYTES)
        with mock.patch.dict(ci_scan.PNG_CHUNK_SIZES, {b"IDAT": (0, 4)}):
            self.assertFalse(ci_scan._png_ok(data))

    def test_a_png_with_every_listed_chunk_passes(self):
        head = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 3, 0, 0, 0))
        extra = b"".join(_chunk(k, b"\0" * n) for k, n in ((b"PLTE", 3), (b"tRNS", 1), (b"gAMA", 4), (b"cHRM", 32), (b"sRGB", 1),
                                                             (b"iCCP", 4), (b"pHYs", 9), (b"bKGD", 1)))
        data = head + extra + _chunk(b"IDAT", zlib.compress(b"\0\0")) + _chunk(b"IEND", b"")
        r = self.repo()
        r.write("img/a.png", data, "wb")
        r.commit("add")
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)

    def test_a_font_with_a_metadata_or_private_block_is_refused(self):
        for magic, name in ((b"wOFF", "a.woff"), (b"wOF2", "a.woff2")):
            for label, data in (("metadata", woff(magic, meta=44)), ("private", woff(magic, priv=44))):
                with self.subTest(name + " " + label):
                    r = self.repo()
                    r.write("img/" + name, data, "wb")
                    r.commit("add")
                    self.refused(r, "not a well-formed one, or has data after its end")

    def test_a_little_padding_at_the_end_of_a_font_or_webp_is_allowed_but_more_is_not(self):
        for name, make in (("a.webp", webp), ("a.woff", woff), ("a.woff2", lambda: woff(b"wOF2"))):
            for pad in range(0, 4):
                with self.subTest("%s pad %d" % (name, pad)):
                    r = self.repo()
                    r.write("img/" + name, make() + b"\0" * pad, "wb")
                    r.commit("add")
                    rc, out = r.scan()
                    self.assertEqual(rc, 0, out)
            with self.subTest("%s pad 4" % name):
                r = self.repo()
                r.write("img/" + name, make() + b"\0" * 4, "wb")
                r.commit("add")
                self.refused(r, "not a well-formed one, or has data after its end")

    def test_padding_that_is_not_zero_bytes_is_still_refused(self):
        r = self.repo()
        r.write("img/a.webp", webp() + b"PK\x03", "wb")
        r.commit("add")
        self.refused(r, "not a well-formed one, or has data after its end")

    def test_a_file_over_the_limit_is_refused_without_being_read(self):
        """#211(e): an over-size file must not be pulled into memory just to be refused."""
        old, pp.MAX_BYTES = pp.MAX_BYTES, 1000
        self.addCleanup(setattr, pp, "MAX_BYTES", old)
        r = self.repo()
        r.write("docs/big.txt", "a" * 4000)
        r.commit("add")
        scan = ci_scan.Scan(r.path, r.base, "HEAD", False)
        scan.load()
        big = [(e, d) for e, d in zip(scan.entries, scan.blobs) if e.path == "docs/big.txt"]
        self.assertEqual(len(big), 1)
        self.assertEqual(big[0][1], b"", "the over-size file was read into memory before being refused")
        self.refused(r, "is over 5 MB")

    def test_a_scan_that_cannot_run_is_not_a_pass(self):
        r = self.repo()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = ci_scan.main(["--repo", r.path, "--base", "0" * 40])
        self.assertEqual(rc, 2)
        self.assertIn("could not run", out.getvalue())


class FeedbackAddressAllowlist(unittest.TestCase):
    """Row 1069: the feedback recipient address is allowed in exactly two files and nowhere else (the narrowest allowlist)."""
    ADDRESS = pp.reveal("nyna.znuba@vaprcgvba42.nv")
    JS, PY = "src/clark/page/src/logic/feedback.js", "tests/test_feedback_tab.py"

    def scan(self, path, text):
        r = Repo()
        self.addCleanup(r.close)
        r.write(path, text)
        r.commit("add")
        return r.scan()

    def test_the_address_is_allowed_in_exactly_the_two_files(self):
        self.assertEqual(pp.FEEDBACK_ADDRESS_PATHS, (self.JS, self.PY))
        for path in (self.JS, self.PY):
            rc, out = self.scan(path, 'ADDRESS = "%s"\n' % self.ADDRESS)
            self.assertEqual(rc, 0, out)

    def test_the_address_is_still_refused_in_any_other_file(self):
        for path in ("src/clark/page/src/logic/other.js", "tests/test_other.py", "README2.md", "docs/a.md", "feedback.js",
                     # mutation hunt on row 1069: the contact-address files and the sibling tests must not borrow the feedback allowance
                     "README.md", "LICENSE", "SECURITY.md", "docs/public/README.md", "tests/test_hostile_feedback.py"):
            rc, out = self.scan(path, 'ADDRESS = "%s"\n' % self.ADDRESS)
            self.assertEqual(rc, 1, path + out)
            self.assertIn("a person's name", out)

    def test_another_address_with_the_same_name_or_domain_is_refused_in_those_files(self):
        local, domain = self.ADDRESS.split("@")
        for path in (self.JS, self.PY):
            for other in (local + "@example.com", "x" + local + "@" + domain, local + "@" + domain + ".evil.io", local + "@" + domain + "x"):
                rc, out = self.scan(path, 'ADDRESS = "%s"\n' % other)
                self.assertEqual(rc, 1, path + other)

    def test_a_second_name_beside_the_address_is_refused_in_those_files(self):
        rc, out = self.scan(self.JS, 'A = "%s"\n// %s\n' % (self.ADDRESS, LISTED))
        self.assertEqual(rc, 1, out)
        rc, out = self.scan(self.JS, 'A = "%s"\nB = "%s"\n' % (self.ADDRESS, self.ADDRESS.split("@")[0]))
        self.assertEqual(rc, 1, out)


class PinnedPublicFiles(unittest.TestCase):
    """Issue 722: the three files of the folder 'meet clark' are the only PDFs (and the only files in that folder) let through,
    and only byte for byte. The tests use tiny fake files and a fake table (the seam is ci_scan.ALLOWED_PUBLIC_FILES); the real
    table is checked for its shape only."""
    PDF = b"%PDF-1.4\n1 0 obj\n<</Title (fake)>>\nendobj\n/La" b"ng (en-GB)\n%%EOF\n"
    PNG = png()
    A, B, C = "meet clark/one.pdf", "meet clark/two.pdf", "meet clark/three.png"

    def table(self, extra=None):
        files = {self.A: self.PDF, self.B: self.PDF + b"2", self.C: self.PNG}
        files.update(extra or {})
        return {k: (ci_scan.hashlib.sha256(v).hexdigest(), len(v)) for k, v in files.items()}

    def put(self, files, table=None, fork=False):
        r = Repo()
        self.addCleanup(r.close)
        for name, data in files.items():
            r.write(name, data, "wb")
        r.commit("add")
        with mock.patch.object(ci_scan, "ALLOWED_PUBLIC_FILES", table if table is not None else self.table()):
            return r, r.scan(fork)

    def good(self):
        return {self.A: self.PDF, self.B: self.PDF + b"2", self.C: self.PNG}

    def refused(self, files, needle, table=None):
        r, (rc, out) = self.put(files, table)
        self.assertEqual(rc, 1, out)
        self.assertIn(needle, out)
        return out

    def test_the_real_table_has_exactly_three_well_formed_pins(self):
        table = ci_scan.ALLOWED_PUBLIC_FILES
        self.assertEqual(len(table), 3)
        self.assertEqual(sorted(table), ["meet clark/clark-getting-started.pdf", "meet clark/clark-overview.pdf",
                                         "meet clark/clark-overview.png"])
        for path, (sha, size) in table.items():
            self.assertTrue(path.startswith("meet clark/") and path.count("/") == 1, path)
            self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", sha), path)
            self.assertIs(type(size), int, path)
            self.assertTrue(0 < size <= pp.MAX_BYTES, path)

    def test_the_next_pins_are_well_formed_and_each_real_file_is_its_current_or_its_next_pin(self):
        self.assertTrue(set(ci_scan.NEXT_PUBLIC_FILES) <= set(ci_scan.ALLOWED_PUBLIC_FILES))   # empty once the files are swapped
        for path, (sha, size) in ci_scan.NEXT_PUBLIC_FILES.items():
            self.assertTrue(re.fullmatch(r"[0-9a-f]{64}", sha), path)
            self.assertTrue(type(size) is int and 0 < size <= pp.MAX_BYTES, path)
        for path in ci_scan.ALLOWED_PUBLIC_FILES:
            data = (ROOT / path).read_bytes()
            have = (ci_scan.hashlib.sha256(data).hexdigest(), len(data))
            self.assertIn(have, (ci_scan.ALLOWED_PUBLIC_FILES[path], ci_scan.NEXT_PUBLIC_FILES.get(path)), path)
            altered = bytearray(data)
            altered[len(altered) // 2] ^= 1
            r = Repo()
            self.addCleanup(r.close)
            r.write(path, bytes(altered), "wb")
            r.commit("add")
            rc, out = r.scan()
            self.assertEqual(rc, 1, out)
            self.assertIn("is in the folder 'meet clark'", out)

    def test_a_file_that_equals_the_next_pin_passes_and_an_altered_byte_of_it_is_refused(self):
        nxt = {self.A: self.PDF + b"N", self.B: self.PDF + b"2N", self.C: self.PNG}
        cur = self.table()
        nxt_table = {k: (ci_scan.hashlib.sha256(v).hexdigest(), len(v)) for k, v in nxt.items()}
        with mock.patch.object(ci_scan, "NEXT_PUBLIC_FILES", nxt_table):
            r, (rc, out) = self.put(nxt, cur)
            self.assertEqual(rc, 0, out)
            bad = dict(nxt)
            bad[self.A] = self.PDF + b"M"
            r, (rc, out) = self.put(bad, cur)
            self.assertEqual(rc, 1, out)
            self.assertIn("is in the folder 'meet clark'", out)

    def test_the_real_table_refuses_a_pdf_at_a_real_path_with_other_bytes(self):
        r = Repo()
        self.addCleanup(r.close)
        r.write("meet clark/clark-overview.pdf", self.PDF, "wb")
        r.commit("add")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertIn("is a PDF", out)

    def test_the_pinned_files_pass(self):
        r, (rc, out) = self.put(self.good())
        self.assertEqual((rc, out.count("REFUSED")), (0, 0), out)

    def test_the_pdf_language_key_is_the_only_listed_word_allowance(self):
        key = ci_scan.PDF_LANG_KEY.decode()
        self.assertEqual(pp.guard_kinds("", self.PDF), set())      # the key was a hit only while a team alias was a listed word (owner ruling 05-12)
        self.assertEqual(pp.guard_kinds("", self.PDF.replace(ci_scan.PDF_LANG_KEY, b"")), set())
        self.assertEqual(key, "/La" + "ng (en-GB)")

    def test_one_changed_byte_is_refused(self):
        for name in (self.A, self.C):
            with self.subTest(name):
                files = self.good()
                files[name] = files[name][:-1] + b"X" if name == self.A else files[name][:-1] + b"\0"
                out = self.refused(files, "which holds only its listed files")
                if name == self.A:
                    self.assertIn("is a PDF", out)

    def test_a_longer_file_with_the_same_start_is_refused(self):
        files = self.good()
        files[self.A] += b"\n"
        self.refused(files, "which holds only its listed files")

    def test_a_fourth_file_in_the_folder_is_refused(self):
        for extra in ("meet clark/four.md", "meet clark/four.pdf", "meet clark/sub/four.txt", "meet clark/.hidden"):
            with self.subTest(extra):
                files = self.good()
                files[extra] = b"hello\n"
                out = self.refused(files, "which holds only its listed files")
                self.assertEqual(out.count("which holds only"), 1, out)

    def test_a_renamed_file_is_refused(self):
        files = self.good()
        files["meet clark/renamed.pdf"] = files.pop(self.A)
        self.refused(files, "meet clark/renamed.pdf) is in the folder")

    def test_a_pinned_file_at_another_path_is_refused(self):
        for path in ("docs/one.pdf", "one.pdf", "meet-clark/one.pdf", "meet  clark/one.pdf", "meet clark /one.pdf"):
            with self.subTest(path):
                self.refused({path: self.PDF}, "is a PDF")

    def test_the_letter_case_of_the_folder_must_match(self):
        for path in ("Meet Clark/one.pdf", "MEET CLARK/one.pdf", "meet clark/ONE.PDF", "Meet clark/other.md"):
            with self.subTest(path):
                self.refused({path: self.PDF}, "is in the folder 'meet clark'")

    def test_the_folder_name_as_a_file_is_refused(self):
        for name in ("meet clark", "Meet Clark"):
            with self.subTest(name):
                self.refused({name: b"text\n"}, "is in the folder 'meet clark'")

    def test_a_link_at_a_pinned_path_is_refused(self):
        r = Repo()
        self.addCleanup(r.close)
        os.makedirs(os.path.join(r.path, "meet clark"))
        os.symlink("/etc/hosts", os.path.join(r.path, self.A))
        r.commit("add")
        with mock.patch.object(ci_scan, "ALLOWED_PUBLIC_FILES", self.table()):
            rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertIn("is a link or submodule", out)
        self.assertIn("is in the folder 'meet clark'", out)

    def test_the_executable_bit_is_refused(self):
        r = Repo()
        self.addCleanup(r.close)
        for name, data in self.good().items():
            r.write(name, data, "wb")
        os.chmod(os.path.join(r.path, self.A), 0o755)
        r.commit("add")
        with mock.patch.object(ci_scan, "ALLOWED_PUBLIC_FILES", self.table()):
            rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertIn("is in the folder 'meet clark'", out)

    def test_a_pinned_file_is_still_read_for_secrets_and_listed_words(self):
        for kind, evil, needle in (("secret", b"\n" + SECRET.encode() + b"\n", "file #1: "), ("name", b"\n" + LISTED.encode() + b" wrote this\n",
                                                                                                  "a person's name")):
            with self.subTest(kind):
                bad = self.PDF + evil               # a file whose OWN pin is this exact content: only the content scans can stop it
                files = {self.A: bad}
                out = self.refused(files, needle, self.table({self.A: bad}))
                self.assertNotIn(LISTED, out)
                self.assertNotIn(SECRET, out)
                self.assertNotIn("holds only its listed files", out)
                self.assertNotIn("is a PDF", out)

    def test_a_pinned_picture_is_still_checked_for_its_shape(self):
        bad = png_with_text()
        files = {self.C: bad}
        out = self.refused(files, "not a well-formed one", self.table({self.C: bad}))
        self.assertNotIn("holds only its listed files", out)

    def test_a_pinned_file_over_the_size_limit_is_refused(self):
        big = self.PDF + b"a" * 64
        with mock.patch.object(pp, "MAX_BYTES", 40):
            self.refused({self.A: big}, "is over 5 MB", self.table({self.A: big}))

    def test_a_pinned_file_at_a_path_that_holds_a_listed_word_is_refused(self):
        path = "meet clark/" + LISTED.lower() + ".pdf"
        self.refused({path: self.PDF}, "a listed word in its path", self.table({path: self.PDF}))

    def test_a_table_entry_does_not_let_a_second_copy_through(self):
        files = self.good()
        files["meet clark/copy.pdf"] = files[self.A]               # same bytes as a pinned file, another path
        self.refused(files, "copy.pdf) is in the folder")


class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = WORKFLOW.read_text(encoding="utf-8")
        cls.raw = raw
        cls.text = "\n".join(re.sub(r"\s+#\s.*$", "", ln) for ln in raw.splitlines() if not ln.lstrip().startswith("#"))

    def test_safety_rules(self):
        self.assertIn("pull_request:", self.text)
        for word in ("pull_request_target", "workflow_run", "secrets.", "secrets:", "write", "self-hosted", "ubuntu-latest"):
            self.assertNotIn(word, self.text, word)
        self.assertRegex(self.text, r"(?m)^permissions:\n  contents: read\n")
        self.assertEqual(self.text.count("permissions:"), 1)
        self.assertEqual(self.text.count("persist-credentials: false"), self.text.count("actions/checkout@"))
        self.assertIn("cancel-in-progress: ${{ github.event_name == 'pull_request' }}", self.text)
        self.assertRegex(self.text, r"timeout-minutes: \d+")

    def test_every_action_is_pinned_with_its_tag_in_a_comment(self):
        lines = [ln for ln in self.raw.splitlines() if re.match(r"^\s*-?\s*uses:", ln)]
        self.assertGreaterEqual(len(lines), 3)
        for ln in lines:
            self.assertRegex(ln, r"@[0-9a-f]{40} # v\d+", ln)

    def test_it_is_off_until_the_variable_is_set_and_runs_the_base_branchs_scan(self):
        self.assertIn("if: vars.CLARK_PUBLIC_SCAN == 'true'", self.text)
        self.assertIn("path: trusted", self.text)
        self.assertIn("github.event.pull_request.base.sha", self.text)
        self.assertIn('python3 -I "$SCAN" --repo pr', self.text)

    def expression(self, key):
        return re.search(r"^\s*%s: \$\{\{ (.+?) \}\}\s*$" % key, self.text, re.M).group(1)

    def evaluate(self, expr, **values):
        """The workflow's own `a && b || c` expression, run on made-up values (None for a missing one)."""
        names = {"github.event_name": "event", "github.event.pull_request.head.repo.full_name": "head_repo",
                 "github.repository": "repo"}
        for dotted in sorted(names, key=len, reverse=True):
            expr = expr.replace(dotted, names[dotted])
        expr = expr.replace("&&", " and ").replace("||", " or ")
        return eval(expr, {"__builtins__": {}}, dict({"event": None, "head_repo": None, "repo": "o/clark"}, **values))

    def test_only_a_pull_request_from_another_repository_is_a_fork(self):
        expr = self.expression("CI_SCAN_FORK")
        self.assertEqual(self.evaluate(expr, event="push"), "")
        self.assertEqual(self.evaluate(expr, event="pull_request", head_repo="o/clark"), "")
        self.assertEqual(self.evaluate(expr, event="pull_request", head_repo="x/clark"), "1")
        self.assertEqual(self.evaluate(expr, event="pull_request", head_repo=None), "1")      # a deleted fork is still a fork

    def test_only_a_pull_request_run_is_ever_cancelled_by_a_newer_one(self):
        expr = self.expression("cancel-in-progress")
        self.assertIs(self.evaluate(expr, event="push"), False)
        self.assertIs(self.evaluate(expr, event="pull_request"), True)
        self.assertRegex(self.text, r"group: scan-\$\{\{ github\.event\.pull_request\.number \|\| github\.sha \}\}")

    def test_the_python_version_is_pinned(self):
        """#211(c): "3.x" would change the scan's own behaviour on the day a new Python ships."""
        version = re.search(r'python-version: "([^"]+)"', self.text).group(1)
        self.assertNotIn("x", version, "pin the version, do not track the newest")
        self.assertRegex(version, r"^3\.\d+(\.\d+)?$")

    def test_a_pull_request_is_scanned_at_its_own_head_from_where_it_left_the_base(self):
        self.assertIn("PR_HEAD: ${{ github.event.pull_request.head.sha || '' }}", self.text)
        self.assertIn('HEAD_SHA="${PR_HEAD:-HEAD}"', self.text)
        self.assertIn('git -C pr merge-base "$BASE" "$PR_HEAD"', self.text)
        self.assertIn('--base "$BASE" --head "$HEAD_SHA"', self.text)
        self.assertNotIn("--head HEAD", self.text)

    def test_the_header_says_what_the_scan_does_not_stop(self):
        head = self.raw.split("\nname: Scan", 1)[0]
        self.assertNotIn("cannot weaken", head)
        self.assertIn(".github/**", head)
        self.assertIn("maintainer's review", head)
        self.assertRegex(head, r"SKIPPED.*required check")

    def test_a_base_branch_without_the_scan_stops_and_never_runs_the_pull_requests_own_copy(self):
        script = self.raw.split("        run: |\n", 1)[1]
        script = "\n".join(ln[10:] for ln in script.splitlines() if ln.startswith(" " * 10))
        with tempfile.TemporaryDirectory() as tmp:
            trap = Path(tmp, "pr", "dev", "tools", "ci_scan.py")
            trap.parent.mkdir(parents=True)
            trap.write_text("print('RAN THE PULL REQUEST COPY')\n", encoding="utf-8")
            done = subprocess.run(["bash", "-c", script], cwd=tmp, env=dict(os.environ, BASE="1" * 40, CI_SCAN_FORK=""),
                                  capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("RAN THE PULL REQUEST COPY", done.stdout + done.stderr)
        self.assertIn("no scan program", done.stdout)

    def test_codeowners_names_an_owner_for_every_file_the_scan_protects(self):
        owned = {}
        for ln in (ROOT / ".github" / "CODEOWNERS").read_text(encoding="utf-8").splitlines():
            if ln.strip() and not ln.startswith("#"):
                path, *owners = ln.split()
                owned[path] = owners
        for path in ci_scan.PROTECTED:
            with self.subTest(path):
                self.assertTrue(owned.get("/" + path), "%s has no owner in .github/CODEOWNERS" % path)

    def test_the_workflow_passes_the_scan_s_own_rules(self):
        r = Repo()
        self.addCleanup(r.close)
        r.write(".github/workflows/scan.yml", self.raw)
        r.commit("add")
        rc, out = r.scan(fork=False)
        self.assertEqual(rc, 0, out)


class VendoredPdfLibrary(unittest.TestCase):
    """#891: the vendored pypdf is third-party code. Four of its files hold listed words (its authors, its licence, a glyph table), so
    the listed-word scan skips the CONTENT of exactly those files, each only at its own path AND with its own SHA-256 (a pin table).
    Anything else under vendor/pypdf/ is scanned in full, and every other rule (secrets, size, links, programs, archives, the path
    itself, the executable bit) still applies to the pinned files too."""
    FOLDER = "vendor/pypdf/"
    PINNED = ("vendor/pypdf/LICENSE", "vendor/pypdf/pagerange.py")      # the glyph-table and constants pins were for a team alias, no longer listed (owner ruling 05-12)

    def refused_one(self, name, data, needle, mode="w"):
        r = Repo()
        self.addCleanup(r.close)
        r.write(name, data, mode)
        r.commit("add")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertIn(needle, out)
        self.assertNotIn(LISTED, out)

    def test_the_pin_table_is_four_exact_paths_with_sha256_digests_and_no_folder_rule(self):
        self.assertFalse(hasattr(ci_scan, "VENDORED_THIRD_PARTY"), "no folder allowance any more")
        self.assertEqual(sorted(ci_scan.VENDORED_PINS), sorted(self.PINNED))
        for digest in ci_scan.VENDORED_PINS.values():
            self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_a_pin_skips_only_the_exact_bytes_at_the_exact_path_in_a_plain_file(self):
        data = ("# %s\n" % LISTED).encode()
        path = self.PINNED[0]
        pins = {path: hashlib.sha256(data).hexdigest()}
        with mock.patch.object(ci_scan, "VENDORED_PINS", pins):
            self.assertTrue(ci_scan.vendored("100644", path, data))
            self.assertFalse(ci_scan.vendored("100755", path, data), "executable: no allowance")
            self.assertFalse(ci_scan.vendored("100644", path, data + b"\n"), "a changed byte: no allowance")
            self.assertFalse(ci_scan.vendored("100644", "vendor/pypdf/copy.py", data), "another path: no allowance")

    def real(self, path):
        return (ROOT / path).read_bytes()

    def test_the_allowance_is_four_pins_and_not_a_folder(self):
        self.assertFalse(hasattr(ci_scan, "VENDORED_THIRD_PARTY"), "no folder allowance any more")
        self.assertEqual(sorted(ci_scan.VENDORED_PINS), sorted(self.PINNED))
        for path, digest in ci_scan.VENDORED_PINS.items():
            with self.subTest(path):
                self.assertRegex(digest, r"^[0-9a-f]{64}$")
                self.assertEqual(hashlib.sha256(self.real(path)).hexdigest(), digest)

    def test_each_pin_is_needed_and_the_real_files_pass_at_their_paths(self):
        for path in self.PINNED:
            with self.subTest(path):
                self.assertTrue(pp.guard_findings([pp.Entry(1, "100644", "0" * 40, 1, "x.py")], [self.real(path)]), "the pin exists because the scan hits it")
        r = Repo()
        self.addCleanup(r.close)
        for path in self.PINNED:
            r.write(path, self.real(path), "wb")
        r.commit("add")
        rc, out = r.scan()
        self.assertEqual((rc, out.count("REFUSED")), (0, 0), out)

    def test_a_changed_byte_in_a_pinned_file_is_refused(self):
        for path in self.PINNED:
            for label, data in (("appended", self.real(path) + b"\n"), ("edited", self.real(path).replace(b"a", b"b", 1))):
                with self.subTest("%s %s" % (path, label)):
                    self.refused_one(path, data, "a person's name", "wb")

    def test_an_unpinned_file_with_a_listed_word_inside_the_folder_is_refused(self):
        for name in ("vendor/pypdf/other.py", "vendor/pypdf/_codecs/glyphs.py", "vendor/pypdf/_encryption.py", "vendor/pypdf/VENDORED.md"):
            with self.subTest(name):
                self.refused_one(name, "# %s\n" % LISTED, "a person's name")

    def test_a_pinned_file_at_another_path_is_refused(self):
        for path in self.PINNED:
            for other in ("vendor/pypdf/copy.py", "vendor/other/" + path.rsplit("/", 1)[-1], "src/clark/" + path.rsplit("/", 1)[-1],
                          "Vendor/pypdf/" + path.rsplit("/", 1)[-1], path + ".txt"):
                with self.subTest("%s at %s" % (path, other)):
                    self.refused_one(other, self.real(path), "a person's name", "wb")

    def test_the_same_word_anywhere_else_is_still_refused(self):
        for name in ("vendor/other/a.py", "vendor/pypdf2/a.py", "vendor/pypdf.py", "vendor/a.py", "Vendor/pypdf/a.py",
                     "VENDOR/PYPDF/a.py", "src/vendor/pypdf/a.py", "vendor/typing_extensions.py",
                     "vendor/licenses/pypdf-1-LICENSE.txt", "vendor/pypdf\u200b/a.py"):
            with self.subTest(name):
                self.refused_one(name, "# %s\n" % LISTED, "a person's name")

    def test_a_pinned_file_that_is_executable_gets_no_allowance(self):
        for path in self.PINNED:
            with self.subTest(path):
                r = Repo()
                self.addCleanup(r.close)
                r.write(path, self.real(path), "wb")
                os.chmod(os.path.join(r.path, *path.split("/")), 0o755)
                r.commit("add")
                rc, out = r.scan()
                self.assertEqual(rc, 1, out)
                self.assertIn("a person's name", out)

    def test_a_listed_word_in_a_path_inside_the_folder_is_still_refused(self):
        self.refused_one(self.FOLDER + "%s.py" % LISTED, "ok\n", "a listed word in its path")

    def test_a_secret_inside_the_folder_is_still_refused(self):
        self.refused_one(self.FOLDER + "a.py", 'token = "%s"\n' % SECRET, "a GitHub token")

    def test_an_archive_program_or_pdf_inside_the_folder_is_still_refused(self):
        for name, data in (("a.zip", b"PK\x03\x04rest"), ("b.dat", b"ab\x00cd"), ("c", b"\x7fELF\x00"), ("d.pdf", b"%PDF-1.4\n")):
            with self.subTest(name):
                self.refused_one(self.FOLDER + name, data, "file #1", "wb")

    def test_a_link_inside_the_folder_is_still_refused(self):
        r = Repo()
        self.addCleanup(r.close)
        os.makedirs(os.path.join(r.path, "vendor", "pypdf"))
        os.symlink("/etc/hosts", os.path.join(r.path, "vendor", "pypdf", "link.py"))
        r.commit("add")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertIn("is a link or submodule", out)

    def test_a_file_over_the_limit_inside_the_folder_is_still_refused(self):
        r = Repo()
        self.addCleanup(r.close)
        r.write(self.FOLDER + "big.py", "a" * 2000)
        r.commit("add")
        old, pp.MAX_BYTES = pp.MAX_BYTES, 1000
        try:
            rc, out = r.scan()
        finally:
            pp.MAX_BYTES = old
        self.assertEqual(rc, 1, out)
        self.assertIn("is over 5 MB", out)

    def test_a_listed_word_in_a_commit_message_is_still_refused_for_a_vendoring_change(self):
        r = Repo()
        self.addCleanup(r.close)
        r.write(self.FOLDER + "a.py", "x = 1\n")
        r.commit("by %s" % LISTED)
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertIn("a listed word in a name, an address or a message", out)

    def test_the_folder_is_in_the_download_list_and_nothing_wider(self):
        from clark import release_files
        self.assertIn("vendor/pypdf/", release_files.SHARED)
        self.assertIn("vendor/typing_extensions.py", release_files.SHARED)
        self.assertEqual([s for s in release_files.SHARED if s.startswith("vendor/") and s != "vendor/" and "pypdf" in s],
                         ["vendor/pypdf/"])


class AddedLinesOnly(unittest.TestCase):
    """The listed-words check reads only the lines a change ADDS: an old hit on the base, a removed line or a context line
    never counts; an added line, a new file and a moved file's added lines do. (owner ruling 27-11 ~22:50.)"""
    OLD = "old line %s here\nplain\n" % LISTED

    def repo(self, files=None):
        r = Repo(files or {"src/old.py": self.OLD})
        self.addCleanup(r.close)
        return r

    CAPPED = "system/prototype/help.js"
    TEMPLATE = pp.reveal("Fpbgg")                   # a real listed name (stand-in), built here so this file does not carry it

    def capped(self):
        """The per-file count mechanism, empty in the tool now: one use of a real listed name (stand-in) allowed in one path."""
        patch = mock.patch.dict(pp.GUARD_ALLOWED, {self.CAPPED: ({self.TEMPLATE: 1}, "stand-in for the mechanism")})
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_capped_table_is_empty_in_the_tool(self):
        self.assertEqual(pp.GUARD_ALLOWED, {})
        self.assertEqual(pp.TEMPLATE_NAME_PATHS, {})

    def test_second_use_in_capped_file_still_fails(self):
        self.capped()
        r = self.repo({self.CAPPED: "a %s b\n" % self.TEMPLATE})
        r.write(self.CAPPED, "a %s b\nc %s d\n" % (self.TEMPLATE, self.TEMPLATE))
        r.commit("second use")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertNotIn(self.TEMPLATE, out)

    def test_capped_file_with_its_one_use_and_another_changed_line_passes(self):
        self.capped()
        r = self.repo({self.CAPPED: "a %s b\nplain\n" % self.TEMPLATE})
        r.write(self.CAPPED, "a %s b\nplain changed\n" % self.TEMPLATE)
        r.commit("edit")
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)

    def test_a_path_that_only_starts_like_a_capped_one_is_not_capped(self):
        self.capped()
        for path in (self.CAPPED + ".orig", "a/other/help.js"):
            with self.subTest(path=path):
                r = self.repo({path: "a %s b\nplain\n" % self.TEMPLATE})
                r.write(path, "a %s b\nplain\nnew clean\n" % self.TEMPLATE)
                r.commit("edit")
                rc, out = r.scan()
                self.assertEqual(rc, 0, out)

    def test_a_pure_move_of_a_capped_file_to_another_path_is_refused(self):
        self.capped()
        r = self.repo({self.CAPPED: "a %s b\nplain\n" % self.TEMPLATE})
        Path(r.path, "src").mkdir()
        r.git("mv", self.CAPPED, "src/moved.js")
        r.commit("move")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertNotIn(self.TEMPLATE, out)

    def test_a_pure_move_of_an_uncapped_file_with_an_old_hit_still_passes(self):
        r = self.repo({"src/other.js": "a %s b\nplain\n" % self.TEMPLATE})
        r.git("mv", "src/other.js", "src/moved.js")
        r.commit("move")
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)

    def vendored_repo(self):
        src = (ROOT / "vendor/pypdf/LICENSE").read_bytes()
        r = self.repo({})
        r.write("vendor/pypdf/LICENSE", src, "wb")
        r.commit("vendor")
        r.base = r.git("rev-parse", "HEAD").strip()
        return r, src

    def test_an_edited_pinned_vendored_file_with_a_clean_added_line_is_read_whole_and_refused(self):
        r, src = self.vendored_repo()
        r.write("vendor/pypdf/LICENSE", src + b"\nclean line\n", "wb")
        r.commit("edit")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)

    def test_a_pinned_vendored_file_moved_to_another_path_is_refused(self):
        r, src = self.vendored_repo()
        r.git("mv", "vendor/pypdf/LICENSE", "vendor/pypdf/LICENSE2")
        r.commit("move")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)

    def test_non_capped_file_with_old_hit_and_unrelated_added_line_passes(self):
        r = self.repo({"src/other.js": "a %s b\nx\n" % self.TEMPLATE})
        r.write("src/other.js", "a %s b\nx\ny\n" % self.TEMPLATE)
        r.commit("edit")
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)

    def test_an_old_word_on_the_base_with_an_added_clean_line_passes(self):
        r = self.repo()
        r.write("src/old.py", self.OLD + "a new clean line\n")
        r.commit("edit")
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)
        self.assertNotIn("REFUSED", out)

    def test_an_added_line_with_a_word_is_refused_and_not_printed(self):
        r = self.repo()
        r.write("src/old.py", self.OLD + "thanks %s\n" % LISTED)
        r.commit("edit")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertIn("file #1: a person's name", out)
        self.assertNotIn(LISTED, out)
        self.assertNotIn(LISTED.lower(), out)

    def test_a_new_file_with_a_word_is_refused(self):
        r = self.repo()
        r.write("src/new.py", "x = 1\n# %s\n" % LISTED)
        r.commit("add")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertIn("a person's name", out)
        self.assertNotIn(LISTED, out)

    def test_a_removed_line_with_a_word_passes(self):
        r = self.repo()
        r.write("src/old.py", "plain\n")
        r.commit("remove the word")
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)

    def test_a_moved_file_counts_only_its_added_lines(self):
        r = self.repo()
        r.git("mv", "src/old.py", "src/moved.py")
        r.commit("move")
        self.assertEqual(r.scan()[0], 0)
        r = self.repo()
        r.git("mv", "src/old.py", "src/moved.py")
        r.write("src/moved.py", self.OLD + "more %s\n" % LISTED)
        r.commit("move and add")
        self.assertEqual(r.scan()[0], 1)

    def test_a_changed_line_that_keeps_the_word_counts_as_added(self):
        r = self.repo()
        r.write("src/old.py", self.OLD.replace("old line", "newer line"))
        r.commit("edit the line")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)

    def test_a_word_only_in_the_second_hunk_is_refused(self):
        base = "".join("line %d\n" % i for i in range(30))
        r = self.repo({"src/old.py": base})
        r.write("src/old.py", base.replace("line 2\n", "line 2 clean\n").replace("line 25\n", "line 25 %s\n" % LISTED))
        r.commit("two hunks, the word in the second only")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)

    def test_a_word_at_the_very_start_of_an_added_line_is_refused(self):
        r = self.repo()
        r.write("src/old.py", self.OLD + "%s starts the line\n" % LISTED)
        r.commit("word first on the added line")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)

    def test_an_added_line_that_itself_starts_with_a_plus_is_refused(self):
        r = self.repo()
        r.write("src/old.py", self.OLD + "+%s\n" % LISTED)
        r.commit("added line whose text starts with a plus")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)

    def test_a_whitespace_only_change_to_a_line_with_the_word_counts_as_added(self):
        r = self.repo()
        r.write("src/old.py", "    " + self.OLD)
        r.commit("re-indent the line that holds the word")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)

    def test_a_utf16_file_with_nuls_is_still_read_whole(self):
        r = self.repo()
        r.write("u.txt", ("%s here\n" % LISTED).encode("utf-16"), "wb")
        r.commit("utf16 base")
        r.base = r.git("rev-parse", "HEAD").strip()
        r.write("u.txt", ("%s here\nmore\n" % LISTED).encode("utf-16"), "wb")
        r.commit("edit")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertIn("a person's name", out)

    def test_an_edited_file_that_starts_with_pk_is_read_whole(self):
        r = self.repo({"z.dat": "PK zip-like start\nold line %s here\n" % LISTED})
        r.write("z.dat", "PK zip-like start\nold line %s here\nmore\n" % LISTED)
        r.commit("edit")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertIn("a person's name", out)

    def test_a_rename_after_another_changed_file_still_counts_its_added_lines(self):
        r = self.repo({"a.py": "a\n", "src/old.py": self.OLD})
        r.write("a.py", "a\nb\n")
        r.git("mv", "src/old.py", "src/z.py")
        r.write("src/z.py", self.OLD + "more %s\n" % LISTED)
        r.commit("edit one file, move and add in another")
        self.assertEqual(r.scan()[0], 1)
        r = self.repo({"a.py": "a\n", "src/old.py": self.OLD})
        r.write("a.py", "a\nb\n")
        r.git("mv", "src/old.py", "src/z.py")
        r.commit("edit one file, plain move of another")
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)

    def test_a_rename_before_another_changed_file_keeps_that_files_old_sha(self):
        r = self.repo({"src/old.py": self.OLD, "zz.py": self.OLD})
        r.git("mv", "src/old.py", "src/z.py")
        r.write("zz.py", self.OLD + "clean\n")
        r.commit("move one file, edit a file sorted after it: its old hit is not an added line")
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)

    def added_text(self, r, path):
        s = ci_scan.Scan(r.path, r.base, "HEAD", False)
        s.load()
        return [s.added(e, d) for e, d in zip(s.entries, s.blobs) if e.path == path][0]

    def test_the_added_text_is_exactly_the_added_lines_without_the_plus_and_the_diff_header(self):
        r = self.repo()
        r.write("src/old.py", "head\n" + self.OLD + "+plus start\nlast\n")
        r.commit("add three lines, one starting with a plus")
        self.assertEqual(self.added_text(r, "src/old.py"), b"head\n+plus start\nlast")

    def test_a_diff_header_line_is_not_added_text(self):
        r = self.repo()
        r.write("src/old.py", self.OLD + "x\n")
        r.commit("edit")
        text = self.added_text(r, "src/old.py")
        self.assertEqual(text, b"x")
        self.assertNotIn(b"+++", text)

    def test_a_textconv_driver_does_not_hide_an_added_line(self):
        r = self.repo({".gitattributes": "* diff=hide\n", "src/old.py": self.OLD})
        r.git("config", "diff.hide.textconv", "echo clean")        # every version converts to the same text: a converted diff is empty
        r.write("src/old.py", self.OLD + "thanks %s\n" % LISTED)
        r.commit("edit")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)

    def test_an_external_diff_program_does_not_hide_an_added_line(self):
        r = self.repo()
        r.write("src/old.py", self.OLD + "thanks %s\n" % LISTED)
        r.commit("edit")
        with mock.patch.dict(os.environ, {"GIT_EXTERNAL_DIFF": "true"}):      # prints nothing: an external diff is empty
            rc, out = r.scan()
        self.assertEqual(rc, 1, out)

    def test_a_file_that_held_a_nul_on_the_base_is_read_by_its_added_lines(self):
        r = self.repo({"src/old.py": b"a\0b\n".decode()})
        r.write("src/old.py", "a\nthanks %s\n" % LISTED)
        r.commit("the base blob has a NUL, the new one has none: git would call the diff binary without --text")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)

    def test_a_word_split_across_two_added_lines_is_not_formed(self):
        r = self.repo()
        r.write("src/old.py", self.OLD + LISTED[:2] + "\n" + LISTED[2:] + "\n")
        r.commit("two added lines that only joined would spell the word")
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)

    PHRASE = pp.reveal("pernvgr cyna")              # a listed phrase with a space in it, built here so this file does not carry it

    def test_a_space_phrase_on_one_added_line_is_refused(self):
        r = self.repo()
        r.write("src/old.py", self.OLD + "see %s\n" % self.PHRASE)
        r.commit("edit")
        self.assertEqual(r.scan()[0], 1)

    def test_a_space_phrase_split_across_two_added_lines_is_refused(self):
        a, b = self.PHRASE.split(" ")
        r = self.repo()
        r.write("src/old.py", self.OLD + a + "\n" + b + "\n")
        r.commit("the phrase's words on two added lines: the line join counts as its space")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)

    def test_a_phrase_split_across_a_context_line_and_an_added_line_is_NOT_covered(self):
        """Known limit of added-lines-only: the old half is not read, so the phrase is not formed. Pinned so a change is seen."""
        a, b = self.PHRASE.split(" ")
        r = self.repo({"src/old.py": "x %s\nplain\n" % a})
        r.write("src/old.py", "x %s\n%s\nplain\n" % (a, b))
        r.commit("edit")
        self.assertEqual(r.scan()[0], 0)

    def test_a_moved_file_is_found_when_the_user_config_turns_rename_detection_off(self):
        r = self.repo()
        r.git("config", "diff.renames", "false")
        r.git("mv", "src/old.py", "src/moved.py")
        r.commit("move")
        rc, out = r.scan()
        self.assertEqual(rc, 0, out)

    def test_a_copied_file_is_a_new_file_and_read_whole(self):
        r = self.repo()
        r.write("src/copy.py", self.OLD)
        r.commit("copy")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)

    def test_an_edited_vendored_path_file_counts_its_added_lines(self):
        r = self.repo({"vendor/pypdf/LICENSE": "x\n"})
        r.write("vendor/pypdf/LICENSE", "x\nthanks %s\n" % LISTED)
        r.commit("edit")
        self.assertEqual(r.scan()[0], 1)

    def test_a_listed_word_in_the_message_is_still_refused_when_the_file_is_untouched(self):
        r = self.repo()
        r.write("src/old.py", self.OLD + "clean\n")
        r.commit("thanks to %s" % LISTED)
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertIn("listed word in a name, an address or a message", out)
        self.assertNotIn(LISTED, out)

    def test_a_listed_word_in_the_path_of_an_edited_file_is_still_refused(self):
        r = self.repo({"docs/%s.md" % LISTED: "a\n"})
        r.write("docs/%s.md" % LISTED, "a\nb\n")
        r.commit("edit")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertIn("a listed word in its path", out)


    def test_a_failed_added_lines_diff_is_never_a_pass(self):
        """The -U0 diff that finds a changed file's added lines fails: the scan must not run (exit 2), never read no lines and pass."""
        r = self.repo()
        r.write("src/old.py", self.OLD + "thanks %s\n" % LISTED)
        r.commit("edit")
        real = pp.git

        def failing(args, **kw):
            if "-U0" in args:
                return subprocess.CompletedProcess(args, 1, b"", b"boom")
            return real(args, **kw)
        out = io.StringIO()
        with mock.patch.object(pp, "git", failing), contextlib.redirect_stdout(out):
            rc = ci_scan.main(["--repo", r.path, "--base", r.base])
        self.assertEqual(rc, 2, out.getvalue())
        self.assertIn("could not run", out.getvalue())
        self.assertNotIn("CI scan: passed", out.getvalue())

    def test_a_submodule_replaced_by_a_file_is_read_whole(self):
        """The base has a gitlink (mode 160000) where HEAD has a plain file: its old id is a commit, not a file, so the file is read in full."""
        r = self.repo({})
        r.git("update-index", "--add", "--cacheinfo", "160000,%s,sub" % r.base)
        r.git("commit", "-q", "-m", "a submodule")      # not r.commit: its add -A would drop a gitlink with no directory behind it
        r.base = r.git("rev-parse", "HEAD").strip()
        r.git("rm", "-q", "--cached", "sub")
        r.write("sub", "thanks %s\n" % LISTED)
        r.commit("a file in its place")
        rc, out = r.scan()
        self.assertEqual(rc, 1, out)
        self.assertNotIn("could not run", out)

    def test_a_forced_color_diff_setting_does_not_hide_added_lines(self):
        """color.diff=always (user config, GIT_CONFIG_COUNT) puts escape codes around '+' and '@@' lines: the scan must still see them."""
        r = self.repo()
        r.write("src/old.py", self.OLD + "thanks %s\n" % LISTED)
        r.commit("edit")
        env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "color.diff", "GIT_CONFIG_VALUE_0": "always"}
        with mock.patch.dict(os.environ, env):
            rc, out = r.scan()
        self.assertEqual(rc, 1, out)

    def test_added_lines_from_two_hunks_are_joined_into_one_stream_a_known_over_refusal(self):
        """Known limit: lines added in two separate hunks are joined by a newline, so a phrase split across them is refused though a
        line of old text lies between. It only over-refuses. Pinned so a change is seen."""
        a, b = self.PHRASE.split(" ")
        old = "".join("keep %d\n" % n for n in range(12))
        r = self.repo({"src/old.py": old})
        r.write("src/old.py", a + "\n" + old + b + "\n")
        r.commit("edit")
        self.assertEqual(r.scan()[0], 1)


if __name__ == "__main__":
    unittest.main()
