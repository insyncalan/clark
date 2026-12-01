"""Read the text of a mail file (.eml) as plain lines (row 1721; the reader for ask clark). Standard library only (`email`).

A pure function: `read(data, truncated=False)` takes the file's bytes (never a path), opens nothing else, starts nothing, and returns
`Read(lines, attachments)`: the headers From, To, Cc, Date and Subject, then the text body (the text/plain parts; when there is none,
the text/html parts with their tags removed). `attachments` is True when the mail carries a part that was not read.

An attachment is never opened or decoded: not its bytes, not its name. A mail attached to the mail (any message/* part) is never opened.
Anything unsafe or unreadable raises EmlRefused and nothing is returned (the caller counts the file as `type`, never as a password):
- a file over MAX_BYTES (the caller passes `truncated` when the file was cut at that size);
- more than MAX_EML_PARTS MIME parts, or a structure too deep for the parser;
- a part whose charset is unknown or does not decode is left out; when no text is left, the file is refused;
- a read header (From, To, Cc, Date, Subject) over MAX_HEADER_CHARS, tested on its raw value before it is parsed;
- a Date value with a run of more than MAX_DATE_DIGITS digits (an oversized year, day or zone), tested on the raw value, the same on every Python;
- a damaged message (the parser or a header failed, whatever the class of the error), an empty file, binary junk.
"""
import codecs
import email
import email.policy
import re
from typing import NamedTuple

from clark import ask_extract

MAX_BYTES = 1024 * 1024        # the file as saved (as ask_passages.MAX_TEXT_BYTES)
MAX_EML_PARTS = 40             # MIME parts of one mail (the container parts count too)
HEADERS = ("From", "To", "Cc", "Date", "Subject")
MAX_HEADER_CHARS = 32768       # the raw value of each of the five read headers; over it the file is refused before the header is parsed (row 1898)
_HEADER_NAMES = frozenset(h.lower() for h in HEADERS)
MAX_DATE_DIGITS = 9            # a digit run in a Date value (day, year, zone) over this is refused before parsing: Python 3.9-3.12 overflow on it, 3.14+ does not, so the rule is the same on every version
_LONG_DIGITS = re.compile(r"\d{%d}" % (MAX_DATE_DIGITS + 1))
_NOT_TEXT = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]")


class EmlRefused(ValueError):
    """The mail was not read (too big, too many parts, damaged, or no text to read). Nothing was returned."""


class Read(NamedTuple):
    lines: list
    attachments: bool


def _clean(text):
    return _NOT_TEXT.sub("", text)


def _is_attachment(part):
    if part.get_content_maintype() != "text":
        return True                       # a picture, a file, an attached message: listed as not read
    return part.get_content_disposition() == "attachment" or part.get_filename() is not None


def _decode(part):
    """The text of one text part, or None when its charset is unknown or does not decode (the part is left out)."""
    payload = part.get_payload(decode=True)
    if not isinstance(payload, bytes):
        return None
    charset = part.get_content_charset() or "utf-8"
    try:
        codecs.lookup(charset)
        return payload.decode(charset, "strict")
    except (LookupError, UnicodeError, ValueError):
        return None


def _parts(msg):
    """Every MIME part in order, counted as it is met; an attached message is one part and is not entered."""
    todo, seen = [msg], 0
    while todo:
        part = todo.pop(0)
        seen += 1
        if seen > MAX_EML_PARTS:
            raise EmlRefused("too many parts")
        yield part
        if part.is_multipart() and part.get_content_maintype() != "message":
            todo = list(part.iter_parts()) + todo


def read(data, truncated=False):
    if truncated or not isinstance(data, (bytes, bytearray)) or len(data) > MAX_BYTES:
        raise EmlRefused("too big")
    if not data.strip() or b"\x00" in data:
        raise EmlRefused("not a mail")
    try:
        msg = email.message_from_bytes(bytes(data), policy=email.policy.default)
        for name, raw in msg.raw_items():
            if name.lower() in _HEADER_NAMES and len(str(raw)) > MAX_HEADER_CHARS:
                raise EmlRefused("header too long")
            if name.lower() == "date" and _LONG_DIGITS.search(str(raw)):
                raise EmlRefused("date too large")
        head = []
        for name in HEADERS:
            value = msg.get(name)
            if value is not None and str(value).strip():
                head.append(f"{name}: {' '.join(_clean(str(value)).split())}")
        if not head:
            raise EmlRefused("no mail headers")
        plain, html, attachments = [], [], False
        for part in _parts(msg):
            if part.is_multipart():
                if part.get_content_maintype() == "message":
                    attachments = True
                continue
            if _is_attachment(part):
                attachments = True
                continue
            text = _decode(part)
            if text is None:
                continue
            kind = part.get_content_type()
            if kind == "text/plain":
                plain.append(text)
            elif kind == "text/html":
                html.append(text)
        lines = []
        if plain:
            for text in plain:
                lines += [_clean(x) for x in text.splitlines()]
        else:
            for text in html:
                for _name, got in ask_extract.html_groups(text.encode("utf-8"), False):
                    lines += [_clean(x) for x in got]
    except EmlRefused:
        raise
    except Exception as e:                        # noqa: BLE001 any error while one mail is parsed (OverflowError of a date, and the next class not listed) counts the file as `type`
        raise EmlRefused("damaged") from e
    if not any(x.strip() for x in lines):
        raise EmlRefused("no text")
    return Read(head + lines, attachments)
