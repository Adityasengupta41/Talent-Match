"""The pipeline with the real repository code, over an in-memory Supabase."""

import hashlib
from datetime import date, timedelta
from typing import Any

import httpx
import pymupdf
import pytest
from fakes import MemorySupabase
from pydantic import BaseModel
from samples import INJECTION, make_report
from supabase import PostgrestAPIError

from talentmatch.core.blind import pseudonym
from talentmatch.core.embeddings import Embedder
from talentmatch.core.extract import CorruptFile, NoTextFound
from talentmatch.core.health import HEALTH_VERSION
from talentmatch.core.llm import LLMUnavailable, NotesReply
from talentmatch.core.models import (
    CandidateProfile,
    EducationLevel,
    Evidence,
    JobRubric,
    PersonalInfo,
    Skill,
)
from talentmatch.core.parsing import JobReply, ParseFailed
from talentmatch.core.pipeline import TOP_TIPS, TOP_VERDICTS, Pipeline
from talentmatch.db.admin import AdminRepo
from talentmatch.db.client import DataError

SKILLS = ["triage", "phlebotomy", "suturing", "charting"]


class FlatModel:
    def embed(self, documents: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in documents]


class BatchLLM:
    """Parses every resume to one skill, and numbers its texts by call: "Text 2 of call 1."."""

    def __init__(self) -> None:
        self.error: Exception | None = None
        self.schemas: list[str] = []
        self.prompts: list[str] = []
        self.rubric: dict[str, Any] = {"title": "", "skills": []}
        self.tokens_used = 0

    @property
    def requests_sent(self) -> int:
        return len(self.schemas)

    def complete_json(self, system: str, user: str, schema: type[BaseModel]) -> BaseModel:
        self.schemas.append(schema.__name__)
        self.prompts.append(user)
        if self.error is not None:
            raise self.error
        if schema is NotesReply:
            call = len(self.schemas)
            notes = [{"item": n, "text": f"Text {n} of call {call}."} for n in range(1, 11)]
            return schema.model_validate({"notes": notes})
        if schema is JobReply:
            skills = [{"name": n, "is_tool": False, "aliases": []} for n in self.rubric["skills"]]
            return schema.model_validate(
                {
                    "title": self.rubric["title"],
                    "must_have_skills": skills,
                    "nice_to_have_skills": [],
                    "min_years_experience": 1,
                    "internships_count": False,
                    "required_education_level": "bachelor",
                    "location": None,
                    "deal_breakers": [],
                }
            )
        personal = {"name": None, "email": None, "phone": None, "location": None}
        skill = {"name": "triage", "evidence": [{"quote": "triage", "section": "experience"}]}
        return schema.model_validate(
            {
                "personal": personal | {"links": [], "colleges": []},
                "skill_lists": [],
                "used_skills": [skill],
                "work_periods": [],
                "stated_years_experience": 2,
                "education_level": "bachelor",
                "education_in_progress": False,
                "titles": [],
                "summary": "",
            }
        )


class World:
    def __init__(self) -> None:
        self.db = MemorySupabase()
        self.llm = BatchLLM()
        self.pipeline = Pipeline(
            AdminRepo(self.db), self.llm, Embedder(FlatModel), lambda: self.db.now
        )

    def add_file(self, id_: str, data: bytes, **changes: Any) -> dict[str, Any]:
        row = {
            "id": id_,
            "candidate_id": "user",
            "uploaded_by": "user",
            "job_id": None,
            "file_path": f"user/{id_}.pdf",
            "file_hash": hashlib.sha256(data).hexdigest(),
            "raw_text": None,
            "parsed": None,
            "embedding": None,
            "health": None,
        } | changes
        self.db.tables["resumes"].append(row)
        self.db.files[row["file_path"]] = data
        return row

    def add_resume(
        self, id_: str, skills: int = 4, candidate: str | None = None, job: str | None = None
    ) -> None:
        """Add a parsed resume with the first `skills` of SKILLS."""
        self.add_file(
            id_,
            id_.encode(),
            candidate_id=candidate,
            job_id=job,
            parsed=profile(*SKILLS[:skills]),
            health=make_report().model_dump(mode="json"),
        )

    def add_job(self, id_: str, must: list[str] | None = None, **changes: Any) -> dict[str, Any]:
        row = {
            "id": id_,
            "is_open": True,
            "rubric": rubric(SKILLS if must is None else must),
            "weights": {"skills": 0.5, "experience": 0.3, "education": 0.2},
            "blind_mode": False,
        } | changes
        self.db.tables["jobs"].append(row)
        return row

    def apply(self, job: str, candidate: str) -> None:
        self.db.tables["applications"].append({"job_id": job, "candidate_id": candidate})

    def matches(self) -> dict[tuple[str, str], dict[str, Any]]:
        return {(m["resume_id"], m["job_id"]): m for m in self.db.tables["matches"]}

    def wait(self, minutes: float) -> None:
        self.db.now += timedelta(minutes=minutes)

    def forget_calls(self) -> None:
        self.llm.schemas.clear()
        self.db.writes.clear()


def profile(*skills: str) -> dict[str, Any]:
    return CandidateProfile(
        personal=PersonalInfo(
            name=None, email=None, phone=None, links=[], location=None, colleges=[]
        ),
        skills=[
            Skill(name=s, evidence=[Evidence(quote=f"Did {s}", section="experience")])
            for s in skills
        ],
        work_periods=[],
        stated_years_experience=1,
        read_on=date(2026, 12, 24),
        education_level=EducationLevel.BACHELOR,
        titles=[],
        summary="",
    ).model_dump(mode="json")


def rubric(must: list[str]) -> dict[str, Any]:
    return JobRubric(
        title="Nurse",
        must_have_skills=must,
        nice_to_have_skills=[],
        min_years_experience=0,
        internships_count=False,
        required_education_level=EducationLevel.NONE,
        location=None,
        deal_breakers=[],
    ).model_dump(mode="json")


def pdf(text: str) -> bytes:
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), text)
        return document.tobytes()


def hiding_pdf(text: str) -> bytes:
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), text)
        page.insert_text((72, 400), INJECTION, fontsize=1, color=(1, 1, 1))
        return document.tobytes()


@pytest.fixture
def world() -> World:
    return World()


def test_process_resume_stores_text_profile_and_embedding(world: World) -> None:
    row = world.add_file("r1", pdf("Did triage daily"))
    world.pipeline.process_resume("r1")
    assert row["raw_text"] == "Did triage daily"
    assert [skill["name"] for skill in row["parsed"]["skills"]] == ["triage"]
    assert row["embedding"] == [1.0, 0.0]
    assert row["health"]["version"] == HEALTH_VERSION
    sent = {"raw_text", "parsed", "embedding", "health"}
    assert [set(rows[0]) for _, rows in world.db.writes] == [sent]


def test_hidden_text_reaches_the_report_but_not_the_model(world: World) -> None:
    row = world.add_file("r1", hiding_pdf("Did triage daily"), candidate_id="c1")
    world.pipeline.process_resume("r1")
    assert INJECTION not in world.llm.prompts[0]
    assert INJECTION not in row["raw_text"]
    assert row["health"]["hidden_text_removed"] and row["health"]["injection_suspected"]
    world.add_job("j1")
    world.apply("j1", "c1")
    world.pipeline.score_job("j1")
    assert "Hidden text found and ignored: Yes." in world.llm.prompts[-1]
    assert INJECTION not in world.llm.prompts[-1]


@pytest.mark.parametrize("old", [None, {"version": "0"}, {"broken": True}])
@pytest.mark.parametrize("scoring", ["score_resume", "score_job"])
def test_a_missing_or_old_report_is_made_again_without_the_model(
    world: World, old: dict[str, Any] | None, scoring: str
) -> None:
    stored = old if old is None or "broken" in old else make_report(**old).model_dump(mode="json")
    parsed = profile("triage")
    row = world.add_file(
        "r1", hiding_pdf("Did triage daily"), job_id="j1", parsed=parsed, health=stored
    )
    world.add_job("j1", ["triage"])
    target = {"score_resume": "r1", "score_job": "j1"}[scoring]
    getattr(world.pipeline, scoring)(target)
    assert row["health"]["version"] == HEALTH_VERSION and row["health"]["hidden_text_removed"]
    assert "ResumeReply" not in world.llm.schemas
    assert row["parsed"] == parsed
    getattr(world.pipeline, scoring)(target)
    assert len(world.db.downloads) == 1  # a current report is kept


def test_scores_do_not_wait_for_a_report_that_cannot_be_made(world: World) -> None:
    world.add_file("r1", b"no pdf", job_id="j1", parsed=profile("triage"))
    world.add_job("j1", ["triage"])
    world.pipeline.score_job("j1")
    assert world.matches()["r1", "j1"]["score"] == 100


def test_the_same_file_is_parsed_only_once(world: World) -> None:
    data = pdf("Did triage daily")
    first = world.add_file("r1", data)
    second = world.add_file("r2", data)
    other = world.add_file("r3", pdf("Did triage weekly"))
    for id_ in ("r1", "r2", "r1"):
        world.pipeline.process_resume(id_)
    assert world.llm.schemas == ["ResumeReply"]
    assert second["parsed"] == first["parsed"]
    assert second["raw_text"] == first["raw_text"]
    world.pipeline.process_resume("r3")
    assert len(world.llm.schemas) == 2
    assert other["parsed"]


def test_a_claimed_hash_does_not_give_access_to_another_profile(world: World) -> None:
    victim = world.add_file("r1", pdf("Did triage daily"))
    world.pipeline.process_resume("r1")
    thief = world.add_file("r2", pdf("Something else"), file_hash=victim["file_hash"])
    with pytest.raises(CorruptFile):
        world.pipeline.process_resume("r2")
    assert thief["parsed"] is None


@pytest.mark.parametrize(
    "path",
    ["other/r1.pdf", "user/../other/r1.pdf", "user/other/r1.pdf", "user/..", "user/", "r1.pdf"],
)
def test_a_file_outside_the_uploaders_folder_is_never_fetched(world: World, path: str) -> None:
    row = world.add_file("r1", pdf("Did triage daily"), file_path=path)
    with pytest.raises(DataError):
        world.pipeline.process_resume("r1")
    assert world.db.downloads == []
    assert row["parsed"] is None


def test_a_file_that_cannot_be_used_stores_nothing(world: World) -> None:
    world.add_file("scan", pdf(""))
    world.add_file("gone", pdf("Did triage"))
    world.add_file("unread", pdf("Did triage"))
    del world.db.files["user/gone.pdf"]
    world.llm.error = LLMUnavailable("down")
    for id_, error in [
        ("scan", NoTextFound),
        ("gone", DataError),
        ("unread", ParseFailed),
        ("no such row", DataError),
    ]:
        with pytest.raises(error):
            world.pipeline.process_resume(id_)
    assert world.db.writes == []


def test_score_resume_covers_every_open_job_with_a_rubric(world: World) -> None:
    world.add_resume("r1", skills=3)
    world.add_job("open")
    world.add_job("closed", is_open=False)
    world.add_job("no rubric", rubric=None)
    world.add_job("broken rubric", rubric={"title": 3})
    world.pipeline.score_resume("r1")
    assert set(world.matches()) == {("r1", "open")}
    match = world.matches()["r1", "open"]
    assert match["score"] == round(100 * (0.5 * 0.75 + 0.5) * 0.75, 2)
    assert match["label"] == "Stretch"
    assert match["missing_skills"] == {"must_have": ["charting"], "nice_to_have": []}
    assert match["matched_skills"][0]["quote"] == "Did triage"
    assert match["breakdown"]["components"] == {"skills": 0.75, "experience": 1, "education": 1}
    assert match["breakdown"]["must_have_multiplier"] == 0.75


def test_tips_take_one_call_for_the_top_ten_and_templates_for_the_rest(world: World) -> None:
    world.add_resume("r1", skills=1)
    for n in range(TOP_TIPS):
        world.add_job(f"good {n}", ["triage", "suturing"])
    world.add_job("worst", ["suturing", "charting"])
    world.pipeline.score_resume("r1")
    assert world.llm.schemas == ["NotesReply"]
    tips = {job: match["tip"] for (_, job), match in world.matches().items()}
    assert tips.pop("worst").startswith("Add evidence of suturing first.")
    assert set(tips.values()) == {f"Text {n} of call 1." for n in range(1, 11)}


def test_unchanged_inputs_cause_no_write_and_no_call(world: World) -> None:
    world.add_resume("r1", skills=3, candidate="c1")
    world.add_job("j1")
    world.apply("j1", "c1")
    world.pipeline.score_resume("r1")
    world.pipeline.score_job("j1")
    world.forget_calls()
    world.wait(60)
    world.pipeline.score_resume("r1")
    world.pipeline.score_job("j1")
    world.pipeline.on_application("j1", "r1")
    assert (world.llm.schemas, world.db.writes) == ([], [])


def test_a_new_job_is_scored_alone_and_gets_the_only_new_tip(world: World) -> None:
    world.add_resume("r1", skills=3)
    world.add_job("j1")
    world.pipeline.score_resume("r1")
    world.forget_calls()
    world.add_job("j2")
    world.pipeline.score_resume("r1")
    assert [[row["job_id"] for row in rows] for _, rows in world.db.writes] == [["j2"]]
    assert world.llm.schemas == ["NotesReply"]
    assert world.llm.prompts[-1].count("Missing must-haves") == 1


def test_a_changed_rubric_is_scored_again(world: World) -> None:
    world.add_resume("r1", skills=1, candidate="c1")
    job = world.add_job("j1")
    world.apply("j1", "c1")
    world.pipeline.score_job("j1")
    before = dict(world.matches()["r1", "j1"])
    job["rubric"] = rubric(["triage"])
    world.pipeline.score_job("j1")
    after = world.matches()["r1", "j1"]
    assert (before["score"] < 50, after["score"]) == (True, 100)
    assert (before["verdict"], after["verdict"]) == ("Text 1 of call 1.", "Text 1 of call 2.")
    assert after["tip"] == "Your CV shows every skill this job lists."


def test_the_pool_holds_applicants_and_this_jobs_uploads_only(world: World) -> None:
    world.add_job("j1")
    world.add_job("j2")
    world.add_resume("applicant", candidate="c1")
    world.add_resume("upload", job="j1")
    world.add_resume("other job's upload", job="j2")
    world.add_resume("other job's applicant", candidate="c2")
    world.add_resume("stranger", candidate="c3")
    world.add_file("unparsed", b"x", candidate_id=None, job_id="j1")
    world.apply("j1", "c1")
    world.apply("j2", "c2")
    world.pipeline.score_job("j1")
    assert set(world.matches()) == {("applicant", "j1"), ("upload", "j1")}


def test_verdicts_take_one_call_and_go_to_the_top_five(world: World) -> None:
    world.add_job("j1")
    for n in range(TOP_VERDICTS):
        world.add_resume(f"good {n}", skills=4, job="j1")
    world.add_resume("weak", skills=1, job="j1")
    world.pipeline.score_job("j1")
    assert world.llm.schemas == ["NotesReply"]
    verdicts = {resume: match["verdict"] for (resume, _), match in world.matches().items()}
    assert verdicts.pop("weak") is None
    assert set(verdicts.values()) == {f"Text {n} of call 1." for n in range(1, 6)}


def test_an_applicant_in_the_top_five_gets_a_verdict_and_others_keep_theirs(world: World) -> None:
    world.add_job("j1")
    for n in range(TOP_VERDICTS):
        world.add_resume(f"r{n}", skills=3, job="j1")
    world.add_resume("strong", skills=4, candidate="c1")
    world.add_resume("weak", skills=1, candidate="c2")
    world.pipeline.score_job("j1")
    world.pipeline.score_resume("strong")
    world.pipeline.score_resume("weak")
    before = {resume: match["verdict"] for (resume, _), match in world.matches().items()}
    world.forget_calls()

    world.apply("j1", "c2")
    world.pipeline.on_application("j1", "weak")
    assert world.llm.schemas == []
    world.apply("j1", "c1")
    world.pipeline.on_application("j1", "strong")
    assert world.llm.schemas == ["NotesReply"]
    after = {resume: match["verdict"] for (resume, _), match in world.matches().items()}
    assert after.pop("strong") == "Text 1 of call 1."
    assert before.pop("strong") is None
    assert after == before


def test_an_applicant_below_the_top_five_causes_no_call(world: World) -> None:
    world.add_job("j1")
    for n in range(TOP_VERDICTS):
        world.add_resume(f"r{n}", skills=3, job="j1")
    world.add_resume("weak", skills=1, candidate="c1")
    world.apply("j1", "c1")
    world.pipeline.on_application("j1", "weak")
    assert world.llm.schemas == []
    assert ("weak", "j1") in world.matches()


def test_a_job_that_moves_up_gets_a_tip_and_keeps_its_verdict(world: World) -> None:
    world.add_resume("r1", skills=2, candidate="c1")
    jobs = [world.add_job(f"good {n}", ["triage", "suturing"]) for n in range(TOP_TIPS)]
    world.add_job("eleventh", ["suturing", "charting"])
    world.apply("eleventh", "c1")
    world.pipeline.score_resume("r1")
    world.pipeline.score_job("eleventh")
    verdict = world.matches()["r1", "eleventh"]["verdict"]
    assert verdict
    jobs[0]["rubric"] = rubric(["suturing", "charting", "dialysis"])
    world.wait(15)
    world.pipeline.score_resume("r1")
    match = world.matches()["r1", "eleventh"]
    assert match["tip"].startswith("Text")
    assert match["verdict"] == verdict


def test_a_failed_call_stores_templates(world: World) -> None:
    world.llm.error = LLMUnavailable("down")
    world.add_job("j1")
    world.add_resume("r1", skills=3, candidate="c1")
    world.apply("j1", "c1")
    world.pipeline.score_resume("r1")
    world.pipeline.score_job("j1")
    match = world.matches()["r1", "j1"]
    assert match["verdict"].startswith("Partial fit (65/100): has 3 of 4 must-haves")
    assert match["tip"].startswith("Add evidence of charting, the one must-have")


def test_templates_are_replaced_once_the_model_answers_again(world: World) -> None:
    world.llm.error = LLMUnavailable("down")
    world.add_job("j1")
    world.add_resume("r1", skills=3, candidate="c1")
    world.apply("j1", "c1")
    world.pipeline.score_resume("r1")
    world.llm.error = None
    world.pipeline.score_job("j1")  # a missing verdict never waits
    match = world.matches()["r1", "j1"]
    assert match["verdict"].startswith("Text")
    assert match["tip"].startswith("Add evidence of")
    world.wait(15)
    world.pipeline.score_resume("r1")
    assert world.matches()["r1", "j1"]["tip"].startswith("Text")


def test_an_outage_costs_one_try_every_fifteen_minutes(world: World) -> None:
    world.llm.error = LLMUnavailable("down")
    world.add_job("j1")
    world.add_resume("r1", skills=3, job="j1")
    tries = []
    for run in (
        lambda: world.pipeline.score_resume("r1"),
        lambda: world.pipeline.score_job("j1"),
    ):
        world.db.tables["matches"].clear()
        for minutes in (0, 5, 9.9, 0.1, 5, 10, 0):
            world.wait(minutes)
            world.forget_calls()
            run()
            tries.append(len(world.llm.schemas))
    assert tries == [1, 0, 0, 1, 0, 1, 0] * 2


def test_a_tip_comes_back_after_the_recruiter_changes_the_weights(world: World) -> None:
    job = world.add_job("j1")
    world.add_resume("r1", skills=3, candidate="c1")
    world.apply("j1", "c1")
    world.pipeline.score_resume("r1")
    job["weights"] = {"skills": 0.6, "experience": 0.2, "education": 0.2}
    world.pipeline.score_job("j1")
    assert world.matches()["r1", "j1"]["tip"].startswith("Add evidence of charting")
    world.wait(15)
    world.pipeline.score_resume("r1")
    assert world.matches()["r1", "j1"]["tip"].startswith("Text")


def test_a_job_with_nothing_missing_is_not_written_again(world: World) -> None:
    world.add_job("j1")
    world.add_resume("r1", skills=4)
    world.pipeline.score_resume("r1")
    world.forget_calls()
    world.wait(60)
    world.pipeline.score_resume("r1")
    assert (world.llm.schemas, world.db.writes) == ([], [])


def test_scoring_never_sends_or_changes_the_recruiters_columns(world: World) -> None:
    job = world.add_job("j1")
    world.add_resume("r1", skills=2, candidate="c1")
    world.add_resume("r2", skills=1, job="j1")
    world.apply("j1", "c1")
    world.pipeline.score_resume("r1")
    world.matches()["r1", "j1"].update(status="shortlisted", revealed_at="2026-01-01")
    job["rubric"] = rubric(["triage"])
    world.pipeline.score_job("j1")
    world.pipeline.score_resume("r1")
    match = world.matches()["r1", "j1"]
    assert (match["status"], match["revealed_at"]) == ("shortlisted", "2026-01-01")
    assert match["score"] == 100
    for table, rows in world.db.writes:
        assert table == "matches"
        for row in rows:
            assert not {"status", "revealed_at"} & set(row)
            assert set(row) == set(rows[0])


def test_a_missing_job_or_unparsed_resume_is_skipped(world: World) -> None:
    world.add_job("no rubric", rubric=None)
    world.add_file("unparsed", b"x")
    for job in ("no rubric", "gone"):
        world.pipeline.score_job(job)
        world.pipeline.on_application(job, "unparsed")
    world.pipeline.score_resume("unparsed")
    world.pipeline.score_resume("gone")
    assert (world.db.writes, world.llm.schemas) == ([], [])


@pytest.mark.parametrize(
    "error",
    [
        PostgrestAPIError({"message": "Failing row: Asha Rao", "code": "23514"}),
        httpx.ConnectError("down"),
    ],
)
def test_database_errors_become_a_plain_message(
    world: World, error: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    world.db.error = error
    with pytest.raises(DataError, match="could not reach the database"):
        world.pipeline.score_job("j1")
    assert "Asha" not in caplog.text


IDENTITY = ["Zubeida", "Quraishi", "zq@example.org", "98300 11223", "zubeida.dev", "Hilltop"]


def add_identified_resume(world: World, id_: str, skills: int = 4) -> dict[str, Any]:
    """Add an upload to job j1 whose quotes hold every kind of personal detail."""
    world.add_resume(id_, skills=skills, job="j1")
    row = world.db.tables["resumes"][-1]
    row["parsed"]["personal"] = {
        "name": "Zubeida Quraishi",
        "email": "zq@example.org",
        "phone": "+91 98300 11223",
        "links": ["https://zubeida.dev"],
        "location": "Pune",
        "colleges": ["Hilltop College"],
    }
    quote = "Zubeida Quraishi (zq@example.org, 98300 11223, zubeida.dev) did it at Hilltop College"
    for skill in row["parsed"]["skills"]:
        skill["evidence"][0]["quote"] = quote
    return row


def assert_nameless(text: str) -> None:
    assert not [part for part in IDENTITY if part.casefold() in text.casefold()]


def test_a_blind_verdict_is_written_without_identity(world: World) -> None:
    world.add_job("j1", blind_mode=True)
    add_identified_resume(world, "r1")
    world.pipeline.score_job("j1")
    (prompt,) = world.llm.prompts
    assert "did it at [hidden]" in prompt
    assert_nameless(prompt)
    match = world.matches()["r1", "j1"]
    assert match["verdict"] == "Text 1 of call 1."
    # The stored proof stays whole: the candidate sees the same match on their own page.
    assert "Zubeida" in match["matched_skills"][0]["quote"]


def test_a_blind_template_uses_the_pseudonym(world: World) -> None:
    world.llm.error = LLMUnavailable("down")
    world.add_job("j1", blind_mode=True)
    add_identified_resume(world, "r1")
    world.pipeline.score_job("j1")
    match = world.matches()["r1", "j1"]
    assert match["verdict"].startswith(f"{pseudonym(match['id'])} is a strong fit (100/100)")
    assert_nameless(match["verdict"])
    world.llm.error = None
    world.wait(15)
    world.pipeline.score_job("j1")  # the template is recognised as one, and replaced
    assert world.matches()["r1", "j1"]["verdict"] == "Text 1 of call 2."


def test_switching_blind_mode_rewrites_the_top_five_in_one_call(world: World) -> None:
    job = world.add_job("j1")
    for n in range(TOP_VERDICTS):
        world.add_resume(f"r{n}", skills=4, job="j1")
    world.add_resume("weak", skills=1, job="j1")
    world.pipeline.score_job("j1")
    before = {key: match["score"] for key, match in world.matches().items()}
    ids = {key: match["id"] for key, match in world.matches().items()}
    for call, blind in ((2, True), (3, False)):
        job["blind_mode"] = blind
        world.pipeline.score_job("j1")
        world.pipeline.score_job("j1")
        assert world.llm.schemas == ["NotesReply"] * call
        after = world.matches()
        verdicts = [after[f"r{n}", "j1"]["verdict"] for n in range(TOP_VERDICTS)]
        assert verdicts == [f"Text {n} of call {call}." for n in range(1, 6)]
        assert after["weak", "j1"]["verdict"] is None
        assert {key: match["score"] for key, match in after.items()} == before
        assert {key: match["id"] for key, match in after.items()} == ids


def test_a_blind_job_keeps_the_recruiters_columns(world: World) -> None:
    job = world.add_job("j1")
    world.add_resume("r1", job="j1")
    world.pipeline.score_job("j1")
    world.matches()["r1", "j1"].update(status="shortlisted", revealed_at="2026-01-01")
    job["blind_mode"] = True
    world.pipeline.score_job("j1")
    match = world.matches()["r1", "j1"]
    assert (match["status"], match["revealed_at"]) == ("shortlisted", "2026-01-01")
    for _, rows in world.db.writes:
        assert all(not {"status", "revealed_at", "id"} & set(row) for row in rows)
