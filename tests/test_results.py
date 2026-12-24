import csv
import io
from dataclasses import replace

import pytest
from samples import flagged_report, make_report, stuffed_report

from talentmatch.core.models import ComponentScores, MatchedSkill
from talentmatch.db.data import Candidate
from talentmatch.ui.cards import candidate_card
from talentmatch.ui.results import (
    all_weak,
    display_name,
    needs_human_look,
    ranking_csv,
    review_reasons,
)

ASHA = Candidate(
    match_id="m1",
    resume_id="r1",
    name="Asha Rao",
    applied=True,
    score=74.99,
    label="Stretch",
    components=ComponentScores(skills=0.75, experience=1, education=0.5),
    must_have_multiplier=0.75,
    matched_skills=[
        MatchedSkill(
            skill="SQL",
            matched_to="SQL",
            method="exact",
            alias=None,
            similarity=None,
            quote="Used SQL daily",
            section="experience",
            demonstrated=True,
        )
    ],
    missing_must_have=["Excel", "Tableau"],
    missing_nice_to_have=["AWS"],
    verdict="A partial fit.",
    status="shortlisted",
)
UNNAMED = replace(ASHA, name=" ", applied=False, score=40, label="Skip", status="new")


def test_csv_has_every_candidate_in_order_and_opens_in_excel() -> None:
    data = ranking_csv([ASHA, UNNAMED])
    assert data.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    assert rows == [
        ["Rank", "Name", "Score", "Label", "Skills %", "Experience %", "Education %"]
        + ["Missing must-haves", "Status", "Source"],
        ["1", "Asha Rao", "74.99", "Stretch", "75", "100", "50"]
        + ["Excel, Tableau", "shortlisted", "Applied via TalentMatch"],
        ["2", "Candidate #2", "40", "Skip", "75", "100", "50"]
        + ["Excel, Tableau", "new", "Uploaded by you"],
    ]


@pytest.mark.parametrize("start", ["=", "+", "-", "@"])
def test_a_name_cannot_become_a_spreadsheet_formula(start: str) -> None:
    text = ranking_csv([replace(ASHA, name=f"{start}1+1")]).decode("utf-8-sig")
    assert f",'{start}1+1," in text


@pytest.mark.parametrize(("name", "shown"), [("Asha", "Asha"), (None, "Candidate #3")])
def test_name_fallback(name: str | None, shown: str) -> None:
    assert display_name(replace(ASHA, name=name), 3) == shown


def test_all_weak_means_nobody_reaches_50() -> None:
    assert all_weak([UNNAMED])
    assert not all_weak([UNNAMED, replace(UNNAMED, score=50)])


def test_the_card_shows_score_gap_proof_and_source() -> None:
    html = candidate_card(ASHA, 1)
    assert "1. Asha Rao" in html
    assert "<strong>74</strong>" in html  # never rounded up into the next label
    assert "lower the score by 25%" in html
    assert '<span class="chip chip-must">Excel</span>' in html
    assert '<span class="chip chip-nice">AWS</span>' in html
    assert "“Used SQL daily”" in html and "A partial fit." in html
    assert "Applied via TalentMatch" in html


def test_a_name_from_a_cv_cannot_add_html() -> None:
    assert "<img" not in candidate_card(replace(ASHA, name="<img src=x>"), 1)


def test_the_card_marks_skills_that_are_only_listed() -> None:
    assert "listed only" not in candidate_card(ASHA, 1)
    listed = ASHA.matched_skills[0].model_copy(update={"demonstrated": False})
    assert "SQL · listed only" in candidate_card(replace(ASHA, matched_skills=[listed]), 1)


def test_a_misread_cv_needs_a_human_look_even_in_last_place() -> None:
    unsure = replace(UNNAMED, score=1, health=make_report(parse_confidence="low"))
    fine = replace(ASHA, health=make_report(parse_confidence="medium"))
    assert needs_human_look([fine, UNNAMED, unsure]) == [(3, unsure)]


def test_the_reasons_to_review_a_cv_are_named_in_words() -> None:
    assert review_reasons(None) == review_reasons(make_report()) == []
    assert review_reasons(flagged_report()) == ["Hidden text removed", "Text aimed at AI screeners"]
    repeated = stuffed_report()
    repeated.checks[0].id = "repeated_words"
    for report in (stuffed_report(), repeated):
        assert review_reasons(report) == ["Possible keyword stuffing"]
