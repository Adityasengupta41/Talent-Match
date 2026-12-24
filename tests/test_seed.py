import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest
from fakes import FakeSupabase
from samples import make_rubric
from supabase import AuthApiError

from talentmatch.config import PROJECT_ROOT, Settings, SettingsError
from talentmatch.db.admin import AdminRepo

SCRIPT = runpy.run_path(str(PROJECT_ROOT / "seed" / "create_demo_users.py"))
create_demo_users = SCRIPT["create_demo_users"]


def make_settings(**passwords: str) -> Settings:
    return Settings(
        _env_file=None,
        supabase_url="https://example.supabase.co",
        supabase_anon_key="anon-value",
        supabase_service_role_key="service-value",
        groq_api_key="groq-value",
        groq_model="some/model",
        **{"demo_recruiter_password": None, "demo_candidate_password": None} | passwords,
    )


def test_creates_both_accounts_without_printing_passwords(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = FakeSupabase()
    settings = make_settings(demo_recruiter_password="r-secret", demo_candidate_password="c-secret")
    create_demo_users(settings, AdminRepo(fake))
    sent = [(body["email"], body["password"], body["user_metadata"]) for _, body in fake.auth.calls]
    assert sent == [
        (
            "demo-recruiter@talentmatch.dev",
            "r-secret",
            {"role": "recruiter", "full_name": "Demo Recruiter"},
        ),
        (
            "demo-candidate@talentmatch.dev",
            "c-secret",
            {"role": "candidate", "full_name": "Demo Candidate"},
        ),
    ]
    fake.auth.error = AuthApiError("exists", 422, "email_exists")
    create_demo_users(settings, AdminRepo(fake))
    output = capsys.readouterr().out
    assert output.count("created") == 2
    assert output.count("already exists") == 2
    assert "secret" not in output


@pytest.mark.parametrize(
    ("given", "missing"),
    [
        ("demo_recruiter_password", "DEMO_CANDIDATE_PASSWORD"),
        ("demo_candidate_password", "DEMO_RECRUITER_PASSWORD"),
    ],
)
def test_a_missing_password_is_named_and_nothing_is_created(given: str, missing: str) -> None:
    fake = FakeSupabase()
    with pytest.raises(SettingsError, match=f"first: {missing}$"):
        create_demo_users(make_settings(**{given: "value"}), AdminRepo(fake))
    assert fake.auth.calls == []


DEMO_JOBS = runpy.run_path(str(PROJECT_ROOT / "seed" / "create_demo_jobs.py"))


def test_demo_jobs_are_posted_once(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "nurse.txt").write_text(
        "Staff Nurse\nHospital: Riverside (fictional)\nLocation: Kolkata, India (hybrid)\n",
        encoding="utf-8",
    )
    fake = FakeSupabase()
    demo = SimpleNamespace(id="recruiter-id", email="demo-recruiter@talentmatch.dev")
    fake.auth.admin.list_users = lambda page, per_page: [demo]
    read: list[str] = []

    def read_rubric(text: str):
        read.append(text)
        return make_rubric(["triage"])

    for _ in range(2):
        assert DEMO_JOBS["create_demo_jobs"](AdminRepo(fake), tmp_path, read_rubric) == 0
    (job,) = fake.memory.tables["jobs"]
    assert (job["recruiter_id"], job["title"]) == ("recruiter-id", "Staff Nurse")
    assert (job["company"], job["location"]) == ("Riverside", "Kolkata, India")
    assert len(read) == 1  # a skipped job costs no model call
    output = capsys.readouterr().out
    assert "Staff Nurse: posted" in output
    assert "Staff Nurse: already posted, skipped" in output


def test_demo_jobs_need_the_demo_recruiter(tmp_path: Path) -> None:
    fake = FakeSupabase()
    fake.auth.admin.list_users = lambda page, per_page: []
    assert DEMO_JOBS["create_demo_jobs"](AdminRepo(fake), tmp_path, None) == 1
    assert fake.memory.tables["jobs"] == []
