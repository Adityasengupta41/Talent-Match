"""Fill the two demo accounts with jobs, resumes, an application and scores.

Safe to run again: it adds only what is missing. The sample files are never parsed here. Their
profiles come from `.cache/parsed/`, so only verdicts and tips use Groq.

Everything a user may do is done as the demo users themselves, so row-level security keeps this
script, and above all `--reset`, away from every other account.

Run from the project folder:  uv run python seed/load_demo.py
Delete the demo data again:   uv run python seed/load_demo.py --reset
"""

import argparse
import hashlib
import sys
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from create_demo_users import create_demo_users
from pydantic import BaseModel
from supabase import AuthError as SupabaseAuthError
from supabase import Client, StorageException

from talentmatch.cli import PARSED_CACHE_DIR, SEED_DIR, saved_profile, saved_rubric
from talentmatch.config import Settings, SettingsError, get_settings
from talentmatch.core.embeddings import Embedder, get_embedder, profile_text
from talentmatch.core.extract import ExtractError, extract_text
from talentmatch.core.health import health_report
from talentmatch.core.llm import LLM, LLMUnavailable, get_llm
from talentmatch.core.models import JobRubric
from talentmatch.core.pipeline import Pipeline
from talentmatch.db.admin import RESUME_BUCKET, AdminRepo, get_admin_repo
from talentmatch.db.client import (
    QUERY_ERRORS,
    AuthError,
    DataError,
    State,
    get_user_client,
    sign_in,
)
from talentmatch.logs import setup_logging

RECRUITER_EMAIL = "demo-recruiter@talentmatch.dev"
CANDIDATE_EMAIL = "demo-candidate@talentmatch.dev"

BLIND_JD = "staff_nurse.txt"
ADVERSARIAL_JD = "data_scientist.txt"
# Karan sells software: a strong fit for the sales job and a weak one for the other.
CANDIDATE_CV = "karan_mehta.docx"
CANDIDATE_APPLIES_TO = ("sales_executive.txt", "data_scientist.txt")

CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
# One batch of texts, with room for its reply, takes most of the 8,000 tokens allowed per minute.
SECONDS_BETWEEN_BATCHES = 60
MAX_LISTED_FILES = 1_000


class LoadError(Exception):
    """The demo data cannot be loaded. The message says what to do."""


@dataclass(frozen=True)
class Account:
    """A demo user, signed in."""

    id: str
    client: Client


@dataclass(frozen=True)
class Job:
    id: str
    title: str


@dataclass
class Summary:
    resumes: dict[str, int] = field(default_factory=dict)  # by job title
    without_parse: set[str] = field(default_factory=set)


class DailyLimitLLM:
    """Passes requests on until one fails for good. After that it fails at once.

    The pipeline then uses its template texts, so every score is still stored.
    """

    def __init__(self, llm: LLM) -> None:
        self._llm = llm
        self.problem: str | None = None

    @property
    def requests_sent(self) -> int:
        return self._llm.requests_sent

    def complete_json[Reply: BaseModel](self, system: str, user: str, schema: type[Reply]) -> Reply:
        if self.problem is not None:
            raise LLMUnavailable("not asked again after the last failure")
        try:
            return self._llm.complete_json(system, user, schema)
        except LLMUnavailable as error:
            self.problem = str(error)
            raise


class DemoLoader:
    def __init__(
        self,
        recruiter: Account,
        candidate: Account,
        repo: AdminRepo,
        embedder: Embedder,
        seed_dir: Path = SEED_DIR,
        cache_dir: Path = PARSED_CACHE_DIR,
    ) -> None:
        self._recruiter = recruiter
        self._candidate = candidate
        self._repo = repo
        self._embedder = embedder
        self._seed_dir = seed_dir
        self._cache_dir = cache_dir
        self.summary = Summary()

    def load(self) -> tuple[list[Job], str]:
        """Add what is missing. Returns the jobs and the id of the candidate's CV."""
        jobs = {path.name: self._job(path) for path in self._job_files()}
        for name, job in jobs.items():
            self._bulk_upload(name, job)
        resume_id = self._candidate_cv()
        self._apply([jobs[name] for name in CANDIDATE_APPLIES_TO])
        return list(jobs.values()), resume_id

    def _job_files(self) -> list[Path]:
        """Check everything that must be there before the first write."""
        paths = sorted((self._seed_dir / "jds").glob("*.txt"))
        names = {path.name for path in paths}
        absent = sorted({BLIND_JD, ADVERSARIAL_JD, *CANDIDATE_APPLIES_TO} - names)
        if absent:
            raise LoadError(f"These job descriptions are missing: {', '.join(absent)}")
        unparsed = [path.name for path in paths if self._rubric(path) is None]
        cv = self._seed_dir / "resumes" / CANDIDATE_CV
        if not cv.is_file():
            raise LoadError(f"{cv} is missing")
        if saved_profile(_hash(cv.read_bytes()), self._cache_dir) is None:
            unparsed.append(CANDIDATE_CV)
        if unparsed:
            raise LoadError(
                f"No saved parse for {', '.join(unparsed)}. Run `talentmatch rank` on them first."
            )
        return paths

    def _rubric(self, jd: Path) -> JobRubric | None:
        return saved_rubric(jd.read_text(encoding="utf-8-sig"), self._cache_dir)

    def _job(self, jd: Path) -> Job:
        table = self._recruiter.client.table("jobs")
        text, rubric = jd.read_text(encoding="utf-8-sig"), self._rubric(jd)
        blind = jd.name == BLIND_JD
        posted = (
            table.select("id, title, raw_jd, blind_mode")
            .eq("recruiter_id", self._recruiter.id)
            .execute()
            .data
        )
        # By text too, because a new parse may word the title differently.
        same = [row for row in posted if row["raw_jd"] == text or row["title"] == rubric.title]
        if same:
            job = Job(same[0]["id"], same[0]["title"])
            if blind and not same[0]["blind_mode"]:
                table.update({"blind_mode": True}).eq("id", job.id).execute()
            print(f"Job already posted: {job.title}")
            return job
        values = {
            "title": rubric.title,
            "location": rubric.location,
            "raw_jd": text,
            "rubric": rubric.model_dump(mode="json"),
            "blind_mode": blind,
        }
        row = table.insert(values).execute().data[0]
        print(f"Job posted: {rubric.title}{' (blind)' if blind else ''}")
        return Job(row["id"], rubric.title)

    def _bulk_upload(self, jd_name: str, job: Job) -> None:
        files = _resumes_in(self._seed_dir / "resumes")
        if jd_name in CANDIDATE_APPLIES_TO:
            # This one arrives as an application. An upload too would list the person twice.
            files = [path for path in files if path.name != CANDIDATE_CV]
        if jd_name == ADVERSARIAL_JD:
            files += _resumes_in(self._seed_dir / "adversarial")
        stored = self._rows(self._recruiter, "job_id", job.id)
        self.summary.resumes[job.title] = 0
        for number, path in enumerate(files, start=1):
            print(f"  {number} of {len(files)}: {path.name}", flush=True)
            if self._store(self._recruiter, path, stored, {"job_id": job.id}) is None:
                self.summary.without_parse.add(path.name)
            else:
                self.summary.resumes[job.title] += 1

    def _candidate_cv(self) -> str:
        stored = self._rows(self._candidate, "candidate_id", self._candidate.id)
        path = self._seed_dir / "resumes" / CANDIDATE_CV
        if stored and _hash(path.read_bytes()) not in stored:
            raise LoadError(
                "The demo candidate already has another CV. Run this with --reset first."
            )
        print(f"Candidate's CV: {path.name}")
        owner = {"candidate_id": self._candidate.id}
        resume_id = self._store(self._candidate, path, stored, owner)
        if resume_id is None:
            raise LoadError(f"No saved parse for {path.name}")
        return resume_id

    def _rows(self, account: Account, column: str, value: str) -> dict[str, dict[str, Any]]:
        """The account's own uploads for one job or candidate, by file hash."""
        table = account.client.table("resumes")
        query = table.select("id, file_hash, parsed, health").eq("uploaded_by", account.id)
        return {row["file_hash"]: row for row in query.eq(column, value).execute().data}

    def _store(
        self,
        account: Account,
        path: Path,
        stored: dict[str, dict[str, Any]],
        owner: dict[str, str],
    ) -> str | None:
        """Upload a file unless it is there, and store its saved profile. None without a profile."""
        data = path.read_bytes()
        file_hash = _hash(data)
        profile = saved_profile(file_hash, self._cache_dir)
        if profile is None:
            return None
        extracted = extract_text(data, path.name)
        health = health_report(data, extracted.inspection, profile)
        row = stored.get(file_hash)
        if row is None:
            extension = path.suffix.lower()
            file_path = f"{account.id}/{uuid.uuid4()}{extension}"
            account.client.storage.from_(RESUME_BUCKET).upload(
                file_path, data, {"content-type": CONTENT_TYPES[extension]}
            )
            values = owner | {"file_path": file_path, "file_hash": file_hash}
            row = account.client.table("resumes").insert(values).execute().data[0]
        # Also repairs a row whose run stopped here, and picks up a newer parse of the same file.
        saved = row.get("parsed"), row.get("health")
        if saved != (profile.model_dump(mode="json"), health.model_dump(mode="json")):
            embedding = self._embedder.embed([profile_text(profile)])[0].tolist()
            self._repo.save_parsed(row["id"], extracted.text, profile, embedding, health)
        return row["id"]

    def _apply(self, jobs: Sequence[Job]) -> None:
        table = self._candidate.client.table("applications")
        query = table.select("job_id").eq("candidate_id", self._candidate.id)
        applied = {row["job_id"] for row in query.execute().data}
        for job in jobs:
            if job.id not in applied:
                values = {"candidate_id": self._candidate.id, "job_id": job.id}
                table.insert(values).execute()
            print(f"Applied to: {job.title}")


def score_everything(
    jobs: Sequence[Job],
    resume_id: str,
    pipeline: Pipeline,
    llm: DailyLimitLLM,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    steps = [(job.title, pipeline.score_job, job.id) for job in jobs]
    steps.append(("the demo candidate", pipeline.score_resume, resume_id))
    asked = False
    for name, run, id_ in steps:
        if asked and llm.problem is None:
            print(f"Waiting {SECONDS_BETWEEN_BATCHES} s for the token limit", flush=True)
            sleep(SECONDS_BETWEEN_BATCHES)
        print(f"Scoring {name}", flush=True)
        before = llm.requests_sent
        run(id_)
        asked = llm.requests_sent > before


def print_summary(summary: Summary, llm: DailyLimitLLM) -> None:
    print("\nDone.")
    for title, count in summary.resumes.items():
        print(f"  {title}: {count} uploaded resumes")
    if summary.without_parse:
        print(f"  Left out, no saved parse: {', '.join(sorted(summary.without_parse))}")
    print(f"  LLM calls: {llm.requests_sent}")
    if llm.problem is not None:
        print(
            f"Groq stopped answering ({llm.problem}). All scores are stored, with template texts "
            "where the model's are missing. Run this again later, after 15 minutes at the "
            "earliest or tomorrow if the daily limit is used up, to fill them in."
        )


def reset(recruiter: Account, candidate: Account, ask: Callable[[str], str] = input) -> bool:
    """Delete the demo accounts' own rows and files, after a yes. Returns False without one."""
    jobs = (
        recruiter.client.table("jobs")
        .select("id, title")
        .eq("recruiter_id", recruiter.id)
        .execute()
        .data
    )
    # Deleting a job deletes its applications, and those of other people are not ours to delete.
    kept = {row["job_id"] for row in _applications_of_others(recruiter, candidate, jobs)}
    files = {account.id: _files(account) for account in (recruiter, candidate)}

    print("This deletes, for the two demo accounts only:")
    for job in jobs:
        note = "KEPT, someone else applied to it" if job["id"] in kept else "with all its scores"
        print(f"  Job: {job['title']} ({note})")
    for email, account in ((RECRUITER_EMAIL, recruiter), (CANDIDATE_EMAIL, candidate)):
        rows = _count(account, "resumes", "uploaded_by")
        print(f"  {email}: {rows} resumes with their scores, {len(files[account.id])} files")
    print(f"  {CANDIDATE_EMAIL}: {_count(candidate, 'applications', 'candidate_id')} applications")
    try:
        answer = ask("Type yes to delete: ")
    except EOFError:
        answer = ""
    if answer.strip().lower() != "yes":
        print("Nothing was deleted.")
        return False

    candidate.client.table("applications").delete().eq("candidate_id", candidate.id).execute()
    for account in (candidate, recruiter):
        account.client.table("resumes").delete().eq("uploaded_by", account.id).execute()
        if files[account.id]:
            account.client.storage.from_(RESUME_BUCKET).remove(files[account.id])
    for job in jobs:
        if job["id"] not in kept:
            table = recruiter.client.table("jobs")
            table.delete().eq("id", job["id"]).eq("recruiter_id", recruiter.id).execute()
    print("Deleted. Run this again without --reset to load the demo data.")
    return True


def _applications_of_others(
    recruiter: Account, candidate: Account, jobs: Sequence[dict[str, Any]]
) -> list[dict[str, Any]]:
    if not jobs:
        return []
    table = recruiter.client.table("applications")
    query = table.select("job_id, candidate_id").in_("job_id", [job["id"] for job in jobs])
    return [row for row in query.execute().data if row["candidate_id"] != candidate.id]


def _count(account: Account, table: str, owner_column: str) -> int:
    query = account.client.table(table).select("id").eq(owner_column, account.id)
    return len(query.execute().data)


def _files(account: Account) -> list[str]:
    bucket = account.client.storage.from_(RESUME_BUCKET)
    found = bucket.list(account.id, {"limit": MAX_LISTED_FILES})
    return [f"{account.id}/{item['name']}" for item in found]


def _resumes_in(folder: Path) -> list[Path]:
    if not folder.is_dir():
        return []
    return [
        path
        for path in sorted(folder.iterdir())
        if path.suffix.lower() in CONTENT_TYPES and not path.name.startswith("~$")
    ]


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _signed_in(email: str, password: str) -> Account:
    state: State = {}
    user = sign_in(state, email, password)
    return Account(user.id, get_user_client(state))


def _accounts(settings: Settings, repo: AdminRepo) -> tuple[Account, Account]:
    create_demo_users(settings, repo)  # also checks that both passwords are set
    return (
        _signed_in(RECRUITER_EMAIL, settings.demo_recruiter_password.get_secret_value()),
        _signed_in(CANDIDATE_EMAIL, settings.demo_candidate_password.get_secret_value()),
    )


def run(delete: bool) -> int:
    repo = get_admin_repo()
    recruiter, candidate = _accounts(get_settings(), repo)
    if delete:
        return 0 if reset(recruiter, candidate) else 1
    print("No resume is parsed, so this needs about 4 Groq calls and takes about 5 minutes.")
    embedder, llm = get_embedder(), DailyLimitLLM(get_llm())
    loader = DemoLoader(recruiter, candidate, repo, embedder)
    jobs, resume_id = loader.load()
    score_everything(jobs, resume_id, Pipeline(repo, llm, embedder), llm)
    print_summary(loader.summary, llm)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Load or delete the demo data.")
    parser.add_argument("--reset", action="store_true", help="delete the demo data instead")
    arguments = parser.parse_args()
    setup_logging()
    try:
        return run(arguments.reset)
    except (SettingsError, LoadError, ExtractError, AuthError, DataError) as error:
        print(error)
    except SupabaseAuthError as error:
        print(f"Supabase refused the request: {error.message}")
    except (*QUERY_ERRORS, StorageException) as error:
        # Only the kind of error: Postgres may quote the whole row.
        print(f"Supabase failed ({type(error).__name__} {getattr(error, 'code', '')}).")
        print("Run this again to continue where it stopped.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
