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
        self.assertEqual(m.group(1), ".txt,.md,.csv,.pdf,.docx,.xlsx,.xlsm,.pptx")
        accepted = {a.lstrip(".") for a in m.group(1).split(",")}
        line = re.search(r'FILES_LINE = "([^"]*)"', (EDIT / "FilesSettings.jsx").read_text(encoding="utf-8")).group(1)
        self.assertEqual(line, "Files: text, Markdown, CSV, PDF, Word, Excel (.xlsx and .xlsm) and PowerPoint (5 files of 10 MB, for that question only). A project can turn these off for itself.")
        named = {"txt", "md", "csv", "pdf", "docx", "xlsx", "xlsm", "pptx"}  # the types the line names
        self.assertEqual(accepted, named)
        srv = (ROOT / "src/clark/ask_files.py").read_text(encoding="utf-8")
        read = set()
        for const in ("TEXT_KINDS", "PDF_KIND", "WORD_KIND", "EXCEL_KIND", "PPTX_KIND"):
            kinds = re.search(const + r' = re\.compile\(r"\\\.\(?([a-z|?]+)\)?\$"', srv).group(1)
            read |= set(kinds.split("|"))
        self.assertEqual(accepted, read)
        not_yet = set(re.search(r"NOT_YET = re\.compile\(r\"[^(]*\(([^)]*)\)", srv).group(1).replace("e?", "e").split("|"))
        self.assertFalse(accepted & not_yet)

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
        for other in ("Pictures", "picture", "image", "PNG", "JPEG"):
            self.assertNotIn(other, line, "AP2 words are not approved: no picture type in the line")

    def test_approved_words(self):
        fs = (EDIT / "FilesSettings.jsx").read_text(encoding="utf-8")
        self.assertIn('"Off for all projects."', fs)
        self.assertIn("<h2>Files</h2>", fs)
        self.assertIn('aria-label="Files"', fs)
        self.assertIn("<h2>{`Files in ${code}`}</h2>", fs)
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
