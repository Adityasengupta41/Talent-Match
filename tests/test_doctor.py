from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from supabase import SupabaseException

from talentmatch import cli
from talentmatch.config import Settings, SettingsError
from talentmatch.db.admin import AdminRepo


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        supabase_url="https://example.supabase.co",
        supabase_anon_key="anon-value",
        supabase_service_role_key="service-value",
        groq_api_key="groq-value",
        groq_model="some/model",
        demo_recruiter_password="recruiter-value",
        demo_candidate_password="candidate-value",
    )


def http_client(status: int, body: Any, seen: list[httpx.Request] | None = None) -> httpx.Client:
    def reply(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=body)

    return httpx.Client(transport=httpx.MockTransport(reply))


def test_anon_key_ok(settings: Settings) -> None:
    seen: list[httpx.Request] = []
    cli.check_anon_key(settings, http_client(200, {"mailer_autoconfirm": True}, seen))
    assert str(seen[0].url) == "https://example.supabase.co/auth/v1/settings"
    assert seen[0].headers["apikey"] == "anon-value"


@pytest.mark.parametrize(
    ("status", "body", "message"),
    [
        (401, {"message": "Invalid API key"}, "401"),
        (200, {"mailer_autoconfirm": False}, "Confirm email"),
        (200, {}, "no mailer_autoconfirm"),
        (200, [], "no mailer_autoconfirm"),
    ],
)
def test_anon_key_failures(settings: Settings, status: int, body: Any, message: str) -> None:
    with pytest.raises(cli.CheckFailed, match=message):
        cli.check_anon_key(settings, http_client(status, body))


class FakeAdminClient:
    """Answers only the two calls that AdminRepo.ping makes."""

    def __init__(self, rows: list[dict[str, str]]) -> None:
        self.rows = rows
        self.tables: list[str] = []
        self.buckets: list[str] = []
        self.storage = SimpleNamespace(get_bucket=self.buckets.append)

    def table(self, name: str) -> "FakeAdminClient":
        self.tables.append(name)
        return self

    def select(self, columns: str) -> "FakeAdminClient":
        return self

    def limit(self, size: int) -> "FakeAdminClient":
        return self

    def execute(self) -> SimpleNamespace:
        return SimpleNamespace(data=self.rows)


@pytest.mark.parametrize(("rows", "text"), [([{"id": "1"}], "read one"), ([], "no rows yet")])
def test_secret_key_reads_profiles_and_bucket(rows: list[dict[str, str]], text: str) -> None:
    client = FakeAdminClient(rows)
    assert text in cli.check_secret_key(lambda: AdminRepo(client))
    assert client.tables == ["profiles"]
    assert client.buckets == ["resumes"]


def test_secret_key_rejected_by_package_gives_exact_error() -> None:
    def make_repo() -> AdminRepo:
        raise SupabaseException("Invalid API key")

    with pytest.raises(cli.CheckFailed, match="rejected the key: Invalid API key"):
        cli.check_secret_key(make_repo)


def test_groq_model_must_be_listed() -> None:
    listing = SimpleNamespace(data=[SimpleNamespace(id="some/model")])
    client = SimpleNamespace(models=SimpleNamespace(list=lambda: listing))
    assert "some/model" in cli.check_groq(client, "some/model")
    with pytest.raises(cli.CheckFailed, match="other/model"):
        cli.check_groq(client, "other/model")


def test_embeddings_must_have_384_numbers() -> None:
    def loader(size: int) -> Callable[[], SimpleNamespace]:
        return lambda: SimpleNamespace(embed=lambda documents: iter([[0.0] * size]))

    assert "384 numbers" in cli.check_embeddings(loader(384))
    with pytest.raises(cli.CheckFailed, match="got 3 numbers"):
        cli.check_embeddings(loader(3))


def test_run_checks_continues_after_a_failure_and_hides_secrets(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    secrets = cli.secret_values(settings)
    assert len(secrets) == 5

    def broken() -> str:
        raise httpx.ConnectError(f"Illegal header value {' '.join(secrets)}")

    assert cli.run_checks([("first", broken), ("second", lambda: "fine")], secrets) is False
    output = capsys.readouterr().out
    assert "FAIL  first: ConnectError" in output
    assert "OK    second: fine" in output
    for secret in secrets:
        assert secret not in output


def test_doctor_stops_when_settings_are_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def missing() -> Settings:
        raise SettingsError("Check these settings in .env: GROQ_API_KEY (missing)")

    monkeypatch.setattr(cli, "get_settings", missing)
    assert cli.main(["doctor"]) == 1
    assert "GROQ_API_KEY (missing)" in capsys.readouterr().out


@pytest.mark.parametrize(("passed", "code"), [(True, 0), (False, 1)])
def test_doctor_exit_code(
    monkeypatch: pytest.MonkeyPatch, settings: Settings, passed: bool, code: int
) -> None:
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(cli, "run_checks", lambda checks, secrets: passed)
    assert cli.main(["doctor"]) == code
