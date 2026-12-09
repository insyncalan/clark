"""#1292 S14: the files a person adds to one question ("files" in POST /api/ask). Unguarded; ask_service.py calls it. Nothing is written
anywhere: the bytes are read from the request, turned into passages named by the file name, and gone when the question is answered.

Each file is {"name", "data"} (the bytes in base64). At most FILE_MAX files of FILE_BYTES each. A name is a plain file name (the same
rule as a passage label, and no slash at all). A text, Markdown or CSV file is read as text; its text goes through the same key and
password screen as every other passage, and one file that looks like it holds a key or a password refuses the whole question (nothing is
sent), naming the file but never what matched. Row 1415: a PDF (read in a separate process by `pdf_reader`), Word, Excel (.xlsx and
.xlsm, hidden sheets skipped) or PowerPoint file is read to text by the same readers the index uses, cut into passages named by the file
name, and screened the same way. A file of those kinds that is hostile, damaged, protected or has no text is refused in plain words,
with the approved reason, and nothing is sent. Row 1743: a PNG or JPEG picture is read to text by the Mac text reader (`ask_picture`),
and only that text is screened and sent, as a passage like a text file; no picture is ever sent. Where there is no reader (not a Mac), or
the reader cannot read the picture or finds no text, the file is refused in plain words, naming it, and nothing is sent.
"""
import base64
import binascii
import re

from clark import ask, ask_data, ask_extract, ask_index, ask_passages, ask_picture, docx_read, pdf_reader

FILE_MAX = 5
FILE_BYTES = 10 * 1024 * 1024
TEXT_KINDS = re.compile(r"\.(txt|md|csv)$", re.IGNORECASE)
PICTURE_KIND = re.compile(r"\.(png|jpe?g)$", re.IGNORECASE)
PDF_KIND = re.compile(r"\.pdf$", re.IGNORECASE)
WORD_KIND = re.compile(r"\.docx$", re.IGNORECASE)
EXCEL_KIND = re.compile(r"\.(xlsx|xlsm)$", re.IGNORECASE)
PPTX_KIND = re.compile(r"\.pptx$", re.IGNORECASE)
OLE_HEAD = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"          # a password-protected Office file is not a zip but this container (so is an old .doc or .xls)
ENCRYPTED_STREAM = "EncryptedPackage".encode("utf-16-le")  # only a really encrypted new-format file names this stream in its container
WHY_EMPTY = "it has no text in it"                          # ruled words for an empty Word, Excel or PowerPoint file
WHY_SCANNED = pdf_reader.why("scanned")                     # the approved reason for a file with no text in it


def _refuse(message):
    raise ask.AskRefused(message)


def _ole_why(raw):
    """The reason for a file that is not a zip: protected with a password only when it is really an encrypted package, else not read safely."""
    return pdf_reader.why("encrypted") if raw.startswith(OLE_HEAD) and _names_encrypted_stream(raw) else pdf_reader.WHY_OTHER


def _names_encrypted_stream(raw):
    """True when a 128-byte directory entry of the container is the stream: its name, then the name's length (with the end mark) and type 2."""
    tail = len(ENCRYPTED_STREAM) + 2
    at = raw.find(ENCRYPTED_STREAM)
    while at >= 0:
        if at % 128 == 0 and raw[at + 64:at + 67] == tail.to_bytes(2, "little") + b"\2" and not raw[at + len(ENCRYPTED_STREAM):at + 64].strip(b"\0"):
            return True
        at = raw.find(ENCRYPTED_STREAM, at + 1)
    return False


def _office_lines(name, raw):
    """The text lines of a PDF, Word, Excel or PowerPoint file; ValueError(why) with the approved reason when it cannot be read."""
    try:
        if PDF_KIND.search(name):
            got = pdf_reader.read(raw)
            if got.status != "ok" or got.left_out:
                raise ValueError(pdf_reader.why(got.reason or "too_big"))
            return [line for n, t in got.pages for line in [f"page {n}"] + t.splitlines()]
        if WORD_KIND.search(name):
            return ask_passages._lines_of_word(raw, name)
        if EXCEL_KIND.search(name):
            return [line for part, lines in ask_index._excel_groups(raw, False) for line in [part] + lines]
        return [line for part, lines in ask_extract.pptx_groups(raw) for line in [part] + lines]
    except ask_index.TooLong as e:
        raise ValueError(pdf_reader.why("too_big")) from e
    except ValueError as e:
        if str(e) in pdf_reader.WHY.values():
            raise
        why = _ole_why(raw)
        raise ValueError(why) from e
    except docx_read.WordRefused as e:
        raise ValueError(_ole_why(raw)) from e
    except (OSError, EOFError, RuntimeError, UnicodeError) as e:
        raise ValueError(pdf_reader.WHY_OTHER) from e


def _picture_text(name, raw):
    """Row 1743: the text the Mac reader finds in a picture; the picture itself goes no further. Refuses, naming the file, when this
    computer has no reader, the reader cannot read the picture, or the picture holds no text."""
    read = ask_picture.reader()
    if read is None:
        _refuse("This Mac has no text reader for a PNG or JPEG file. Nothing was sent.")      # the words are ruled (row 1743, 28-11 02:58); the file is named by the question it sits in
    if len(raw) > ask_picture.MAX_PICTURE_BYTES:
        _refuse(f"{name} could not be read: it is too big. Nothing was sent.")
    try:
        text = read(raw)
    except ask_picture.PictureUnreadable:
        _refuse(f"{name} could not be read: clark cannot read this picture. Nothing was sent.")
    if not isinstance(text, str) or not text.strip():
        _refuse(f"{name} could not be read: it has no text in it. Nothing was sent.")
    return text


# Row 1294: the words when the Files switch is off (ruled by the design lead 20-11 10:30, NEW-WORDS.md): the file refusal is true here, the question is not sent either
OFF_WORDS = "Files are turned off for asking, so none were sent. Turn them on in Settings, or ask again without them."


# Row 1786: the words when the Pictures switch is off (logged in NEW-WORDS), the file named as the other refusals here name it
PICTURES_OFF = "{name} cannot be used. Pictures are off. Nothing was sent."


def passages(files, allowed=True, pictures=True):
    """The passages for the files named in a request, in order. `files` is the request's value (None or [] means none). Raises
    `ask.AskRefused` (plain words) for a wrong shape, too many or too large files, a bad name, bytes that are not base64, a kind
    that is not read yet, or a file that looks like it holds a password or a key. Row 1294: with `allowed` False (the Files switch is off for
    the computer or the project) any file at all is refused, in the words of OFF_WORDS. Row 1786: with `pictures` False (the Pictures switch is off for
    the computer or the project) a PNG or JPEG is refused, naming it, in the words of PICTURES_OFF, before it is read; nothing is sent."""
    if files is None or files == []:
        return []
    if not allowed:
        _refuse(OFF_WORDS)
    if not isinstance(files, list):
        _refuse("The files could not be read. Nothing was sent. Reload the page and ask again.")
    if len(files) > FILE_MAX:
        _refuse(f"{FILE_MAX} files at most for one question. Nothing was sent. Remove one and ask again.")
    out = []
    for item in files:
        if not (isinstance(item, dict) and set(item) == {"name", "data"} and isinstance(item["name"], str) and isinstance(item["data"], str)):
            _refuse("The files could not be read. Nothing was sent. Reload the page and ask again.")
        name = item["name"]
        if not ask._label_ok(name) or "/" in name or "\x00" in name:
            _refuse("A file has a name that cannot be used. Nothing was sent.")
        if not pictures and PICTURE_KIND.search(name):
            _refuse(PICTURES_OFF.format(name=name))
        if len(item["data"]) > FILE_BYTES * 4 // 3 + 8:                 # base64 is a third longer: refuse before decoding
            _refuse(f"{name} is over 10 MB. Nothing was sent. Add a smaller one.")
        try:
            raw = base64.b64decode(item["data"], validate=True)
        except (binascii.Error, ValueError):
            _refuse(f"{name} could not be read. Nothing was sent.")
        if len(raw) > FILE_BYTES:
            _refuse(f"{name} is over 10 MB. Nothing was sent. Add a smaller one.")
        office = any(k.search(name) for k in (PDF_KIND, WORD_KIND, EXCEL_KIND, PPTX_KIND))
        picture = bool(PICTURE_KIND.search(name))
        if not (office or picture or TEXT_KINDS.search(name)):
            _refuse(f"{name} cannot be read. Nothing was sent. Add a text, Markdown, CSV, PDF, Word, Excel, PowerPoint, PNG or JPEG file.")
        lines = None
        if picture:
            text = _picture_text(name, raw)
        elif office:
            try:
                lines = _office_lines(name, raw)
            except ValueError as e:
                _refuse(f"{name} could not be read: {e}. Nothing was sent.")
            if not any(x.strip() for x in lines):
                _refuse(f"{name} could not be read: {WHY_SCANNED if PDF_KIND.search(name) else WHY_EMPTY}. Nothing was sent.")
            text = "\n".join(lines)
        else:
            text = raw.decode("utf-8", errors="replace")
        if ask._secret(text) or ask._secret(name):
            _refuse(f"{name} looks like it holds a password or a key. Nothing was sent. Take it out and ask again.")
        if office:
            out.extend(ask_data._cut(name, list(ask_passages._chunks(lines))))
        else:
            out.append(ask.Passage(label=name, text=text))
    return out
