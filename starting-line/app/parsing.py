"""Turn an uploaded file into text. The binary is never kept.

Supported: .txt .md .vtt .srt (as text), .eml, .pdf, .docx.
Anything unreadable or empty raises ParseError with a message for the PM.
"""
from __future__ import annotations

import dataclasses
import io
import re
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass
from email import message_from_bytes, policy
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import PurePath

from .config import MAX_TEXT_CHARS, MAX_UPLOAD_BYTES

MAX_UNPACKED_BYTES = 60 * 1024 * 1024  # what a .docx may unpack to before it is opened
# What one compressed stream of a .pdf may unpack to. pypdf reads a whole page stream before any of its
# text reaches the text cap, so this is what bounds the time and memory one page can cost: twice the
# characters a whole source may hold is room for any page of text, and well under a whole upload.
MAX_PDF_STREAM_BYTES = min(MAX_UPLOAD_BYTES, MAX_TEXT_CHARS * 2)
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


class _TooMuchText(Exception):
    pass


_PDF_STREAM_LIMITS = ("zlib_maximum_output_length", "lzw_maximum_output_length", "run_length_maximum_output_length",
                      "brotli_maximum_output_length", "ascii85_maximum_output_length", "array_based_stream_maximum_output_length",
                      "maximum_declared_stream_length")


@contextmanager
def _pdf_limits():
    """A PDF's page is a compressed stream, and a few kilobytes can unpack to gigabytes. pypdf
    stops unpacking at limits of its own, which are generous; hold each of them to
    MAX_PDF_STREAM_BYTES, so a small file cannot cost what a far larger one would."""
    try:
        from pypdf import Configuration, apply_configuration
    except ImportError:  # pypdf before 7 keeps its limits as constants of one module
        import pypdf.filters as filters
        for name in ("ZLIB_MAX_OUTPUT_LENGTH", "LZW_MAX_OUTPUT_LENGTH", "RUN_LENGTH_MAX_OUTPUT_LENGTH"):
            if isinstance(getattr(filters, name, None), int):
                setattr(filters, name, min(getattr(filters, name), MAX_PDF_STREAM_BYTES))
        yield
        return
    known = {f.name for f in dataclasses.fields(Configuration)}
    with apply_configuration(**{name: MAX_PDF_STREAM_BYTES for name in _PDF_STREAM_LIMITS if name in known}):
        yield


def _pdf(data: bytes, name: str) -> Parsed:
    from pypdf import PdfReader
    from pypdf.errors import LimitReachedError, PyPdfError

    size = 0

    def count(text, *_):
        # Called with each piece of text as it is taken from a page, so the cap is enforced
        # during extraction: reading stops inside the page that goes over, before its text is built.
        nonlocal size
        size += len(text or "")
        if size > MAX_TEXT_CHARS + 1024:  # a little room for the spaces that are stripped afterwards
            raise _TooMuchText()

    try:
        with _pdf_limits():
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ParseError(f"{name} is password protected and could not be read.")
            pages, kept = [], 0
            for page in reader.pages:
                pages.append((page.extract_text(visitor_text=count) or "").strip())
                kept += len(pages[-1])
                if kept > MAX_TEXT_CHARS:
                    raise too_long(name)
    except ParseError:
        raise
    except _TooMuchText:
        raise too_long(name) from None
    except LimitReachedError as exc:
        raise ParseError(f"A page of {name} holds or unpacks to far more than a page should, so the file was not read.") from exc
    except MemoryError as exc:
        raise ParseError(f"{name} needs more memory to open than this machine has, so it was not read.") from exc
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
