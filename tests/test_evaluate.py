import hashlib
import math
from datetime import date
from pathlib import Path

import pytest

from talentmatch import cli
from talentmatch.core.embeddings import Embedder
from talentmatch.core.models import (
    CandidateProfile,
    ComponentScores,
    EducationLevel,
    Evidence,
    JobRubric,
    MatchResult,
    PersonalInfo,
    Skill,
    Weights,
)

PICKS = ["a", "b", "c"]
SKILLS = ["triage", "suturing", "dosage", "charting"]


@pytest.mark.parametrize(
    ("ranking", "overlap", "hit", "ndcg"),
    [
        (["a", "b", "c", "x", "y"], 3, True, 1.0),
        (["x", "y", "z", "v", "w", "a", "b", "c"], 0, False, 0.0),
        # Only the first pick, in fifth place: 3 / log2(6), of an ideal 3 + 2 / log2(3) + 1 / 2.
        (["x", "y", "z", "w", "a"], 0, True, (3 / math.log2(6)) / (3.5 + 2 / math.log2(3))),
        # Reversed: 1 + 2 / log2(3) + 3 / 2.
        (["c", "b", "a"], 3, True, (2.5 + 2 / math.log2(3)) / (3.5 + 2 / math.log2(3))),
    ],
)
def test_the_metrics_on_known_rankings(
    ranking: list[str], overlap: int, hit: bool, ndcg: float
) -> None:
    assert cli.overlap_at_3(PICKS, ranking) == overlap
    assert cli.hit_at_5(PICKS, ranking) is hit
    assert cli.ndcg_at_5(PICKS, ranking) == pytest.approx(ndcg)


@pytest.mark.parametrize(
    ("skills", "experience", "education", "multiplier", "expected"),
    [
        (0.2, 0.9, 1.0, 1.0, "skills (-40.0 points)"),
        (0.9, 0.0, 1.0, 1.0, "experience (-30.0 points)"),
        (0.9, 0.9, 0.0, 1.0, "education (-20.0 points)"),
        (1.0, 1.0, 1.0, 0.75, "must-have penalty (-25.0 points)"),
    ],
)
def test_the_biggest_loss_is_named(
    skills: float, experience: float, education: float, multiplier: float, expected: str
) -> None:
    result = MatchResult(
        score=0,
        label="Skip",
        components=ComponentScores(skills=skills, experience=experience, education=education),
        must_have_multiplier=multiplier,
        matched_skills=[],
        missing_must_have=[],
        missing_nice_to_have=[],
        learning_overlap=[],
        job_lists_no_skills=False,
        education_in_progress=False,
        inputs_hash="",
    )
    assert cli.biggest_loss(result, Weights()) == expected


def save_profile(cache: Path, resume: Path, skills: list[str]) -> None:
    profile = CandidateProfile(
        personal=PersonalInfo(
            name=None, email=None, phone=None, links=[], location=None, colleges=[]
        ),
        skills=[Skill(name=s, evidence=[Evidence(quote=s, section="other")]) for s in skills],
        work_periods=[],
        stated_years_experience=0,
        read_on=date(2026, 12, 24),
        education_level=EducationLevel.NONE,
        titles=[],
        summary="",
    )
    file_hash = hashlib.sha256(resume.read_bytes()).hexdigest()
    (cache / f"{file_hash}.json").write_text(profile.model_dump_json(), encoding="utf-8")


@pytest.fixture
def seed(tmp_path: Path) -> Path:
    """Four resumes, r1 to r4, with 1 to 4 of the job's skills. The key wants r1 first."""
    for name in ("jds", "resumes", "cache/jobs"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "jds" / "nurse.txt").write_text("Nurse wanted", encoding="utf-8")
    rubric = JobRubric(
        title="Nurse",
        must_have_skills=SKILLS,
        nice_to_have_skills=[],
        min_years_experience=0,
        internships_count=False,
        required_education_level=EducationLevel.NONE,
        location=None,
        deal_breakers=[],
    )
    text_hash = hashlib.sha256(b"Nurse wanted").hexdigest()
    saved = tmp_path / "cache" / "jobs" / f"{text_hash}.json"
    saved.write_text(rubric.model_dump_json(), encoding="utf-8")
    for count in range(1, 5):
        resume = tmp_path / "resumes" / f"r{count}.pdf"
        resume.write_bytes(f"resume {count}".encode())
        save_profile(tmp_path / "cache", resume, SKILLS[:count])
    write_key(tmp_path, "r1.pdf", "r4.pdf", "r3.pdf")
    return tmp_path


def write_key(seed: Path, *picks: str) -> None:
    lines = [f"{place}. {name}" for place, name in enumerate(picks, start=1)]
    text = "\n".join(["# Key", "", "## nurse.txt", "", *lines, "", "## Notes", "", "1. Free text"])
    (seed / "expected.md").write_text(text, encoding="utf-8")


def run(seed: Path) -> int:
    embedder = Embedder(lambda: pytest.fail("one-word skills need no model"))
    return cli.evaluate(embedder, seed, seed / "cache", seed / "out" / "evaluation.md")


def test_the_report_holds_the_metrics_and_explains_each_miss(
    seed: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(seed) == 0
    report = (seed / "out" / "evaluation.md").read_text(encoding="utf-8")
    # The system ranks r4, r3, r2, r1: worth 2, 1, 0 and 3.
    ndcg = (2 + 1 / math.log2(3) + 3 / math.log2(5)) / (3.5 + 2 / math.log2(3))
    row = f"| nurse.txt | 2 of 3 | yes | {ndcg:.3f} |"
    assert row in report
    assert row in capsys.readouterr().out
    start = "| nurse.txt | r1.pdf (#1)"
    miss = next(line for line in report.splitlines() if line.startswith(start))
    assert "| 4 |" in miss
    assert "suturing, dosage, charting" in miss
    assert "not independent proof" in report


def test_picks_that_only_win_a_tie_are_named(seed: Path) -> None:
    report = seed / "out" / "evaluation.md"
    run(seed)
    assert "No pick owes its place in the top 3 to a tie." in report.read_text(encoding="utf-8")
    # r1 now has as many skills as r2. The two share third place, and r1 has the first name.
    save_profile(seed / "cache", seed / "resumes" / "r1.pdf", SKILLS[:2])
    run(seed)
    text = report.read_text(encoding="utf-8")
    assert "| nurse.txt | 3 of 3 |" in text
    assert "**Ties:** 1 of these 3 picks" in text
    assert "the top 3: r1.pdf (nurse.txt)." in text
    assert "could be as low as 2." in text


def test_the_answer_key_is_never_changed(seed: Path) -> None:
    before = (seed / "expected.md").read_bytes()
    run(seed)
    assert (seed / "expected.md").read_bytes() == before


def test_a_missing_key_gives_a_clear_message(
    seed: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (seed / "expected.md").unlink()
    assert run(seed) == 1
    assert "expected.md is missing" in capsys.readouterr().out
    assert not (seed / "out").exists()


@pytest.mark.parametrize(
    ("picks", "message"),
    [
        (["r1.pdf", "r2.pdf", "ghost.pdf"], "do not exist: ghost.pdf"),
        (["r1.pdf", "r2.pdf"], "must name 3 different resumes for nurse.txt"),
        (["r1.pdf", "r1.pdf", "r2.pdf"], "must name 3 different resumes for nurse.txt"),
    ],
)
def test_a_key_that_does_not_fit_the_files_is_refused(
    seed: Path, picks: list[str], message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    write_key(seed, *picks)
    assert run(seed) == 1
    assert message in capsys.readouterr().out


def test_a_resume_without_a_saved_parse_stops_the_run(
    seed: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (seed / "resumes" / "r2.pdf").write_bytes(b"changed")
    assert run(seed) == 1
    assert "No saved parse for r2.pdf" in capsys.readouterr().out


def test_the_command_needs_no_language_model(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = []
    monkeypatch.setattr(cli, "get_llm", lambda: pytest.fail("evaluate must not use Groq"))
    monkeypatch.setattr(cli, "get_embedder", lambda: "embedder")
    monkeypatch.setattr(cli, "evaluate", lambda *arguments: seen.append(arguments) or 0)
    assert cli.main(["evaluate"]) == 0
    assert seen == [("embedder",)]
