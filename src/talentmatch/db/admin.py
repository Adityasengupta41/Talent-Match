"""SERVER ONLY: the service-role Supabase client. It bypasses row-level security.

Pages under `app/` must never import this module.
"""

import itertools
import logging
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Any

from pydantic import BaseModel, ValidationError
from supabase import AuthError as SupabaseAuthError
from supabase import Client, ClientOptions, StorageException, create_client

from talentmatch.config import Settings, get_settings
from talentmatch.core.models import (
    CandidateProfile,
    HealthReport,
    JobRubric,
    MatchResult,
    Weights,
)
from talentmatch.db.client import EMAIL_TAKEN_CODES, QUERY_ERRORS, DataError, Role, check_role

logger = logging.getLogger(__name__)

RESUME_BUCKET = "resumes"
TIMEOUT_SECONDS = 20
USERS_PER_PAGE = 100
PARSED_COLUMNS = "id, parsed, health"
JOB_COLUMNS = "id, rubric, weights, blind_mode"


@dataclass(frozen=True)
class ResumeFile:
    """A `resumes` row as its uploader wrote it. None of it is proven yet."""

    id: str
    uploaded_by: str
    file_path: str
    file_hash: str


@dataclass(frozen=True)
class ParsedResume:
    id: str
    profile: CandidateProfile
    health: HealthReport | None  # None if the file was read before there were reports


@dataclass(frozen=True)
class ScorableJob:
    id: str
    rubric: JobRubric
    weights: Weights
    blind_mode: bool


@dataclass(frozen=True)
class StoredMatch:
    id: str
    resume_id: str
    job_id: str
    score: float
    inputs_hash: str | None
    verdict: str | None
    tip: str | None
    updated_at: datetime


@dataclass(frozen=True)
class NewMatch:
    resume_id: str
    job_id: str
    result: MatchResult
    verdict: str | None
    tip: str | None


def create_admin_client(settings: Settings) -> Client:
    """Build a client that uses the secret key and holds no user session."""
    return create_client(
        settings.supabase_url,
        settings.supabase_service_role_key.get_secret_value(),
        ClientOptions(
            auto_refresh_token=False,
            persist_session=False,
            postgrest_client_timeout=TIMEOUT_SECONDS,
            storage_client_timeout=TIMEOUT_SECONDS,
        ),
    )


class AdminRepo:
    """Backend reads and writes made with the service role.

    The pipeline's methods raise DataError if Supabase fails.
    """

    def __init__(self, client: Client) -> None:
        self._client = client

    def ping(self) -> int:
        """Read at most one profile and look up the resume bucket.

        Returns the number of profile rows read; raises if either is out of reach.
        """
        response = self._client.table("profiles").select("id").limit(1).execute()
        self._client.storage.get_bucket(RESUME_BUCKET)
        return len(response.data)

    def create_user(self, email: str, password: str, role: Role, full_name: str) -> bool:
        """Create a confirmed user. Returns False, changing nothing, if the email exists."""
        check_role(role)
        try:
            self._client.auth.admin.create_user(
                {
                    "email": email,
                    "password": password,
                    "email_confirm": True,
                    "user_metadata": {"role": role, "full_name": full_name},
                }
            )
        except SupabaseAuthError as error:
            if error.code in EMAIL_TAKEN_CODES:
                return False
            raise
        return True

    def user_id(self, email: str) -> str | None:
        """Look a user up by email, for the seed scripts."""
        for page in itertools.count(1):
            users = self._client.auth.admin.list_users(page=page, per_page=USERS_PER_PAGE)
            found = next((user.id for user in users if user.email == email), None)
            if found or len(users) < USERS_PER_PAGE:
                return found

    def job_titles(self, recruiter_id: str) -> set[str]:
        query = self._client.table("jobs").select("title").eq("recruiter_id", recruiter_id)
        return {row["title"] for row in _run(query.execute).data}

    def add_job(
        self,
        recruiter_id: str,
        title: str,
        company: str,
        location: str,
        raw_jd: str,
        rubric: JobRubric,
    ) -> None:
        """Post an open job for a recruiter, for the seed scripts. Pages use Data instead."""
        row = {
            "recruiter_id": recruiter_id,
            "title": title,
            "company": company,
            "location": location,
            "raw_jd": raw_jd,
            "rubric": rubric.model_dump(mode="json"),
        }
        _run(self._client.table("jobs").insert(row).execute)

    def resume_file(self, resume_id: str) -> ResumeFile | None:
        rows = _run(
            self._client.table("resumes")
            .select("id, uploaded_by, file_path, file_hash")
            .eq("id", resume_id)
            .execute
        ).data
        return ResumeFile(**rows[0]) if rows else None

    def download(self, file_path: str) -> bytes:
        bucket = self._client.storage.from_(RESUME_BUCKET)
        return _run(lambda: bucket.download(file_path))

    def signed_url(self, file_path: str, seconds: int) -> str:
        """Return a link that opens the file for anyone who has it, until it expires."""
        bucket = self._client.storage.from_(RESUME_BUCKET)
        return _run(lambda: bucket.create_signed_url(file_path, seconds))["signedURL"]

    def profile_by_hash(self, file_hash: str) -> CandidateProfile | None:
        """Return the profile of any resume already parsed from the same file."""
        rows = _run(
            self._client.table("resumes")
            .select("id, parsed")
            .eq("file_hash", file_hash)
            .not_.is_("parsed", None)
            .limit(1)
            .execute
        ).data
        return _read(CandidateProfile, rows[0]["parsed"], rows[0]["id"]) if rows else None

    def parsed_hashes(self, hashes: Collection[str]) -> set[str]:
        """Return those of the hashes whose file has been parsed for any resume."""
        if not hashes:
            return set()
        query = self._client.table("resumes").select("file_hash").in_("file_hash", list(hashes))
        return {row["file_hash"] for row in _run(query.not_.is_("parsed", None).execute).data}

    def save_parsed(
        self,
        resume_id: str,
        raw_text: str,
        profile: CandidateProfile,
        embedding: list[float],
        health: HealthReport,
    ) -> None:
        values = {
            "raw_text": raw_text,
            "parsed": profile.model_dump(mode="json"),
            "embedding": embedding,
            "health": health.model_dump(mode="json"),
        }
        _run(self._client.table("resumes").update(values).eq("id", resume_id).execute)

    def save_health(self, resume_id: str, health: HealthReport) -> None:
        values = {"health": health.model_dump(mode="json")}
        _run(self._client.table("resumes").update(values).eq("id", resume_id).execute)

    def parsed_resume(self, resume_id: str) -> ParsedResume | None:
        """Return the resume if it exists and has been parsed."""
        query = self._client.table("resumes").select(PARSED_COLUMNS).eq("id", resume_id)
        return next(iter(_parsed_resumes(query)), None)

    def job_pool(self, job_id: str) -> list[ParsedResume]:
        """Return the parsed resumes a job's recruiter may see: applicants and bulk uploads."""
        applications = _run(
            self._client.table("applications").select("candidate_id").eq("job_id", job_id).execute
        ).data
        uploads = self._client.table("resumes").select(PARSED_COLUMNS).eq("job_id", job_id)
        if not applications:
            return _parsed_resumes(uploads)
        applicants = [row["candidate_id"] for row in applications]
        own_cvs = self._client.table("resumes").select(PARSED_COLUMNS)
        return _parsed_resumes(uploads) + _parsed_resumes(own_cvs.in_("candidate_id", applicants))

    def job(self, job_id: str) -> ScorableJob | None:
        """Return the job if it exists and has a rubric."""
        query = self._client.table("jobs").select(JOB_COLUMNS).eq("id", job_id)
        return next(iter(_scorable_jobs(query)), None)

    def open_jobs(self) -> list[ScorableJob]:
        """Return the open jobs that have a rubric."""
        query = self._client.table("jobs").select(JOB_COLUMNS).eq("is_open", True)
        return _scorable_jobs(query)

    def job_matches(self, job_id: str) -> list[StoredMatch]:
        return self._matches("job_id", job_id)

    def resume_matches(self, resume_id: str) -> list[StoredMatch]:
        return self._matches("resume_id", resume_id)

    def save_matches(self, matches: Sequence[NewMatch]) -> None:
        """Insert or replace results. A recruiter's `status` and `revealed_at` stay untouched."""
        if matches:
            rows = [_match_row(match) for match in matches]
            table = self._client.table("matches")
            _run(table.upsert(rows, on_conflict="resume_id,job_id").execute)

    def _matches(self, column: str, value: str) -> list[StoredMatch]:
        rows = _run(
            self._client.table("matches")
            .select(
                "id, resume_id, job_id, score, verdict, tip, updated_at, "
                "inputs_hash:breakdown->>inputs_hash"
            )
            .eq(column, value)
            .execute
        ).data
        return [
            StoredMatch(**row | {"updated_at": datetime.fromisoformat(row["updated_at"])})
            for row in rows
        ]


@lru_cache
def get_admin_repo() -> AdminRepo:
    """The process-wide repo. Sharing is safe because it is not tied to any user."""
    return AdminRepo(create_admin_client(get_settings()))


def _run[Reply](call: Callable[[], Reply]) -> Reply:
    try:
        return call()
    except (*QUERY_ERRORS, StorageException) as error:
        # Only the kind of error: Postgres may quote the whole row, personal details included.
        logger.warning("Supabase failed: %s %s", type(error).__name__, getattr(error, "code", ""))
        raise DataError("We could not reach the database. Try again in a minute.") from error


def _parsed_resumes(query: Any) -> list[ParsedResume]:
    resumes = []
    for row in _run(query.not_.is_("parsed", None).execute).data:
        profile = _read(CandidateProfile, row["parsed"], row["id"])
        if profile:
            health = _read(HealthReport, row["health"], row["id"]) if row["health"] else None
            resumes.append(ParsedResume(row["id"], profile, health))
    return resumes


def _scorable_jobs(query: Any) -> list[ScorableJob]:
    jobs = []
    for row in _run(query.not_.is_("rubric", None).execute).data:
        rubric = _read(JobRubric, row["rubric"], row["id"])
        weights = _read(Weights, row["weights"], row["id"])
        if rubric and weights:
            jobs.append(ScorableJob(row["id"], rubric, weights, row["blind_mode"]))
    return jobs


def _read[Model: BaseModel](model: type[Model], value: Any, row_id: str) -> Model | None:
    """Return None for unreadable JSON: recruiters write rubrics, and one bad row must not
    stop everyone else's scoring."""
    try:
        return model.model_validate(value)
    except ValidationError as error:
        logger.warning(
            "Skipped row %s: its %s has %d problems", row_id, model.__name__, error.error_count()
        )
        return None


def _match_row(match: NewMatch) -> dict[str, Any]:
    """Every row has the same keys, or a batch would write null for the missing ones."""
    result = match.result
    return {
        "resume_id": match.resume_id,
        "job_id": match.job_id,
        "score": result.score,
        "label": result.label,
        "breakdown": result.model_dump(
            mode="json",
            include={
                "components",
                "must_have_multiplier",
                "learning_overlap",
                "job_lists_no_skills",
                "education_in_progress",
                "inputs_hash",
            },
        ),
        "matched_skills": [skill.model_dump(mode="json") for skill in result.matched_skills],
        "missing_skills": {
            "must_have": result.missing_must_have,
            "nice_to_have": result.missing_nice_to_have,
        },
        "verdict": match.verdict,
        "tip": match.tip,
    }
