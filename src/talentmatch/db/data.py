"""The only module pages use for data.

Every query runs as the signed-in user, so row-level security applies. The role checks here
come on top of it, not instead of it.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from pydantic import ValidationError
from supabase import StorageException

from talentmatch.core.models import CandidateProfile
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
UNREACHABLE = "We could not reach the database. Try again in a minute."


@dataclass(frozen=True)
class MyResume:
    id: str
    file_hash: str
    profile: CandidateProfile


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
            .select("id, file_hash, parsed")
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
        return MyResume(rows[0]["id"], rows[0]["file_hash"], profile)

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


def _run(call: Callable[[], Any], messages: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Run a query and return its rows. `messages` maps a Postgres error code to a plain text."""
    try:
        return call().data
    except QUERY_ERRORS as error:
        # Only the kind of error: Postgres may quote the whole row, personal details included.
        code = getattr(error, "code", None)
        logger.warning("Query failed: %s %s", type(error).__name__, code)
        raise DataError((messages or {}).get(code, UNREACHABLE)) from error
