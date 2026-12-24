from datetime import date

import pytest
from pydantic import ValidationError

from talentmatch.core.models import (
    CandidateProfile,
    EducationLevel,
    Evidence,
    PersonalInfo,
    Skill,
    Weights,
    WorkPeriod,
)


def test_default_weights() -> None:
    assert Weights().model_dump() == {"skills": 0.5, "experience": 0.3, "education": 0.2}


def test_weights_are_normalised_and_survive_saving() -> None:
    weights = Weights(skills=3, experience=2, education=2)
    assert weights.skills == pytest.approx(3 / 7)
    assert sum(weights.model_dump().values()) == pytest.approx(1.0)
    assert Weights.model_validate_json(weights.model_dump_json()) == weights


@pytest.mark.parametrize(
    "values",
    [
        {"skills": 0, "experience": 0, "education": 0},
        {"skills": -1, "experience": 1, "education": 1},
        {"skills": float("nan")},
        {"skills": float("inf")},
    ],
)
def test_unusable_weights_are_refused(values: dict[str, float]) -> None:
    with pytest.raises(ValidationError):
        Weights(**values)


def test_weights_cannot_be_changed_afterwards() -> None:
    with pytest.raises(ValidationError):
        Weights().skills = 0.9


def test_education_levels_are_ordered() -> None:
    assert list(EducationLevel) == sorted(EducationLevel)
    assert EducationLevel.DIPLOMA < EducationLevel.BACHELOR < EducationLevel.PHD


def test_profile_survives_saving_and_keeps_personal_details_apart() -> None:
    profile = CandidateProfile(
        personal=PersonalInfo(
            name="Asha Rao", email=None, phone=None, links=[], location=None, colleges=["KIIT"]
        ),
        skills=[Skill(name="SQL", evidence=[Evidence(quote="Wrote SQL", section="projects")])],
        work_periods=[WorkPeriod(kind="internship", start="2025-08", end=None)],
        stated_years_experience=0,
        read_on=date(2026, 12, 24),
        education_level=EducationLevel.BACHELOR,
        titles=[],
        summary="A student.",
    )
    assert CandidateProfile.model_validate_json(profile.model_dump_json()) == profile
    blind = profile.model_dump_json(exclude={"personal"})
    assert "Asha" not in blind
    assert "KIIT" not in blind


def test_profiles_saved_before_the_progress_flags_still_load() -> None:
    assert Skill.model_validate({"name": "SQL", "evidence": []}).learning is False
    saved = {
        "personal": dict.fromkeys(("name", "email", "phone", "location"))
        | {"links": [], "colleges": []},
        "skills": [],
        "work_periods": [],
        "stated_years_experience": 0,
        "read_on": "2026-12-24",
        "education_level": 3,
        "titles": [],
        "summary": "",
    }
    assert CandidateProfile.model_validate(saved).education_in_progress is False


def test_unknown_section_is_refused() -> None:
    with pytest.raises(ValidationError):
        Evidence(quote="Wrote SQL", section="hobbies")
