"""PDF or DOCX bytes in, plain text out."""

import hashlib
import io
import re
import threading
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import docx
import pymupdf
from docx.document import Document
from docx.opc.exceptions import OpcError
from docx.oxml.ns import qn
from docx.oxml.xmlchemy import BaseOxmlElement
from docx.section import _Footer, _Header
from docx.table import Table, _Cell
from lxml.etree import LxmlError

FileType = Literal["pdf", "docx"]

MAX_FILE_BYTES = 5 * 1024 * 1024
# A small DOCX can unpack to gigabytes, and the live server has 512 MB of memory.
MAX_UNPACKED_BYTES = 25 * 1024 * 1024
# The PDF format allows a little junk before the header.
PDF_HEADER_WINDOW = 1024

# Without this, "fi" and "ffi" can come out as one joined character and never match a quote.
PDF_TEXT_FLAGS = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES
# Postgres refuses text that contains NUL characters.
CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0e-\x1f\x7f]")

FALLBACK_TAG = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"

PDF_ERRORS = (RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase)
DOCX_ERRORS = (
    zipfile.BadZipFile,
    zlib.error,
    OpcError,
    LxmlError,
    KeyError,
    AttributeError,  # python-docx assumes parts that a damaged file may lack
    ValueError,
    RuntimeError,
    EOFError,
)

# MuPDF must not run in two threads at once, and Streamlit serves each visitor in its own thread.
_pdf_lock = threading.Lock()


class ExtractError(Exception):
    """The file cannot be used. The message is plain and safe to show to a visitor."""


class UnsupportedFile(ExtractError):
    pass


class FileTooLarge(ExtractError):
    pass


class CorruptFile(ExtractError):
    pass


class NoTextFound(ExtractError):
    pass


@dataclass(frozen=True)
class Extracted:
    text: str
    page_count: int | None  # None for DOCX, which does not store its page count
    file_type: FileType
    sha256: str


def extract_text(data: bytes, filename: str) -> Extracted:
    """Read the text of a resume. Raises an ExtractError if the file cannot be used."""
    file_type = _check_file(data, filename)
    page_count: int | None = None
    if file_type == "pdf":
        raw_text, page_count = _read_pdf(data)
    else:
        raw_text = _read_docx(data)
    text = _clean(raw_text)
    if not text:
        raise NoTextFound(
            "This PDF has no readable text. It is probably a scan or a photo. "
            "Upload a PDF exported from your word processor instead."
            if file_type == "pdf"
            else "This Word file has no readable text."
        )
    return Extracted(text, page_count, file_type, hashlib.sha256(data).hexdigest())


def _check_file(data: bytes, filename: str) -> FileType:
    extension = Path(filename).suffix.lower()
    if extension not in (".pdf", ".docx"):
        raise UnsupportedFile("Only PDF and DOCX files are supported.")
    if len(data) > MAX_FILE_BYTES:
        raise FileTooLarge("The file is larger than 5 MB.")
    if extension == ".pdf":
        if b"%PDF-" not in data[:PDF_HEADER_WINDOW]:
            raise CorruptFile("This file is named .pdf but is not a valid PDF.")
        return "pdf"
    if not data.startswith(b"PK\x03\x04"):
        raise CorruptFile("This file is named .docx but is not a valid Word file.")
    return "docx"


def _read_pdf(data: bytes) -> tuple[str, int]:
    try:
        with _pdf_lock, pymupdf.open(stream=data, filetype="pdf") as document:
            if document.needs_pass:
                raise CorruptFile("This PDF is password-protected. Remove the password first.")
            pages = [page.get_text(flags=PDF_TEXT_FLAGS) for page in document]
            # MuPDF repairs broken files silently. One left without text is damaged, not a scan.
            if document.is_repaired and not "".join(pages).strip():
                raise CorruptFile("This PDF is damaged and its text cannot be read.")
    except PDF_ERRORS as error:
        raise CorruptFile("This PDF is damaged and cannot be opened.") from error
    return "\n".join(pages), len(pages)


def _read_docx(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            unpacked = sum(item.file_size for item in archive.infolist())
        if unpacked > MAX_UNPACKED_BYTES:
            raise FileTooLarge("This Word file is too large once unpacked.")
        document = docx.Document(io.BytesIO(data))
        _unwrap_hidden_text(document.element.body)
        return "\n".join([*_blocks(document), "", *_header_footer_lines(document)])
    except DOCX_ERRORS as error:
        raise CorruptFile("This Word file is damaged and cannot be opened.") from error


def _header_footer_lines(document: Document) -> list[str]:
    """Return each header and footer line once, however many sections repeat it."""
    lines: dict[str, None] = {}  # a dict keeps the order
    for section in document.sections:
        parts = [section.header, section.footer]
        # Word keeps these when they are switched off, but then no reader sees them.
        if section.different_first_page_header_footer:
            parts += [section.first_page_header, section.first_page_footer]
        if document.settings.odd_and_even_pages_header_footer:
            parts += [section.even_page_header, section.even_page_footer]
        for part in parts:
            # A linked part has no text of its own: it shows the previous section's.
            if not part.is_linked_to_previous:
                _unwrap_hidden_text(part.part.element)
                text = _clean("\n".join(_blocks(part)))
                lines |= dict.fromkeys(text.splitlines())
    return list(lines)


def _unwrap_hidden_text(root: BaseOxmlElement) -> None:
    """Move text out of content controls and text boxes, which python-docx skips.

    Word's own resume templates use both. Only this copy in memory changes.
    """
    for control in list(root.iter(qn("w:sdt"))):
        content = control.find(qn("w:sdtContent"))
        for child in list(content) if content is not None else []:
            control.addprevious(child)
        control.getparent().remove(control)
    for box in list(root.iter(qn("w:txbxContent"))):
        host = next(box.iterancestors(qn("w:p")), None)
        # Word stores a second copy of the same box, the fallback, for old versions.
        is_copy = next(box.iterancestors(FALLBACK_TAG), None) is not None
        if host is not None and not is_copy:
            for child in reversed(list(box)):
                host.addnext(child)


def _blocks(container: Document | _Cell | _Header | _Footer) -> Iterator[str]:
    """Yield the text of paragraphs and table rows in reading order."""
    for block in container.iter_inner_content():
        if isinstance(block, Table):
            yield from _table_rows(block)
        else:
            yield block.text


def _table_rows(table: Table) -> Iterator[str]:
    seen = set()
    for row in table.rows:
        cells = []
        for cell in row.cells:
            # A merged cell is returned once for every grid position it covers.
            if cell._tc not in seen:
                seen.add(cell._tc)
                cells.append("\n".join(_blocks(cell)).strip())
        cells = [text for text in cells if text]
        # Many resumes use a table for page layout. Cells with several lines keep them.
        yield ("\n" if any("\n" in text for text in cells) else " | ").join(cells)


def _clean(text: str) -> str:
    """Collapse spaces inside lines and blank lines between them, and keep the line breaks."""
    lines = (" ".join(line.split()) for line in CONTROL_CHARACTERS.sub("", text).splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
