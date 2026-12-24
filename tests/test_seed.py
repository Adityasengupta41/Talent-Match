import runpy

import pytest
from fakes import FakeSupabase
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
