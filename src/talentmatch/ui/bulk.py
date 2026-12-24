"""Adding many resumes to one job. Does not import Streamlit.

One resume costs about 3,900 tokens and Groq's free plan allows 8,000 a minute, so new files go
through one by one at about one a minute.
"""

import time
from collections import deque
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

from talentmatch.core.llm import DailyLimitReached, Usage
from talentmatch.db.data import BulkFile
from talentmatch.ui.uploads import READ_ERRORS, NewFile, attempt, upload_problem

MAX_FILES = 30

WINDOW_SECONDS = 60.0
MAX_REQUESTS = 10
MAX_TOKENS = 7_000
# What the next call may use. A failing call is tried up to 3 times.
RESERVED_REQUESTS = 3
RESERVED_TOKENS = 4_500

Report = Callable[[int, str], None]  # how many files are done, and what happens now


class Pacer:
    """Holds back the next model call while the last minute has no room for it.

    It reads the server's usage counter, so what other visitors use meanwhile counts too.
    """

    def __init__(
        self,
        usage: Callable[[], Usage],
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._usage = usage
        self._clock = clock
        self._sleep = sleep
        self._seen = usage()
        self._recent: deque[tuple[float, Usage]] = deque()
        self._reserved_tokens = RESERVED_TOKENS

    def wait(self, on_wait: Callable[[int], None]) -> None:
        """Return once there is room. `on_wait` gets the seconds left, about once a second."""
        while not self._has_room():
            oldest, _ = self._recent[0]
            on_wait(max(1, round(oldest + WINDOW_SECONDS - self._clock())))
            self._sleep(1.0)

    def _has_room(self) -> bool:
        now, total = self._clock(), self._usage()
        used = Usage(total.requests - self._seen.requests, total.tokens - self._seen.tokens)
        self._seen = total
        if any(used):
            self._recent.append((now, used))
            # Long resumes tend to come together, so expect the next one to be as long.
            self._reserved_tokens = min(max(self._reserved_tokens, used.tokens), MAX_TOKENS)
        while self._recent and now - self._recent[0][0] >= WINDOW_SECONDS:
            self._recent.popleft()
        requests = sum(usage.requests for _, usage in self._recent)
        tokens = sum(usage.tokens for _, usage in self._recent)
        # With an empty minute there is nothing to wait for, whatever the next call needs.
        return not self._recent or (
            requests + RESERVED_REQUESTS <= MAX_REQUESTS
            and tokens + self._reserved_tokens <= MAX_TOKENS
        )


@dataclass(frozen=True)
class FileResult:
    name: str
    status: Literal["added", "duplicate", "failed"]
    reason: str = ""


@dataclass(frozen=True)
class BulkOutcome:
    results: list[FileResult] = field(default_factory=list)
    left: int = 0  # files not looked at because the daily limit ran out


class BulkStore(Protocol):
    def my_bulk_hashes(self, job_id: str) -> dict[str, BulkFile]: ...
    def upload_bulk_file(self, data: bytes, ext: str) -> str: ...
    def insert_bulk_resume(self, job_id: str, path: str, sha256: str) -> str: ...
    def delete_bulk_resume(self, resume_id: str) -> None: ...


class BulkPipeline(Protocol):
    def unread_files(self, hashes: Collection[str]) -> set[str]: ...
    def process_resume(self, resume_id: str) -> None: ...
    def score_job(self, job_id: str) -> None: ...


def new_hashes(files: Iterable[NewFile], known: Mapping[str, BulkFile]) -> set[str]:
    """Return the hashes of the usable files that this job does not have yet."""
    hashes = {file.sha256 for file in files if upload_problem(file) is None}
    return {sha256 for sha256 in hashes if not _is_duplicate(sha256, known)}


def estimate(new: int, unread: int) -> str:
    """Say how long `new` files take when `unread` of them need a model call."""
    if not new:
        return "Nothing new to add: this job already has these files, or they cannot be used."
    files = f"{new} new resume{'' if new == 1 else 's'}"
    if not unread:
        return f"{files}, already read before: less than a minute."
    return f"{files}, about {unread} minute{'' if unread == 1 else 's'}. Keep this page open."


def add_files(
    files: Sequence[NewFile],
    job_id: str,
    store: BulkStore,
    pipeline: BulkPipeline,
    pacer: Pacer,
    report: Report,
) -> BulkOutcome:
    """Add each file to the job, then score the job once. One bad file does not stop the rest."""
    known = store.my_bulk_hashes(job_id)
    unread = pipeline.unread_files(new_hashes(files, known))
    results: list[FileResult] = []
    left = 0
    for number, file in enumerate(files):
        problem = upload_problem(file)
        if problem:
            results.append(FileResult(file.name, "failed", problem))
            continue
        if _is_duplicate(file.sha256, known):
            results.append(FileResult(file.name, "duplicate", "This job already has this file."))
            continue
        if file.sha256 in unread:
            pacer.wait(_waiting(report, number))
        report(number, f"Reading {file.name}")
        try:
            resume_id = _add_file(file, job_id, known.get(file.sha256), store, pipeline)
        except READ_ERRORS as error:
            # Parsing chains the model's error to its own.
            if isinstance(error.__cause__, DailyLimitReached):
                left = len(files) - number
                break
            results.append(FileResult(file.name, "failed", str(error)))
            continue
        known[file.sha256] = BulkFile(resume_id, is_read=True)
        results.append(FileResult(file.name, "added"))
    if any(result.status == "added" for result in results):
        if not left:
            pacer.wait(_waiting(report, len(files)))  # the verdicts take a call of their own
        report(len(results), "Scoring candidates")
        attempt("score the job", lambda: pipeline.score_job(job_id))
    return BulkOutcome(results, left)


def _add_file(
    file: NewFile,
    job_id: str,
    unfinished: BulkFile | None,
    store: BulkStore,
    pipeline: BulkPipeline,
) -> str:
    """Store and read one file, and return its resume id. An unreadable one leaves nothing."""
    if unfinished:
        resume_id = unfinished.resume_id
    else:
        path = store.upload_bulk_file(file.data, file.ext)
        resume_id = store.insert_bulk_resume(job_id, path, file.sha256)
    try:
        pipeline.process_resume(resume_id)
    except READ_ERRORS:
        attempt("remove an unread resume", lambda: store.delete_bulk_resume(resume_id))
        raise
    return resume_id


def _is_duplicate(sha256: str, known: Mapping[str, BulkFile]) -> bool:
    return sha256 in known and known[sha256].is_read


def _waiting(report: Report, done: int) -> Callable[[int], None]:
    return lambda seconds: report(done, f"Waiting {seconds} s, to stay within the model's limit")
