from datetime import date
from typing import Any

import pytest

from talentmatch.core import scoring
from talentmatch.core.embeddings import Embedder
from talentmatch.core.models import (
    CandidateProfile,
    EducationLevel,
    Evidence,
    JobRubric,
    MatchResult,
    PersonalInfo,
    Section,
    Skill,
    Weights,
    WorkPeriod,
)
from talentmatch.core.scoring import (
    best_evidence,
    inputs_hash,
    is_demonstrated,
    is_list_quote,
    label_for,
    score,
    years_of_experience,
)

# Cosine similarity to "ledger keeping": 0.8 for "account books", 0.6 for "simple sums".
# Any other text raises a KeyError, so these tests also prove that single words are never embedded.
VECTORS = {
    "ledger keeping": [1, 0, 0, 0],
    "account books": [0.8, 0.6, 0, 0],
    "simple sums": [0.6, 0, 0.8, 0],
    "Retrieval (RAG)": [0, 0, 0, 1],
    "Ledgers (triage)": [0, 0, 0, 1],
    # "First aid" is close to "life support" (0.9) and "wound care" (0.8). "minor injuries" is
    # close to "wound care" only (0.76).
    "First aid": [0, 1, 0, 0],
    "life support": [0, 0.9, 0.436, 0],
    "wound care": [0, 0.8, 0, 0.6],
    "minor injuries": [0.65, 0.608, 0, 0.456],
}


class FixedModel:
    def embed(self, documents: list[str]) -> list[list[float]]:
        return [VECTORS[text] for text in documents]


EMBEDDER = Embedder(FixedModel)


class OrthogonalModel:
    """No two different texts are alike, so only the name rules can match."""

    def __init__(self) -> None:
        self._seen: list[str] = []

    def embed(self, documents: list[str]) -> list[list[float]]:
        self._seen += documents
        return [[float(self._seen.index(text) == n) for n in range(9)] for text in documents]


def skill(name: str, *, learning: bool = False, section: Section = "experience") -> Skill:
    quote = Evidence(quote=f"Did {name}", section=section)
    return Skill(name=name, evidence=[quote], learning=learning)


def profile(*skills: Skill, **changes: Any) -> CandidateProfile:
    personal = PersonalInfo(name=None, email=None, phone=None, links=[], location=None, colleges=[])
    values = {
        "personal": personal,
        "skills": list(skills),
        "work_periods": [],
        "stated_years_experience": 0,
        "read_on": date(2026, 12, 24),
        "education_level": EducationLevel.NONE,
        "titles": [],
        "summary": "",
    }
    return CandidateProfile(**values | changes)


def rubric(must: list[str], nice: list[str] | None = None, **changes: Any) -> JobRubric:
    values = {
        "title": "Job",
        "must_have_skills": must,
        "nice_to_have_skills": nice or [],
        "min_years_experience": 0,
        "internships_count": False,
        "required_education_level": EducationLevel.NONE,
        "location": None,
        "deal_breakers": [],
    }
    return JobRubric(**values | changes)


def test_a_full_match_scores_100() -> None:
    result = score(profile(skill("triage")), rubric(["triage"]), Weights(), EMBEDDER)
    assert (result.score, result.label, result.must_have_multiplier) == (100, "Apply", 1)
    assert result.missing_must_have == result.missing_nice_to_have == []


def test_a_similar_skill_matches_and_a_less_similar_one_does_not() -> None:
    job = rubric(["ledger keeping"])
    near = score(profile(skill("simple sums"), skill("account books")), job, Weights(), EMBEDDER)
    assert [m.model_dump() for m in near.matched_skills] == [
        {
            "skill": "ledger keeping",
            "matched_to": "account books",
            "method": "phrase",
            "alias": None,
            "similarity": 0.8,
            "quote": "Did account books",
            "section": "experience",
            "demonstrated": True,
        }
    ]
    far = score(profile(skill("simple sums")), job, Weights(), EMBEDDER)
    assert far.matched_skills == []
    assert far.missing_must_have == ["ledger keeping"]


def test_a_similar_skill_earns_half_the_credit_and_half_the_penalty() -> None:
    owned = profile(skill("account books"), skill("triage"))
    must = score(owned, rubric(["ledger keeping", "triage"]), Weights(), EMBEDDER)
    assert must.components.skills == 0.75
    assert must.must_have_multiplier == 0.875
    assert must.score == round(100 * (0.5 * 0.75 + 0.5) * 0.875, 2)
    assert (must.missing_must_have, must.matched_skills[0].similar_to) == ([], "account books")
    assert must.matched_skills[1].similar_to is None
    nice = score(owned, rubric(["triage"], ["ledger keeping"]), Weights(), EMBEDDER)
    assert nice.components.skills == pytest.approx(2.5 / 3)
    assert nice.must_have_multiplier == 1


@pytest.mark.parametrize("section", ["skills", "courses", "certifications"])
def test_a_listed_skill_earns_half_the_credit_without_a_penalty(section: Section) -> None:
    job = rubric(["triage", "Excel"])
    result = score(
        profile(skill("triage", section=section), skill("Excel")), job, Weights(), EMBEDDER
    )
    assert [match.demonstrated for match in result.matched_skills] == [False, True]
    assert result.components.skills == 0.75
    assert (result.must_have_multiplier, result.missing_must_have) == (1, [])


def test_a_similar_skill_that_is_only_listed_earns_a_quarter() -> None:
    owned = profile(skill("account books", section="skills"))
    result = score(owned, rubric(["ledger keeping"]), Weights(), EMBEDDER)
    assert result.components.skills == 0.25
    assert result.must_have_multiplier == 0.875


def test_one_use_is_enough_to_demonstrate_a_skill() -> None:
    listed = Evidence(quote="Excel", section="skills")
    list_in_a_project = Evidence(quote="Excel, Word, Outlook", section="projects")
    used = Evidence(quote="Wrote the ward rota in Excel", section="experience")
    assert not is_demonstrated(Skill(name="Excel", evidence=[listed, list_in_a_project]))
    assert is_demonstrated(Skill(name="Excel", evidence=[listed, used]))


def test_first_aid_cannot_clear_both_wound_care_and_life_support() -> None:
    for must in (["wound care", "life support"], ["life support", "wound care"]):
        result = score(profile(skill("First aid")), rubric(must), Weights(), EMBEDDER)
        assert how(result) == [("life support", "First aid", "phrase", None)]
        assert result.missing_must_have == ["wound care"]
        assert result.must_have_multiplier == 0.75 * 0.875


def test_a_skill_left_over_goes_to_the_next_closest_one() -> None:
    owned = profile(skill("First aid"), skill("minor injuries"))
    result = score(owned, rubric(["wound care"], ["life support"]), Weights(), EMBEDDER)
    assert how(result) == [
        ("wound care", "minor injuries", "phrase", None),
        ("life support", "First aid", "phrase", None),
    ]


def test_the_closest_skill_wins_whatever_the_order() -> None:
    near, nearer = skill("minor injuries"), skill("First aid")
    for owned in ([near, nearer], [nearer, near]):
        result = score(profile(*owned), rubric(["wound care"]), Weights(), EMBEDDER)
        assert how(result) == [("wound care", "First aid", "phrase", None)]


def test_a_job_skill_matched_by_name_does_not_use_up_a_similar_one() -> None:
    owned = profile(skill("life support"), skill("First aid"))
    result = score(owned, rubric(["life support", "wound care"]), Weights(), EMBEDDER)
    assert how(result) == [
        ("life support", "life support", "exact", None),
        ("wound care", "First aid", "phrase", None),
    ]


def how(result: MatchResult) -> list[tuple[str, str, str, str | None]]:
    return [(m.skill, m.matched_to, m.method, m.alias) for m in result.matched_skills]


@pytest.mark.parametrize(
    ("wanted", "owned"),
    [
        ("Front-end  Development", "front end development"),
        ("CI/CD", "ci cd"),
        ("Problem\u2011solving", "problem-solving"),
        ("Triage.", "TRIAGE"),
    ],
)
def test_spelling_differences_are_still_an_exact_match(wanted: str, owned: str) -> None:
    result = score(profile(skill(owned)), rubric([wanted]), Weights(), EMBEDDER)
    assert how(result) == [(wanted, owned, "exact", None)]
    assert result.matched_skills[0].similarity is None


@pytest.mark.parametrize(("wanted", "owned"), [("C", "C++"), ("C#", "C"), ("Java", "JavaScript")])
def test_single_words_match_only_by_name(wanted: str, owned: str) -> None:
    assert how(score(profile(skill(owned)), rubric([wanted]), Weights(), EMBEDDER)) == []


def test_a_skill_the_job_names_does_not_prove_a_similar_one() -> None:
    owned = profile(skill("account books"))
    job = rubric(["account books"], ["ledger keeping"])
    result = score(owned, job, Weights(), EMBEDDER)
    assert how(result) == [("account books", "account books", "exact", None)]
    assert result.missing_nice_to_have == ["ledger keeping"]


def test_training_others_in_a_skill_is_not_the_skill() -> None:
    result = score(profile(skill("Sales training")), rubric(["Sales"]), Weights(), EMBEDDER)
    assert how(result) == []


def test_generic_words_do_not_make_a_phrase() -> None:
    # The fixed model raises a KeyError if either name is embedded.
    owned = profile(skill("JavaScript development"), skill("account books"))
    assert how(score(owned, rubric(["Java development"]), Weights(), EMBEDDER)) == []
    owned = profile(skill("JavaScript development"))
    assert how(score(owned, rubric(["ledger keeping"]), Weights(), EMBEDDER)) == []


def test_a_phrase_is_never_compared_with_a_single_word() -> None:
    for wanted, owned in (("ledger keeping", "triage"), ("triage", "ledger keeping")):
        assert how(score(profile(skill(owned)), rubric([wanted]), Weights(), EMBEDDER)) == []


def test_an_alias_matches_by_name_and_is_recorded() -> None:
    job = rubric(["spreadsheets"], skill_aliases={"spreadsheets": ["Tally", "MS Excel (EXCEL)"]})
    result = score(profile(skill("excel")), job, Weights(), EMBEDDER)
    assert how(result) == [("spreadsheets", "excel", "alias", "MS Excel (EXCEL)")]
    assert result.missing_must_have == []


def test_the_order_is_name_then_alias_then_phrase() -> None:
    job = rubric(["ledger keeping"], skill_aliases={"ledger keeping": ["Tally"]})
    books, tally, exact = skill("account books"), skill("Tally"), skill("Ledger Keeping")
    for owned, expected in [
        ([books, tally, exact], ("Ledger Keeping", "exact", None)),
        ([books, tally], ("Tally", "alias", "Tally")),
        ([books], ("account books", "phrase", None)),
    ]:
        assert how(score(profile(*owned), job, Weights(), EMBEDDER)) == [
            ("ledger keeping", *expected)
        ]


@pytest.mark.parametrize("wanted", ["C++", "simple sums"])
def test_an_alias_matches_only_by_name_never_by_similarity(wanted: str) -> None:
    job = rubric([wanted], skill_aliases={wanted: ["ledger keeping"]})
    assert how(score(profile(skill("account books")), job, Weights(), EMBEDDER)) == []
    by_name = score(profile(skill("Ledger Keeping")), job, Weights(), EMBEDDER)
    assert how(by_name) == [(wanted, "Ledger Keeping", "alias", "ledger keeping")]


@pytest.mark.parametrize(
    ("longer", "shorter"),
    [
        ("SQL databases", "SQL"),
        ("React development", "React"),
        ("Adobe Photoshop", "Photoshop"),
        ("MS Excel", "Excel"),
        ("Python programming language", "python"),
        ("Oracle Database", "Oracle"),
        ("Apache Spark framework", "Spark"),
        ("Front-end development", "front end"),
        ("First Aid certificate", "First aid"),
        ("Basic Life Support certification", "Basic Life Support"),
        ("Food safety course", "Food safety"),
    ],
)
def test_generic_endings_and_vendors_are_ignored_everywhere(longer: str, shorter: str) -> None:
    for wanted, owned in ((longer, shorter), (shorter, longer)):
        result = score(profile(skill(owned)), rubric([wanted]), Weights(), EMBEDDER)
        assert how(result) == [(wanted, owned, "exact", None)]
        job = rubric(["triage"], skill_aliases={"triage": [wanted]})
        result = score(profile(skill(owned)), job, Weights(), EMBEDDER)
        assert how(result) == [("triage", owned, "alias", wanted)]


@pytest.mark.parametrize(
    ("wanted", "owned"),
    [
        ("Java development", "JavaScript"),
        ("Java development", "JavaScript development"),
        ("Software", "Development"),
        ("Software development", "Database programming"),
        ("Google", "Microsoft"),
        ("Google tools", "Microsoft tools"),
        ("Tools for triage", "triage"),
        ("Database design", "Database"),
        ("Triage with Google", "triage"),
    ],
)
def test_ignored_words_do_not_make_different_skills_equal(wanted: str, owned: str) -> None:
    flat = Embedder(OrthogonalModel)
    assert how(score(profile(skill(owned)), rubric([wanted]), Weights(), flat)) == []


def test_a_learning_skill_overlaps_through_an_alias_too() -> None:
    job = rubric(["spreadsheets"], skill_aliases={"spreadsheets": ["Excel"]})
    result = score(profile(skill("Excel", learning=True)), job, Weights(), EMBEDDER)
    assert (how(result), result.learning_overlap) == ([], ["spreadsheets"])


def test_an_abbreviation_in_brackets_matches_on_its_own_on_either_side() -> None:
    result = score(
        profile(skill("account books"), skill("Retrieval (RAG)"), skill("triage")),
        rubric(["triage", "RAG", "Retrieval", "ledger keeping"]),
        Weights(),
        EMBEDDER,
    )
    assert {m.skill: m.matched_to for m in result.matched_skills} == {
        "triage": "triage",
        "RAG": "Retrieval (RAG)",
        "Retrieval": "Retrieval (RAG)",
        "ledger keeping": "account books",
    }
    job = rubric(["ledger keeping", "Retrieval (RAG)"])
    result = score(profile(skill("RAG")), job, Weights(), EMBEDDER)
    assert [m.skill for m in result.matched_skills] == ["Retrieval (RAG)"]


def test_other_words_in_brackets_do_not_match_on_their_own() -> None:
    job = rubric(["triage"])
    assert score(profile(skill("Ledgers (triage)")), job, Weights(), EMBEDDER).score < 50


def test_must_haves_count_double_and_each_missing_one_costs_a_quarter() -> None:
    job = rubric(["ledger keeping", "triage"], ["account books"])
    result = score(profile(skill("triage")), job, Weights(), EMBEDDER)
    assert result.components.skills == pytest.approx(2 / 5)
    assert result.must_have_multiplier == 0.75
    assert result.missing_must_have == ["ledger keeping"]
    assert result.missing_nice_to_have == ["account books"]
    assert result.score == pytest.approx(100 * (0.5 * 2 / 5 + 0.3 + 0.2) * 0.75)
    nothing = score(profile(), job, Weights(), EMBEDDER)
    assert nothing.must_have_multiplier == 0.75**2
    assert nothing.score == round(100 * 0.5 * 0.75**2, 2)


def test_a_missing_nice_to_have_brings_no_multiplier() -> None:
    result = score(
        profile(skill("triage")), rubric(["triage"], ["simple sums"]), Weights(), EMBEDDER
    )
    assert result.must_have_multiplier == 1
    assert result.components.skills == pytest.approx(2 / 3)


def test_a_job_without_skills_gives_the_full_component_and_says_so() -> None:
    result = score(profile(), rubric([]), Weights(), EMBEDDER)
    assert (result.components.skills, result.job_lists_no_skills, result.score) == (1, True, 100)
    assert not score(profile(), rubric(["simple sums"]), Weights(), EMBEDDER).job_lists_no_skills


def test_learning_skills_never_match_but_are_reported() -> None:
    job = rubric(["ledger keeping"], ["triage"])
    learner = profile(
        skill("account books", learning=True), skill("triage", learning=True), skill("triage")
    )
    result = score(learner, job, Weights(), EMBEDDER)
    assert [m.skill for m in result.matched_skills] == ["triage"]
    assert result.missing_must_have == ["ledger keeping"]
    assert result.learning_overlap == ["ledger keeping"]


@pytest.mark.parametrize(
    ("years", "required", "expected"), [(1, 4, 0.25), (4, 4, 1), (9, 4, 1), (0, 0, 1), (0, 2, 0)]
)
def test_experience(years: float, required: float, expected: float) -> None:
    job = rubric([], min_years_experience=required)
    result = score(profile(stated_years_experience=years), job, Weights(), EMBEDDER)
    assert result.components.experience == expected


def work(*periods: tuple[str, str, str | None], stated: float = 7) -> CandidateProfile:
    """A profile read on 24 December 2026."""
    dated = [WorkPeriod(kind=kind, start=start, end=end) for kind, start, end in periods]
    return profile(work_periods=dated, stated_years_experience=stated)


@pytest.mark.parametrize(
    ("periods", "months"),
    [
        ([("2024-01", None), ("2023-02", "2023-12")], 47),
        ([("2023-01", "2023-12"), ("2023-07", "2024-06")], 18),  # overlaps count once
        ([("2023-05", "2023-05")], 1),
        ([("2018", "2020")], 24),
        ([("2021", "2021")], 1),
        ([("2026-01", "2030-12")], 12),  # nothing after the reading day counts
        ([("2025-05", "2025-07"), ("soon", None), ("2025-13", None)], 3),
        ([], 84),  # no dates: what the resume claims
        ([("a while ago", "2020-01")], 84),
    ],
)
def test_code_adds_up_the_dates(periods: list[tuple[str, str | None]], months: int) -> None:
    person = work(*[("job", start, end) for start, end in periods])
    assert years_of_experience(person, internships_count=False) == pytest.approx(months / 12)


def test_internships_count_in_full_only_if_the_job_says_so() -> None:
    intern = work(("internship", "2025-01", "2025-12"))
    for counts, expected in ((True, 1), (False, 0.5)):
        job = rubric([], min_years_experience=1, internships_count=counts)
        assert score(intern, job, Weights(), EMBEDDER).components.experience == expected


def test_a_month_that_is_both_job_and_internship_counts_once_as_a_job() -> None:
    both = work(("job", "2025-01", "2025-12"), ("internship", "2025-07", "2026-06"))
    assert years_of_experience(both, internships_count=True) == 1.5
    assert years_of_experience(both, internships_count=False) == 1.25


@pytest.mark.parametrize(
    ("level", "required", "expected"),
    [
        (EducationLevel.BACHELOR, EducationLevel.BACHELOR, 1),
        (EducationLevel.PHD, EducationLevel.BACHELOR, 1),
        (EducationLevel.DIPLOMA, EducationLevel.BACHELOR, 0.5),
        (EducationLevel.HIGH_SCHOOL, EducationLevel.BACHELOR, 0),
        (EducationLevel.NONE, EducationLevel.NONE, 1),
        (EducationLevel.NONE, EducationLevel.HIGH_SCHOOL, 0.5),
    ],
)
def test_education(level: EducationLevel, required: EducationLevel, expected: float) -> None:
    job = rubric([], required_education_level=required)
    result = score(profile(education_level=level), job, Weights(), EMBEDDER)
    assert result.components.education == expected


def test_a_degree_in_progress_counts_in_full_and_is_passed_on() -> None:
    student = profile(education_level=EducationLevel.BACHELOR, education_in_progress=True)
    job = rubric([], required_education_level=EducationLevel.BACHELOR)
    result = score(student, job, Weights(), EMBEDDER)
    assert result.components.education == 1
    assert result.education_in_progress


@pytest.mark.parametrize(
    ("total", "label"),
    [(100, "Apply"), (75, "Apply"), (74.99, "Stretch"), (50, "Stretch"), (49.99, "Skip")],
)
def test_label_boundaries(total: float, label: str) -> None:
    assert label_for(total) == label


def test_weights_are_normalised_before_use() -> None:
    job = rubric(["triage"], min_years_experience=1)
    result = score(
        profile(skill("triage")), job, Weights(skills=2, experience=1, education=1), EMBEDDER
    )
    assert result.score == 75


def test_the_best_quote_shows_use_rather_than_a_list() -> None:
    course = Evidence(quote="Python, Advanced Python, OOP, NumPy, and Flask", section="projects")
    listed = Evidence(quote="Programming: Python", section="skills")
    project = Evidence(quote="Built a pricing model in Python", section="projects")
    work = Evidence(quote="Wrote Python reports for the bank", section="experience")
    summary = Evidence(quote="Analyst who works in Python daily", section="summary")
    for evidence, best in [
        ([listed, course, project, work], work),
        ([listed, course, project], project),
        ([listed, course], listed),
        ([listed, summary], summary),
    ]:
        assert best_evidence(Skill(name="Python", evidence=evidence)) == best


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        ("Python, Advanced Python, OOP, NumPy, and Flask fundamentals.", True),
        ("Tools: Excel; Tally; QuickBooks", True),
        ("Applied AI · Generative AI · AI Agents", True),
        ("Explored predictive modelling and evaluated performance using MSE, MAE, and R².", False),
        ("Investigated pricing in Python, room type, and availability patterns", False),
        ("Gave wound care to 20 patients a day", False),
        ("Built it with Flask, SQL", False),
        ("", False),
    ],
)
def test_list_quotes_are_recognised(quote: str, expected: bool) -> None:
    assert is_list_quote(quote) is expected


def test_the_hash_changes_with_every_input(monkeypatch: pytest.MonkeyPatch) -> None:
    person, job = profile(skill("triage")), rubric(["triage"])
    first = inputs_hash(person, job, Weights())
    assert first == inputs_hash(person.model_copy(deep=True), job, Weights())
    assert first == score(person, job, Weights(), EMBEDDER).inputs_hash
    assert first == inputs_hash(person, job, Weights(), blind_mode=False)
    blind = inputs_hash(person, job, Weights(), blind_mode=True)
    assert blind == score(person, job, Weights(), EMBEDDER, blind_mode=True).inputs_hash
    others = [
        blind,
        inputs_hash(person, job, Weights(skills=0.6, experience=0.2)),
        inputs_hash(profile(skill("simple sums")), job, Weights()),
        inputs_hash(person, rubric(["simple sums"]), Weights()),
        inputs_hash(person, rubric(["triage"], skill_aliases={"triage": ["ESI"]}), Weights()),
    ]
    monkeypatch.setattr(scoring, "SCORING_VERSION", "test")
    others.append(inputs_hash(person, job, Weights()))
    assert len({first, *others}) == 7
