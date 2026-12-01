"""ask: passages from the folders a person saved for one project (#47d). Read only; nothing here writes, opens the database or
starts a process. Standard library only.

ONLY WHAT WAS SAVED, ONLY WHAT IS SAFE. The caller gives the project's own saved folders (the store's `source_folders` rows for
that project and no other). Each is judged again here with `reach.never_inside`, so a folder that has since become, or turned
out to be inside, a place clark keeps closed is dropped. The files come from `reach.readable_files` (which already leaves out
secrets such as .env and .pem files, clark's own data, links, files with more than one name, online-only and other-disk files).
A listing is only a list: EVERY file is opened again through `reach.read_bytes`, which classifies the path afresh, opens it
with O_NOFOLLOW and checks the open file (a regular file, one name on disk, the saved folder's disk) before reading a byte, so a
path swapped for a link, or for another file, after it was listed is refused at that moment.

TYPES. Word files (.docx) are read by `docx_read` (which refuses a hostile one); mail files (.eml by `eml_read`, .msg by `msg_read`; headers and text body; a damaged or hostile one is counted in `other`, an attachment is never opened and sets `attachments`); plain text files (.txt, .md, .csv and a few
more) are read as UTF-8. PDF is read by `pdf_reader` in a separate process (#891): each page is a passage labelled "name, page N"; a PDF that
could not be read (scanned, encrypted, damaged, too big, too slow) is counted in `pdf` and its reason code is in `pdf_reasons`. Any other type is counted too.

WHAT COMES BACK. `FolderData`: the chosen passages (each labelled with a name inside its folder, never a path), `left_out` (how
many did not fit the budget), `safety` (how many files were left out for safety, with the listing's own count), `pdf` and
`other` (files of a type not read), `stopped` (the listing was cut short) and `secret_labels` (#215: files left out whole because
the text looks like a password or a key, screened by `secret_screen` before any of it becomes a passage; counted in `safety` too) and `limit` (files not opened because the limit for one question was reached: the file, byte, character or time cap; kept apart from `other`, which is the type). No path, no file text and no reason that holds a
path is returned or logged here.
"""
import codecs
import os
import time
from dataclasses import dataclass

from clark import ask, ask_data, ask_exclude, doc_read, docx_read, eml_read, msg_read, pdf_reader, reach, secret_screen

TEXT_TYPES = (".txt", ".md", ".markdown", ".csv", ".tsv", ".rst")
WORD_TYPES = (".docx",)
PDF_TYPES = (".pdf",)
EML_TYPES = (".eml",)
MSG_TYPES = (".msg",)
DOC_TYPES = (".doc",)                      # old Word (row 1723): read by `doc_read`, counted like a mail on both paths
MAX_PDF_BYTES = pdf_reader.MAX_BYTES
MAX_TEXT_BYTES = 1024 * 1024               # a plain text file is read to here
MAX_FILES_READ = 300                       # files opened for one question
MAX_BYTES_READ = 60 * 1024 * 1024          # all the bytes opened for one question
MAX_CHARS = 2_000_000                      # all the text kept before passages are chosen
MAX_PARTS = 40                             # passages one file can give
MAX_PDF_PARTS = 400                        # passages one PDF can give (a page is at least one, so the page numbers reach the end of a long file)
READ_SECONDS = 20.0                        # time spent opening files for one question; files after it are left out


@dataclass(frozen=True)
class FolderData:
    passages: tuple = ()
    left_out: int = 0          # passages that did not fit the budget
    safety: int = 0            # files and folders left out for safety (including a Word file refused as unsafe)
    pdf: int = 0               # PDFs not read (any reason; the codes are in pdf_reasons)
    other: int = 0             # files of a type that is not read
    stopped: bool = False      # the listing was cut short by a cap
    secret_labels: tuple = ()  # labels of files left out because they look like a password or a key (already counted in `safety`)
    pdf_reasons: tuple = ()    # (label, code) for each PDF not read; codes are pdf_reader.REASONS
    limit: int = 0             # readable files not opened because a read cap was reached (files, bytes, characters or time); never counted in `other`
    attachments: bool = False  # a mail that was read had an attachment (listed as not read, never opened)


def _lines_of_word(data, name):
    got = docx_read.read(data, name)
    lines = []
    for b in got.blocks:
        if b.get("kind") == "table":
            lines += [" | ".join(str(c).replace("\n", " ") for c in row) for row in b.get("rows") or ()]
        elif b.get("text"):
            lines.append(str(b["text"]))
    return lines


def _lines_of_text(data, truncated):
    if b"\x00" in data:
        raise ValueError("not text")
    text = codecs.getincrementaldecoder("utf-8")("strict").decode(data, final=not truncated)    # a cut inside a character is not an error
    return text.lstrip("﻿").splitlines()


def _chunks(lines):
    """Lines no longer than a passage, so a long line is split and not cut."""
    size = ask_data.PASSAGE_SIZE
    for line in lines:
        line = line.rstrip()
        if not line.strip():
            continue
        for i in range(0, len(line), size):
            yield line[i:i + size]


def _label(root, path, prefix=None):
    """"<folder name>/<name inside it>"; `prefix` stands for the folder name when two saved folders share one (see ask_index._prefixes)."""
    rel = os.path.relpath(path, root)
    name = f"{prefix or os.path.basename(str(root))}/{rel.replace(os.sep, '/')}"
    return name if ask._label_ok(name) else None


def _gone(rels):
    """The test the folder walk is given for one saved folder: True for a path (a tuple of names below the folder) that the person left out."""
    return lambda names: ask_exclude.left_out(names, rels)


def left_out_path(path, leave_out, home=None):
    """True when `path` is, or is below, a subfolder or file the person left out of any saved folder in `leave_out` ({saved folder: stored list}),
    the same rule the folder walk applies (row 1365). Fails closed: a path that cannot be resolved, or a saved folder holding it whose list cannot be read, is True."""
    try:
        names = reach.real(path, home).parts
    except (reach.BadPath, OSError, ValueError, RuntimeError):
        return True
    for folder, raw in (leave_out or {}).items():
        try:
            base = reach.real(folder, home).parts
        except (reach.BadPath, OSError, ValueError, RuntimeError):
            continue
        if names[:len(base)] != base:
            continue
        try:
            if ask_exclude.left_out(names[len(base):], ask_exclude.parse(raw)):
                return True
        except ValueError:
            return True
    return False


def folder_data(folders, data_dir, question="", budget=ask.BUDGET, home=None, max_passages=ask.MAX_PASSAGES, leave_out=None, extra=()):
    """Passages from the saved `folders` (a list of paths) for one question; `data_dir` is clark's own folder. See the module note.
    `leave_out` (row 1365) is {saved folder: the stored list of subfolders left out (text or list)}: those are never entered or read. A
    folder whose list cannot be read is not read at all (counted in `safety`): a broken list never means "read everything"."""
    safety = pdf = other = limit = 0
    secret_labels, pdf_reasons = [], []
    attached = False                          # a mail that was kept had an attachment
    cut = 0                                   # PDF pages and parts that were not read or did not fit the part cap
    usable, cuts = [], {}
    for f in folders or ():
        try:
            why = reach.never_inside(f, data_dir, home)
            if not why:
                got = ask_exclude.parse((leave_out or {}).get(f))
                if got:
                    cuts[f] = _gone(got)
        except (OSError, ValueError, RuntimeError):
            why = "unusable"
        if why:
            safety += 1
        else:
            usable.append(f)
    if not usable:
        return FolderData(safety=safety)
    listing = reach.readable_files(usable, data_dir, None, home, cuts)
    safety += listing.skipped
    roots = reach.roots(usable, home)
    passages, files_read, bytes_read, chars = [], 0, 0, 0
    deadline = time.monotonic() + READ_SECONDS
    for path in listing.files:
        low = str(path).lower()
        is_pdf = low.endswith(PDF_TYPES)
        word = low.endswith(WORD_TYPES)
        mail = low.endswith(EML_TYPES + MSG_TYPES + DOC_TYPES)
        if not word and not mail and not is_pdf and not low.endswith(TEXT_TYPES):
            other += 1
            continue
        root = next((r for r in roots if reach.inside(path, r)), None)
        label = _label(root, path) if root is not None else None
        if label is None:
            safety += 1
            continue
        if files_read >= MAX_FILES_READ or bytes_read >= MAX_BYTES_READ or chars >= MAX_CHARS or time.monotonic() > deadline:
            limit += 1
            continue
        files_read += 1
        try:
            raw, truncated = reach.read_bytes(path, usable, data_dir, MAX_PDF_BYTES if is_pdf else docx_read.MAX_FILE_BYTES if word else MAX_TEXT_BYTES, home)
        except reach.Never:
            safety += 1                                   # changed since it was listed, or never allowed
            continue
        bytes_read += len(raw)
        pages = None
        if is_pdf:
            got = pdf_reader.read(raw, truncated=truncated)
            if got.status != "ok":
                pdf += 1
                pdf_reasons.append((label, got.reason))
                continue
            pages = got.pages
            lines = [line for _n, text in pages for line in text.splitlines()]
        has_attachment = False
        try:
            if pages is not None:
                pass
            elif mail:
                got_mail = (msg_read if low.endswith(MSG_TYPES) else doc_read if low.endswith(DOC_TYPES) else eml_read).read(raw, truncated)
                lines, has_attachment = got_mail.lines, got_mail.attachments
            elif word:
                if truncated:
                    raise docx_read.WordRefused("too big")
                lines = _lines_of_word(raw, os.path.basename(str(path)))
            else:
                lines = _lines_of_text(raw, truncated)
        except eml_read.EmlRefused:
            other += 1                                    # a damaged or hostile mail: left out as `type`, never `safety`
            continue
        except (docx_read.WordRefused, ValueError, UnicodeError):
            safety += 1                                   # a Word file refused as unsafe or damaged, or text that isn't text
            continue
        if secret_screen.name_looks_like_secret(label) or secret_screen.looks_like_secret("\n".join(lines)):      # #215, #257: its name and the whole file
            safety += 1
            secret_labels.append(label)
            continue
        if pages is not None:
            parts = []
            for number, text in pages:
                chunks = ask_data._cut(pdf_reader.SOURCE_PAGE.format(name=label, page=number), list(_chunks(text.splitlines())))
                parts += [ask.Passage(c.label if i == 1 else f"{pdf_reader.SOURCE_PAGE.format(name=label, page=number)}, part {i}", c.text, file=label, page=number) for i, c in enumerate(chunks, 1)]
            cut += got.left_out + max(0, len(parts) - MAX_PDF_PARTS)      # pages past the read budget count only for a file that is kept
            parts = parts[:MAX_PDF_PARTS]
            chars += sum(len(p.text) for p in parts)
            passages += parts
            continue
        attached = attached or has_attachment
        parts = [ask.Passage(p.label, p.text, file=label) for p in ask_data._cut(label, list(_chunks(lines)))[:MAX_PARTS]]
        chars += sum(len(p.text) for p in parts)
        if len(parts) > 1:
            parts = [ask.Passage(f"{label} (part {i})", p.text, file=label) for i, p in enumerate(parts, 1)]
        passages += parts
    chosen, left = ask_data.choose(passages, " ".join([question, *extra]), budget, need_match=True)      # `extra`: item IDs the chat named earlier, so a follow-up ("and who owns it?") still finds their files
    left += cut
    if len(chosen) > max_passages:
        left += len(chosen) - max_passages
        chosen = chosen[:max_passages]
    return FolderData(chosen, left, safety, pdf, other, bool(listing.stopped), tuple(secret_labels), tuple(pdf_reasons), limit, attached)
