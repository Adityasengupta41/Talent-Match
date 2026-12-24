from collections.abc import Iterator
from pathlib import Path

import pytest

from talentmatch.config import Settings, SettingsError, get_settings

REQUIRED = {
    "SUPABASE_URL": "https://example.supabase.co/",
    "SUPABASE_ANON_KEY": "anon-value",
    "SUPABASE_SERVICE_ROLE_KEY": "service-value",
    "GROQ_API_KEY": "groq-value",
    "GROQ_MODEL": "some/model",
}


@pytest.fixture(autouse=True)
def env_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """Point Settings at a temporary .env so the real one is never read."""
    path = tmp_path / ".env"
    monkeypatch.setitem(Settings.model_config, "env_file", path)
    for name in (*REQUIRED, "DEMO_RECRUITER_PASSWORD", "DEMO_CANDIDATE_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    yield path
    get_settings.cache_clear()


def write_env(path: Path, values: dict[str, str]) -> None:
    path.write_text("\n".join(f"{k}={v}" for k, v in values.items()), encoding="utf-8")


def test_loads_from_env_file_and_caches(env_file: Path) -> None:
    write_env(env_file, REQUIRED)
    settings = get_settings()
    assert settings.supabase_url == "https://example.supabase.co"
    assert settings.groq_api_key.get_secret_value() == "groq-value"
    assert settings.demo_recruiter_password is None
    assert get_settings() is settings


def test_repr_hides_every_secret(env_file: Path) -> None:
    write_env(env_file, REQUIRED | {"DEMO_RECRUITER_PASSWORD": "demo-value"})
    text = repr(get_settings())
    for secret in ("anon-value", "service-value", "groq-value", "demo-value"):
        assert secret not in text


@pytest.mark.parametrize("name", REQUIRED)
@pytest.mark.parametrize("blank", [True, False])
def test_missing_or_blank_key_is_named_without_leaking_others(
    env_file: Path, name: str, blank: bool
) -> None:
    values = {key: value for key, value in REQUIRED.items() if key != name}
    write_env(env_file, values | ({name: ""} if blank else {}))
    with pytest.raises(SettingsError) as caught:
        get_settings()
    message = str(caught.value)
    assert f"{name} (missing)" in message
    for other, value in values.items():
        assert f"{other} (" not in message
        assert value not in message
