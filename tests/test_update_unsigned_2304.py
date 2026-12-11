"""Row 2304: a release needs no .sig. The app and the two release tools stop asking for one; a .sig that is there is still checked;
a refused update leaves the installed version alone. Stub data folders in temporary places; no network, no real install.
Run: python3 dev/run_tests.py test_update_unsigned_2304
"""
import importlib.util
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _paths import ROOT
import _signing
from clark import update_helper as h, update_install as ui, updates
from clark.updates import UpdateError
from test_publish_public import Base as PublishBase, GOOD
from test_release_assets import good
from test_update_install import Base as InstallBase, STAMP, SYSTEM, install_release
from test_update_helper import FakeSeams, snapshot
from test_updates import Base as UpdatesBase, listed_files, make_zip

spec = importlib.util.spec_from_file_location("check_release_assets", ROOT / "dev" / "tools" / "check_release_assets.py")
assets = importlib.util.module_from_spec(spec)
spec.loader.exec_module(assets)


class Unsigned(UpdatesBase):
    def test_an_unsigned_1_6_0_download_is_accepted(self):                       # AP1
        zipped = make_zip(self.fresh(), version="1.6.0", sign=False)
        for key in (None, _signing.TEST_PUBLIC):
            with self.subTest(key=key):
                release = self.read(zipped, installed="1.5.0", public_key=key)
                self.assertEqual("1.6.0", release.version)

    def test_a_wrong_sig_still_refuses_and_a_right_one_passes(self):             # AP2
        zipped = make_zip(self.fresh(), version="1.6.0", sign=False)
        sig = Path(str(zipped) + updates.SIGNATURE_SUFFIX)
        sig.write_bytes(_signing.signature_for(b"other bytes"))
        self.refuses(zipped, "badsig", installed="1.5.0")
        sig.write_bytes(b"short")
        self.refuses(zipped, "badsig", installed="1.5.0")
        _signing.sign_file(zipped)
        self.assertEqual("1.6.0", self.read(zipped, installed="1.5.0").version)

    def test_a_refused_update_leaves_the_installed_version_alone(self):          # AP5
        app = install_release(make_zip(self.fresh(), version="1.5.0", sign=False), Path(self.fresh()) / "clark-1.5.0")
        before = snapshot(app)
        bad = make_zip(self.fresh(), version="1.6.0", sign=False, name="clark-1.6.0-mac.zip", tweak=lambda files: None)
        Path(str(bad) + updates.SIGNATURE_SUFFIX).write_bytes(_signing.signature_for(b"other bytes"))
        self.refuses(bad, "badsig", installed="1.5.0")
        broken = Path(self.fresh()) / "clark-1.6.0-mac.zip"
        broken.write_bytes(b"not a zip")
        self.refuses(broken, "damaged", installed="1.5.0")
        self.assertEqual(before, snapshot(app))


class Installs(InstallBase):
    def test_unsigned_1_6_0_installs_over_a_stub_1_5_0(self):                    # AP3
        old = make_zip(self.root, version="1.5.0", sign=False)
        app = install_release(old, self.root / "clark-1.5.0")
        files = listed_files("1.6.0")
        download = make_zip(self.downloads, version="1.6.0", files=files, sign=False)
        self.assertFalse(Path(str(download) + updates.SIGNATURE_SUFFIX).exists())
        path, digest = ui.take_in(download, self.data, SYSTEM)
        release = ui.read_taken(path, digest, SYSTEM, "1.5.0", 2)
        backup_dir = ui.back_up(app, self.data, self.db, STAMP, "1.5.0", "1.6.0", updates.plan(release, app))
        staging = ui.stage(release, app, STAMP)
        ui.first_check(staging)
        marker = h.begin(self.data, app, staging, STAMP, "1.5.0", "1.6.0", backup_dir=str(backup_dir), **self.begin_kwargs())
        code, result = h.run_update(marker, FakeSeams(), None)
        self.assertEqual((h.OK, "installed"), (code, result["status"]))
        self.assertIn('"1.6.0"', (app / ".app/src/clark/__init__.py").read_text(encoding="utf-8"))


class Tools(PublishBase):
    def test_the_release_tools_accept_a_release_with_only_the_zip(self):         # AP4
        rel = good("v1.6.0", prerelease=False, name="clark 1.6.0")
        self.assertEqual(["clark-1.6.0-mac.zip"], [a["name"] for a in rel["assets"]])
        for key in (_signing.TEST_PUBLIC, updates.RELEASE_PUBLIC_KEY):
            with self.subTest(key=key):
                self.assertEqual([], assets.problems([rel], {"v1.6.0"}, [], lambda a: b"zip", key))
        self.make_private(GOOD)
        zipped = self.tmp / "clark-1.6.0-mac.zip"
        zipped.write_bytes(b"zip bytes")
        for flags in ((), ("--zip", str(zipped))):
            with self.subTest(flags=flags):
                code, out = self.go("--branch", "release-1.6.0", *flags)
                self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
