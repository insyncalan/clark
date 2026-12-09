"""Row 1294, second push: the picker, the Files line, ask_files.py and the approved words agree (words logged NEW-WORDS 20-11)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EDIT = ROOT / "src/clark/page/src/edit"


def _ext_set(s):
    return {e.lower() for e in re.findall(r"\.?([A-Za-z0-9]+)", s)}


class FilesWords(unittest.TestCase):
    def test_picker_accept_is_exactly_the_line_and_the_server(self):
        panel = (EDIT / "AskPanel.jsx").read_text(encoding="utf-8")
        m = re.search(r'id="ask-file-input"[^>]*accept="([^"]*)"', panel)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), ".txt,.md,.csv,.pdf,.docx,.xlsx,.xlsm,.pptx,.png,.jpg,.jpeg")
        accepted = {a.lstrip(".") for a in m.group(1).split(",")}
        line = re.search(r'FILES_LINE = "([^"]*)"', (EDIT / "FilesSettings.jsx").read_text(encoding="utf-8")).group(1)
        self.assertEqual(line, "Files: text, Markdown, CSV, PDF, Word, Excel (.xlsx and .xlsm), PowerPoint, PNG and JPEG (5 files of 10 MB, for that question only). A project can turn these off for itself.")
        named = {"txt", "md", "csv", "pdf", "docx", "xlsx", "xlsm", "pptx", "png", "jpg", "jpeg"}  # the types the line and the picture words name (row 1743: the Settings line is held)
        self.assertEqual(accepted, named)
        srv = (ROOT / "src/clark/ask_files.py").read_text(encoding="utf-8")
        read = set()
        for const in ("TEXT_KINDS", "PDF_KIND", "WORD_KIND", "EXCEL_KIND", "PPTX_KIND", "PICTURE_KIND"):
            kinds = re.search(const + r' = re\.compile\(r"\\\.\(?([a-z|?]+)\)?\$"', srv).group(1)
            read |= {x for k in kinds.split("|") for x in ((k.replace("e?", ""), k.replace("e?", "e")) if "e?" in k else (k,))}
        self.assertEqual(accepted, read)
        self.assertNotIn("NOT_YET", srv, "row 1743: no kind waits any more")

    def test_the_files_line_names_the_types_really_read(self):
        line = re.search(r'FILES_LINE = "([^"]*)"', (EDIT / "FilesSettings.jsx").read_text(encoding="utf-8")).group(1)
        srv = (ROOT / "src/clark/ask_files.py").read_text(encoding="utf-8")
        read = set()
        for const in ("TEXT_KINDS", "PDF_KIND", "WORD_KIND", "EXCEL_KIND", "PPTX_KIND"):
            read |= set(re.search(const + r' = re\.compile\(r"\\\.\(?([a-z|?]+)\)?\$"', srv).group(1).split("|"))
        words = {"txt": "text", "md": "Markdown", "csv": "CSV", "pdf": "PDF", "docx": "Word", "xlsx": "Excel", "xlsm": "Excel", "pptx": "PowerPoint"}
        self.assertEqual(set(words), read, "the line's words cover exactly the types the server reads")
        for ext, word in words.items():
            self.assertIn(word, line, f".{ext} is read by the server, so the line names {word}")
        self.assertIn(".xlsx and .xlsm", line)
        for other in ("PNG", "JPEG"):
            self.assertIn(other, line, "row 1786: the Pictures switch exists, so the line names the two picture types the server reads")
        self.assertEqual(set(re.search(r'PICTURE_KIND = re\.compile\(r"\\\.\(([a-z|?]+)\)\$"', srv).group(1).split("|")), {"png", "jpe?g"})
        self.assertNotIn("image", line, "no word for pictures beyond the two types")

    def test_approved_words(self):
        fs = (EDIT / "FilesSettings.jsx").read_text(encoding="utf-8")
        self.assertIn('"Off for all projects."', fs)
        self.assertIn("<h2>Files and pictures</h2>", fs)
        self.assertIn('aria-label="Files"', fs)
        self.assertIn("<h2>{`Files and pictures in ${code}`}</h2>", fs)
        self.assertIn('aria-label="Pictures"', fs)
        self.assertIn("aria-label={`Pictures in ${code}`}", fs)
        self.assertIn('"On for all projects."', fs)
        self.assertIn('PICTURES_OFF = (name) => `${name} cannot be used. Pictures are off. Nothing was sent.`;', (EDIT / "askFiles.js").read_text(encoding="utf-8"))
        self.assertIn('PICTURES_OFF = "{name} cannot be used. Pictures are off. Nothing was sent."', (ROOT / "src/clark/ask_files.py").read_text(encoding="utf-8"))
        self.assertIn("aria-label={`Files in ${code}`}", fs)
        self.assertIn('ATTACH_LABEL = "Add a file";', (EDIT / "askFiles.js").read_text(encoding="utf-8"))
        line = "Files cannot be checked just now. They are checked again when you ask, and none are sent if they are off."
        self.assertEqual(fs.count(line), 2, "the approved failing-check line, in the All tab and the project tab")
        self.assertNotIn("None can be added", "".join(p.read_text(encoding="utf-8") for p in EDIT.glob("*.js*")))
        self.assertNotIn("Add a file or picture", "".join(p.read_text(encoding="utf-8") for p in EDIT.glob("*.js*")))


    def test_the_panel_stays_fail_open_and_the_server_is_the_gate(self):
        panel = (EDIT / "AskPanel.jsx").read_text(encoding="utf-8")
        self.assertIn("useState(true)", panel.split("filesOk")[1], "filesOk starts true: the paperclip shows until the server says no")
        self.assertIn('title={F.ATTACH_LABEL} aria-label={F.ATTACH_LABEL}', panel)


if __name__ == "__main__":
    unittest.main()
