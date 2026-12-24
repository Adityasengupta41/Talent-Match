from collections.abc import Callable, Collection

import pytest

from talentmatch.core.extract import NoTextFound
from talentmatch.core.llm import DailyLimitReached, LLMUnavailable, Usage
from talentmatch.core.parsing import ParseFailed
from talentmatch.db.data import BulkFile
from talentmatch.ui.bulk import FileResult, Pacer, add_files, estimate, new_hashes
from talentmatch.ui.uploads import NewFile


class Office:
    """Store, pipeline and clock in one. Each parse takes 5 seconds and the given tokens."""

    def __init__(self, tokens: Collection[int] = (), requests_per_parse: int = 1) -> None:
        self.time = 0.0
        self.usage = Usage(100, 50_000)  # used before this upload began
        self.calls: list[tuple[float, int, int]] = []  # start, requests, tokens
        self.rows: dict[str, BulkFile] = {}
        self.known_elsewhere: set[str] = set()
        self.errors: dict[str, Exception] = {}  # by resume id
        self.scored: list[str] = []
        self.deleted: list[str] = []
        self.uploads = 0
        self._tokens = list(tokens)
        self._requests = requests_per_parse

    def sleep(self, seconds: float) -> None:
        self.time += seconds

    def my_bulk_hashes(self, job_id: str) -> dict[str, BulkFile]:
        return dict(self.rows)

    def upload_bulk_file(self, data: bytes, ext: str) -> str:
        self.uploads += 1
        return data.decode()

    def insert_bulk_resume(self, job_id: str, path: str, sha256: str) -> str:
        return f"id-{path}"

    def delete_bulk_resume(self, resume_id: str) -> None:
        self.deleted.append(resume_id)

    def unread_files(self, hashes: Collection[str]) -> set[str]:
        return set(hashes) - self.known_elsewhere

    def process_resume(self, resume_id: str) -> None:
        if resume_id in self.errors:
            raise self.errors[resume_id]
        if self._tokens:
            tokens = self._tokens.pop(0)
            self.calls.append((self.time, self._requests, tokens))
            self.time += 5
            requests = self.usage.requests + self._requests
            self.usage = Usage(requests, self.usage.tokens + tokens)

    def score_job(self, job_id: str) -> None:
        self.scored.append(job_id)

    def add(self, files: list[NewFile], report: Callable[[int, str], None] = lambda *_: None):
        pacer = Pacer(lambda: self.usage, lambda: self.time, self.sleep)
        return add_files(files, "job", self, self, pacer, report)


def cvs(*names: str) -> list[NewFile]:
    return [NewFile(f"{name}.pdf", name.encode()) for name in names]


def statuses(results: list[FileResult]) -> list[str]:
    return [result.status for result in results]


@pytest.mark.parametrize(
    ("tokens", "requests"),
    [
        ([3900] * 12, 1),
        ([300] * 12, 1),
        ([300] * 12, 3),  # every call needs all its tries
        ([1500, 4400, 2600, 5200, 3100, 900, 4000, 3900, 6100, 2000, 3500, 4400], 1),
    ],
)
def test_no_rolling_minute_goes_over_the_limits(tokens: list[int], requests: int) -> None:
    office = Office(tokens, requests)
    outcome = office.add(cvs(*"abcdefghijkl"))
    assert statuses(outcome.results) == ["added"] * 12
    assert len(office.calls) == 12
    for start, _, _ in office.calls:
        minute = [call for call in office.calls if start <= call[0] < start + 60]
        assert sum(call[1] for call in minute) <= 10
        assert sum(call[2] for call in minute) <= 7_000


def test_twelve_new_files_take_about_a_minute_each() -> None:
    office = Office([3900] * 12)
    office.add(cvs(*"abcdefghijkl"))
    assert 11 * 60 <= office.time <= 14 * 60


def test_files_read_before_are_not_held_back() -> None:
    office = Office()
    files = cvs(*"abcdefghijkl")
    office.known_elsewhere = {file.sha256 for file in files}
    office.add(files)
    assert office.time == 0


def test_duplicates_in_the_job_and_in_the_batch_are_skipped() -> None:
    office = Office()
    old, new = cvs("old", "new")
    office.rows[old.sha256] = BulkFile("id-old", is_read=True)
    outcome = office.add([old, new, NewFile("copy.pdf", new.data)])
    assert statuses(outcome.results) == ["duplicate", "added", "duplicate"]
    assert office.uploads == 1


def test_an_interrupted_file_is_finished_and_not_a_duplicate() -> None:
    office = Office()
    (file,) = cvs("half")
    office.rows[file.sha256] = BulkFile("id-half", is_read=False)
    assert statuses(office.add([file]).results) == ["added"]
    assert office.uploads == 0


def test_a_bad_file_does_not_stop_the_rest_and_the_job_is_scored_once() -> None:
    office = Office()
    office.errors = {"id-scan": NoTextFound("scanned PDF, no text"), "id-busy": ParseFailed("busy")}
    outcome = office.add([NewFile("notes.txt", b"x"), *cvs("a", "scan", "busy", "b")])
    assert statuses(outcome.results) == ["failed", "added", "failed", "failed", "added"]
    assert outcome.results[2].reason == "scanned PDF, no text"
    assert office.deleted == ["id-scan", "id-busy"]
    assert office.scored == ["job"]
    assert outcome.left == 0


def test_nothing_added_means_nothing_to_score() -> None:
    office = Office()
    office.errors = {"id-scan": NoTextFound("no text")}
    office.add(cvs("scan"))
    assert office.scored == []


def parse_failure(cause: Exception) -> ParseFailed:
    try:
        raise ParseFailed("busy") from cause
    except ParseFailed as error:
        return error


def test_the_daily_limit_stops_the_batch_and_keeps_what_is_done() -> None:
    office = Office()
    office.errors = {"id-c": parse_failure(DailyLimitReached("gone"))}
    outcome = office.add(cvs("a", "b", "c", "d", "e"))
    assert statuses(outcome.results) == ["added", "added"]
    assert outcome.left == 3
    assert office.deleted == ["id-c"]
    assert office.scored == ["job"]


def test_a_short_outage_is_not_the_daily_limit() -> None:
    office = Office()
    office.errors = {"id-a": parse_failure(LLMUnavailable("Groq answered 503"))}
    assert statuses(office.add(cvs("a", "b")).results) == ["failed", "added"]


def test_the_estimate_counts_only_what_must_be_read() -> None:
    files = [*cvs("a", "b"), NewFile("copy.pdf", b"a"), NewFile("notes.txt", b"x")]
    assert new_hashes(files, {}) == {file.sha256 for file in files[:2]}
    assert estimate(18, 18).startswith("18 new resumes, about 18 minutes.")
    assert estimate(1, 1).startswith("1 new resume, about 1 minute.")
    assert "less than a minute" in estimate(5, 0)
    assert "Nothing new" in estimate(0, 0)
