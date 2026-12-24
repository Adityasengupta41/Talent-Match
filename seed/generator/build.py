# ruff: noqa
# One-off generator for the sample data, not app code.
"""Build the sample JDs and resumes into OUT (default ./out)."""

import sys
from pathlib import Path

from docx import Document
from docx.shared import Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    FrameBreak,
    ListFlowable,
    ListItem,
    PageTemplate,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
)

from data import JDS, RESUMES

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "out")

H1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=18, leading=22, spaceAfter=2)
SUB = ParagraphStyle("sub", fontName="Helvetica", fontSize=9.5, leading=12, textColor=colors.HexColor("#444444"))
H2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=11.5, leading=14, spaceBefore=9, spaceAfter=3,
                    textColor=colors.HexColor("#1f3a5f"))
BODY = ParagraphStyle("body", fontName="Helvetica", fontSize=9.8, leading=12.6, alignment=TA_LEFT)
ROLE = ParagraphStyle("role", parent=BODY, fontName="Helvetica-Bold")


def contact_line(r: dict) -> str:
    parts = [r["email"], r["phone"], r["location"], *r["links"]]
    return " | ".join(parts)


def bullets(items: list[str]) -> ListFlowable:
    return ListFlowable(
        [ListItem(Paragraph(t, BODY), leftIndent=10) for t in items],
        bulletType="bullet", start="•", leftIndent=10, bulletFontSize=8,
    )


def body_flow(r: dict, include_skills: bool = True) -> list:
    flow = [Paragraph("Summary", H2), Paragraph(r["summary"], BODY)]
    flow.append(Paragraph("Experience", H2))
    for title, org, dates, points in r["experience"]:
        flow.append(Paragraph(f"{title}, {org} &nbsp;&nbsp;<font color='#666666'>{dates}</font>", ROLE))
        flow.append(bullets(points))
        flow.append(Spacer(1, 3))
    if r["projects"]:
        flow.append(Paragraph("Projects", H2))
        for name, desc in r["projects"]:
            flow.append(Paragraph(f"<b>{name}:</b> {desc}", BODY))
    flow.append(Paragraph("Education", H2))
    for degree, school, dates in r["education"]:
        flow.append(Paragraph(f"<b>{degree}</b>, {school} ({dates})", BODY))
    if include_skills:
        flow += skills_flow(r)
    return flow


def skills_flow(r: dict) -> list:
    flow = [Paragraph("Skills", H2)]
    for group, items in r["skills"].items():
        flow.append(Paragraph(f"<b>{group}:</b> {items}", BODY))
    if r["certs"]:
        flow.append(Paragraph("Certifications", H2))
        flow.append(bullets(r["certs"]))
    return flow


def pdf_single(r: dict, path: Path) -> None:
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=16 * mm, bottomMargin=16 * mm, title=f"{r['name']} - Resume",
                            author=r["name"])
    doc.build([Paragraph(r["name"], H1), Paragraph(contact_line(r), SUB), *body_flow(r)])


def pdf_two_column(r: dict, path: Path) -> None:
    w, h = A4
    margin = 15 * mm
    side_w = 62 * mm
    gap = 7 * mm
    top_h = 24 * mm
    doc = BaseDocTemplate(str(path), pagesize=A4, title=f"{r['name']} - Resume", author=r["name"])
    header = Frame(margin, h - margin - top_h, w - 2 * margin, top_h, id="header", showBoundary=0)
    side = Frame(margin, margin, side_w, h - 2 * margin - top_h, id="side", showBoundary=0)
    main = Frame(margin + side_w + gap, margin, w - 2 * margin - side_w - gap, h - 2 * margin - top_h,
                 id="main", showBoundary=0)

    def background(canvas, _doc):
        canvas.saveState()
        canvas.setFillColor(colors.HexColor("#eef2f7"))
        canvas.rect(margin - 3 * mm, margin - 3 * mm, side_w + 5 * mm, h - 2 * margin - top_h + 3 * mm,
                    stroke=0, fill=1)
        canvas.restoreState()

    doc.addPageTemplates([PageTemplate(id="two", frames=[header, side, main], onPage=background)])
    contact = [Paragraph("Contact", H2)] + [Paragraph(x, BODY) for x in [r["email"], r["phone"], r["location"], *r["links"]]]
    flow = [Paragraph(r["name"], H1), Paragraph(r["summary"], SUB), FrameBreak(),
            *contact, *skills_flow(r), FrameBreak(), *body_flow(r, include_skills=False)]
    doc.build(flow)


def _docx_base(r: dict, contact_in_header: bool) -> Document:
    d = Document()
    style = d.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)
    if contact_in_header:
        hdr = d.sections[0].header.paragraphs[0]
        run = hdr.add_run(f"{r['name']}   |   {r['email']}   |   {r['phone']}   |   {r['location']}")
        run.font.size = Pt(9)
        title = d.add_paragraph()
        t = title.add_run("Curriculum Vitae")
        t.bold = True
        t.font.size = Pt(16)
    else:
        title = d.add_paragraph()
        t = title.add_run(r["name"])
        t.bold = True
        t.font.size = Pt(18)
        c = d.add_paragraph(contact_line(r))
        c.runs[0].font.color.rgb = RGBColor(0x44, 0x44, 0x44)
    return d


def _docx_heading(d: Document, text: str) -> None:
    p = d.add_paragraph()
    run = p.add_run(text.upper())
    run.bold = True
    run.font.size = Pt(11.5)
    run.font.color.rgb = RGBColor(0x1F, 0x3A, 0x5F)


def _docx_body(d: Document, r: dict) -> None:
    _docx_heading(d, "Profile")
    d.add_paragraph(r["summary"])
    _docx_heading(d, "Work Experience")
    for title, org, dates, points in r["experience"]:
        p = d.add_paragraph()
        p.add_run(f"{title}, {org}").bold = True
        p.add_run(f"    {dates}")
        for pt in points:
            d.add_paragraph(pt, style="List Bullet")
    if r["projects"]:
        _docx_heading(d, "Projects")
        for name, desc in r["projects"]:
            p = d.add_paragraph()
            p.add_run(f"{name}: ").bold = True
            p.add_run(desc)
    _docx_heading(d, "Education")
    for degree, school, dates in r["education"]:
        p = d.add_paragraph()
        p.add_run(degree).bold = True
        p.add_run(f", {school} ({dates})")


def _docx_skills_paragraphs(d: Document, r: dict) -> None:
    _docx_heading(d, "Skills")
    for group, items in r["skills"].items():
        p = d.add_paragraph()
        p.add_run(f"{group}: ").bold = True
        p.add_run(items)


def _docx_skills_table(d: Document, r: dict) -> None:
    _docx_heading(d, "Technical Skills")
    table = d.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    for group, items in r["skills"].items():
        cells = table.add_row().cells
        cells[0].text = group
        cells[1].text = items


def _docx_certs(d: Document, r: dict) -> None:
    if r["certs"]:
        _docx_heading(d, "Certifications")
        for c in r["certs"]:
            d.add_paragraph(c, style="List Bullet")


def docx_resume(r: dict, path: Path, variant: str) -> None:
    d = _docx_base(r, contact_in_header=(variant == "docx_header"))
    _docx_body(d, r)
    if variant == "docx_table":
        _docx_skills_table(d, r)
    else:
        _docx_skills_paragraphs(d, r)
    _docx_certs(d, r)
    d.core_properties.author = r["name"]
    d.core_properties.title = f"{r['name']} - Resume"
    d.save(str(path))


def main() -> None:
    (OUT / "jds").mkdir(parents=True, exist_ok=True)
    (OUT / "resumes").mkdir(parents=True, exist_ok=True)
    for name, text in JDS.items():
        (OUT / "jds" / name).write_text(text, encoding="utf-8")
    for r in RESUMES:
        layout = r["layout"]
        if layout == "pdf":
            pdf_single(r, OUT / "resumes" / f"{r['file']}.pdf")
        elif layout == "pdf2col":
            pdf_two_column(r, OUT / "resumes" / f"{r['file']}.pdf")
        else:
            docx_resume(r, OUT / "resumes" / f"{r['file']}.docx", layout)
    print(f"{len(JDS)} JDs, {len(RESUMES)} resumes -> {OUT}")


if __name__ == "__main__":
    main()
