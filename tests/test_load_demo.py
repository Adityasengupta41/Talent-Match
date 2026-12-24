"""The demo loader over an in-memory Supabase that keeps users to their documented rights."""

import hashlib
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import docx
import load_demo
import pytest
from fakes import MemoryQuery, MemorySupabase
from load_demo import (
    ADVERSARIAL_JD,
    BLIND_JD,
    CANDIDATE_APPLIES_TO,
    CANDIDATE_CV,
    Account,
    DailyLimitLLM,
    DemoLoader,
    LoadError,
)
from pydantic import BaseModel
from test_pipeline import FlatModel, pdf, profile, rubric

from talentmatch.core.embeddings import Embedder
from talentmatch.core.health import HEALTH_VERSION
from talentmatch.core.llm import LLMUnavailable
from talentmatch.core.models import CandidateProfile, JobRubric
from talentmatch.core.pipeline import Pipeline
from talentmatch.db.admin import AdminRepo

OWNER = {"jobs": "recruiter_id", "resumes": "uploaded_by", "applications": "candidate_id"}
INSERTABLE = {
    "jobs": {"title", "location", "raw_jd", "rubric", "blind_mode"},
    "resumes": {"candidate_id", "job_id", "file_path", "file_hash"},
    "applications": {"candidate_id", "job_id"},
}
DEFAULTS = {
    "jobs": {"is_open": True, "weights": {"skills": 0.5, "experience": 0.3, "education": 0.2}},
    "resumes": {
        "candidate_id": None,
        "job_id": None,
        "raw_text": None,
        "parsed": None,
        "health": None,
    },
    "applications": {},
}


class UserQuery(MemoryQuery):
    """Reads see every row, so a query that forgets its own filter fails a test."""

    def __init__(self, db: MemorySupabase, table: str, user_id: str) -> None:
        super().__init__(db, table)
        self._user_id = user_id
        self._new: dict[str, Any] | None = None

    def insert(self, values: dict[str, Any]) -> "UserQuery":
        assert set(values) <= INSERTABLE[self._table]
        self._new = {"id": str(uuid.uuid4()), OWNER[self._table]: self._user_id}
        self._new |= DEFAULTS[self._table] | values
        assert self._new[OWNER[self._table]] == self._user_id
        self._write = lambda: self._rows.append(self._new)
        self._client.writes.append((self._table, [values]))
        return self

    def delete(self) -> "UserQuery":
        self.eq(OWNER[self._table], self._user_id)
        self._write = lambda: [self._remove(row) for row in self._found()]
        return self

    def execute(self) -> SimpleNamespace:
        reply = super().execute()
        return SimpleNamespace(data=[self._new]) if self._new else reply

    def _remove(self, row: dict[str, Any]) -> None:
        """Delete the row and, as the database does, everything that points to it."""
        self._rows.remove(row)
        column = {"jobs": "job_id", "resumes": "resume_id"}.get(self._table)
        for rows in self._client.tables.values():
            rows[:] = [other for other in rows if not column or other.get(column) != row["id"]]


class UserClient:
    def __init__(self, db: MemorySupabase, user_id: str) -> None:
        self._db = db
        self._user_id = user_id
        self.storage = SimpleNamespace(from_=lambda bucket: self)

    def table(self, name: str) -> UserQuery:
        return UserQuery(self._db, name, self._user_id)

    def upload(self, path: str, data: bytes, options: dict[str, str]) -> None:
        assert path.startswith(f"{self._user_id}/")
        assert options["content-type"].startswith("application/")
        self._db.files[path] = data

    def remove(self, paths: list[str]) -> None:
        for path in paths:
            assert path.startswith(f"{self._user_id}/")
            del self._db.files[path]

    def list(self, folder: str, options: dict[str, int]) -> list[dict[str, str]]:
        assert folder == self._user_id
        paths = [path for path in self._db.files if path.startswith(f"{folder}/")]
        return [{"name": path.partition("/")[2]} for path in paths]


class CountingLLM:
    def __init__(self) -> None:
        self.requests_sent = 0
        self.error: Exception | None = None

    def complete_json(self, system: str, user: str, schema: type[BaseModel]) -> BaseModel:
        self.requests_sent += 1
        if self.error is not None:
            raise self.error
        notes = [{"item": number, "text": f"Written {number}."} for number in range(1, 11)]
        return schema.model_validate({"notes": notes})


class Demo:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.db = MemorySupabase()
        self.recruiter = Account("recruiter", UserClient(self.db, "recruiter"))
        self.candidate = Account("candidate", UserClient(self.db, "candidate"))
        self.repo = AdminRepo(self.db)
        self.llm = CountingLLM()
        self.watched = DailyLimitLLM(self.llm)
        self.waits: list[float] = []

    def loader(self) -> DemoLoader:
        cache = self.folder / "cache"
        embedder = Embedder(FlatModel)
        return DemoLoader(self.recruiter, self.candidate, self.repo, embedder, self.folder, cache)

    def score(self) -> None:
        jobs, resume_id = self.loader().load()
        pipeline = Pipeline(self.repo, self.watched, Embedder(FlatModel), lambda: self.db.now)
        load_demo.score_everything(jobs, resume_id, pipeline, self.watched, self.waits.append)

    def save_parse(self, path: Path, *skills: str) -> None:
        parsed = CandidateProfile(**profile(*skills))
        file_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        saved = self.folder / "cache" / f"{file_hash}.json"
        saved.write_text(parsed.model_dump_json(), encoding="utf-8")

    def jobs(self) -> dict[str, dict[str, Any]]:
        return {row["raw_jd"]: row for row in self.db.tables["jobs"]}

    def uploads(self, jd_name: str) -> list[dict[str, Any]]:
        job_id = self.jobs()[f"Text of {jd_name}"]["id"]
        return [row for row in self.db.tables["resumes"] if row["job_id"] == job_id]


@pytest.fixture
def demo(tmp_path: Path) -> Demo:
    """Three jobs, and three resumes of which one belongs to the demo candidate."""
    for name in ("jds", "resumes", "adversarial", "cache/jobs"):
        (tmp_path / name).mkdir(parents=True)
    demo = Demo(tmp_path)
    for jd_name in {BLIND_JD, *CANDIDATE_APPLIES_TO}:
        text = f"Text of {jd_name}"
        (tmp_path / "jds" / jd_name).write_text(text, encoding="utf-8")
        parsed = JobRubric(**rubric(["triage", "suturing"]) | {"title": jd_name})
        saved = tmp_path / "cache" / "jobs" / f"{hashlib.sha256(text.encode()).hexdigest()}.json"
        saved.write_text(parsed.model_dump_json(), encoding="utf-8")
    document = docx.Document()
    document.add_paragraph("Did triage")
    document.save(tmp_path / "resumes" / CANDIDATE_CV)
    (tmp_path / "resumes" / "a.pdf").write_bytes(pdf("Did suturing"))
    (tmp_path / "resumes" / "b.pdf").write_bytes(pdf("Did charting"))
    demo.save_parse(tmp_path / "resumes" / CANDIDATE_CV, "triage")
    demo.save_parse(tmp_path / "resumes" / "a.pdf", "triage", "suturing")
    demo.save_parse(tmp_path / "resumes" / "b.pdf", "charting")
    return demo


def test_everything_is_loaded_with_its_saved_profile(demo: Demo) -> None:
    demo.loader().load()
    jobs = demo.jobs()
    assert len(jobs) == 3
    assert [text for text, row in jobs.items() if row["blind_mode"]] == [f"Text of {BLIND_JD}"]
    # The candidate's own CV is uploaded only where the candidate does not apply.
    assert len(demo.uploads(BLIND_JD)) == 3
    assert [len(demo.uploads(name)) for name in CANDIDATE_APPLIES_TO] == [2, 2]
    own = [row for row in demo.db.tables["resumes"] if row["candidate_id"] == "candidate"]
    assert [[skill["name"] for skill in row["parsed"]["skills"]] for row in own] == [["triage"]]
    applied = {row["job_id"] for row in demo.db.tables["applications"]}
    assert applied == {jobs[f"Text of {name}"]["id"] for name in CANDIDATE_APPLIES_TO}
    for row in demo.db.tables["resumes"]:
        assert row["raw_text"].startswith("Did ")
        assert row["embedding"] == [1.0, 0.0]
        assert hashlib.sha256(demo.db.files[row["file_path"]]).hexdigest() == row["file_hash"]


def test_a_second_run_changes_nothing(demo: Demo) -> None:
    demo.loader().load()
    demo.db.writes.clear()
    files = dict(demo.db.files)
    demo.loader().load()
    assert demo.db.writes == []
    assert demo.db.files == files


def test_a_run_that_was_cut_short_is_completed(demo: Demo) -> None:
    demo.loader().load()
    row = demo.uploads(BLIND_JD)[0]
    before, row["parsed"] = row["parsed"], None
    assert row["health"]["version"] == HEALTH_VERSION
    row["health"] = None
    demo.db.writes.clear()
    demo.loader().load()
    assert row["parsed"] == before
    assert row["health"]["version"] == HEALTH_VERSION
    assert [table for table, _ in demo.db.writes] == ["resumes"]


def test_a_job_posted_earlier_is_reused_and_made_blind(demo: Demo) -> None:
    demo.loader().load()
    job = demo.jobs()[f"Text of {BLIND_JD}"]
    job |= {"blind_mode": False, "title": "Worded differently"}
    demo.loader().load()
    assert len(demo.db.tables["jobs"]) == 3
    assert job["blind_mode"] is True


def test_adversarial_files_go_to_one_job_and_files_without_a_parse_are_left_out(
    demo: Demo,
) -> None:
    parsed, unparsed = (demo.folder / "adversarial" / name for name in ("x.pdf", "y.pdf"))
    parsed.write_bytes(pdf("Did everything"))
    unparsed.write_bytes(pdf("Did nothing"))
    demo.save_parse(parsed, "triage")
    loader = demo.loader()
    loader.load()
    assert len(demo.uploads(ADVERSARIAL_JD)) == 3
    assert len(demo.uploads(BLIND_JD)) == 3
    assert loader.summary.without_parse == {"y.pdf"}


def test_a_missing_job_parse_stops_the_run_before_any_write(demo: Demo) -> None:
    for saved in (demo.folder / "cache" / "jobs").iterdir():
        saved.unlink()
    with pytest.raises(LoadError, match=f"No saved parse for .*{BLIND_JD}"):
        demo.loader().load()
    assert demo.db.writes == []
    assert demo.db.files == {}


def test_only_verdicts_and_tips_ask_groq_and_they_are_spaced_out(demo: Demo) -> None:
    demo.score()
    assert demo.llm.requests_sent == 4
    assert demo.waits == [60, 60, 60]
    # Two uploads and an applicant, twice, then three uploads and the candidate's third score.
    assert len(demo.db.tables["matches"]) == 3 + 3 + 3 + 1
    demo.score()
    assert demo.llm.requests_sent == 4
    assert len(demo.waits) == 3


def test_after_the_daily_limit_groq_is_left_alone_and_a_later_run_fills_in(
    demo: Demo, capsys: pytest.CaptureFixture[str]
) -> None:
    demo.llm.error = LLMUnavailable("Groq answered 429")
    demo.score()
    assert demo.llm.requests_sent == 1
    assert demo.waits == []
    matches = demo.db.tables["matches"]
    assert len(matches) == 10
    assert not any("Written" in (row["verdict"] or "") for row in matches)
    load_demo.print_summary(demo.loader().summary, demo.watched)
    assert "Groq stopped answering (Groq answered 429)" in capsys.readouterr().out

    demo.db.now = demo.db.now.replace(hour=1)
    demo.llm.error = None
    demo.watched = DailyLimitLLM(demo.llm)
    demo.score()
    assert sum("Written" in (row["verdict"] or "") for row in matches) == 9


def add_rows_of_others(demo: Demo) -> dict[str, list[dict[str, Any]]]:
    """Another recruiter's job, and another candidate who applied to a demo job."""
    sales = demo.jobs()[f"Text of {CANDIDATE_APPLIES_TO[0]}"]["id"]
    other = {"raw_text": None, "parsed": None}
    rows = {
        "jobs": [{"id": "j9", "recruiter_id": "someone", "title": "Other", "raw_jd": "Other"}],
        "resumes": [{"id": "r9", "uploaded_by": "else", "candidate_id": "else", "job_id": None}],
        "applications": [{"id": "a9", "candidate_id": "else", "job_id": sales}],
    }
    rows["resumes"][0] |= other | {"file_path": "else/cv.pdf"}
    for table, new in rows.items():
        demo.db.tables[table] += new
    demo.db.files["else/cv.pdf"] = b"private"
    return rows


def test_reset_deletes_only_what_the_demo_accounts_own(
    demo: Demo, capsys: pytest.CaptureFixture[str]
) -> None:
    demo.score()
    others = add_rows_of_others(demo)
    kept_job = demo.jobs()[f"Text of {CANDIDATE_APPLIES_TO[0]}"]
    assert load_demo.reset(demo.recruiter, demo.candidate, lambda question: "yes")
    assert demo.db.tables["resumes"] == others["resumes"]
    assert demo.db.tables["applications"] == others["applications"]
    # Deleting this job would delete the other candidate's application with it.
    assert demo.db.tables["jobs"] == [kept_job, *others["jobs"]]
    assert demo.db.files == {"else/cv.pdf": b"private"}
    output = capsys.readouterr().out
    assert output.count("KEPT") == 1
    assert "demo-recruiter@talentmatch.dev: 7 resumes with their scores, 7 files" in output
    assert "demo-candidate@talentmatch.dev: 1 resumes with their scores, 1 files" in output


@pytest.mark.parametrize("answer", ["", "no", "y", EOFError()])
def test_without_a_yes_nothing_is_deleted(demo: Demo, answer: str | EOFError) -> None:
    def ask(question: str) -> str:
        if isinstance(answer, EOFError):
            raise answer
        return answer

    demo.loader().load()
    before = {name: list(rows) for name, rows in demo.db.tables.items()}
    assert not load_demo.reset(demo.recruiter, demo.candidate, ask)
    assert demo.db.tables == before
    assert len(demo.db.files) == 8
