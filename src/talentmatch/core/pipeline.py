"""From an uploaded file to stored scores, verdicts and tips.

Ids are taken on trust here: callers check first that the user may act on them.
"""

import logging
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Protocol

from talentmatch.core.blind import pseudonym, redact_matched
from talentmatch.core.embeddings import Embedder, profile_text
from talentmatch.core.extract import CorruptFile, Extracted, ExtractError, extract_text
from talentmatch.core.health import HEALTH_VERSION, health_report
from talentmatch.core.llm import (
    LLM,
    JobMatch,
    ReviewedMatch,
    Usage,
    tip_template,
    verdict_template,
    write_tips,
    write_verdicts,
)
from talentmatch.core.models import CandidateProfile, JobRubric, MatchResult, Weights
from talentmatch.core.parsing import parse_job, parse_resume
from talentmatch.core.scoring import inputs_hash, score
from talentmatch.db.admin import (
    AdminRepo,
    NewMatch,
    ParsedResume,
    ResumeFile,
    ScorableJob,
    StoredMatch,
)
from talentmatch.db.client import DataError

logger = logging.getLogger(__name__)

TOP_VERDICTS = 5
TOP_TIPS = 10
# While Groq is down, a page must not wait for it on every visit.
RETRY_TEMPLATES_AFTER = timedelta(minutes=15)


class Scorable(Protocol):
    """A job as a page or the repository holds it."""

    id: str
    rubric: JobRubric
    weights: Weights
    blind_mode: bool


def outdated_matches(
    profile: CandidateProfile, jobs: Iterable[Scorable], stored: Mapping[str, str | None]
) -> dict[str, str]:
    """Find the jobs that have no match for this profile yet, or one from before a change.

    `stored` maps job ids to the inputs hash of their match. The answer maps the ids of the
    outdated ones to the hash that a new match will have.
    """
    current = {j.id: inputs_hash(profile, j.rubric, j.weights, j.blind_mode) for j in jobs}
    return {job_id: new for job_id, new in current.items() if stored.get(job_id) != new}


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass
class _Pair:
    """One resume against one job. `stored` is None if there is no match row or it is outdated."""

    resume: ParsedResume
    job: ScorableJob
    stored: StoredMatch | None
    result: MatchResult | None  # None while the stored row is good enough
    score: float


class Pipeline:
    def __init__(
        self,
        repo: AdminRepo,
        llm: LLM,
        embedder: Embedder,
        now: Callable[[], datetime] = _now,
    ) -> None:
        self._repo = repo
        self._llm = llm
        self._embedder = embedder
        self._now = now

    def process_resume(
        self, resume_id: str, on_text_read: Callable[[], None] = lambda: None
    ) -> None:
        """Read an uploaded file and store its profile and its health report.

        `on_text_read` lets a page show progress.

        Raises an ExtractError, ParseFailed or DataError, all with a plain message, and then
        stores nothing.
        """
        data, extracted = self._read_file(resume_id)
        on_text_read()
        profile = self._repo.profile_by_hash(extracted.sha256)
        if profile is None:
            profile = parse_resume(extracted.text, self._llm)
        embedding = self._embedder.embed([profile_text(profile)])[0].tolist()
        health = health_report(data, extracted.inspection, profile)
        self._repo.save_parsed(resume_id, extracted.text, profile, embedding, health)

    def _read_file(self, resume_id: str) -> tuple[bytes, Extracted]:
        file = self._repo.resume_file(resume_id)
        if file is None:
            raise DataError("This resume no longer exists.")
        _check_folder(file)
        data = self._repo.download(file.file_path)
        extracted = extract_text(data, file.file_path)
        # Users write the hash themselves. Trusting it would hand them the profile of any file
        # whose hash they know, or let them plant a false profile for someone else's file.
        if extracted.sha256 != file.file_hash:
            raise CorruptFile("The file changed during the upload. Please upload it again.")
        return data, extracted

    def _with_health(self, resume: ParsedResume) -> ParsedResume:
        """Redo a report that is missing or older than the checks. This needs no model call."""
        if resume.health is not None and resume.health.version == HEALTH_VERSION:
            return resume
        try:
            data, extracted = self._read_file(resume.id)
            health = health_report(data, extracted.inspection, resume.profile)
            self._repo.save_health(resume.id, health)
        except (ExtractError, DataError) as error:
            # Scores do not depend on the report, so they must not wait for it.
            logger.warning("No new health report for %s: %s", resume.id, type(error).__name__)
            return resume
        return replace(resume, health=health)

    def draft_rubric(self, jd_text: str) -> JobRubric:
        """Read a job description. Raises ParseFailed, with a plain message, if that fails."""
        return parse_job(jd_text, self._llm)

    def llm_usage(self) -> Usage:
        """Return what this server has used so far, all users together."""
        return Usage(self._llm.requests_sent, self._llm.tokens_used)

    def unread_files(self, hashes: Collection[str]) -> set[str]:
        """Return the hashes of files that nobody uploaded before. Each one costs a model call."""
        return set(hashes) - self._repo.parsed_hashes(hashes)

    def score_resume(self, resume_id: str) -> None:
        """Score one resume against every open job, and write tips for its best ones."""
        resume = self._repo.parsed_resume(resume_id)
        if resume is None:
            return
        resume = self._with_health(resume)
        stored = {match.job_id: match for match in self._repo.resume_matches(resume_id)}
        pairs = _best_first(
            self._pair(resume, job, stored.get(job.id)) for job in self._repo.open_jobs()
        )
        new_tips = [pair for pair in pairs[:TOP_TIPS] if self._needs_tip(pair)]
        items = {p.job.id: JobMatch(p.job.rubric, self._result(p)) for p in new_tips}
        self._save(pairs, tips=write_tips(resume.profile, items, self._llm))

    def score_job(self, job_id: str) -> None:
        """Score a job's applicants and bulk uploads, and write verdicts for the best ones."""
        job = self._repo.job(job_id)
        if job is not None:
            self._refresh_job(job, self._rank_pool(job))

    def on_application(self, job_id: str, resume_id: str) -> None:
        """Refresh the job's verdicts if the new applicant is among its best candidates."""
        job = self._repo.job(job_id)
        if job is None:
            return
        pairs = self._rank_pool(job)
        if resume_id in {pair.resume.id for pair in pairs[:TOP_VERDICTS]}:
            self._refresh_job(job, pairs)
        else:
            self._save(pairs)

    def _rank_pool(self, job: ScorableJob) -> list[_Pair]:
        stored = {match.resume_id: match for match in self._repo.job_matches(job.id)}
        pool = map(self._with_health, self._repo.job_pool(job.id))
        return _best_first(self._pair(resume, job, stored.get(resume.id)) for resume in pool)

    def _refresh_job(self, job: ScorableJob, pairs: list[_Pair]) -> None:
        # A verdict describes one candidate, so it stays true until that candidate's inputs change.
        new = [pair for pair in pairs[:TOP_VERDICTS] if self._needs_verdict(pair)]
        ids: dict[str, str] = {}
        if job.blind_mode and new:
            # A pseudonym comes from the match's id, which a new match only gets when it is saved.
            self._save(pairs)
            ids = {match.resume_id: match.id for match in self._repo.job_matches(job.id)}
            pairs = new
        items = {pair.resume.id: self._reviewed(pair, ids.get(pair.resume.id)) for pair in new}
        self._save(pairs, verdicts=write_verdicts(job.rubric, items, self._llm))

    def _reviewed(self, pair: _Pair, match_id: str | None) -> ReviewedMatch:
        """Gather what a verdict is written from, without identity if the job is blind."""
        result, health = self._result(pair), pair.resume.health
        if not pair.job.blind_mode:
            return ReviewedMatch(result, health)
        matched = redact_matched(result.matched_skills, pair.resume.profile.personal)
        hidden = result.model_copy(update={"matched_skills": matched})
        return ReviewedMatch(hidden, health, pseudonym(match_id) if match_id else None)

    def _needs_tip(self, pair: _Pair) -> bool:
        """A stored template stands for a failed call, or for a job that was not in the top yet."""
        if pair.stored is None or not pair.stored.tip:
            return True
        if not self._may_retry(pair.stored):
            return False
        result = self._result(pair)
        has_gap = bool(result.missing_must_have or result.missing_nice_to_have)
        # Without a gap the model is never asked, so the template is the final text.
        return has_gap and pair.stored.tip == tip_template(pair.job.rubric, result)

    def _needs_verdict(self, pair: _Pair) -> bool:
        if pair.stored is None or not pair.stored.verdict:
            return True
        if not self._may_retry(pair.stored):
            return False
        reviewed = self._reviewed(pair, pair.stored.id)
        return pair.stored.verdict == verdict_template(pair.job.rubric, reviewed)

    def _may_retry(self, stored: StoredMatch) -> bool:
        return self._now() - stored.updated_at >= RETRY_TEMPLATES_AFTER

    def _pair(self, resume: ParsedResume, job: ScorableJob, stored: StoredMatch | None) -> _Pair:
        current = inputs_hash(resume.profile, job.rubric, job.weights, job.blind_mode)
        if stored is not None and stored.inputs_hash == current:
            return _Pair(resume, job, stored, None, stored.score)
        result = self._score(resume, job)
        return _Pair(resume, job, None, result, result.score)

    def _score(self, resume: ParsedResume, job: ScorableJob) -> MatchResult:
        return score(resume.profile, job.rubric, job.weights, self._embedder, job.blind_mode)

    def _result(self, pair: _Pair) -> MatchResult:
        if pair.result is None:
            pair.result = self._score(pair.resume, pair.job)
        return pair.result

    def _save(
        self,
        pairs: Iterable[_Pair],
        verdicts: Mapping[str, str] | None = None,
        tips: Mapping[str, str] | None = None,
    ) -> None:
        """Write new results and new texts. Pairs with neither are left alone.

        A text that is a template once more is written too: that moves `updated_at`, which is what
        spaces out the retries.
        """
        rows = []
        for pair in pairs:
            verdict = (verdicts or {}).get(pair.resume.id)
            tip = (tips or {}).get(pair.job.id)
            if pair.stored is not None and not verdict and not tip:
                continue
            result = self._result(pair)
            old = pair.stored
            rows.append(
                NewMatch(
                    resume_id=pair.resume.id,
                    job_id=pair.job.id,
                    result=result,
                    verdict=verdict or (old.verdict if old else None),
                    tip=tip or (old.tip if old else None) or tip_template(pair.job.rubric, result),
                )
            )
        self._repo.save_matches(rows)


def _check_folder(file: ResumeFile) -> None:
    """Users write the path themselves, and the service role could read any folder."""
    if not re.fullmatch(rf"{re.escape(file.uploaded_by)}/[\w-]+\.\w+", file.file_path):
        raise DataError("This resume's file could not be found. Please upload it again.")


def _best_first(pairs: Iterable[_Pair]) -> list[_Pair]:
    """Equal scores keep a fixed order, so the same candidates get the verdicts every time."""
    return sorted(pairs, key=lambda pair: (-pair.score, pair.resume.id, pair.job.id))
