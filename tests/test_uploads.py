import pytest

from talentmatch.core.extract import MAX_FILE_BYTES, NoTextFound
from talentmatch.core.parsing import ParseFailed
from talentmatch.db.client import DataError
from talentmatch.ui.uploads import NewFile, replace_cv, upload_problem

NEW = NewFile("cv.PDF", b"new file")


class FakeStore:
    def __init__(self) -> None:
        self.ids = ["old", "unread leftover"]
        self.log: list[str] = []
        self.delete_error: DataError | None = None

    def my_resume_ids(self) -> list[str]:
        return list(self.ids)

    def upload_my_file(self, data: bytes, ext: str) -> str:
        self.log.append(f"upload {ext}")
        return "path"

    def insert_my_resume(self, path: str, sha256: str) -> str:
        assert sha256 == NEW.sha256
        self.ids.append("new")
        return "new"

    def delete_my_resume(self, resume_id: str) -> None:
        self.log.append(f"delete {resume_id}")
        if self.delete_error:
            raise self.delete_error
        self.ids.remove(resume_id)


class FakePipeline:
    def __init__(self, store: FakeStore) -> None:
        self.store = store
        self.read_error: Exception | None = None
        self.score_error: Exception | None = None

    def process_resume(self, resume_id: str, on_text_read) -> None:
        self.store.log.append(f"process {resume_id}")
        if self.read_error:
            raise self.read_error
        on_text_read()

    def score_resume(self, resume_id: str) -> None:
        self.store.log.append(f"score {resume_id}")
        if self.score_error:
            raise self.score_error


@pytest.fixture
def store() -> FakeStore:
    return FakeStore()


@pytest.fixture
def pipeline(store: FakeStore) -> FakePipeline:
    return FakePipeline(store)


def test_the_old_cv_goes_only_after_the_new_one_is_read(
    store: FakeStore, pipeline: FakePipeline
) -> None:
    steps: list[str] = []
    replace_cv(NEW, store, pipeline, steps.append)
    assert store.log == [
        "upload pdf",
        "process new",
        "delete old",
        "delete unread leftover",
        "score new",
    ]
    assert store.ids == ["new"]
    assert steps == [
        "Uploading",
        "Reading your CV",
        "Understanding your skills",
        "Scoring jobs",
        "Done",
    ]


@pytest.mark.parametrize("error", [NoTextFound("scan"), ParseFailed("busy"), DataError("down")])
def test_a_cv_that_cannot_be_read_is_removed_and_the_old_one_stays(
    store: FakeStore, pipeline: FakePipeline, error: Exception
) -> None:
    pipeline.read_error = error
    with pytest.raises(type(error), match=str(error)):
        replace_cv(NEW, store, pipeline, lambda step: None)
    assert store.ids == ["old", "unread leftover"]
    assert "score new" not in store.log


def test_a_failed_cleanup_does_not_hide_why_the_cv_was_refused(
    store: FakeStore, pipeline: FakePipeline
) -> None:
    pipeline.read_error = NoTextFound("scan")
    store.delete_error = DataError("down")
    with pytest.raises(NoTextFound, match="scan"):
        replace_cv(NEW, store, pipeline, lambda step: None)


def test_problems_after_the_new_cv_is_read_do_not_fail_the_upload(
    store: FakeStore, pipeline: FakePipeline
) -> None:
    store.delete_error = pipeline.score_error = DataError("down")
    replace_cv(NEW, store, pipeline, lambda step: None)
    assert store.log[-1] == "score new"


@pytest.mark.parametrize(
    ("file", "message"),
    [
        (NewFile("cv.txt", b"x"), "PDF or DOCX"),
        (NewFile("cv", b"x"), "PDF or DOCX"),
        (NewFile("cv.pdf", b""), "empty"),
        (NewFile("cv.docx", b"x" * (MAX_FILE_BYTES + 1)), "larger than 5 MB"),
        (NEW, None),
    ],
)
def test_type_and_size_are_checked_first(file: NewFile, message: str | None) -> None:
    problem = upload_problem(file)
    assert problem is None if message is None else message in problem
