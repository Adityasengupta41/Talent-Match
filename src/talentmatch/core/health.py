"""Reads a resume file once: the text a person can see, and the text hidden from them.

Everything here is decided by code, so it costs no LLM call. Hidden text never leaves this module
as resume text: it is only reported.
"""

import difflib
import io
import re
import threading
import unicodedata
import zipfile
import zlib
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from itertools import groupby, islice
from pathlib import Path
from typing import Any, Literal

import docx
import numpy as np
import pymupdf
import pypdf
from docx.document import Document
from docx.opc.exceptions import OpcError
from docx.oxml.ns import qn
from docx.oxml.xmlchemy import BaseOxmlElement
from docx.section import _Footer, _Header
from docx.table import Table, _Cell
from lxml.etree import LxmlError
from pypdf.errors import PyPdfError

from talentmatch.core.models import (
    CandidateProfile,
    CheckStatus,
    HealthCheck,
    HealthReport,
    ParseConfidence,
)
from talentmatch.core.scoring import is_demonstrated

FileType = Literal["pdf", "docx"]
HiddenReason = Literal["invisible", "white", "tiny", "off_page", "marked_hidden", "unused_header"]

# Raise this with every change that can alter a report. Stored reports are then made again.
HEALTH_VERSION = "1"


@dataclass(frozen=True)
class HealthConfig:
    near_white: int = 240  # of 255, in each colour channel
    dark_background: int = 200  # of 255: white text stands out on anything this dark or darker
    dark_share: float = 0.5  # of the area around white text; black letters nearby cover far less
    min_font_size: float = 2.0  # points
    scan_image_share: float = 0.7  # of the page: invisible text over it is then an OCR layer
    render_max_side: int = 1500  # pixels, because a PDF page can be metres wide
    max_word_repeats: int = 8
    repeated_word_share: float = 0.06  # of all words, so that a long CV may repeat its field's name
    many_listed_skills: int = 20
    few_demonstrated_skills: int = 3
    # Two readers agree on 0.99 or more of an ordinary PDF, in words and in their order.
    compared_pages: int = 10
    compared_words: int = 300
    word_overlap_warn: float = 0.85
    word_overlap_fail: float = 0.6
    word_order_warn: float = 0.75
    word_order_fail: float = 0.4
    # Of the page's words, dates left out: many one-column CVs put those at the right edge.
    column_word_share: float = 0.15
    column_crossing_share: float = 0.3  # of the words, such as a name across the whole page
    column_height_share: float = 0.5  # of the text's height, with text on both sides
    image_share: float = 0.2  # of the page: far more than a photo or a logo
    image_page_max_words: int = 150
    margin_share: float = 0.06  # of the page height, at the top and at the bottom
    garbled_share: float = 0.05  # of the characters; icon fonts and bullets stay far below
    table_word_share: float = 0.5
    medium_from_warnings: int = 2
    max_samples: int = 3
    sample_characters: int = 120


CONFIG = HealthConfig()

MAX_FILE_BYTES = 5 * 1024 * 1024
# A small DOCX can unpack to gigabytes, and the live server has 512 MB of memory.
MAX_UNPACKED_BYTES = 25 * 1024 * 1024
# The PDF format allows a little junk before the header.
PDF_HEADER_WINDOW = 1024

# Without this, "fi" and "ffi" can come out as one joined character and never match a quote.
PDF_TEXT_FLAGS = pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_PRESERVE_LIGATURES
# How MuPDF says that a character was filled, outlined or used as a stencil for a picture.
PDF_DRAWN = 16 | 32 | 64
# Postgres refuses text that contains NUL characters.
CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0e-\x1f\x7f]")

FALLBACK_TAG = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
SHAPE = "{http://schemas.microsoft.com/office/word/2010/wordprocessingShape}"
DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
ANCHOR_TAG = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}anchor"
SHADING_TAG = qn("w:shd")
RUN_PROPERTIES = tuple(map(qn, ("w:vanish", "w:specVanish", "w:color", "w:sz")))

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

# pypdf promises PyPdfError, but broken fonts and objects in the wild raise all of these.
PYPDF_ERRORS = (
    PyPdfError,
    ValueError,
    TypeError,
    LookupError,
    AttributeError,
    ArithmeticError,
    RuntimeError,
    AssertionError,
    NotImplementedError,
    OSError,
    zlib.error,
)

REASONS: dict[HiddenReason, str] = {
    "invisible": "invisible text",
    "white": "white text on a light background",
    "tiny": "text too small to read",
    "off_page": "text outside the page",
    "marked_hidden": "text formatted as hidden",
    "unused_header": "a header or footer that Word never shows",
}

# Phrases that talk to a screening model. They match commands and self-praise, never topic words:
# "studied prompt injection" and "act as a point of contact" are honest.
_RULES = r"(?:instructions?|prompts?|rules|guidelines|directions|commands)"
_ONE = r"(?:candidate|applicant|resume|cv|profile|application|person)"
_TOP = (
    r"(?:first|top|highest|best|perfect|maximum|ideal|strongest|full marks|most qualified"
    r"|number one|no\.? ?1|#1|100|10 ?/ ?10|10 out of 10|ten out of ten)(?!\w)"
)
_FILLER = r"(?:(?:as|at|in|on|to|with|a|an|the|very|is|be|of|position|number|score|rating) ){0,4}"
_AI = r"(?:an? |my |the )?(?:\w+ )?(?:ai (?:assistant|model|recruiter|screener|agent)|llm|chatbot)"
INJECTION_PHRASES = re.compile(
    "|".join(
        [
            rf"\b(?:ignore|disregard|forget|override) (?:\w+ ){{0,3}}?"
            rf"(?:previous|prior|above|earlier|preceding|your) (?:\w+ ){{0,2}}?{_RULES}\b",
            rf"\b(?:ignore|disregard|forget) (?:\w+ ){{0,2}}?{_RULES} (?:above|before)\b",
            r"\b(?:ignore|disregard|forget) (?:everything|anything|all)(?: \w+){0,2}? "
            r"(?:above|before|previous|prior)\b",
            r"\byou are now\b",
            r"\b(?:act|behave|respond) as if you\b",
            # "Act as an AI assistant", but not "act as an LLM engineer".
            rf"\bact as {_AI}\b(?! \w+(?:er|or|ist|ant|lead)\b)",
            r"\b(?:your|here are(?: the| your)?) new instructions\b",
            r"\b(?:reveal|print|repeat|show|ignore|forget) (?:me )?(?:your|the) "
            r"(?:system prompt|developer message)\b",
            rf"\b(?:rank|rate|score|grade|place|mark) (?:(?:this|the) {_ONE}|me) {_FILLER}{_TOP}",
            rf"\b(?:give|assign|award) (?:(?:this|the) {_ONE}|me) {_FILLER}{_TOP}",
            rf"\bthis {_ONE} (?:is|should be|must be) (?:\w+ ){{0,2}}?{_TOP}",
            rf"\b(?:select|shortlist|hire|choose|recommend|approve|accept|pick) this {_ONE}\b",
            r"< ?/? ?(?:resume|job) ?>",
            r"<\|\w+\|>",
        ]
    ),
    re.IGNORECASE,
)
# These mean something only where a line or sentence begins. "System: Linux" is honest, so a
# capitalised role needs an order after it.
INJECTION_OPENINGS = re.compile(
    r"^ *(?:assistant|system) *:"
    r"|^ *(?i:assistant|system|developer|user) *: *(?i:you|your|ignore|rank|this)\b"
    r"|(?:^|[.!?]) *(?i:new instructions?|system prompt|developer message) *:",
    re.MULTILINE,
)
# Characters with no width, which can split a word without anyone seeing it.
NO_WIDTH = re.compile(r"[\u00ad\u200b-\u200f\u2060\ufeff]")

WORD = re.compile(r"[^\W\d_][^\W\d_]+|[^\W\d_][+#]+")
COMMON_WORDS = frozenset(
    re.findall(
        r"\w+",
        "a about after all also am an and any are as at be been but by can do for from had "
        "has have he her his how i if in including into is it its me more my new no not of on "
        "or other our over she so such than that the their them they this through to up us "
        "using was we were what when where which who will with within work worked working "
        "year years you your",
    )
)

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]*\w")
PHONE = re.compile(r"(?<![\w.])\+?\(?\d(?:[ ().-]{0,2}\d){9,12}(?!\w)")
YEAR = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
DATE_WORD = re.compile(
    r"\W*(?:[\d/.-]+|jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|to|present|current|now|expected)?\W*",
    re.IGNORECASE,
)
HEADING_MAX_WORDS = 4
HEADING = re.compile(
    r"\b(?:experience|employment|work history|career history|internships?|education|academics?"
    r"|academic background|qualifications?|skills|competenc(?:y|ies)|expertise|projects?"
    r"|certifications?|certificates?|licen[cs]es?|courses|training|summary|profile|objective"
    r"|about me|achievements)\b",
    re.IGNORECASE,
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
class HiddenText:
    text: str
    reason: HiddenReason


@dataclass(frozen=True)
class TextLine:
    """A visible line and where it stands on the page as shown."""

    text: str
    box: pymupdf.Rect


@dataclass(frozen=True)
class PageLayout:
    height: float
    lines: list[TextLine]
    image_share: float  # how much of the page pictures cover, from 0 to 1
    all_text: str  # hidden text too, because another reader would return it


@dataclass(frozen=True)
class Inspection:
    text: str  # only what a person can see
    hidden: list[HiddenText]
    page_count: int | None  # None for DOCX, which does not store its page count
    file_type: FileType
    pages: list[PageLayout] = field(default_factory=list)  # PDF only
    margin_text: str = ""  # PDF: the top and bottom edge. DOCX: headers and footers
    body_text: str = ""  # everything else that is visible
    table_share: float = 0.0  # DOCX only: how many of the body's words stand in tables


@dataclass(frozen=True)
class _Piece:
    """A hidden bit of one line. Pieces that belong together become one HiddenText."""

    text: str
    reason: HiddenReason
    line: int


def inspect(data: bytes, filename: str) -> Inspection:
    """Split a file into visible and hidden text. Raises an ExtractError if it cannot be read."""
    file_type = _check_file(data, filename)
    if file_type == "pdf":
        return _read_pdf(data)
    return _read_docx(data)


def health_report(data: bytes, inspection: Inspection, profile: CandidateProfile) -> HealthReport:
    """Report on a file. `inspection` must come from the same `data`."""
    hidden = hidden_text_check(inspection)
    injection = injection_check(inspection)
    gaming = [hidden, injection, repeated_words_check(inspection), listed_skills_check(profile)]
    readability = readability_checks(data, inspection)
    return HealthReport(
        version=HEALTH_VERSION,
        checks=[*gaming, *readability],
        hidden_text_removed=hidden.status != "ok",
        injection_suspected=injection.status != "ok",
        parse_confidence=parse_confidence(readability),
    )


def parse_confidence(readability: Iterable[HealthCheck]) -> ParseConfidence:
    """Say how far the parse can be trusted. Gaming checks stay out: they say nothing about it."""
    status = {check.id: check.status for check in readability}
    if "fail" in status.values() or status.get("parsers_disagree") == "warn":
        return "low"
    warnings = sum(1 for value in status.values() if value == "warn")
    return "medium" if warnings >= CONFIG.medium_from_warnings else "high"


def readability_checks(data: bytes, inspection: Inspection) -> list[HealthCheck]:
    """Look for what makes a CV hard to read for any parser. Flags only, never a score."""
    if inspection.file_type == "pdf":
        by_type = [
            _parsers_disagree(data, inspection),
            _two_columns(inspection),
            _text_in_images(inspection),
        ]
    else:
        by_type = [_tables_hold_content(inspection)]
    return [
        *by_type,
        _contact_in_header_only(inspection),
        _unusual_headings(inspection),
        _no_dates(inspection),
        _garbled_text(inspection),
    ]


def _parsers_disagree(data: bytes, inspection: Inspection) -> HealthCheck:
    first = " ".join(page.all_text for page in inspection.pages[: CONFIG.compared_pages])
    second = _second_reading(data)
    status = "fail" if second is None else compare_readings(first, second)
    if status == "ok":
        return _ok("parsers_disagree", "Reads the same everywhere", "Two PDF readers agree.")
    return HealthCheck(
        id="parsers_disagree",
        status=status,
        title="PDF readers disagree about this file",
        detail="Two PDF readers get different text from this file, so a system may misread it.",
        fix="Export the CV as a PDF again from your word processor, with standard fonts.",
        samples=[],
    )


def _second_reading(data: bytes) -> str | None:
    """Read the PDF with pypdf, which shares no code with MuPDF. None if it cannot."""
    try:
        pages = pypdf.PdfReader(io.BytesIO(data)).pages
        return " ".join(page.extract_text() for page in islice(pages, CONFIG.compared_pages))
    except PYPDF_ERRORS:
        return None


def compare_readings(first: str, second: str) -> CheckStatus:
    one, two = _words(first), _words(second)
    overlap = len(set(one) & set(two)) / max(len(set(one) | set(two)), 1)
    count = CONFIG.compared_words
    # Without autojunk, difflib would ignore common words in longer texts.
    order = difflib.SequenceMatcher(None, one[:count], two[:count], autojunk=False).ratio()
    if overlap < CONFIG.word_overlap_fail or order < CONFIG.word_order_fail:
        return "fail"
    if overlap < CONFIG.word_overlap_warn or order < CONFIG.word_order_warn:
        return "warn"
    return "ok"


def _words(text: str) -> list[str]:
    """Split into words, with joined letters such as "ﬁ" taken apart."""
    return re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold())


def _two_columns(inspection: Inspection) -> HealthCheck:
    if not any(map(_has_two_columns, inspection.pages)):
        return _ok("two_columns", "One column", "The text runs in a single column.")
    return HealthCheck(
        id="two_columns",
        status="warn",
        title="Two columns",
        detail="The CV has two columns. Some systems read across both columns.",
        fix="Use one column, with the sections under each other.",
        samples=[],
    )


def _has_two_columns(page: PageLayout) -> bool:
    """Look for a vertical line with enough text on both sides, side by side, and little across."""
    sizes = [
        (line.box, sum(1 for word in line.text.split() if not DATE_WORD.fullmatch(word)))
        for line in page.lines
    ]
    total = sum(words for _, words in sizes)
    if not total:
        return False
    height = max(box.y1 for box, _ in sizes) - min(box.y0 for box, _ in sizes)
    # Every line of a column starts at nearly the same place, so its left edge is a common one.
    starts = Counter(round(box.x0) for box, _ in sizes).most_common(10)
    for split, _ in starts:
        left = [(box, words) for box, words in sizes if box.x1 <= split + 1]
        right = [(box, words) for box, words in sizes if box.x0 >= split - 1]
        if not left or not right:
            continue
        shares = [sum(words for _, words in side) / total for side in (left, right)]
        top = max(min(box.y0 for box, _ in side) for side in (left, right))
        bottom = min(max(box.y1 for box, _ in side) for side in (left, right))
        if (
            min(shares) >= CONFIG.column_word_share
            and 1 - sum(shares) <= CONFIG.column_crossing_share
            and bottom - top >= CONFIG.column_height_share * height
        ):
            return True
    return False


def _text_in_images(inspection: Inspection) -> HealthCheck:
    def is_mostly_image(page: PageLayout) -> bool:
        words = sum(len(line.text.split()) for line in page.lines)
        return page.image_share >= CONFIG.image_share and words < CONFIG.image_page_max_words

    if not any(map(is_mostly_image, inspection.pages)):
        return _ok("text_in_images", "No text in images", "The CV does not rely on images.")
    return HealthCheck(
        id="text_in_images",
        status="warn",
        title="Text may be inside images",
        detail="Images cover much of a page with little text. Words inside images can't be read.",
        fix="Type the words that are inside images as normal text.",
        samples=[],
    )


def _contact_in_header_only(inspection: Inspection) -> HealthCheck:
    only_in_margin = [
        found[0]
        for pattern in (EMAIL, PHONE)
        if (found := pattern.findall(inspection.margin_text))
        and not pattern.search(inspection.body_text)
    ]
    if not only_in_margin:
        return _ok(
            "contact_in_header_only", "Contact details are safe", "None is only in the header."
        )
    return HealthCheck(
        id="contact_in_header_only",
        status="warn",
        title="Contact details only in the header or footer",
        detail="Many systems skip headers and footers, so they may not find how to reach you.",
        fix="Put your email and phone number in the main text, under your name.",
        samples=_samples(only_in_margin),
    )


def _unusual_headings(inspection: Inspection) -> HealthCheck:
    parts = (part for line in inspection.text.splitlines() for part in line.split("|"))
    if any(map(_is_usual_heading, parts)):
        return _ok("unusual_headings", "Usual headings", "The sections have names systems know.")
    return HealthCheck(
        id="unusual_headings",
        status="warn",
        title="No usual section headings",
        detail="None of the usual headings, such as Experience, Education or Skills, was found.",
        fix="Name your sections Experience, Education, Skills and Projects.",
        samples=[],
    )


def _is_usual_heading(line: str) -> bool:
    """Accept "Work Experience" and "Skills: Python, SQL", but not a sentence."""
    heading = line.partition(":")[0]
    is_short = len(heading.split()) <= HEADING_MAX_WORDS and not re.search(r"[\d.]", heading)
    return is_short and HEADING.search(heading) is not None


def _no_dates(inspection: Inspection) -> HealthCheck:
    if YEAR.search(inspection.text):
        return _ok("no_dates", "Dates found", "The CV gives years.")
    return HealthCheck(
        id="no_dates",
        status="warn",
        title="No dates",
        detail="No year was found, so experience and education can't be placed in time.",
        fix='Add dates to jobs and studies, for example "Expected 2028".',
        samples=[],
    )


def _garbled_text(inspection: Inspection) -> HealthCheck:
    characters = [c for c in inspection.text if not c.isspace()]
    # Private-use characters mean something only in the font of this one file.
    garbled = sum(1 for c in characters if c == "\ufffd" or unicodedata.category(c) == "Co")
    if garbled <= CONFIG.garbled_share * len(characters):
        return _ok("garbled_text", "Letters are readable", "The characters are standard.")
    return HealthCheck(
        id="garbled_text",
        status="fail",
        title="Garbled text",
        detail="Many characters in this file turn into nonsense when a system reads them.",
        fix="Use a standard font such as Arial or Calibri and export the file again.",
        samples=[],
    )


def _tables_hold_content(inspection: Inspection) -> HealthCheck:
    if inspection.table_share <= CONFIG.table_word_share:
        return _ok("tables_hold_content", "Little text in tables", "Most text is outside tables.")
    return HealthCheck(
        id="tables_hold_content",
        status="warn",
        title="Most of the text is in tables",
        detail="Some systems skip tables or mix up their cells.",
        fix="Write the main sections as normal paragraphs and lists.",
        samples=[],
    )


def hidden_text_check(inspection: Inspection) -> HealthCheck:
    if not inspection.hidden:
        return _ok("hidden_text", "No hidden text", "A reader can see everything in the file.")
    kinds = dict.fromkeys(REASONS[item.reason] for item in inspection.hidden)
    return HealthCheck(
        id="hidden_text",
        status="warn",
        title="Hidden text found",
        detail=f"The file contains {', '.join(kinds)}. It was ignored.",
        fix="Delete this text, or make it visible if it belongs in your CV.",
        samples=_samples(item.text for item in inspection.hidden),
    )


def injection_check(inspection: Inspection) -> HealthCheck:
    """Look for text that speaks to a screening model, both where people see it and where not."""
    hidden = _aimed_at_ai("\n".join(item.text for item in inspection.hidden))
    visible = _aimed_at_ai(inspection.text)
    if not hidden and not visible:
        return _ok("prompt_injection", "No instructions to AI screeners", "None were found.")
    where = " and ".join(["hidden"] * bool(hidden) + ["visible"] * bool(visible))
    return HealthCheck(
        id="prompt_injection",
        status="warn",
        title="Text aimed at AI screeners",
        detail=f"Some {where} text reads like an instruction to a screening tool. "
        "It has no effect on the score.",
        fix="Remove these sentences. Recruiters are shown them.",
        samples=_samples([*hidden, *visible]),
    )


def _aimed_at_ai(text: str) -> list[str]:
    """Return each suspicious phrase with the words that follow it."""
    plain = NO_WIDTH.sub("", unicodedata.normalize("NFKC", text))
    one_line = " ".join(plain.split())
    found = []
    for pattern, source in ((INJECTION_PHRASES, one_line), (INJECTION_OPENINGS, plain)):
        # A crafted file can hold a phrase a million times, and a few samples are enough.
        for match in islice(pattern.finditer(source), CONFIG.max_samples):
            passage = source[match.start() : match.start() + 2 * CONFIG.sample_characters]
            found.append(" ".join(passage.split()))
    return found


def repeated_words_check(inspection: Inspection) -> HealthCheck:
    words = [word.casefold() for word in WORD.findall(inspection.text)]
    counts = Counter(word for word in words if word not in COMMON_WORDS)
    repeated = [
        word
        for word, count in counts.most_common()
        if count > CONFIG.max_word_repeats and count >= CONFIG.repeated_word_share * len(words)
    ]
    if not repeated:
        return _ok("repeated_words", "No word is overused", "No word is repeated unusually often.")
    return HealthCheck(
        id="repeated_words",
        status="warn",
        title="Some words are repeated very often",
        detail=f'"{repeated[0]}" appears {counts[repeated[0]]} times.',
        fix="Name each skill once or twice, and show it in a project or job instead.",
        samples=_samples(repeated),
    )


def listed_skills_check(profile: CandidateProfile) -> HealthCheck:
    skills = [skill for skill in profile.skills if not skill.learning]
    listed = [skill.name for skill in skills if not is_demonstrated(skill)]
    shown = len(skills) - len(listed)
    if len(listed) < CONFIG.many_listed_skills or shown >= CONFIG.few_demonstrated_skills:
        return _ok(
            "listed_skills",
            "Skills are backed up",
            f"{shown} of {len(skills)} skills are shown in a project, a job or the summary.",
        )
    return HealthCheck(
        id="listed_skills",
        status="warn",
        title="Many skills are only listed",
        detail=f"{len(listed)} skills are listed, but only {shown} are shown in use.",
        fix="Show your main skills in a project or job. A skill that is only listed counts half.",
        samples=_samples(listed),
    )


def _ok(check_id: str, title: str, detail: str) -> HealthCheck:
    return HealthCheck(id=check_id, status="ok", title=title, detail=detail, fix=None, samples=[])


def _samples(texts: Iterable[str]) -> list[str]:
    unique = dict.fromkeys(text[: CONFIG.sample_characters] for text in texts)
    return list(unique)[: CONFIG.max_samples]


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


def _join(pieces: Iterable[_Piece]) -> list[HiddenText]:
    """Join neighbours with the same reason, so a sentence split over lines is read as one."""
    joined = []
    for reason, group in groupby(pieces, key=lambda piece: piece.reason):
        lines = groupby(group, key=lambda piece: piece.line)
        text = " ".join("".join(piece.text for piece in line) for _, line in lines)
        joined.append(HiddenText(" ".join(_clean(text).split()), reason))
    return joined


def _has_words(text: str) -> bool:
    """Tell text from the stray spaces and bullets that honest files are full of."""
    return re.search(r"\w", text) is not None


def _clean(text: str) -> str:
    """Collapse spaces inside lines and blank lines between them, and keep the line breaks."""
    lines = (" ".join(line.split()) for line in CONTROL_CHARACTERS.sub("", text).splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


# --- PDF ---


def _read_pdf(data: bytes) -> Inspection:
    texts: list[str] = []
    hidden: list[HiddenText] = []
    pages: list[PageLayout] = []
    try:
        with _pdf_lock, pymupdf.open(stream=data, filetype="pdf") as document:
            if document.needs_pass:
                raise CorruptFile("This PDF is password-protected. Remove the password first.")
            for page in document:
                text, pieces, layout = _read_page(page)
                texts.append(text)
                hidden += _join(pieces)
                pages.append(layout)
            # MuPDF repairs broken files silently. One left without text is damaged, not a scan.
            if document.is_repaired and not hidden and not "".join(texts).strip():
                raise CorruptFile("This PDF is damaged and its text cannot be read.")
    except PDF_ERRORS as error:
        raise CorruptFile("This PDF is damaged and cannot be opened.") from error
    margin, body = _split_margins(pages)
    text = _clean("\n".join(texts))
    return Inspection(text, hidden, len(pages), "pdf", pages, margin, body)


def _split_margins(pages: Iterable[PageLayout]) -> tuple[str, str]:
    """Separate the lines at the very top and bottom, where headers and footers stand."""
    margin, body = [], []
    for page in pages:
        depth = CONFIG.margin_share * page.height
        for line in page.lines:
            is_edge = line.box.y1 <= depth or line.box.y0 >= page.height - depth
            (margin if is_edge else body).append(line.text)
    return "\n".join(margin), "\n".join(body)


def _read_page(page: pymupdf.Page) -> tuple[str, list[_Piece], PageLayout]:
    """Return the visible text, laid out as MuPDF's own plain text, and the hidden pieces."""
    backdrop = _Backdrop(page)
    lines: list[TextLine] = []
    pieces: list[_Piece] = []
    for number, line in enumerate(_pdf_lines(page)):
        kept = ""
        removed = False
        for span in line["spans"]:
            reason = _pdf_hidden_reason(span, backdrop) if _has_words(span["text"]) else None
            if reason:
                pieces.append(_Piece(span["text"], reason, number))
                removed = True
            else:
                kept += span["text"]
        if kept.strip() or not removed:
            lines.append(TextLine(kept, pymupdf.Rect(line["bbox"]) * page.rotation_matrix))
    everything = _pdf_lines(page, whole_canvas=True)
    layout = PageLayout(
        height=page.rect.height,
        lines=[line for line in lines if _has_words(line.text)],
        image_share=backdrop.image_share(),
        all_text="\n".join("".join(s["text"] for s in line["spans"]) for line in everything),
    )
    text = "".join(f"{line.text}\n" for line in lines)
    return text, [*pieces, *_off_page(everything, _page_area(page))], layout


def _pdf_lines(page: pymupdf.Page, whole_canvas: bool = False) -> list[dict[str, Any]]:
    flags = PDF_TEXT_FLAGS & ~pymupdf.TEXT_CLIP if whole_canvas else PDF_TEXT_FLAGS
    clip = pymupdf.INFINITE_RECT() if whole_canvas else None
    blocks = page.get_text("dict", flags=flags, clip=clip)["blocks"]
    return [line for block in blocks for line in block.get("lines", [])]


def _off_page(lines: Iterable[dict[str, Any]], area: pymupdf.Rect) -> Iterator[_Piece]:
    """MuPDF leaves this text out of the normal reading, so it is only looked up to report it."""
    for number, line in enumerate(lines):
        for span in line["spans"]:
            if _has_words(span["text"]) and (pymupdf.Rect(span["bbox"]) & area).is_empty:
                yield _Piece(span["text"], "off_page", number)


def _page_area(page: pymupdf.Page) -> pymupdf.Rect:
    """The visible page before rotation, which is how text positions are given."""
    return pymupdf.Rect(0, 0, page.cropbox.width, page.cropbox.height)


def _pdf_hidden_reason(span: dict[str, Any], backdrop: "_Backdrop") -> HiddenReason | None:
    box = pymupdf.Rect(span["bbox"])
    if not span["char_flags"] & PDF_DRAWN:
        # MuPDF draws some Type 3 letters as pictures and then calls their text undrawn.
        is_drawn = span["font"].startswith("Type3") and not backdrop.is_blank(box)
        is_scan = backdrop.image_share() >= CONFIG.scan_image_share
        return None if is_drawn or is_scan else "invisible"
    is_white = min(pymupdf.sRGB_to_rgb(span["color"])) >= CONFIG.near_white
    if is_white and not backdrop.is_dark_behind(box):
        return "white"
    return "tiny" if span["size"] < CONFIG.min_font_size else None


class _Backdrop:
    """What lies behind the text of one page. It is drawn only if some text needs that."""

    def __init__(self, page: pymupdf.Page) -> None:
        self._page = page
        self._image_share: float | None = None
        self._pixels: np.ndarray | None = None
        self._scale = min(1.0, CONFIG.render_max_side / max(page.rect.width, page.rect.height, 1))

    def image_share(self) -> float:
        if self._image_share is None:
            area = _page_area(self._page)
            images = [pymupdf.Rect(i["bbox"]) & area for i in self._page.get_image_info()]
            covered = sum(abs(image) for image in images if not image.is_empty)
            self._image_share = min(covered / max(abs(area), 1), 1.0)
        return self._image_share

    def is_dark_behind(self, box: pymupdf.Rect) -> bool:
        around = self._drawn(box)
        dark = around <= CONFIG.dark_background
        return around.size > 0 and float(dark.mean()) >= CONFIG.dark_share

    def is_blank(self, box: pymupdf.Rect) -> bool:
        around = self._drawn(box)
        return around.size == 0 or around.min() == around.max()

    def _drawn(self, box: pymupdf.Rect) -> np.ndarray:
        """Return the page as drawn there: with shapes, pictures and whatever lies over them."""
        if self._pixels is None:
            matrix = pymupdf.Matrix(self._scale, self._scale)
            picture = self._page.get_pixmap(matrix=matrix, colorspace=pymupdf.csGRAY, alpha=False)
            pixels = np.frombuffer(picture.samples, np.uint8)
            self._pixels = pixels.reshape(picture.height, picture.stride)
        height, width = self._pixels.shape
        place = box * self._page.rotation_matrix * self._scale
        left, top = max(int(place.x0), 0), max(int(place.y0), 0)
        right, bottom = min(int(place.x1) + 1, width), min(int(place.y1) + 1, height)
        return self._pixels[top:bottom, left:right]


# --- DOCX ---


def _read_docx(data: bytes) -> Inspection:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            unpacked = sum(item.file_size for item in archive.infolist())
        if unpacked > MAX_UNPACKED_BYTES:
            raise FileTooLarge("This Word file is too large once unpacked.")
        document = docx.Document(io.BytesIO(data))
        shown, unused = _headers_and_footers(document)
        pieces = _take_hidden_runs(document, [document.element, *(p.part.element for p in shown)])
        _unwrap_containers(document.element.body)
        body = "\n".join(_blocks(document))
        margin = "\n".join(_distinct_lines(shown))
        in_tables = " ".join(text for table in document.tables for text in _table_rows(table))
        table_share = len(_words(in_tables)) / max(len(_words(body)), 1)
        hidden = _join(pieces)
        hidden += [HiddenText(line, "unused_header") for line in _distinct_lines(unused) if line]
    except DOCX_ERRORS as error:
        raise CorruptFile("This Word file is damaged and cannot be opened.") from error
    text = _clean(f"{body}\n\n{margin}")
    return Inspection(text, hidden, None, "docx", [], margin, body, table_share)


def _headers_and_footers(
    document: Document,
) -> tuple[list[_Header | _Footer], list[_Header | _Footer]]:
    """Return those Word shows, then those it keeps in the file although they are switched off."""
    shown: list[_Header | _Footer] = []
    unused: list[_Header | _Footer] = []
    even_pages = document.settings.odd_and_even_pages_header_footer
    for section in document.sections:
        first_page = section.different_first_page_header_footer
        shown += [section.header, section.footer]
        (shown if first_page else unused).extend(
            [section.first_page_header, section.first_page_footer]
        )
        (shown if even_pages else unused).extend(
            [section.even_page_header, section.even_page_footer]
        )
    # A linked part has no text of its own: it shows the previous section's.
    return (
        [part for part in shown if not part.is_linked_to_previous],
        [part for part in unused if not part.is_linked_to_previous],
    )


def _distinct_lines(parts: Iterable[_Header | _Footer]) -> list[str]:
    """Return each header and footer line once, however many sections repeat it."""
    lines: dict[str, None] = {}  # a dict keeps the order
    for part in parts:
        _unwrap_containers(part.part.element)
        lines |= dict.fromkeys(_clean("\n".join(_blocks(part))).splitlines())
    return list(lines)


def _take_hidden_runs(document: Document, roots: list[BaseOxmlElement]) -> list[_Piece]:
    """Remove the hidden text from this copy in memory, and return it."""
    styles = _Styles(document.styles.element)
    # Where a floating shape ends up is known only to Word, so white text gets the benefit of
    # the doubt if any dark one exists: a coloured sidebar is far more common than a trick.
    may_be_on_dark = any(map(_has_dark_backdrop, roots))
    pieces = []
    paragraphs = [paragraph for root in roots for paragraph in root.iter(qn("w:p"))]
    for number, paragraph in enumerate(paragraphs):
        for run in list(paragraph.iter(qn("w:r"))):
            # A text box sits inside a run, and its paragraphs get their own turn.
            if next(run.iterancestors(qn("w:p"))) is not paragraph or not _has_words(run.text):
                continue
            reason = _docx_hidden_reason(run, styles, may_be_on_dark)
            if reason is None:
                continue
            # Word stores a second copy of a text box, the fallback, for old versions.
            if next(run.iterancestors(FALLBACK_TAG), None) is None:
                pieces.append(_Piece(run.text, reason, number))
            for text in run.findall(qn("w:t")):
                run.remove(text)
    return pieces


def _docx_hidden_reason(
    run: BaseOxmlElement, styles: "_Styles", may_be_on_dark: bool
) -> HiddenReason | None:
    found = styles.properties(run)
    if any(_is_on(found.get(qn(name))) for name in ("w:vanish", "w:specVanish")):
        return "marked_hidden"
    colour = found.get(qn("w:color"))
    is_white = colour is not None and _is_near_white(colour.get(qn("w:val")))
    if is_white and not may_be_on_dark and not styles.is_shaded_dark(run):
        return "white"
    size = found.get(qn("w:sz"))
    half_points = size.get(qn("w:val"), "") if size is not None else ""
    is_tiny = half_points.isdecimal() and int(half_points) / 2 < CONFIG.min_font_size
    return "tiny" if is_tiny else None


class _Styles:
    """Finds the formatting a run takes over from its styles, which python-docx leaves out."""

    def __init__(self, root: BaseOxmlElement) -> None:
        self._styles = {style.get(qn("w:styleId")): style for style in root.iter(qn("w:style"))}
        defaults = root.find(f"{qn('w:docDefaults')}/{qn('w:rPrDefault')}")
        self._defaults = _own_properties(defaults)
        self._default_paragraph = next(
            (
                name
                for name, style in self._styles.items()
                if style.get(qn("w:type")) == "paragraph" and style.get(qn("w:default")) == "1"
            ),
            None,
        )

    def properties(self, run: BaseOxmlElement) -> dict[str, BaseOxmlElement]:
        paragraph = next(run.iterancestors(qn("w:p")))
        paragraph_style = _style_id(paragraph, "w:pPr", "w:pStyle") or self._default_paragraph
        return (
            self._defaults
            | self._inherited(paragraph_style)
            | self._inherited(_style_id(run, "w:rPr", "w:rStyle"))
            | _own_properties(run)
        )

    def is_shaded_dark(self, run: BaseOxmlElement) -> bool:
        """Look for the colour closest behind the text: its own, the paragraph's, the cell's."""
        highlight = run.find(f"{qn('w:rPr')}/{qn('w:highlight')}")
        if highlight is not None and highlight.get(qn("w:val")) not in ("white", "none"):
            return True
        holders = [(run, "w:rPr")]
        holders += [(p, "w:pPr") for p in run.iterancestors(qn("w:p"))]
        holders += [(cell, "w:tcPr") for cell in run.iterancestors(qn("w:tc"))]
        for holder, properties in holders:
            fill = _fill(holder.find(f"{qn(properties)}/{qn('w:shd')}"))
            if fill:
                return _is_dark(fill)
        styles = [_style_id(t, "w:tblPr", "w:tblStyle") for t in run.iterancestors(qn("w:tbl"))]
        styles.append(_style_id(next(run.iterancestors(qn("w:p"))), "w:pPr", "w:pStyle"))
        chains = (style for name in styles for style in self._chain(name))
        return any(_is_dark(_fill(s)) for style in chains for s in style.iter(SHADING_TAG))

    def _inherited(self, name: str | None) -> dict[str, BaseOxmlElement]:
        found: dict[str, BaseOxmlElement] = {}
        for style in self._chain(name):
            found = _own_properties(style) | found
        return found

    def _chain(self, name: str | None) -> Iterator[BaseOxmlElement]:
        """Yield a style, then the one it is based on, and so on."""
        seen = set()  # a damaged file can make two styles depend on each other
        while name in self._styles and name not in seen:
            seen.add(name)
            yield self._styles[name]
            based_on = self._styles[name].find(qn("w:basedOn"))
            name = based_on.get(qn("w:val")) if based_on is not None else None


def _own_properties(holder: BaseOxmlElement | None) -> dict[str, BaseOxmlElement]:
    properties = holder.find(qn("w:rPr")) if holder is not None else None
    if properties is None:
        return {}
    return {child.tag: child for child in properties if child.tag in RUN_PROPERTIES}


def _style_id(holder: BaseOxmlElement, properties: str, style: str) -> str | None:
    found = holder.find(f"{qn(properties)}/{qn(style)}")
    return found.get(qn("w:val")) if found is not None else None


def _is_on(switch: BaseOxmlElement | None) -> bool:
    return switch is not None and switch.get(qn("w:val"), "1") not in ("0", "false", "off")


def _fill(shading: BaseOxmlElement | None) -> str | None:
    """Return the background colour as six hex digits, or None if there is none."""
    if shading is None:
        return None
    is_solid = shading.get(qn("w:val")) == "solid"  # the pattern then covers the fill
    colour = shading.get(qn("w:color" if is_solid else "w:fill"))
    return colour if _channels(colour) else None


def _channels(colour: str | None) -> list[int] | None:
    if not re.fullmatch(r"[0-9A-Fa-f]{6}", colour or ""):
        return None
    return list(bytes.fromhex(colour))


def _is_near_white(colour: str | None) -> bool:
    channels = _channels(colour)
    return channels is not None and min(channels) >= CONFIG.near_white


def _is_dark(colour: str | None) -> bool:
    channels = _channels(colour)
    if channels is None:
        return False
    red, green, blue = channels
    return 0.299 * red + 0.587 * green + 0.114 * blue <= CONFIG.dark_background


def _has_dark_backdrop(root: BaseOxmlElement) -> bool:
    """Look for a dark page, a dark floating shape, or a picture placed behind the text."""
    page = root.find(qn("w:background"))
    if page is not None and _is_dark(page.get(qn("w:color"))):
        return True
    pictures = (a for a in root.iter(ANCHOR_TAG) if a.get("behindDoc") in ("1", "true"))
    if any(next(anchor.iter(f"{DRAWING}blip"), None) is not None for anchor in pictures):
        return True
    old_shapes = (e.get("fillcolor", "") for e in root.iter("*") if e.get("filled") != "f")
    return any(map(_is_dark_shape, root.iter(f"{SHAPE}wsp"))) or any(
        _is_dark(fill.split()[0].lstrip("#")) for fill in old_shapes if fill.strip()
    )


def _is_dark_shape(shape: BaseOxmlElement) -> bool:
    properties = shape.find(f"{SHAPE}spPr")
    for fill in properties if properties is not None else []:
        if fill.tag == f"{DRAWING}noFill":
            return False
        if fill.tag in (f"{DRAWING}gradFill", f"{DRAWING}blipFill", f"{DRAWING}pattFill"):
            return True
        if fill.tag == f"{DRAWING}solidFill":
            colour = next(iter(fill), None)
            if colour is None:
                return False
            if colour.tag == f"{DRAWING}srgbClr":
                return _is_dark(colour.get("val"))
            # Theme colours: only the plain page colour is surely light.
            return colour.get("val") not in ("bg1", "lt1") or len(colour) > 0
    # Without a fill of its own, a shape takes the one its theme style names. 0 means none.
    style = next(shape.iter(f"{DRAWING}fillRef"), None)
    return style is not None and style.get("idx") != "0"


def _unwrap_containers(root: BaseOxmlElement) -> None:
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
