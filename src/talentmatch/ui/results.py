"""The recruiter's ranking as text and as a file. Does not import Streamlit."""

import csv
import io
from collections.abc import Sequence

from talentmatch.core.models import HealthCheck, HealthReport
from talentmatch.core.scoring import CONFIG
from talentmatch.db.data import Candidate

STUFFING_CHECKS = ("listed_skills", "repeated_words")

CSV_COLUMNS = [
    "Rank",
    "Name",
    "Score",
    "Label",
    "Skills %",
    "Experience %",
    "Education %",
    "Missing must-haves",
    "Status",
    "Source",
]


def display_name(candidate: Candidate, place: int) -> str:
    return (candidate.name or "").strip() or f"Candidate #{place}"


def source_name(candidate: Candidate) -> str:
    return "Applied via TalentMatch" if candidate.applied else "Uploaded by you"


def all_weak(candidates: Sequence[Candidate]) -> bool:
    return all(candidate.score < CONFIG.stretch_from for candidate in candidates)


def needs_human_look(candidates: Sequence[Candidate]) -> list[tuple[int, Candidate]]:
    """Return everyone whose CV may have been misread, with their place, whatever their score."""
    return [
        (place, candidate)
        for place, candidate in enumerate(candidates, start=1)
        if candidate.health and candidate.health.parse_confidence == "low"
    ]


def stuffing_problems(report: HealthReport) -> list[HealthCheck]:
    """Return the checks that found many skills without proof, or a word repeated too often."""
    return [c for c in report.checks if c.id in STUFFING_CHECKS and c.status != "ok"]


def review_reasons(report: HealthReport | None) -> list[str]:
    """Name what a recruiter should know about a CV file, for its card and for the table."""
    if report is None:
        return []
    found = {
        "Hidden text removed": report.hidden_text_removed,
        "Text aimed at AI screeners": report.injection_suspected,
        "Possible keyword stuffing": bool(stuffing_problems(report)),
    }
    return [reason for reason, is_found in found.items() if is_found]


def ranking_csv(candidates: Sequence[Candidate]) -> bytes:
    """Write the full ranking, best first, in the encoding that Excel recognises by itself."""
    file = io.StringIO(newline="")
    writer = csv.writer(file)
    writer.writerow(CSV_COLUMNS)
    for place, candidate in enumerate(candidates, start=1):
        parts = candidate.components
        writer.writerow(
            [
                place,
                _cell(display_name(candidate, place)),
                candidate.score,
                candidate.label,
                *(round(100 * part) for part in (parts.skills, parts.experience, parts.education)),
                _cell(", ".join(candidate.missing_must_have)),
                candidate.status,
                source_name(candidate),
            ]
        )
    return file.getvalue().encode("utf-8-sig")


def _cell(text: str) -> str:
    """A name such as "=HYPERLINK(...)" in a CV must not become a formula in the spreadsheet."""
    return f"'{text}" if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text
