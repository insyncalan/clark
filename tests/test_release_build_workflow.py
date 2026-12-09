"""The release build workflow (.github/workflows/release-build.yml, Bifrost 2.0 P8 slice 2b): text checks only, no YAML parser.
A pushed tag v* builds the Mac zip on the macOS runner, takes its digest and uploads both as an artifact. It is READ-ONLY (no write permission, no secret): the tag, the
draft, the attach, the asset check and the publish are done by Dum-E's hands from the artifact, so ci_scan stays as it is. A Mac that is off or times out gives no artifact = "not run".

Run: python3 dev/run_tests.py test_release_build_workflow"""
import re
import unittest

from _paths import ROOT

WF = ROOT / ".github" / "workflows" / "release-build.yml"


def text():
    return WF.read_text(encoding="utf-8")


def code():
    return "\n".join(l for l in text().splitlines() if not l.lstrip().startswith("#"))


def upload_path():
    """The value of `path:` in the step `Upload the zip and the digest`."""
    m = re.search(r"- name: Upload the zip and the digest\n(?:\s+.*\n)*?\s+path: (.+)\n", code() + "\n")
    assert m, "the upload step has no path"
    return m.group(1).strip()


def relative_segments(path):
    """The '.' and '..' segments of a path value, each as <.> or <..> (an expression such as ${{ runner.temp }} is one segment, never split)."""
    return ["<%s>" % seg for seg in path.split("/") if seg in (".", "..")]


class ReleaseBuild(unittest.TestCase):
    def test_a_pushed_version_tag_is_the_only_trigger(self):
        c = code()
        self.assertRegex(c, r"(?m)^on:\n  push:\n    tags: \['v\*'\]\n")
        for other in ("pull_request", "schedule", "workflow_dispatch", "branches"):
            self.assertNotIn(other, c)

    def test_it_is_read_only_no_write_no_secret_no_id_token(self):
        c = code()
        self.assertRegex(c, r"(?m)^permissions:\n  contents: read\n")
        self.assertEqual(len(re.findall(r"(?m)^\s*permissions:", c)), 1)
        self.assertNotRegex(c, r"secrets\.|\bwrite\b|write-all|id-token")

    def test_the_zip_is_built_from_the_tag_on_macos_with_release_flags_and_the_digest_is_taken(self):
        c = code()
        self.assertIn("runs-on: macos-latest", c)
        self.assertRegex(c, r"actions/checkout@[0-9a-f]{40}")
        self.assertNotRegex(c, r"(?m)^\s+ref:")            # a tag push checks out the tagged commit itself: never a later one, and no github.ref in a line ci_scan refuses
        self.assertIn("python3 dev/tools/package.py mac --release", c)
        self.assertRegex(c, r"shasum -a 256 .*clark-\$\{VERSION\}-mac\.zip")

    def test_the_zip_and_digest_are_uploaded_as_one_artifact_named_by_the_tag(self):
        c = code()
        self.assertRegex(c, r"actions/upload-artifact@[0-9a-f]{40}")
        self.assertIn("name: release-${{ github.ref_name }}", c)
        self.assertIn("if-no-files-found: error", c)                      # no zip = a red job = "not run", never an empty artifact

    def test_the_upload_path_has_no_relative_segment(self):
        """Row 1909: upload-artifact refuses a path with '.' or '..' ("Relative pathing '.' and '..' is not allowed", runs 46608795804 and 46422696124)."""
        self.assertEqual(relative_segments(upload_path()), [])
        self.assertEqual(relative_segments("${{ github.workspace }}/../zips/clark-*"), ["<..>"])      # the old value is caught
        self.assertEqual(relative_segments("./zips/clark-*"), ["<.>"])
        self.assertEqual(relative_segments("a/b/../c/./d"), ["<..>", "<.>"])
        self.assertEqual(relative_segments("${{ runner.temp }}/zips/clark-*"), [])
        self.assertEqual(relative_segments("zips/clark-1.5.0-mac.zip"), [])      # dots inside a name are fine

    def test_the_build_the_digest_and_the_upload_name_the_same_folder(self):
        """Row 1909: one folder for --out, the shasum line and the cat line (both steps set ZIPS to the same value) and the upload path."""
        zips = re.findall(r"(?m)^\s+ZIPS: (.+)$", code())
        self.assertEqual(len(zips), 2)      # the build step and the digest step
        self.assertEqual(len(set(zips)), 1)
        folder = zips[0].strip()
        self.assertEqual(upload_path(), folder + "/clark-*")
        c = code()
        self.assertIn('--out "$ZIPS"', c)
        self.assertEqual(len(re.findall(r'"\$ZIPS/clark-\$\{VERSION\}-mac\.zip"', c)), 1)      # the shasum input
        self.assertEqual(len(re.findall(r'"\$ZIPS/clark-\$\{VERSION\}-mac\.zip\.sha256"', c)), 2)      # the shasum output and the cat
        self.assertNotIn("../zips", c)

    def test_the_job_has_a_timeout_so_a_stuck_mac_runner_is_not_run_not_hung(self):
        self.assertRegex(code(), r"timeout-minutes: \d+")


if __name__ == "__main__":
    unittest.main()
