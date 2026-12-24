import hashlib
import random
import re
import time
import uuid
from datetime import date

import numpy as np
import pytest
from samples import flagged_report
from test_texts import PROFILE

from talentmatch.cli import PARSED_CACHE_DIR
from talentmatch.core.blind import (
    pseudonym,
    redact_matched,
    redact_profile,
    redact_report,
    scrub,
)
from talentmatch.core.embeddings import Embedder
from talentmatch.core.models import (
    CandidateProfile,
    EducationLevel,
    Evidence,
    JobRubric,
    MatchedSkill,
    MatchResult,
    PersonalInfo,
    Section,
    Skill,
    Weights,
    WorkPeriod,
)
from talentmatch.core.scoring import is_list_quote, score

ASHA = PersonalInfo(
    name="Asha Devi Rao",
    email="asha.rao@example.com",
    phone="+91 98765 43210",
    links=["https://www.linkedin.com/in/asha-rao/", "GitHub"],
    location="Pune",
    colleges=["Hill College of Nursing (HCN), Pune", "IIT Madras"],
)
NOBODY = PersonalInfo(name=None, email=None, phone=None, links=[], location=None, colleges=[])


def person(**changes: object) -> PersonalInfo:
    return NOBODY.model_copy(update=changes)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Asha Devi Rao is a nurse", "[hidden] is a nurse"),
        ("ASHA  RAO, nurse", "[hidden], nurse"),
        ("Asha's ward", "[hidden]'s ward"),
        ("Led by Rao", "Led by [hidden]"),
        ("Write to asha.rao@example.com.", "Write to [hidden]."),
        ("See https://www.linkedin.com/in/asha-rao/ now", "See [hidden] now"),
        ("See linkedin.com/in/asha-rao", "See [hidden]"),
        ("See LinkedIn.com/in/asha-rao/details/skills, please", "See [hidden], please"),
        ("Studied at Hill College of Nursing (HCN), Pune", "Studied at [hidden]"),
        ("Studied at hill college of nursing in 2020", "Studied at [hidden] in 2020"),
        ("Topper at HCN", "Topper at [hidden]"),
        ("Research at IIT Madras", "Research at [hidden]"),
        ("Pushed code to GitHub", "Pushed code to GitHub"),
        ("Ward nurse in Pune", "Ward nurse in Pune"),
        ("", ""),
    ],
)
def test_identity_is_hidden(text: str, expected: str) -> None:
    assert scrub(text, ASHA) == expected


@pytest.mark.parametrize(
    ("college", "text", "expected"),
    [
        (
            "IIT Bombay, Mumbai",
            "Research intern at IIT Bombay, trained models in PyTorch",
            "Research intern at [hidden], trained models in PyTorch",
        ),
        (
            "KIIT University, Bhubaneswar",
            "Led the KIIT robotics club",
            "Led the [hidden] robotics club",
        ),
        (
            "Kalinga Institute of Industrial Technology, Bhubaneswar",
            "Python workshop at KIIT",
            "Python workshop at [hidden]",
        ),
        # The town stays, because the initials alone do not say that it belongs to the college.
        (
            "Indian Institute of Technology Bombay",
            "Research at IIT Bombay",
            "Research at [hidden] Bombay",
        ),
        ("St. Xavier's College, Kolkata", "Fest at St Xavier’s College", "Fest at [hidden]"),
    ],
)
def test_a_college_is_hidden_by_its_short_names_too(college: str, text: str, expected: str) -> None:
    assert scrub(text, person(colleges=[college])) == expected


@pytest.mark.parametrize(
    ("college", "text"),
    [
        # Its initials are "ANDS", and "AND" without the last word.
        ("American National Dental School", "Triage and charting"),
        ("KIIT University, Bhubaneswar", "Built a kiit in Python"),
        ("HILL COLLEGE OF NURSING, PUNE", "Nursing care of 20 patients"),
    ],
)
def test_ordinary_words_that_spell_a_short_name_stay(college: str, text: str) -> None:
    assert scrub(text, person(colleges=[college])) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("React demo at asharao.vercel.app.", "React demo at [hidden]."),
        ("Code: github.com/asha_rao/app, in Go", "Code: [hidden], in Go"),
        ("Code: github.com/night-owl/app, in Go", "Code: [hidden], in Go"),
        ("Shop at www2.asharao.vercel.app/shop, in Go", "Shop at [hidden], in Go"),
        ("Portfolio of asha_rao in React", "Portfolio of [hidden] in React"),
        ("AshaDeviRao, React", "[hidden], React"),
    ],
)
def test_addresses_and_handles_the_parse_did_not_list_are_hidden(text: str, expected: str) -> None:
    assert scrub(text, person(name="Asha Devi Rao")) == expected


@pytest.mark.parametrize("piece", ["a.", "a-", "a/", "a@", "asha_", "www."])
def test_a_crafted_line_cannot_stall_the_search(piece: str) -> None:
    line = piece * (9_000 // len(piece))
    started = time.perf_counter()
    scrub(line, person(name="Asha Devi Rao"))
    assert time.perf_counter() - started < 0.5


def test_tools_that_look_like_addresses_stay() -> None:
    text = "Node.js/Express, ASP.NET/C#, socket.io, CI/CD"
    assert scrub(text, ASHA) == text


@pytest.mark.parametrize(
    "written",
    [
        "+91 98765 43210",
        "9876543210",
        "98765-43210",
        "+91-9876543210",
        "+919876543210",
        "(+91) 98765 43210",
        "098765 43210",
        "987 654 3210",
        "98765\u201143210",
    ],
)
@pytest.mark.parametrize("parsed", ["+91 98765 43210", "9876543210", "98300 55667 / 98765 43210"])
def test_a_phone_is_hidden_however_it_is_written(parsed: str, written: str) -> None:
    result = scrub(f"Call {written} today", person(phone=parsed))
    assert not re.search(r"\d", result)
    assert result.startswith("Call ") and result.endswith(" today")


def test_other_numbers_stay() -> None:
    text = "Order 19876543210555, 2019 to 2021, 20 patients"
    assert scrub(text, ASHA) == text


def test_a_name_inside_another_word_stays() -> None:
    ram = person(name="Ram Das", colleges=["MIT"])
    text = "Programming, dashboards, framework, admitted patients"
    assert scrub(text, ram) == text
    assert scrub("Ram did the programming", ram) == "[hidden] did the programming"


def test_short_name_parts_stay_on_their_own() -> None:
    assert scrub("Plan A to Z with Li", person(name="A. Li Wong")) == "Plan A to Z with Li"
    assert scrub("By A. Li Wong", person(name="A. Li Wong")) == "By [hidden]"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("He leads and she follows", "They leads and they follows"),
        ("Helped him and her.", "Helped them and them."),
        ("Told her to rest", "Told them to rest"),
        ("Her team and his ward", "Their team and their ward"),
        ("The idea was hers, not his.", "The idea was theirs, not theirs."),
        ("HE RAN HIS WARD", "THEY RAN THEIR WARD"),
        ("Taught himself Python", "Taught themselves Python"),
        ("The theme of this hero is there", "The theme of this hero is there"),
        ("HER2 testing", "HER2 testing"),
    ],
)
def test_pronouns_become_neutral_and_keep_their_capitals(text: str, expected: str) -> None:
    assert scrub(text, NOBODY) == expected


def test_special_characters_in_the_details_are_harmless() -> None:
    odd = person(name="(Asha [", email="a+b@x.io", phone="n/a", links=["/", ""], colleges=["(", ""])
    assert scrub("Mail a+b@x.io or aab@x.io", odd) == "Mail [hidden] or aab@x.io"


def skill(name: str, *quotes: str, section: Section = "experience") -> Skill:
    return Skill(name=name, evidence=[Evidence(quote=q, section=section) for q in quotes])


RICH = CandidateProfile(
    personal=ASHA,
    skills=[
        skill("Triage", "Asha led triage at Hill College of Nursing for her ward"),
        # Each is a list or a sentence only as long as its words and commas are counted right.
        skill("Python", "Python, taught at Hill College of Nursing, SQL"),
        skill("SQL", "Excel, SQL, sessions for Asha Devi Rao"),
        skill("Excel", "Tools, https://www.linkedin.com/in/asha-rao/, Excel, Word"),
        skill("Word", "Word, Excel, call +91 98765 43210"),
        skill("Tally", "Tally, Excel", section="skills"),
    ],
    work_periods=[WorkPeriod(kind="job", start="2022-01", end="2024-06")],
    stated_years_experience=0,
    read_on=date(2026, 12, 24),
    education_level=EducationLevel.BACHELOR,
    titles=["Staff nurse", "Teaching assistant, IIT Madras"],
    summary="Asha is a nurse from IIT Madras. She runs her ward.",
)


def test_a_redacted_profile_holds_no_identity() -> None:
    before = RICH.model_copy(deep=True)
    redacted = redact_profile(RICH)
    assert before == RICH
    assert redacted.personal == NOBODY
    assert redacted.summary == "[hidden] is a nurse from [hidden]. They runs their ward."
    assert redacted.titles == ["Staff nurse", "Teaching assistant, [hidden]"]
    quote = redacted.skills[0].evidence[0].quote
    assert quote == "[hidden] led triage at [hidden] for their ward"
    text = redacted.model_dump_json().casefold()
    for secret in ("asha", "rao", "devi", "hill", "madras", "linkedin", "98765", "43210", "@"):
        assert secret not in text
    kept = {"personal", "skills", "titles", "summary"}
    assert redacted.model_dump(exclude=kept) == RICH.model_dump(exclude=kept)


# --- The proof that identity never affected a score ---


class AnyModel:
    """Gives every text its own fixed vector, so similar names can be tried without a download."""

    def embed(self, documents: list[str]) -> list[np.ndarray]:
        seeds = [int(hashlib.sha256(text.encode()).hexdigest()[:8], 16) for text in documents]
        return [np.random.default_rng(seed).normal(size=3) for seed in seeds]


def rubric(must: list[str], nice: list[str]) -> JobRubric:
    return JobRubric(
        title="Job",
        must_have_skills=must,
        nice_to_have_skills=nice,
        min_years_experience=3,
        internships_count=False,
        required_education_level=EducationLevel.MASTER,
        location=None,
        deal_breakers=[],
    )


def assert_scores_the_same(profile: CandidateProfile, jobs: list[JobRubric]) -> None:
    def numbers(result: MatchResult) -> tuple[object, ...]:
        demonstrated = [(match.skill, match.demonstrated) for match in result.matched_skills]
        return result.score, result.label, result.components, demonstrated

    embedder = Embedder(AnyModel)
    redacted = redact_profile(profile)
    for job in jobs:
        before = score(profile, job, Weights(), embedder)
        assert numbers(score(redacted, job, Weights(), embedder)) == numbers(before)


def test_redaction_changes_no_score() -> None:
    names = [item.name for item in RICH.skills]
    assert_scores_the_same(RICH, [rubric([name], []) for name in names])
    assert_scores_the_same(RICH, [rubric(names, ["Docker"]), rubric(["wound care"], names)])
    assert_scores_the_same(PROFILE, [rubric(["Docker"], ["Kafka"])])


def test_redaction_never_turns_a_sentence_into_a_list_or_back() -> None:
    choose = random.Random(0)
    pieces = ["Asha", "Asha Devi Rao", "Hill College of Nursing (HCN), Pune", "IIT Madras", "she"]
    pieces += ["asha.rao@example.com", "+91 98765 43210", "https://www.linkedin.com/in/asha-rao"]
    pieces += [
        "asharao.vercel.app",
        "github.com/asha_rao/app",
        "https://night-owl.example/a",
        "IIT",
    ]
    pieces += ["Python", "SQL", "wound care", "ran the ward every day", "her", "Tools:"]
    changed = 0
    for _ in range(3000):
        words = [choose.choice(pieces) for _ in range(choose.randint(1, 7))]
        quote = "".join(word + choose.choice([" ", ", ", "; ", " · ", ": "]) for word in words)
        evidence = [Evidence(quote=quote, section="projects")]
        profile = RICH.model_copy(update={"skills": [Skill(name="x", evidence=evidence)]})
        redacted = redact_profile(profile).skills[0].evidence[0].quote
        assert is_list_quote(redacted) == is_list_quote(quote), quote
        changed += is_list_quote(scrub(quote, ASHA)) != is_list_quote(quote)
    assert changed > 0  # or this test would prove nothing


def test_redaction_changes_no_score_of_a_real_parse() -> None:
    paths = sorted(PARSED_CACHE_DIR.glob("*.json"))
    if not paths:
        pytest.skip("no parse is saved: run `uv run talentmatch rank`")
    jobs = [
        JobRubric.model_validate_json(path.read_bytes())
        for path in sorted((PARSED_CACHE_DIR / "jobs").glob("*.json"))
    ]
    for path in paths:
        profile = CandidateProfile.model_validate_json(path.read_bytes())
        names = [item.name for item in profile.skills]
        assert_scores_the_same(profile, [*jobs, rubric(names, []), rubric([], names)])
        text = redact_profile(profile).model_dump_json(exclude={"skills": {"__all__": {"name"}}})
        personal = profile.personal
        secrets = [personal.name, personal.email, personal.phone, *personal.links]
        for secret in filter(None, [*secrets, *personal.colleges]):
            assert secret.casefold() not in text.casefold()


# --- Pseudonyms ---


def test_pseudonyms_are_stable_and_distinct() -> None:
    choose = random.Random(0)
    ids = [str(uuid.UUID(int=choose.getrandbits(128))) for _ in range(1000)]
    names = [pseudonym(match_id) for match_id in ids]
    assert names == [pseudonym(match_id) for match_id in ids]
    assert len(set(names)) == 1000
    assert all(re.fullmatch(r"Candidate [0-9A-F]{4}-[0-9A-F]{4}", name) for name in names)


def test_a_report_is_shown_without_identity_even_if_the_parse_missed_it() -> None:
    text = "Hire Asha Rao, second@example.org or 91234 56789"
    report = redact_report(flagged_report(text), ASHA)
    assert {sample for check in report.checks for sample in check.samples} == {
        "Hire [hidden], [hidden] or [hidden]"
    }
    assert report.hidden_text_removed and report.injection_suspected


def test_shown_matches_keep_the_jobs_words_and_lose_the_identity() -> None:
    matched = MatchedSkill(
        skill="triage",
        matched_to="HCN triage",
        method="phrase",
        alias=None,
        similarity=0.8,
        quote="Asha Rao did triage at HCN",
        section="experience",
        demonstrated=True,
    )
    (shown,) = redact_matched([matched], ASHA)
    assert (shown.skill, shown.similar_to) == ("triage", "[hidden] triage")
    assert shown.quote == "[hidden] did triage at [hidden]"
    assert matched.quote == "Asha Rao did triage at HCN"
