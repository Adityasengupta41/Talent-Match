import hashlib
import io
import random
import zipfile
from collections.abc import Callable

import docx
import pymupdf
import pytest

from talentmatch.core.extract import (
    MAX_FILE_BYTES,
    MAX_UNPACKED_BYTES,
    CorruptFile,
    ExtractError,
    FileTooLarge,
    NoTextFound,
    UnsupportedFile,
    extract_text,
)

NOISE = random.Random(0).randbytes(2000)


NO_BODY = b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>'


def make_pdf(*pages: str, **save_options: object) -> bytes:
    with pymupdf.open() as document:
        for text in pages:
            document.new_page().insert_text((72, 72), text)
        return document.tobytes(**save_options)


def make_docx(build: Callable[[docx.document.Document], None]) -> bytes:
    document = docx.Document()
    build(document)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def rezip(data: bytes, changes: dict[str, bytes | None]) -> bytes:
    """Copy a DOCX with some parts replaced, added, or removed (None)."""
    with zipfile.ZipFile(io.BytesIO(data)) as source:
        parts: dict[str, bytes | None] = {name: source.read(name) for name in source.namelist()}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for name, content in (parts | changes).items():
            if content is not None:
                target.writestr(name, content)
    return buffer.getvalue()


SIMPLE_DOCX = make_docx(lambda document: document.add_paragraph("Asha Rao"))


def test_pdf_keeps_lines_and_pages() -> None:
    data = make_pdf("Asha   Rao\nPython and SQL", "Second page")
    result = extract_text(data, "My CV.PDF")
    assert result.text.splitlines() == ["Asha Rao", "Python and SQL", "", "Second page"]
    assert (result.page_count, result.file_type) == (2, "pdf")
    assert result.sha256 == hashlib.sha256(data).hexdigest()


def test_pdf_with_junk_before_the_header_is_read() -> None:
    assert extract_text(b"\xef\xbb\xbf\r\n" + make_pdf("Asha Rao"), "cv.pdf").text == "Asha Rao"


def test_joined_letters_are_split_so_quotes_can_match() -> None:
    with pymupdf.open() as document:
        page = document.new_page()
        writer = pymupdf.TextWriter(page.rect)
        writer.append((72, 72), "\ufb01nance o\ufb03ce", font=pymupdf.Font("cjk"))
        writer.write_text(page)
        data = document.tobytes()
    assert extract_text(data, "cv.pdf").text == "finance office"


def test_docx_reads_paragraphs_and_tables_in_order() -> None:
    def build(document: docx.document.Document) -> None:
        document.add_paragraph("Before the table")
        table = document.add_table(3, 2)
        table.cell(0, 0).merge(table.cell(0, 1)).text = "Skills"
        table.cell(1, 0).text = "Python"
        table.cell(1, 1).text = "3 years"
        table.cell(2, 0).text = "Nurse\nWard 4"
        table.cell(2, 1).add_table(1, 1).cell(0, 0).text = "Nested"
        document.add_paragraph("After the table")

    result = extract_text(make_docx(build), "cv.docx")
    assert result.text.splitlines() == [
        "Before the table",
        "Skills",
        "Python | 3 years",
        "Nurse",
        "Ward 4",
        "Nested",
        "After the table",
    ]
    assert (result.page_count, result.file_type) == (None, "docx")


def test_docx_reads_content_controls_and_text_boxes_once() -> None:
    def paragraph(text: str) -> str:
        return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"

    def control(content: str) -> str:
        return f"<w:sdt><w:sdtPr/><w:sdtContent>{content}</w:sdtContent></w:sdt>"

    box = f"<w:txbxContent>{paragraph('Box one')}{paragraph('Box two')}</w:txbxContent>"
    added = (
        control(paragraph("Block control") + control(paragraph("Nested control")))
        + f"<w:p>{control('<w:r><w:t>Inline control</w:t></w:r>')}</w:p>"
        + "<w:p><w:r><w:t>Host</w:t></w:r><w:r>"
        + '<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/'
        + f'markup-compatibility/2006"><mc:Choice Requires="wps">{box}</mc:Choice>'
        + f"<mc:Fallback><w:pict>{box}</w:pict></mc:Fallback></mc:AlternateContent>"
        + "</w:r></w:p>"
        + paragraph("End")
    )
    with zipfile.ZipFile(io.BytesIO(SIMPLE_DOCX)) as archive:
        xml = archive.read("word/document.xml").decode()
    data = rezip(
        SIMPLE_DOCX,
        {"word/document.xml": xml.replace("<w:sectPr", added + "<w:sectPr", 1).encode()},
    )
    assert extract_text(data, "cv.docx").text.splitlines() == [
        "Asha Rao",
        "Block control",
        "Nested control",
        "Inline control",
        "Host",
        "Box one",
        "Box two",
        "End",
    ]


def test_docx_name_and_email_only_in_the_header_are_read_after_the_body() -> None:
    def build(document: docx.document.Document) -> None:
        document.add_paragraph("Staff nurse, 4 years")
        header = document.sections[0].header
        header.paragraphs[0].text = "Asha Rao"
        header.add_paragraph("asha@example.com")

    result = extract_text(make_docx(build), "cv.docx")
    assert result.text == "Staff nurse, 4 years\n\nAsha Rao\nasha@example.com"


def test_headers_and_footers_repeated_across_sections_are_read_once() -> None:
    def build(document: docx.document.Document) -> None:
        document.add_paragraph("Body")
        document.add_section()  # linked: shows the first section's header
        own = document.add_section()
        own.header.is_linked_to_previous = False
        own.header.paragraphs[0].text = "Asha Rao"
        own.header.add_paragraph("Publications")
        document.sections[0].header.paragraphs[0].text = "Asha Rao"
        document.sections[0].footer.paragraphs[0].text = "asha@example.com"

    lines = extract_text(make_docx(build), "cv.docx").text.splitlines()
    assert lines == ["Body", "", "Asha Rao", "asha@example.com", "Publications"]


@pytest.mark.parametrize("shown", [True, False])
def test_special_headers_count_only_when_word_shows_them(shown: bool) -> None:
    def build(document: docx.document.Document) -> None:
        document.add_paragraph("Body")
        section = document.sections[0]
        section.first_page_header.paragraphs[0].text = "First page"
        section.even_page_footer.paragraphs[0].text = "Even page"
        section.different_first_page_header_footer = shown
        document.settings.odd_and_even_pages_header_footer = shown

    lines = extract_text(make_docx(build), "cv.docx").text.splitlines()
    assert lines == (["Body", "", "First page", "Even page"] if shown else ["Body"])


def test_header_text_inside_a_content_control_is_read() -> None:
    def build(document: docx.document.Document) -> None:
        document.add_paragraph("Body")
        document.sections[0].header.paragraphs[0].text = "Asha Rao"

    data = make_docx(build)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        name = next(n for n in archive.namelist() if n.startswith("word/header"))
        xml = archive.read(name).decode()
    wrapped = xml.replace("<w:p>", "<w:sdt><w:sdtContent><w:p>", 1).replace(
        "</w:p>", "</w:p></w:sdtContent></w:sdt>", 1
    )
    assert wrapped != xml
    assert extract_text(rezip(data, {name: wrapped.encode()}), "cv.docx").text == "Body\n\nAsha Rao"


def test_text_box_outside_a_paragraph_does_not_crash() -> None:
    with zipfile.ZipFile(io.BytesIO(SIMPLE_DOCX)) as archive:
        xml = archive.read("word/document.xml").decode()
    stray = "<w:txbxContent><w:p/></w:txbxContent><w:sectPr"
    data = rezip(SIMPLE_DOCX, {"word/document.xml": xml.replace("<w:sectPr", stray, 1).encode()})
    assert extract_text(data, "cv.docx").text == "Asha Rao"


def test_whitespace_is_tidied_but_line_breaks_stay() -> None:
    def build(document: docx.document.Document) -> None:
        for text in ("  Asha\u00a0\u00a0 Rao\t", "", "", "", "Nurse"):
            document.add_paragraph(text)

    assert extract_text(make_docx(build), "cv.docx").text == "Asha Rao\n\nNurse"


def test_image_only_pdf_has_no_text() -> None:
    with pymupdf.open() as document:
        page = document.new_page()
        picture = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 50, 50))
        picture.clear_with(200)
        page.insert_image(page.rect, pixmap=picture)
        data = document.tobytes()
    with pytest.raises(NoTextFound, match="scan"):
        extract_text(data, "scan.pdf")


def test_empty_docx_has_no_text() -> None:
    with pytest.raises(NoTextFound, match="Word file"):
        extract_text(make_docx(lambda document: None), "cv.docx")


@pytest.mark.parametrize(
    ("data", "filename"),
    [
        (NOISE, "random.pdf"),
        (b"", "empty.pdf"),
        (b"%PDF-1.7\n" + NOISE, "header-then-random.pdf"),
        (make_pdf("Asha Rao")[:400], "truncated.pdf"),
        (SIMPLE_DOCX, "docx-named.pdf"),
        (NOISE, "random.docx"),
        (b"", "empty.docx"),
        (b"PK\x03\x04" + NOISE, "header-then-random.docx"),
        (b"junk" + SIMPLE_DOCX, "junk-first.docx"),
        (SIMPLE_DOCX[: len(SIMPLE_DOCX) // 2], "truncated.docx"),
        (make_pdf("Asha Rao"), "pdf-named.docx"),
        (rezip(SIMPLE_DOCX, {"word/document.xml": b"<oops"}), "broken-xml.docx"),
        (rezip(SIMPLE_DOCX, {"word/document.xml": None}), "no-text-part.docx"),
        (rezip(SIMPLE_DOCX, {"word/document.xml": NO_BODY}), "no-body.docx"),
        (rezip(SIMPLE_DOCX, {"[Content_Types].xml": None}), "plain-zip.docx"),
    ],
    ids=lambda value: value if isinstance(value, str) else "",
)
def test_damaged_or_disguised_files_are_corrupt(data: bytes, filename: str) -> None:
    with pytest.raises(CorruptFile):
        extract_text(data, filename)


def test_password_protected_pdf_says_so() -> None:
    data = make_pdf(
        "Asha Rao", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="user", owner_pw="owner"
    )
    with pytest.raises(CorruptFile, match="password"):
        extract_text(data, "cv.pdf")


@pytest.mark.parametrize("filename", ["cv.txt", "cv.doc", "cv", "cv.pdf.exe"])
def test_other_file_types_are_unsupported(filename: str) -> None:
    with pytest.raises(UnsupportedFile):
        extract_text(make_pdf("Asha Rao"), filename)


def test_size_limit_is_exact() -> None:
    with pytest.raises(FileTooLarge, match="5 MB"):
        extract_text(b"%PDF-" + b"0" * (MAX_FILE_BYTES - 4), "cv.pdf")
    at_limit = make_pdf("Asha Rao")
    at_limit += b"\n" * (MAX_FILE_BYTES - len(at_limit))
    assert extract_text(at_limit, "cv.pdf").text == "Asha Rao"


def test_docx_that_unpacks_to_a_huge_size_is_refused() -> None:
    bomb = rezip(SIMPLE_DOCX, {"word/media/big.bin": b"0" * (MAX_UNPACKED_BYTES + 1)})
    assert len(bomb) < MAX_FILE_BYTES
    with pytest.raises(FileTooLarge, match="unpacked"):
        extract_text(bomb, "cv.docx")


def test_same_bytes_give_the_same_hash() -> None:
    data = make_pdf("Asha Rao")
    first = extract_text(data, "a.pdf")
    assert extract_text(data, "b.pdf").sha256 == first.sha256
    assert extract_text(make_pdf("Ben Roy"), "a.pdf").sha256 != first.sha256


def test_every_error_can_be_caught_as_one_type() -> None:
    for error in (UnsupportedFile, FileTooLarge, CorruptFile, NoTextFound):
        assert issubclass(error, ExtractError)
