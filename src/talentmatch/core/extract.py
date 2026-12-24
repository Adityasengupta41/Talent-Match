"""PDF or DOCX bytes in, plain text out."""

import hashlib
from dataclasses import dataclass

from talentmatch.core.health import (
    MAX_FILE_BYTES,
    MAX_UNPACKED_BYTES,
    CorruptFile,
    ExtractError,
    FileTooLarge,
    FileType,
    Inspection,
    NoTextFound,
    UnsupportedFile,
    inspect,
)

# The errors belong to reading a file, which health.py does. Callers import them from here.
__all__ = [
    "MAX_FILE_BYTES",
    "MAX_UNPACKED_BYTES",
    "CorruptFile",
    "ExtractError",
    "Extracted",
    "FileTooLarge",
    "NoTextFound",
    "UnsupportedFile",
    "extract_text",
]


@dataclass(frozen=True)
class Extracted:
    text: str
    page_count: int | None  # None for DOCX, which does not store its page count
    file_type: FileType
    sha256: str
    inspection: Inspection  # what the health report is made from


def extract_text(data: bytes, filename: str) -> Extracted:
    """Read the visible text of a resume. Raises an ExtractError if the file cannot be used."""
    seen = inspect(data, filename)
    if not seen.text:
        raise NoTextFound(
            "This PDF has no readable text. It is probably a scan or a photo. "
            "Upload a PDF exported from your word processor instead."
            if seen.file_type == "pdf"
            else "This Word file has no readable text."
        )
    return Extracted(
        text=seen.text,
        page_count=seen.page_count,
        file_type=seen.file_type,
        sha256=hashlib.sha256(data).hexdigest(),
        inspection=seen,
    )
