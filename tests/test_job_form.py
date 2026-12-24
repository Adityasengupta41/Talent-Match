import pytest
from samples import make_rubric

from talentmatch.core.models import Weights
from talentmatch.ui.job_form import (
    ALIASES,
    MUST,
    NEED,
    NICE,
    SKILL,
    lines,
    skill_rows,
    skills_from_rows,
    slider_values,
    weights_from_sliders,
)


def row(skill: object, need: object = MUST, aliases: object = "") -> dict[str, object]:
    return {SKILL: skill, NEED: need, ALIASES: aliases}


def test_an_untouched_table_gives_back_the_same_skills() -> None:
    aliases = {"SQL": ["PostgreSQL", "MySQL"], "Excel": []}
    rubric = make_rubric(["SQL"], ["Excel"], skill_aliases=aliases)
    assert skills_from_rows(skill_rows(rubric)) == (["SQL"], ["Excel"], aliases)


def test_skills_can_be_added_removed_and_moved() -> None:
    rows = skill_rows(make_rubric(["SQL", "Python"], ["Excel"]))
    del rows[1]
    rows[0][NEED] = NICE
    rows[1][NEED] = MUST
    rows.append(row(" Data   cleaning ", None, float("nan")))
    skills = skills_from_rows(rows)
    assert skills.must_have == ["Excel", "Data cleaning"]
    assert skills.nice_to_have == ["SQL"]


def test_blank_rows_go_and_repeated_skills_merge() -> None:
    rows = [row(None), row("  "), row("SQL", NICE, "Postgres"), row("sql", MUST, "MySQL")]
    assert skills_from_rows(rows) == (["SQL"], [], {"SQL": ["Postgres", "MySQL"]})


def test_aliases_are_trimmed_without_blanks_repeats_or_the_skill_itself() -> None:
    rows = [row("CRM", MUST, " HubSpot ,, hubspot, crm,Zoho  CRM ")]
    assert skills_from_rows(rows).aliases == {"CRM": ["HubSpot", "Zoho CRM"]}


def test_sliders_are_normalised() -> None:
    weights = weights_from_sliders({"skills": 60, "experience": 60, "education": 0}, Weights())
    assert weights == Weights(skills=0.5, experience=0.5, education=0)
    nothing = {"skills": 0, "experience": 0, "education": 0}
    assert weights_from_sliders(nothing, Weights()) is None


def test_untouched_sliders_keep_the_saved_weights_exactly() -> None:
    saved = Weights(skills=1, experience=1, education=1)
    assert slider_values(saved) == {"skills": 33, "experience": 33, "education": 33}
    assert weights_from_sliders(slider_values(saved), saved) is saved
    assert slider_values(Weights()) == {"skills": 50, "experience": 30, "education": 20}


@pytest.mark.parametrize(("text", "expected"), [("", []), (" a \n\n b  c\n", ["a", "b c"])])
def test_lines(text: str, expected: list[str]) -> None:
    assert lines(text) == expected
