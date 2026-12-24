"""What happens to an uploaded CV. Plain decisions, so this module does not import Streamlit."""

import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePath
from typing import Protocol

from talentmatch.core.extract import MAX_FILE_BYTES, ExtractError
from talentmatch.core.parsing import ParseFailed
from talentmatch.db.client import DataError

logger = logging.getLogger(__name__)

FILE_TYPES = ("pdf", "docx")
# All of these carry a plain message that is safe to show.
READ_ERRORS = (ExtractError, ParseFailed, DataError)

SAME_CV = "This is the CV you already uploaded."


@dataclass(frozen=True)
class NewFile:
    name: str
    data: bytes

    @property
    def ext(self) -> str:
        return PurePath(self.name).suffix.lower().lstrip(".")

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


class CvStore(Protocol):
    def my_resume_ids(self) -> list[str]: ...
    def upload_my_file(self, data: bytes, ext: str) -> str: ...
    def insert_my_resume(self, path: str, sha256: str) -> str: ...
    def delete_my_resume(self, resume_id: str) -> None: ...


class CvPipeline(Protocol):
    def process_resume(self, resume_id: str, on_text_read: Callable[[], None]) -> None: ...
    def score_resume(self, resume_id: str) -> None: ...


def upload_problem(file: NewFile) -> str | None:
    """Return why a file cannot be uploaded, or None. Its content is checked when it is read."""
    if file.ext not in FILE_TYPES:
        return "Please choose a PDF or DOCX file."
    if not file.data:
        return "This file is empty."
    if len(file.data) > MAX_FILE_BYTES:
        return f"This file is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB."
    return None


def replace_cv(
    file: NewFile, store: CvStore, pipeline: CvPipeline, report: Callable[[str], None]
) -> None:
    """Make `file` the candidate's CV. Raises one of READ_ERRORS, and then the old CV stays."""
    report("Uploading")
    resume_id = store.insert_my_resume(store.upload_my_file(file.data, file.ext), file.sha256)
    report("Reading your CV")
    try:
        pipeline.process_resume(resume_id, lambda: report("Understanding your skills"))
    except READ_ERRORS:
        attempt("remove the unread CV", lambda: store.delete_my_resume(resume_id))
        raise
    # The new CV is safe from here on. What fails now is done again on a later visit or upload.
    attempt("remove the old CV", lambda: _delete_others(store, resume_id))
    report("Scoring jobs")
    attempt("score the new CV", lambda: pipeline.score_resume(resume_id))
    report("Done")


def _delete_others(store: CvStore, resume_id: str) -> None:
    for other in store.my_resume_ids():
        if other != resume_id:
            store.delete_my_resume(other)


def attempt(what: str, action: Callable[[], None]) -> None:
    """Do something that may fail without stopping the upload around it."""
    try:
        action()
    except DataError as error:
        logger.warning("Could not %s: %s", what, error)
