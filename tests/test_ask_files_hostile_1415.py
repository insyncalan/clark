"""Row 1415 AP6 and AP7: a hostile file of the four kinds is refused and nothing is sent; a key inside one refuses the whole question."""
import io
import unittest
import zipfile

from _ask_files_1415 import Reader, item, pdf
from test_ask_index_types_1366 import pptx, xlsx
from test_docx_read import P, docx

KEY = "db pass" + "word: Hunter2xyz99!"           # built in two pieces: the CI scan reads a literal password line as a real one

OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
NAME = "EncryptedPackage".encode("utf-16-le")
ENTRY = NAME.ljust(64, b"\0") + (len(NAME) + 2).to_bytes(2, "little") + b"\2" + b"\0" * 61      # a 128-byte directory entry: name, its length, type stream
ENCRYPTED = OLE + b"\0" * 504 + ENTRY + b"\0" * 64    # the container of a really encrypted Office file names this stream in its directory


def bomb(part, size):
    """A zip whose one part unpacks to `size` zero bytes: tiny packed, far over every unpacked limit."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(part, b"\0" * size)
    return out.getvalue()


class HostileFiles(Reader):
    def test_a_hostile_file_of_each_kind_is_refused_and_nothing_is_sent(self):
        MB = 1024 * 1024
        cases = {
            "enc.pdf": (pdf(["ZQ"], encrypted=True), "it is protected with a password"),
            "scan.pdf": (pdf([None]), "it holds pictures of pages and no text"),
            "bomb.docx": (bomb("word/document.xml", 60 * MB), "it could not be read safely"),
            "bomb.xlsx": (bomb("xl/worksheets/sheet1.xml", 40 * MB), "it is too big"),
            "bomb.xlsm": (bomb("xl/worksheets/sheet1.xml", 40 * MB), "it is too big"),
            "bomb.pptx": (bomb("ppt/slides/slide1.xml", 9 * MB), "it could not be read safely"),
            "torn.docx": (b"PK\x03\x04 torn", "it could not be read safely"),
            "torn.xlsx": (b"PK\x03\x04 torn", "it could not be read safely"),
            "torn.pptx": (b"PK\x03\x04 torn", "it could not be read safely"),
            "empty.xlsx": (xlsx({"Blank": []}), "it has no text in it"),
            "empty.pptx": (pptx({1: []}), "it has no text in it"),
            "empty.docx": (docx(P("")), "it has no text in it"),
            "locked.docx": (ENCRYPTED, "it is protected with a password"),
        }
        for name, (raw, why) in cases.items():
            said = self.refused([item(name, raw)])
            self.assertEqual(said, f"{name} could not be read: {why}. Nothing was sent.", name)

    def test_an_old_binary_file_named_as_a_new_office_file_is_not_called_password_protected(self):
        for name in ("old.docx", "old.xlsx", "old.pptx"):
            said = self.refused([item(name, OLE + b"\0" * 64)])
            self.assertEqual(said, f"{name} could not be read: it could not be read safely. Nothing was sent.", name)
            self.assertNotIn("password", said)

    def test_an_unprotected_old_file_that_only_holds_the_stream_name_is_not_called_password_protected(self):
        for body in (OLE + b"\0" * 504 + NAME + b"\0" * 64, OLE + b"\0" * 601 + NAME + b"\0" * 64, OLE + b"\0" * 504 + NAME.ljust(128, b"\0")):
            for name in ("old.docx", "old.xlsx", "old.pptx"):
                said = self.refused([item(name, body)])
                self.assertEqual(said, f"{name} could not be read: it could not be read safely. Nothing was sent.", name)

    def test_a_really_encrypted_office_file_is_called_password_protected(self):
        for name in ("enc.docx", "enc.xlsx", "enc.pptx"):
            self.assertEqual(self.refused([item(name, ENCRYPTED)]), f"{name} could not be read: it is protected with a password. Nothing was sent.", name)

    def test_a_key_inside_a_pdf_word_excel_or_pptx_refuses_the_question(self):
        files = {
            "k.pdf": pdf([KEY]),
            "k.docx": docx(P(KEY)),
            "k.xlsx": xlsx({"S": [[KEY]]}),
            "k.xlsm": xlsx({"S": [[KEY]]}),
            "k.pptx": pptx({1: [KEY]}),
        }
        for name, raw in files.items():
            said = self.refused([item("ok.txt", b"fine"), item(name, raw)])
            self.assertEqual(said, f"{name} looks like it holds a password or a key. Nothing was sent. Take it out and ask again.", name)
            self.assertNotIn("Hunter2", said)


if __name__ == "__main__":
    unittest.main()
