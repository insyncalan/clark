"""Read the text of a mail file (.eml) as plain lines (row 1721; the reader for ask clark). Standard library only (`email`).

A pure function: `read(data, truncated=False)` takes the file's bytes (never a path), opens nothing else, starts nothing, and returns
`Read(lines, attachments)`: the headers From, To, Cc, Date and Subject, then the text body (the text/plain parts; when there is none,
the text/html parts with their tags removed). `attachments` is True when the mail carries a part that was not read.

An attachment is never opened or decoded: not its bytes, not its name. A mail attached to the mail (message/rfc822) is never opened.
Anything unsafe or unreadable raises EmlRefused and nothing is returned (the caller counts the file as `type`, never as a password):
- a file over MAX_BYTES (the caller passes `truncated` when the file was cut at that size);
- more than MAX_EML_PARTS MIME parts, or a structure too deep for the parser;
- a part whose charset is unknown or does not decode is left out; when no text is left, the file is refused;
- a damaged message (the parser or a header failed), an empty file, binary junk.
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
        if part.is_multipart() and part.get_content_type() != "message/rfc822":
            todo = list(part.iter_parts()) + todo


def read(data, truncated=False):
    if truncated or not isinstance(data, (bytes, bytearray)) or len(data) > MAX_BYTES:
        raise EmlRefused("too big")
    if not data.strip() or b"\x00" in data:
        raise EmlRefused("not a mail")
    try:
        msg = email.message_from_bytes(bytes(data), policy=email.policy.default)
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
                if part.get_content_type() == "message/rfc822":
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
    except (ValueError, TypeError, LookupError, RecursionError, MemoryError, AttributeError, IndexError, KeyError, UnicodeError) as e:
        raise EmlRefused("damaged") from e
    if not any(x.strip() for x in lines):
        raise EmlRefused("no text")
    return Read(head + lines, attachments)
