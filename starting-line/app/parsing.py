"""Turn an uploaded file into text. The binary is never kept.

Supported: .txt .md .vtt .srt (as text), .eml, .pdf, .docx.
Anything unreadable or empty raises ParseError with a message for the PM.
"""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from email import message_from_bytes, policy
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import PurePath

from .config import MAX_TEXT_CHARS

MAX_UNPACKED_BYTES = 60 * 1024 * 1024  # what a .docx may unpack to before it is opened
TEXT_TYPES = {".txt", ".md", ".vtt", ".srt"}
SUPPORTED = sorted(TEXT_TYPES | {".eml", ".pdf", ".docx"})


class ParseError(Exception):
    pass


@dataclass
class Parsed:
    text: str
    title: str = ""
    author: str = ""
    occurred_on: str = ""
    kind: str = ""  # a suggestion from the file type; "" when there is none
    note: str = ""  # anything that was not read, in a sentence


def clean(text: str) -> str:
    """Normalise line endings and remove characters that are not text. A lone surrogate (half of
    a character, which some PDFs and chat tools leave behind) becomes the replacement character."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f]", "", text)
    text = re.sub(r"[\ud800-\udfff]", "\ufffd", text)
    return "\n".join(line.rstrip() for line in text.split("\n")).strip()


def one_line(text: str, limit: int = 300) -> str:
    """A title, an author: one line of plain text, no longer than `limit`."""
    return " ".join(clean(text or "").split())[:limit]


def too_long(name: str) -> ParseError:
    return ParseError(f"{name} holds more than {MAX_TEXT_CHARS:,} characters of text, which is more than is read as one source. "
                      "Split it and add the parts.")


def safe_filename(name: str) -> str:
    return PurePath((name or "").replace("\\", "/")).name[:200]


def parse_file(filename: str, data: bytes) -> Parsed:
    name = safe_filename(filename)
    ext = PurePath(name).suffix.lower()
    if ext not in SUPPORTED:
        raise ParseError(f"{name or 'This file'} is not a type that can be read. Use one of: {' '.join(SUPPORTED)}, or paste the text.")
    if not data:
        raise ParseError(f"{name} is empty.")
    if ext in TEXT_TYPES:
        parsed = Parsed(text=_decode(data, name), kind="meeting" if ext in (".vtt", ".srt") else "")
    elif ext == ".eml":
        parsed = _eml(data, name)
    elif ext == ".pdf":
        parsed = _pdf(data, name)
    else:
        parsed = _docx(data, name)
    if len(parsed.text) > MAX_TEXT_CHARS + 1024:
        raise too_long(name)
    parsed.text = clean(parsed.text)
    if not parsed.text:
        raise ParseError(f"No text could be read from {name}.")
    if len(parsed.text) > MAX_TEXT_CHARS:
        raise too_long(name)
    parsed.title = one_line(parsed.title) or one_line(PurePath(name).stem) or name
    parsed.author = one_line(parsed.author)
    return parsed


def _decode(data: bytes, name: str) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    if b"\x00" in data[:4096]:
        raise ParseError(f"{name} does not look like a text file.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


class _Strip(HTMLParser):
    """HTML to plain text: block tags become line breaks, scripts and styles go."""
    _BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "table", "ul", "ol", "hr"}
    _SKIP = {"script", "style", "head", "title"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skipping += 1
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP:
            self._skipping = max(0, self._skipping - 1)
        elif tag in self._BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self._skipping:
            self.parts.append(data)


def strip_html(html: str) -> str:
    parser = _Strip()
    parser.feed(html)
    parser.close()
    text = "".join(parser.parts).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n\s*", "\n\n", text).strip()


def _eml(data: bytes, name: str) -> Parsed:
    try:
        msg = message_from_bytes(data, policy=policy.default)
    except Exception as exc:  # the email package raises many kinds
        raise ParseError(f"{name} could not be read as an email.") from exc
    headers = {h: str(msg.get(h, "") or "").strip() for h in ("From", "To", "Date", "Subject")}
    if not any(headers.values()) and not msg.get_payload():
        raise ParseError(f"{name} could not be read as an email.")
    body = ""
    try:
        part = msg.get_body(preferencelist=("plain", "html"))
        if part is not None:
            body = part.get_content()
            if part.get_content_type() == "text/html":
                body = strip_html(body)
    except Exception as exc:
        raise ParseError(f"The body of {name} could not be decoded.") from exc
    if not str(body).strip():
        raise ParseError(f"{name} has no readable message text.")
    attachments = [a.get_filename() or "unnamed" for a in msg.iter_attachments()]
    occurred_on = ""
    if headers["Date"]:
        try:
            occurred_on = parsedate_to_datetime(headers["Date"]).date().isoformat()
        except (TypeError, ValueError):
            pass
    head = "\n".join(f"{h}: {v}" for h, v in headers.items() if v)
    note = ""
    if attachments:
        note = "Attachments were not read: " + ", ".join(attachments) + ". Add them as their own files."
    return Parsed(text=head + "\n\n" + str(body), title=headers["Subject"], author=headers["From"], occurred_on=occurred_on, kind="email", note=note)


def _pdf(data: bytes, name: str) -> Parsed:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ParseError(f"{name} is password protected and could not be read.")
        pages, size = [], 0
        for page in reader.pages:
            pages.append((page.extract_text() or "").strip())
            size += len(pages[-1])
            if size > MAX_TEXT_CHARS:
                raise too_long(name)
    except ParseError:
        raise
    except (PyPdfError, ValueError, KeyError, OSError, RecursionError) as exc:
        raise ParseError(f"{name} could not be read as a PDF.") from exc
    blank = [str(n) for n, text in enumerate(pages, start=1) if not text]
    if len(blank) == len(pages):
        raise ParseError(f"No text could be read from {name}. It may be a scan; scans are not read.")
    note = ""
    if blank:
        shown = ", ".join(blank[:20]) + (" and others" if len(blank) > 20 else "")
        note = f"No text could be read from page {shown} of {len(pages)}. Those pages may be scans or images." if len(blank) == 1 \
            else f"No text could be read from pages {shown} of {len(pages)}. Those pages may be scans or images."
    return Parsed(text="\n\n".join(p for p in pages if p), note=note)


def _docx(data: bytes, name: str) -> Parsed:
    import docx
    from docx.table import Table

    # A .docx is a zip: a small file can unpack to gigabytes. Look at what it says it holds first.
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            unpacked = sum(member.file_size for member in archive.infolist())
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise ParseError(f"{name} could not be read as a Word document.") from exc
    if unpacked > MAX_UNPACKED_BYTES:
        raise ParseError(f"{name} unpacks to far more than a document of its size should and was not opened.")
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:  # python-docx raises zipfile, KeyError and its own errors
        raise ParseError(f"{name} could not be read as a Word document.") from exc
    blocks: list[str] = []
    size = 0

    def keep(line: str) -> None:
        nonlocal size
        blocks.append(line)
        size += len(line)
        if size > MAX_TEXT_CHARS:
            raise too_long(name)

    for block in document.iter_inner_content():
        if isinstance(block, Table):
            for row in block.rows:
                cells = list(dict.fromkeys(cell.text.strip() for cell in row.cells))
                line = " | ".join(c for c in cells if c)
                if line:
                    keep(line)
        elif block.text.strip():
            keep(block.text.strip())
    props = document.core_properties
    return Parsed(text="\n\n".join(blocks), author=(props.author or "").strip(),
                  note="Text in headers, footers, footnotes and comments was not read.")
