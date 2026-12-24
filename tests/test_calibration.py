"""Checks the match rules against the real model. Skip with: pytest -m "not real_model"."""

from datetime import date

import pytest
from fakes import FakeLLM
from fastembed import TextEmbedding
from skill_pairs import (
    CV_SKILLS,
    JOB_SKILLS,
    SHOULD_MATCH,
    SHOULD_NOT_MATCH,
    TOOLS_NOT_IN_CV,
    UNRELATED_TO_CV,
)

from talentmatch.config import EMBEDDING_CACHE_DIR, EMBEDDING_MODEL
from talentmatch.core.embeddings import Embedder
from talentmatch.core.models import (
    CandidateProfile,
    EducationLevel,
    Evidence,
    PersonalInfo,
    Skill,
    Weights,
)
from talentmatch.core.parsing import parse_job
from talentmatch.core.scoring import score

pytestmark = pytest.mark.real_model


@pytest.fixture(scope="module")
def embedder() -> Embedder:
    try:
        model = TextEmbedding(
            EMBEDDING_MODEL, cache_dir=str(EMBEDDING_CACHE_DIR), local_files_only=True
        )
    except ValueError:
        pytest.skip("the model is not downloaded yet: run `uv run talentmatch doctor`")
    return Embedder(lambda: model)


def matched(owned: list[str], wanted: list[str], embedder: Embedder) -> set[str]:
    """Send the skills through the real job clean-up and the real scoring."""
    known = {skill["name"]: skill for skill in JOB_SKILLS}
    unknown = {"is_tool": False, "aliases": []}
    reply = {
        "title": "Job",
        "must_have_skills": [known.get(name, {"name": name} | unknown) for name in wanted],
        "nice_to_have_skills": [],
        "min_years_experience": 0,
        "internships_count": False,
        "required_education_level": "none",
        "location": None,
        "deal_breakers": [],
    }
    profile = CandidateProfile(
        personal=PersonalInfo(
            name=None, email=None, phone=None, links=[], location=None, colleges=[]
        ),
        skills=[Skill(name=n, evidence=[Evidence(quote=n, section="skills")]) for n in owned],
        work_periods=[],
        stated_years_experience=0,
        read_on=date(2026, 12, 24),
        education_level=EducationLevel.NONE,
        titles=[],
        summary="",
    )
    result = score(profile, parse_job("x", FakeLLM(reply)), Weights(), embedder)
    return {match.skill for match in result.matched_skills}


def test_different_skills_do_not_match(embedder: Embedder) -> None:
    assert [p for p in SHOULD_NOT_MATCH if matched([p[0]], [p[1]], embedder)] == []


def test_equivalent_skills_match(embedder: Embedder) -> None:
    # Known misses: no alias in this reply is exactly one of these candidate skills.
    assert [p for p in SHOULD_MATCH if not matched([p[0]], [p[1]], embedder)] == [
        ("bookkeeping", "accounts management"),
        ("customer service", "client support"),
    ]


def test_one_shared_word_in_an_alias_is_not_a_match(embedder: Embedder) -> None:
    # Computer vision has the alias "machine vision".
    assert matched(["Machine Learning"], ["Computer vision"], embedder) == set()


@pytest.mark.parametrize("owned", ["JavaScript", "JavaScript development"])
def test_java_is_not_javascript(owned: str, embedder: Embedder) -> None:
    assert matched([owned], ["Java development"], embedder) == set()


def test_a_whole_cv_does_not_match_skills_it_lacks(embedder: Embedder) -> None:
    assert matched(CV_SKILLS, UNRELATED_TO_CV, embedder) == set()
    assert matched(CV_SKILLS, TOOLS_NOT_IN_CV, embedder) == set()
