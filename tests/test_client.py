import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fakes import FakeSupabase
from supabase import (
    AuthApiError,
    AuthInvalidCredentialsError,
    AuthRetryableError,
    AuthWeakPasswordError,
    ClientOptions,
    PostgrestAPIError,
    create_client,
)

from talentmatch.config import Settings
from talentmatch.db import client as db


@pytest.fixture(autouse=True)
def made_clients(monkeypatch: pytest.MonkeyPatch) -> list[SimpleNamespace]:
    """Replace the real client factory and settings; list every client that gets made."""
    made: list[SimpleNamespace] = []

    def fake_create(url: str, key: str, options: ClientOptions) -> FakeSupabase:
        fake = FakeSupabase()
        made.append(SimpleNamespace(client=fake, key=key, options=options))
        return fake

    settings = Settings(
        _env_file=None,
        supabase_url="https://example.supabase.co",
        supabase_anon_key="anon-value",
        supabase_service_role_key="service-value",
        groq_api_key="groq-value",
        groq_model="some/model",
    )
    monkeypatch.setattr(db, "create_client", fake_create)
    monkeypatch.setattr(db, "get_settings", lambda: settings)
    return made


def test_one_client_per_state(made_clients: list[SimpleNamespace]) -> None:
    first: dict[str, Any] = {}
    second: dict[str, Any] = {}
    assert db.get_user_client(first) is db.get_user_client(first)
    assert db.get_user_client(first) is not db.get_user_client(second)
    assert [made.key for made in made_clients] == ["anon-value", "anon-value"]
    assert all(made.options.auto_refresh_token is False for made in made_clients)


def test_sign_up_sends_metadata_and_never_writes_profiles() -> None:
    state: dict[str, Any] = {}
    user = db.sign_up(state, "asha@example.com", "long-password", "Asha Rao", "candidate")
    fake = state[db.CLIENT_KEY]
    name, body = fake.auth.calls[0]
    assert name == "sign_up"
    assert body["options"] == {"data": {"role": "candidate", "full_name": "Asha Rao"}}
    assert [query["action"] for query in fake.queries] == ["select"]
    assert user == db.SessionUser(
        "id-of-asha@example.com", "asha@example.com", "candidate", "Asha Rao"
    )


@pytest.mark.parametrize("role", ["admin", "", "Recruiter"])
def test_invalid_role_is_refused_before_any_client_exists(
    made_clients: list[SimpleNamespace], role: str
) -> None:
    with pytest.raises(ValueError, match="recruiter, candidate"):
        db.sign_up({}, "asha@example.com", "long-password", "Asha Rao", role)
    assert made_clients == []


def test_sign_up_without_a_session_asks_to_confirm_the_email() -> None:
    state: dict[str, Any] = {}
    db.get_user_client(state).auth.gives_session = False
    with pytest.raises(db.AuthError, match="confirm your email"):
        db.sign_up(state, "asha@example.com", "long-password", "Asha Rao", "candidate")
    assert db.USER_KEY not in state


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (AuthApiError("raw detail", 400, "invalid_credentials"), db.InvalidCredentials),
        (AuthInvalidCredentialsError("raw detail"), db.InvalidCredentials),
        (AuthApiError("raw detail", 422, "user_already_exists"), db.EmailTaken),
        (AuthApiError("raw detail", 422, "email_exists"), db.EmailTaken),
        (AuthWeakPasswordError("raw detail", 422, ["length"]), db.WeakPassword),
        (AuthApiError("raw detail", 429, "over_request_rate_limit"), db.AuthError),
        (AuthRetryableError("raw detail", 0), db.AuthError),
    ],
)
@pytest.mark.parametrize("action", ["sign_up", "sign_in"])
def test_auth_errors_become_plain_exceptions(
    caplog: pytest.LogCaptureFixture, action: str, error: Exception, expected: type[Exception]
) -> None:
    state: dict[str, Any] = {}
    db.get_user_client(state).auth.error = error
    with pytest.raises(db.AuthError) as caught:
        if action == "sign_up":
            db.sign_up(state, "asha@example.com", "long-password", "Asha Rao", "candidate")
        else:
            db.sign_in(state, "asha@example.com", "long-password")
    assert type(caught.value) is expected
    assert "raw detail" not in str(caught.value)
    assert "raw detail" in caplog.text


def test_current_user_reads_the_profile_once() -> None:
    state: dict[str, Any] = {}
    assert db.current_user(state) is None
    user = db.sign_in(state, "asha@example.com", "long-password")
    assert db.current_user(state) is user
    assert len(state[db.CLIENT_KEY].queries) == 1


def test_logging_in_as_someone_else_replaces_the_cached_user() -> None:
    state: dict[str, Any] = {}
    db.sign_in(state, "asha@example.com", "long-password")
    db.sign_in(state, "ben@example.com", "long-password")
    assert db.current_user(state).email == "ben@example.com"


@pytest.mark.parametrize("error", [None, AuthRetryableError("offline", 0)])
def test_sign_out_clears_state_and_only_this_device(error: Exception | None) -> None:
    state: dict[str, Any] = {"other": "kept"}
    db.sign_in(state, "asha@example.com", "long-password")
    fake = state[db.CLIENT_KEY]
    fake.auth.error = error
    db.sign_out(state)
    assert state == {"other": "kept"}
    assert fake.auth.calls[-1] == ("sign_out", {"scope": "local"})
    assert db.current_user(state) is None


def test_refused_refresh_logs_the_user_out() -> None:
    state: dict[str, Any] = {}
    db.sign_in(state, "asha@example.com", "long-password")
    state[db.CLIENT_KEY].auth.error = AuthApiError("revoked", 400, "session_not_found")
    assert db.current_user(state) is None
    assert state == {}


@pytest.mark.parametrize(
    "error", [AuthRetryableError("offline", 0), AuthApiError("slow down", 429, None)]
)
def test_outage_during_refresh_keeps_the_user_logged_in(error: Exception) -> None:
    state: dict[str, Any] = {}
    user = db.sign_in(state, "asha@example.com", "long-password")
    state[db.CLIENT_KEY].auth.error = error
    with pytest.raises(db.AuthError):
        db.current_user(state)
    state[db.CLIENT_KEY].auth.error = None
    assert db.current_user(state) is user


@pytest.mark.parametrize(
    "error", [httpx.ConnectError("raw detail"), PostgrestAPIError({"message": "raw detail"})]
)
def test_unreadable_profile_gives_a_plain_message(error: Exception) -> None:
    state: dict[str, Any] = {}
    db.get_user_client(state).query_error = error
    with pytest.raises(db.AuthError, match="could not load your profile"):
        db.sign_in(state, "asha@example.com", "long-password")


def test_missing_profile_row_is_an_error() -> None:
    state: dict[str, Any] = {}
    db.get_user_client(state).rows = []
    with pytest.raises(db.AuthError, match="no profile"):
        db.sign_in(state, "asha@example.com", "long-password")


def test_real_clients_keep_two_users_apart(monkeypatch: pytest.MonkeyPatch) -> None:
    """Uses the real Supabase client over a fake transport: each query carries its own token."""

    def reply(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/auth/v1/token":
            email = json.loads(request.content)["email"]
            user = {
                "id": f"id-{email}",
                "email": email,
                "aud": "authenticated",
                "app_metadata": {},
                "user_metadata": {},
                "created_at": "2026-01-01T00:00:00Z",
            }
            session = {
                "access_token": f"token-{email}",
                "refresh_token": "refresh",
                "expires_in": 3600,
                "token_type": "bearer",
                "user": user,
            }
            return httpx.Response(200, json=session)
        name = request.headers["authorization"].removeprefix("Bearer ")
        return httpx.Response(200, json=[{"role": "candidate", "full_name": name}])

    def create(url: str, key: str, options: ClientOptions) -> Any:
        options.httpx_client = httpx.Client(transport=httpx.MockTransport(reply))
        return create_client(url, key, options)

    monkeypatch.setattr(db, "create_client", create)
    first: dict[str, Any] = {}
    second: dict[str, Any] = {}
    db.sign_in(first, "asha@example.com", "long-password")
    db.sign_in(second, "ben@example.com", "long-password")
    for state, email in ((first, "asha@example.com"), (second, "ben@example.com")):
        profile = db.fetch_profile(db.get_user_client(state), f"id-{email}", email)
        assert profile.full_name == f"token-{email}"
        assert db.current_user(state).email == email
