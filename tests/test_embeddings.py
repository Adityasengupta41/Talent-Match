import threading
import time
from datetime import date

import numpy as np
import pytest

from talentmatch.core import embeddings
from talentmatch.core.embeddings import Embedder, profile_text, rubric_text
from talentmatch.core.models import (
    CandidateProfile,
    EducationLevel,
    Evidence,
    JobRubric,
    PersonalInfo,
    Skill,
)


class CountingModel:
    def __init__(self) -> None:
        self.seen: list[str] = []

    def embed(self, documents: list[str]) -> list[list[float]]:
        self.seen += documents
        return [[len(text), 1.0] for text in documents]


def test_rows_are_unit_length_and_in_the_order_asked() -> None:
    vectors = Embedder(CountingModel).embed(["aaa", "b", "aaa"])
    assert np.linalg.norm(vectors, axis=1) == pytest.approx([1, 1, 1])
    assert vectors[0] == pytest.approx(np.array([3, 1]) / 10**0.5)
    assert vectors[1] == pytest.approx(np.array([1, 1]) / 2**0.5)
    assert (vectors[0] == vectors[2]).all()


def test_short_texts_are_remembered_and_long_ones_are_not() -> None:
    model = CountingModel()
    embedder = Embedder(lambda: model)
    long_text = "x" * 500
    embedder.embed(["SQL", long_text])
    embedder.embed(["SQL", long_text, "Excel"])
    assert model.seen == ["SQL", long_text, long_text, "Excel"]


def test_the_cache_stays_within_its_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(embeddings, "MAX_CACHED_VECTORS", 3)
    embedder = Embedder(CountingModel)
    for number in range(10):
        assert embedder.embed([f"skill {number}", "SQL"]).shape == (2, 2)
        assert len(embedder._cache) <= 3


def test_no_texts_need_no_model() -> None:
    def refuse() -> CountingModel:
        raise AssertionError("the model was loaded")

    assert Embedder(refuse).embed([]).shape == (0, 384)


def test_the_model_is_loaded_once_even_from_many_threads() -> None:
    loads: list[int] = []

    def load() -> CountingModel:
        loads.append(1)
        time.sleep(0.05)
        return CountingModel()

    embedder = Embedder(load)
    assert loads == []
    threads = [threading.Thread(target=embedder.embed, args=([f"t{i}"],)) for i in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert loads == [1]


def test_texts_to_embed_leave_out_personal_details() -> None:
    profile = CandidateProfile(
        personal=PersonalInfo(
            name="Asha Rao", email=None, phone=None, links=[], location="Pune", colleges=["KIIT"]
        ),
        skills=[Skill(name="Triage", evidence=[Evidence(quote="Triage", section="skills")])],
        work_periods=[],
        stated_years_experience=2,
        read_on=date(2026, 12, 24),
        education_level=EducationLevel.BACHELOR,
        titles=["Ward nurse"],
        summary="A nurse.",
    )
    assert profile_text(profile) == "A nurse.\nWard nurse\nTriage"
    rubric = JobRubric(
        title="Nurse",
        must_have_skills=["Triage"],
        nice_to_have_skills=["Hindi"],
        min_years_experience=0,
        internships_count=False,
        required_education_level=EducationLevel.NONE,
        location=None,
        deal_breakers=["Night shifts"],
    )
    assert rubric_text(rubric) == "Nurse\nTriage, Hindi"
