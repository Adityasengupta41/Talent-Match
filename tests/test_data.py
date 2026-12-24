from dataclasses import replace
from typing import Any

import httpx
import pytest
from fakes import FakeSupabase, MemorySupabase
from samples import make_profile, make_rubric
from supabase import PostgrestAPIError

from talentmatch.core.models import Weights
from talentmatch.db.admin import AdminRepo
from talentmatch.db.client import CLIENT_KEY, current_user, sign_in
from talentmatch.db.data import Data, DataError, JobDraft


def logged_in(role: str) -> dict[str, Any]:
    state: dict[str, Any] = {CLIENT_KEY: FakeSupabase(role=role)}
    sign_in(state, "asha@example.com", "long-password")
    return state


@pytest.mark.parametrize(
    ("role", "other"), [("candidate", "recruiter"), ("recruiter", "candidate")]
)
def test_require_role(role: str, other: str) -> None:
    data = Data(logged_in(role))
    data.require_role(role)
    with pytest.raises(PermissionError, match=f"Only a {other}"):
        data.require_role(other)


@pytest.mark.parametrize("state", [{}, {CLIENT_KEY: FakeSupabase()}])
def test_logged_out_visitor_is_refused(state: dict[str, Any]) -> None:
    with pytest.raises(PermissionError, match="log in"):
        Data(state)


def test_profile_reads_only_the_own_row() -> None:
    state = logged_in("candidate")
    state[CLIENT_KEY].rows = [{"role": "candidate", "full_name": "Changed Elsewhere"}]
    assert Data(state).profile().full_name == "Changed Elsewhere"
    assert state[CLIENT_KEY].queries[-1]["filters"] == {"id": "id-of-asha@example.com"}


def test_update_full_name_changes_only_the_own_name() -> None:
    state = logged_in("candidate")
    Data(state).update_full_name("  Asha R. Rao ")
    assert state[CLIENT_KEY].queries[-1] == {
        "table": "profiles",
        "action": "update",
        "values": {"full_name": "Asha R. Rao"},
        "filters": {"id": "id-of-asha@example.com"},
    }
    assert current_user(state).full_name == "Asha R. Rao"


def test_blank_name_is_refused_without_a_query() -> None:
    state = logged_in("candidate")
    before = len(state[CLIENT_KEY].queries)
    with pytest.raises(ValueError, match="enter your name"):
        Data(state).update_full_name("   ")
    assert len(state[CLIENT_KEY].queries) == before


def test_failed_or_refused_queries_give_a_plain_message() -> None:
    state = logged_in("candidate")
    data = Data(state)
    state[CLIENT_KEY].rows = []
    with pytest.raises(DataError):
        data.profile()
    with pytest.raises(DataError):
        data.update_full_name("New Name")
    state[CLIENT_KEY].query_error = httpx.ConnectError("raw detail")
    for action in (data.profile, lambda: data.update_full_name("New Name")):
        with pytest.raises(DataError) as caught:
            action()
        assert "raw detail" not in str(caught.value)
    assert current_user(state).full_name == "Asha Rao"


ME = "id-of-asha@example.com"


def make_data(role: str) -> tuple[Data, MemorySupabase]:
    state = logged_in(role)
    return Data(state), state[CLIENT_KEY].memory


def add_cv(db: MemorySupabase, **changes: Any) -> dict[str, Any]:
    row = db.defaults("resumes") | {
        "candidate_id": ME,
        "uploaded_by": ME,
        "job_id": None,
        "file_path": f"{ME}/old.pdf",
        "file_hash": "old-hash",
        "parsed": make_profile("SQL").model_dump(mode="json"),
    }
    db.tables["resumes"].append(row | changes)
    return db.tables["resumes"][-1]


def test_a_cv_is_stored_in_the_own_folder_with_only_the_allowed_columns() -> None:
    data, db = make_data("candidate")
    path = data.upload_my_file(b"file", "pdf")
    assert path.startswith(f"{ME}/") and path.endswith(".pdf")
    assert db.files == {path: b"file"}
    assert data.insert_my_resume(path, "hash") == db.tables["resumes"][0]["id"]
    assert db.writes == [
        (
            "resumes",
            [
                {
                    "candidate_id": ME,
                    "uploaded_by": ME,
                    "job_id": None,
                    "file_path": path,
                    "file_hash": "hash",
                }
            ],
        )
    ]


def test_a_file_whose_row_is_refused_is_removed_again() -> None:
    data, db = make_data("candidate")
    path = data.upload_my_file(b"file", "pdf")
    db.error = PostgrestAPIError({"code": "42501", "message": "raw detail"})
    with pytest.raises(DataError) as caught:
        data.insert_my_resume(path, "hash")
    assert "raw detail" not in str(caught.value)
    assert db.files == {}


def test_my_resume_is_the_newest_one_that_was_read() -> None:
    data, db = make_data("candidate")
    assert data.my_resume() is None
    add_cv(db)
    newest = add_cv(db, file_hash="new-hash")
    unread = add_cv(db, parsed=None)
    add_cv(db, candidate_id="someone-else")
    assert data.my_resume().file_hash == "new-hash"
    assert data.my_resume_ids()[1:] == [newest["id"], unread["id"]]


def test_deleting_a_cv_removes_the_row_and_the_file_but_never_another_users() -> None:
    data, db = make_data("candidate")
    mine = add_cv(db)
    other = add_cv(db, uploaded_by="someone-else", file_path="someone-else/cv.pdf")
    db.files = {mine["file_path"]: b"mine", other["file_path"]: b"other"}
    data.delete_my_resume(mine["id"])
    data.delete_my_resume(other["id"])
    assert db.tables["resumes"] == [other]
    assert db.files == {other["file_path"]: b"other"}


CANDIDATE_CALLS = [
    ("my_resume",),
    ("my_resume_ids",),
    ("upload_my_file", b"file", "pdf"),
    ("insert_my_resume", "path", "hash"),
    ("delete_my_resume", "id"),
    ("open_jobs",),
    ("my_matches", "id"),
    ("my_applications",),
    ("apply", "job"),
    ("withdraw", "job"),
]


@pytest.mark.parametrize("call", CANDIDATE_CALLS, ids=lambda call: call[0])
def test_a_recruiter_cannot_use_candidate_methods(call: tuple[Any, ...]) -> None:
    data, _ = make_data("recruiter")
    with pytest.raises(PermissionError, match="Only a candidate"):
        getattr(data, call[0])(*call[1:])


DRAFT = JobDraft(
    "Nurse", "", "Kolkata", "We need triage.", make_rubric(["triage"]), Weights(), False
)
RECRUITER_CALLS = [
    ("my_jobs",),
    ("create_job", DRAFT),
    ("update_job", "job", DRAFT),
    ("set_job_open", "job", False),
    ("my_bulk_hashes", "job"),
    ("upload_bulk_file", b"file", "pdf"),
    ("insert_bulk_resume", "job", "path", "hash"),
    ("delete_bulk_resume", "id"),
    ("job_matches", "job"),
    ("set_match_status", "match", "shortlisted"),
    ("cv_link", "match"),
    ("set_blind_mode", "job", False),
    ("reveal", "match"),
]


@pytest.mark.parametrize("call", RECRUITER_CALLS, ids=lambda call: call[0])
def test_a_candidate_cannot_use_recruiter_methods(call: tuple[Any, ...]) -> None:
    data, db = make_data("candidate")
    with pytest.raises(PermissionError, match="Only a recruiter"):
        getattr(data, call[0])(*call[1:])
    assert db.writes == []


def test_a_job_is_created_listed_and_updated() -> None:
    data, db = make_data("recruiter")
    job_id = data.create_job(DRAFT)
    assert "recruiter_id" not in db.writes[0][1][0]  # the database takes it from the login
    for _ in range(2):
        db.tables["matches"].append({"job_id": job_id})
    newer = data.create_job(replace(DRAFT, title="Surgeon"))
    data.update_job(job_id, replace(DRAFT, title="Staff Nurse"))
    data.set_job_open(job_id, False)
    jobs = data.my_jobs()
    assert [(job.id, job.title, job.is_open, job.candidates) for job in jobs] == [
        (newer, "Surgeon", True, 0),
        (job_id, "Staff Nurse", False, 2),
    ]
    assert jobs[1].rubric == DRAFT.rubric


def test_another_recruiters_job_cannot_be_changed() -> None:
    data, db = make_data("recruiter")
    job_id = data.create_job(DRAFT)
    db.tables["jobs"][0]["recruiter_id"] = "someone-else"
    for change in (
        lambda: data.update_job(job_id, replace(DRAFT, title="Taken")),
        lambda: data.set_job_open(job_id, False),
    ):
        with pytest.raises(DataError, match="not found among your jobs"):
            change()
    assert db.tables["jobs"][0]["title"] == "Nurse"
    assert data.my_jobs() == []


def test_bulk_files_belong_to_the_job_and_no_candidate() -> None:
    data, db = make_data("recruiter")
    path = data.upload_bulk_file(b"file", "docx")
    assert path.startswith(f"{ME}/") and path.endswith(".docx")
    resume_id = data.insert_bulk_resume("job", path, "hash")
    sent = db.writes[-1][1][0]
    assert sent["candidate_id"] is None and sent["job_id"] == "job"
    add_cv(db, candidate_id=None, job_id="job", file_hash="read")
    add_cv(db, candidate_id=None, job_id="other job", file_hash="elsewhere")
    files = data.my_bulk_hashes("job")
    assert {sha: file.is_read for sha, file in files.items()} == {"hash": False, "read": True}
    data.delete_bulk_resume(resume_id)
    assert set(data.my_bulk_hashes("job")) == {"read"}
    assert db.files == {}


def test_the_status_is_the_only_thing_a_recruiter_writes_to_a_match() -> None:
    data, db = make_data("recruiter")
    db.tables["matches"].append({"id": "match", "status": "new", "score": 60})
    data.set_match_status("match", "shortlisted")
    assert db.writes == [("matches", [{"status": "shortlisted"}])]
    assert db.tables["matches"] == [{"id": "match", "status": "shortlisted", "score": 60}]
    with pytest.raises(DataError, match="no longer on your list"):
        data.set_match_status("someone else's match", "shortlisted")


def test_cv_link_is_signed_only_after_the_recruiters_own_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data, db = make_data("recruiter")
    asked: list[str] = []

    def admin_repo() -> AdminRepo:
        asked.append("admin")
        return AdminRepo(db)

    monkeypatch.setattr("talentmatch.db.data.get_admin_repo", admin_repo)
    with pytest.raises(DataError, match="no longer available"):
        data.cv_link("hidden by row-level security")
    assert asked == []
    match = add_match(data, db)
    assert f"{ME}/old.pdf" in data.cv_link(match["id"])
    assert db.signed == [(f"{ME}/old.pdf", 300)]


def add_match(data: Data, db: MemorySupabase, blind: bool = False, **changes: Any) -> dict:
    """Post a job and match one CV to it."""
    job_id = data.create_job(replace(DRAFT, blind_mode=blind))
    row = db.defaults("matches") | {"job_id": job_id, "resume_id": add_cv(db)["id"]} | changes
    db.tables["matches"].append(row)
    return row


def test_a_hidden_candidates_cv_stays_closed_until_the_reveal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data, db = make_data("recruiter")
    monkeypatch.setattr("talentmatch.db.data.get_admin_repo", lambda: AdminRepo(db))
    match = add_match(data, db, blind=True, status="shortlisted")
    with pytest.raises(DataError, match="Reveal the candidate first"):
        data.cv_link(match["id"])
    assert db.signed == []
    data.reveal(match["id"])
    assert db.writes[-1] == ("matches", [{"revealed_at": match["revealed_at"]}])
    assert data.cv_link(match["id"])


def test_a_refused_reveal_gives_a_friendly_message() -> None:
    data, db = make_data("recruiter")
    match = add_match(data, db, blind=True)
    with pytest.raises(DataError, match="Shortlist this candidate first"):
        data.reveal(match["id"])
    assert match["revealed_at"] is None
    match["status"] = "shortlisted"
    data.reveal(match["id"])
    first = match["revealed_at"]
    for id_ in (match["id"], "someone else's match"):
        with pytest.raises(DataError, match="already revealed, or no longer on your list"):
            data.reveal(id_)
    assert match["revealed_at"] == first
    db.error = httpx.ConnectError("raw detail")
    with pytest.raises(DataError, match="could not reach"):
        data.reveal(match["id"])


def test_only_the_owner_switches_blind_mode() -> None:
    data, db = make_data("recruiter")
    job_id = data.create_job(DRAFT)
    for on in (True, False, True):
        data.set_blind_mode(job_id, on)
        assert data.my_jobs()[0].blind_mode is on
    db.tables["jobs"][0]["recruiter_id"] = "someone-else"
    with pytest.raises(DataError, match="not found among your jobs"):
        data.set_blind_mode(job_id, False)
    assert db.tables["jobs"][0]["blind_mode"] is True


def test_applying_twice_makes_one_application() -> None:
    data, db = make_data("candidate")
    data.apply("job")
    data.apply("job")
    assert len(db.tables["applications"]) == 1
    assert data.my_applications() == {"job"}
    data.withdraw("another job")
    assert data.my_applications() == {"job"}
    data.withdraw("job")
    assert data.my_applications() == set()


def test_applying_to_a_closed_job_says_so_and_an_outage_does_not() -> None:
    data, db = make_data("candidate")
    db.error = PostgrestAPIError({"code": "42501", "message": "raw detail"})
    with pytest.raises(DataError, match="no longer open"):
        data.apply("job")
    db.error = httpx.ConnectError("raw detail")
    with pytest.raises(DataError, match="could not reach"):
        data.apply("job")


def test_open_jobs_skips_closed_and_unreadable_ones() -> None:
    data, db = make_data("candidate")
    good = {
        "title": "Nurse",
        "company": None,
        "location": "Kolkata",
        "rubric": make_rubric(["triage"]).model_dump(mode="json"),
        "weights": {"skills": 1, "experience": 0, "education": 0},
    }
    for changes in ({}, {"is_open": False}, {"rubric": None}, {"rubric": {"title": 1}}):
        db.tables["jobs"].append(db.defaults("jobs") | good | changes)
    jobs = data.open_jobs()
    assert [(job.title, job.company, job.location) for job in jobs] == [("Nurse", "", "Kolkata")]


def test_a_login_that_ended_stops_the_next_call() -> None:
    state = logged_in("candidate")
    data = Data(state)
    state[CLIENT_KEY].auth.session = None
    with pytest.raises(PermissionError, match="log in again"):
        data.my_resume()
