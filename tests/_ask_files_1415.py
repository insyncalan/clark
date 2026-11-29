"""Row 1415: shared helpers for the attached-file reader tests. Made-up files only."""
import base64
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _paths import SRC  # noqa: F401

from clark import ask, ask_files, pdf_reader
from test_ask_pdf_passages import FAKE_PYPDF, pdf  # noqa: F401


def item(name, raw):
    return {"name": name, "data": base64.b64encode(raw).decode()}


def texts(got):
    return "\n".join(p.text for p in got)


class Reader(unittest.TestCase):
    """The PDF child process runs against a small stand-in pypdf in a temporary vendor folder."""

    def setUp(self):
        d = Path(os.path.realpath(tempfile.mkdtemp(prefix="clark-test-")))
        self.addCleanup(shutil.rmtree, d, True)
        (d / "pypdf").mkdir(parents=True)
        (d / "pypdf" / "__init__.py").write_text(FAKE_PYPDF, encoding="utf-8")
        p = mock.patch.object(pdf_reader, "VENDOR", d)
        p.start()
        self.addCleanup(p.stop)

    def refused(self, files):
        with self.assertRaises(ask.AskRefused) as caught:
            ask_files.passages(files)
        return str(caught.exception)
