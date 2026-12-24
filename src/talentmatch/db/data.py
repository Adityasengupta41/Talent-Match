"""The only module pages use for data.

Every query runs as the signed-in user, so row-level security applies. The role checks here
come on top of it, not instead of it.
"""

import logging
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import ValidationError
from supabase import StorageException

from talentmatch.core.blind import pseudonym, redact_matched, redact_report, scrub
from talentmatch.core.models import (
    CandidateProfile,
    ComponentScores,
    HealthReport,
    JobRubric,
    Label,
    MatchedSkill,
    PersonalInfo,
    Weights,
)
from talentmatch.db.admin import get_admin_repo
from talentmatch.db.client import (
    QUERY_ERRORS,
    USER_KEY,
    AuthError,
    DataError,
    Role,
    SessionUser,
    State,
    current_user,
    fetch_profile,
    get_user_client,
)

logger = logging.getLogger(__name__)

BUCKET = "resumes"
CONTENT_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
ALREADY_EXISTS = "23505"
NOT_ALLOWED = "42501"
# What a trigger may refuse a change with. docs/schema.md does not say which one this trigger uses.
TRIGGER_REFUSALS = (NOT_ALLOWED, "P0001", "23514")
CV_LINK_SECONDS = 5 * 60
NOBODY = PersonalInfo(name=None, email=None, phone=None, links=[], location=None, colleges=[])
UNREACHABLE = "We could not reach the database. Try again in a minute."


@dataclass(frozen=True)
class MyResume:
    id: str
    file_hash: str
    profile: CandidateProfile
    health: HealthReport | None = None  # None until the file is processed again


@dataclass(frozen=True)
class OpenJob:
    id: str
    title: str
    company: str
    location: str
    rubric: JobRubric
    weights: Weights
    blind_mode: bool


@dataclass(frozen=True)
class MyMatch:
    """How my CV fits one job."""

    job_id: str
    score: float
    label: Label
    matched_skills: list[MatchedSkill]
    missing_must_have: list[str]
    missing_nice_to_have: list[str]
    tip: str
    inputs_hash: str | None


@dataclass(frozen=True)
class JobDraft:
    """What a recruiter fills in for a job."""

    title: str
    company: str
    location: str
    raw_jd: str
    rubric: JobRubric
    weights: Weights
    blind_mode: bool


@dataclass(frozen=True)
class MyJob:
    id: str
    title: str
    company: str
    location: str
    raw_jd: str
    rubric: JobRubric | None
    weights: Weights
    blind_mode: bool
    is_open: bool
    created_at: datetime
    candidates: int  # scored applicants and bulk uploads


@dataclass(frozen=True)
class BulkFile:
    resume_id: str
    is_read: bool  # False if the upload was interrupted before the file was parsed


MatchStatus = Literal["new", "shortlisted", "rejected"]


@dataclass(frozen=True)
class Candidate:
    """How one resume fits one of my jobs. While `is_hidden`, nothing here tells who it is."""

    match_id: str
    resume_id: str
    name: str | None  # a pseudonym while the candidate is hidden
    applied: bool  # False for my own bulk upload
    score: float
    label: Label
    components: ComponentScores
    must_have_multiplier: float
    matched_skills: list[MatchedSkill]
    missing_must_have: list[str]
    missing_nice_to_have: list[str]
    verdict: str
    status: MatchStatus
    health: HealthReport | None = None  # None until the job is scored again
    blind_mode: bool = False  # of the job
    revealed_at: datetime | None = None

    @property
    def is_hidden(self) -> bool:
        return self.blind_mode and self.revealed_at is None


class Data:
    """Data access for the user logged in to this browser session."""

    def __init__(self, state: State) -> None:
        user = current_user(state)
        if user is None:
            raise PermissionError("Please log in first.")
        self.user = user
        self._state = state
        self._client = get_user_client(state)

    def require_role(self, role: Role) -> None:
        """Refuse the wrong role, and renew the login, which can expire during a long upload."""
        try:
            user = current_user(self._state)
        except AuthError as error:
            raise DataError(str(error)) from error
        if user is None or user.id != self.user.id:
            raise PermissionError("Please log in again.")
        if self.user.role != role:
            raise PermissionError(
                f"Only a {role} can do this. You are logged in as a {self.user.role}."
            )

    def profile(self) -> SessionUser:
        """Read the user's own profile fresh from the database."""
        try:
            profile = fetch_profile(self._client, self.user.id, self.user.email)
        except QUERY_ERRORS as error:
            logger.warning("Could not read the profile: %s", error)
            raise DataError("We could not load your profile. Try again in a minute.") from error
        if profile is None:
            raise DataError("Your profile was not found.")
        return profile

    def update_full_name(self, name: str) -> SessionUser:
        full_name = name.strip()
        if not full_name:
            raise ValueError("Please enter your name.")
        try:
            response = (
                self._client.table("profiles")
                .update({"full_name": full_name})
                .eq("id", self.user.id)
                .execute()
            )
        except QUERY_ERRORS as error:
            logger.warning("Could not update the name: %s", error)
            raise DataError("We could not save your name. Try again in a minute.") from error
        # Row-level security hides a refused update as "no rows changed".
        if not response.data:
            raise DataError("We could not save your name.")
        self.user = replace(self.user, full_name=full_name)
        self._state[USER_KEY] = self.user
        return self.user

    def my_resume(self) -> MyResume | None:
        """Return the newest CV that has been read. An interrupted upload leaves an unread one."""
        self.require_role("candidate")
        rows = _run(
            self._client.table("resumes")
            .select("id, file_hash, parsed, health")
            .eq("candidate_id", self.user.id)
            .not_.is_("parsed", None)
            .order("created_at", desc=True)
            .limit(1)
            .execute
        )
        if not rows:
            return None
        try:
            profile = CandidateProfile.model_validate(rows[0]["parsed"])
        except ValidationError:
            logger.warning("Resume %s has an unreadable profile", rows[0]["id"])
            return None
        row = rows[0]
        return MyResume(row["id"], row["file_hash"], profile, _health(row["health"], row["id"]))

    def my_resume_ids(self) -> list[str]:
        """Return every CV row of mine, unread leftovers included."""
        self.require_role("candidate")
        query = self._client.table("resumes").select("id").eq("candidate_id", self.user.id)
        return [row["id"] for row in _run(query.execute)]

    def upload_my_file(self, data: bytes, ext: str) -> str:
        self.require_role("candidate")
        return self._upload(data, ext)

    def insert_my_resume(self, path: str, sha256: str) -> str:
        self.require_role("candidate")
        return self._insert_resume(path, sha256, candidate_id=self.user.id, job_id=None)

    def delete_my_resume(self, resume_id: str) -> None:
        self.require_role("candidate")
        self._delete_resume(resume_id)

    def open_jobs(self) -> list[OpenJob]:
        """Return the open jobs that can be scored, as the pipeline sees them."""
        self.require_role("candidate")
        rows = _run(
            self._client.table("jobs")
            .select("id, title, company, location, rubric, weights, blind_mode")
            .eq("is_open", True)
            .not_.is_("rubric", None)
            .execute
        )
        return _readable(rows, _open_job)

    def my_matches(self, resume_id: str) -> list[MyMatch]:
        self.require_role("candidate")
        rows = _run(
            self._client.table("matches")
            .select(
                "id, job_id, score, label, matched_skills, missing_skills, tip, "
                "inputs_hash:breakdown->>inputs_hash"
            )
            .eq("resume_id", resume_id)
            .execute
        )
        return _readable(rows, _my_match)

    def my_applications(self) -> set[str]:
        """Return the ids of the jobs I applied to."""
        self.require_role("candidate")
        query = self._client.table("applications").select("job_id")
        return {row["job_id"] for row in _run(query.eq("candidate_id", self.user.id).execute)}

    def apply(self, job_id: str) -> None:
        """Apply to a job. Doing it twice, for example in two tabs, changes nothing."""
        self.require_role("candidate")
        row = {"candidate_id": self.user.id, "job_id": job_id}
        try:
            self._client.table("applications").insert(row).execute()
        except QUERY_ERRORS as error:
            code = getattr(error, "code", None)
            if code == ALREADY_EXISTS:
                return
            closed = "This job is no longer open."
            raise _data_error(error, {NOT_ALLOWED: closed}) from error

    def withdraw(self, job_id: str) -> None:
        self.require_role("candidate")
        query = self._client.table("applications").delete().eq("candidate_id", self.user.id)
        _run(query.eq("job_id", job_id).execute)

    def my_jobs(self) -> list[MyJob]:
        """Return my jobs, newest first."""
        self.require_role("recruiter")
        rows = _run(
            self._client.table("jobs")
            .select(
                "id, title, company, location, raw_jd, rubric, weights, blind_mode, is_open, "
                "created_at, matches(count)"
            )
            .eq("recruiter_id", self.user.id)
            .order("created_at", desc=True)
            .execute
        )
        return _readable(rows, _my_job)

    def create_job(self, draft: JobDraft) -> str:
        """Post an open job and return its id."""
        self.require_role("recruiter")
        # The database fills in the recruiter from the login.
        return _run(self._client.table("jobs").insert(_job_row(draft)).execute)[0]["id"]

    def update_job(self, job_id: str, draft: JobDraft) -> None:
        self.require_role("recruiter")
        self._update_own_job(job_id, _job_row(draft))

    def set_job_open(self, job_id: str, is_open: bool) -> None:
        self.require_role("recruiter")
        self._update_own_job(job_id, {"is_open": is_open})

    def set_blind_mode(self, job_id: str, on: bool) -> None:
        """Hide or show who the candidates are. Score the job afterwards to rewrite its verdicts."""
        self.require_role("recruiter")
        self._update_own_job(job_id, {"blind_mode": on})

    def my_bulk_hashes(self, job_id: str) -> dict[str, BulkFile]:
        """Return the files I uploaded for this job, by hash."""
        self.require_role("recruiter")
        rows = _run(
            self._client.table("resumes")
            .select("id, file_hash, read_on:parsed->>read_on")
            .eq("job_id", job_id)
            .eq("uploaded_by", self.user.id)
            .execute
        )
        return {row["file_hash"]: BulkFile(row["id"], row["read_on"] is not None) for row in rows}

    def upload_bulk_file(self, data: bytes, ext: str) -> str:
        self.require_role("recruiter")
        return self._upload(data, ext)

    def insert_bulk_resume(self, job_id: str, path: str, sha256: str) -> str:
        self.require_role("recruiter")
        return self._insert_resume(path, sha256, candidate_id=None, job_id=job_id)

    def delete_bulk_resume(self, resume_id: str) -> None:
        self.require_role("recruiter")
        self._delete_resume(resume_id)

    def job_matches(self, job_id: str) -> list[Candidate]:
        """Return a job's candidates, best first, in the order in which verdicts are written.

        On a blind job, identities are removed here, so that no page can show one by mistake.
        """
        self.require_role("recruiter")
        rows = _run(
            self._client.table("matches")
            .select(
                "id, resume_id, score, label, breakdown, matched_skills, missing_skills, verdict, "
                "status, revealed_at, jobs(blind_mode), "
                "resumes(candidate_id, health, personal:parsed->personal)"
            )
            .eq("job_id", job_id)
            .execute
        )
        return sorted(_readable(rows, _candidate), key=lambda c: (-c.score, c.resume_id))

    def set_match_status(self, match_id: str, status: MatchStatus) -> None:
        self.require_role("recruiter")
        query = self._client.table("matches").update({"status": status}).eq("id", match_id)
        # Row-level security hides a refused update as "no rows changed".
        if not _run(query.execute):
            raise DataError("This candidate is no longer on your list.")

    def reveal(self, match_id: str) -> None:
        """Show who a shortlisted candidate of a blind job is. The database keeps this for good."""
        self.require_role("recruiter")
        now = datetime.now(UTC).isoformat()
        query = self._client.table("matches").update({"revealed_at": now}).eq("id", match_id)
        try:
            rows = query.is_("revealed_at", None).execute().data
        except QUERY_ERRORS as error:
            refusal = "Shortlist this candidate first. Then you can reveal who they are."
            raise _data_error(error, dict.fromkeys(TRIGGER_REFUSALS, refusal)) from error
        if not rows:
            raise DataError("This candidate is already revealed, or no longer on your list.")

    def cv_link(self, match_id: str) -> str:
        """Return a link to a candidate's CV that works for 5 minutes.

        The user's own client looks the file up, so row-level security decides who may see it.
        Only then does the admin client, which could open any file, sign a link to it.
        """
        self.require_role("recruiter")
        query = self._client.table("matches").select(
            "id, revealed_at, jobs(blind_mode), resumes(file_path)"
        )
        rows = _run(query.eq("id", match_id).execute)
        if not rows or not rows[0]["resumes"]:
            raise DataError("This CV is no longer available to you.")
        if _is_hidden(rows[0]):
            raise DataError("This CV shows who the candidate is. Reveal the candidate first.")
        return get_admin_repo().signed_url(rows[0]["resumes"]["file_path"], CV_LINK_SECONDS)

    def _update_own_job(self, job_id: str, values: dict[str, Any]) -> None:
        query = self._client.table("jobs").update(values).eq("id", job_id)
        # Row-level security hides a refused update as "no rows changed".
        if not _run(query.eq("recruiter_id", self.user.id).execute):
            raise DataError("This job was not found among your jobs.")

    def _upload(self, data: bytes, ext: str) -> str:
        """Store a file in the user's own folder and return its path."""
        path = f"{self.user.id}/{uuid.uuid4()}.{ext}"
        bucket = self._client.storage.from_(BUCKET)
        options = {"content-type": CONTENT_TYPES[ext]}
        try:
            bucket.upload(path, data, options)
        except (*QUERY_ERRORS, StorageException) as error:
            logger.warning("Upload failed: %s", type(error).__name__)
            raise DataError("The file could not be uploaded. Try again in a minute.") from error
        return path

    def _insert_resume(
        self, path: str, sha256: str, candidate_id: str | None, job_id: str | None
    ) -> str:
        row = {
            "candidate_id": candidate_id,
            "uploaded_by": self.user.id,
            "job_id": job_id,
            "file_path": path,
            "file_hash": sha256,
        }
        try:
            return _run(self._client.table("resumes").insert(row).execute)[0]["id"]
        except DataError:
            self._remove_file(path)  # nothing points at it, so nobody would ever delete it
            raise

    def _delete_resume(self, resume_id: str) -> None:
        """Delete the row, which takes its matches along, and then the file."""
        query = self._client.table("resumes").delete().eq("id", resume_id)
        for row in _run(query.eq("uploaded_by", self.user.id).execute):
            self._remove_file(row["file_path"])

    def _remove_file(self, path: str) -> None:
        try:
            self._client.storage.from_(BUCKET).remove([path])
        except (*QUERY_ERRORS, StorageException) as error:
            # The row is what counts. A stray file in a private folder harms nobody.
            logger.warning("Could not remove a file: %s", type(error).__name__)


def _run(call: Callable[[], Any]) -> list[dict[str, Any]]:
    """Run a query and return its rows."""
    try:
        return call().data
    except QUERY_ERRORS as error:
        raise _data_error(error) from error


def _data_error(error: Exception, messages: Mapping[str, str] | None = None) -> DataError:
    """`messages` maps a Postgres error code to a plain text for the visitor."""
    # Only the kind of error: Postgres may quote the whole row, personal details included.
    code = getattr(error, "code", None)
    logger.warning("Query failed: %s %s", type(error).__name__, code)
    return DataError((messages or {}).get(code, UNREACHABLE))


def _readable[Item](
    rows: Iterable[dict[str, Any]], read: Callable[[dict[str, Any]], Item]
) -> list[Item]:
    """Skip rows with unreadable JSON: one bad row must not break a whole page."""
    items = []
    for row in rows:
        try:
            items.append(read(row))
        except ValidationError as error:
            logger.warning("Skipped row %s: %d problems", row["id"], error.error_count())
    return items


def _open_job(row: dict[str, Any]) -> OpenJob:
    return OpenJob(
        id=row["id"],
        title=row["title"],
        company=row["company"] or "",
        location=row["location"] or "",
        rubric=JobRubric.model_validate(row["rubric"]),
        weights=Weights.model_validate(row["weights"]),
        blind_mode=row["blind_mode"],
    )


def _my_job(row: dict[str, Any]) -> MyJob:
    return MyJob(
        id=row["id"],
        title=row["title"],
        company=row["company"] or "",
        location=row["location"] or "",
        raw_jd=row["raw_jd"],
        rubric=JobRubric.model_validate(row["rubric"]) if row["rubric"] else None,
        weights=Weights.model_validate(row["weights"]),
        blind_mode=row["blind_mode"],
        is_open=row["is_open"],
        created_at=datetime.fromisoformat(row["created_at"]),
        candidates=row["matches"][0]["count"],
    )


def _candidate(row: dict[str, Any]) -> Candidate:
    resume = row["resumes"] or {}
    personal = PersonalInfo.model_validate(resume.get("personal") or NOBODY)
    name, verdict = personal.name, row["verdict"] or ""
    matched = [MatchedSkill.model_validate(skill) for skill in row["matched_skills"]]
    health = _health(resume.get("health"), row["resume_id"])
    if _is_hidden(row):
        name = pseudonym(row["id"])
        matched = redact_matched(matched, personal)
        # A verdict may be from before the job became blind.
        verdict = scrub(verdict, personal)
        health = redact_report(health, personal) if health else None
    revealed_at = row["revealed_at"]
    return Candidate(
        match_id=row["id"],
        resume_id=row["resume_id"],
        name=name,
        applied=resume.get("candidate_id") is not None,
        score=row["score"],
        label=row["label"],
        components=ComponentScores.model_validate(row["breakdown"]["components"]),
        must_have_multiplier=row["breakdown"]["must_have_multiplier"],
        matched_skills=matched,
        missing_must_have=row["missing_skills"]["must_have"],
        missing_nice_to_have=row["missing_skills"]["nice_to_have"],
        verdict=verdict,
        status=row["status"],
        health=health,
        blind_mode=_is_blind(row),
        revealed_at=datetime.fromisoformat(revealed_at) if revealed_at else None,
    )


def _is_blind(match: dict[str, Any]) -> bool:
    """A job that cannot be read counts as blind: hiding too much is the safe mistake."""
    return match["jobs"] is None or match["jobs"]["blind_mode"]


def _is_hidden(match: dict[str, Any]) -> bool:
    return _is_blind(match) and match["revealed_at"] is None


def _health(stored: Any, resume_id: str) -> HealthReport | None:
    """An unreadable report counts as missing: a candidate must not vanish because of it."""
    try:
        return HealthReport.model_validate(stored) if stored else None
    except ValidationError:
        logger.warning("Resume %s has an unreadable health report", resume_id)
        return None


def _job_row(draft: JobDraft) -> dict[str, Any]:
    return {
        "title": draft.title,
        "company": draft.company,
        "location": draft.location,
        "raw_jd": draft.raw_jd,
        "rubric": draft.rubric.model_dump(mode="json"),
        "weights": draft.weights.model_dump(mode="json"),
        "blind_mode": draft.blind_mode,
    }


def _my_match(row: dict[str, Any]) -> MyMatch:
    return MyMatch(
        job_id=row["job_id"],
        score=row["score"],
        label=row["label"],
        matched_skills=[MatchedSkill.model_validate(skill) for skill in row["matched_skills"]],
        missing_must_have=row["missing_skills"]["must_have"],
        missing_nice_to_have=row["missing_skills"]["nice_to_have"],
        tip=row["tip"] or "",
        inputs_hash=row["inputs_hash"],
    )
