"""Command line entry point: `talentmatch doctor`."""

import argparse
import time
from collections.abc import Callable, Iterable, Sequence
from typing import Protocol

import httpx
from groq import Groq, GroqError
from supabase import PostgrestAPIError, StorageException, SupabaseException

from talentmatch.config import (
    EMBEDDING_CACHE_DIR,
    EMBEDDING_DIMENSIONS,
    EMBEDDING_MODEL,
    Settings,
    SettingsError,
    get_settings,
)
from talentmatch.db.admin import RESUME_BUCKET, AdminRepo, create_admin_client

TIMEOUT_SECONDS = 20

Check = tuple[str, Callable[[], str]]


class CheckFailed(Exception):
    """A doctor check got an answer, but not the one the app needs."""


class EmbeddingModel(Protocol):
    def embed(self, documents: list[str]) -> Iterable[Sequence[float]]: ...


# ValueError covers unreadable JSON, unexpected reply shapes and fastembed download failures.
CHECK_ERRORS = (
    CheckFailed,
    httpx.HTTPError,
    GroqError,
    SupabaseException,
    PostgrestAPIError,
    StorageException,
    OSError,
    ValueError,
)


def check_anon_key(settings: Settings, http: httpx.Client) -> str:
    response = http.get(
        f"{settings.supabase_url}/auth/v1/settings",
        headers={"apikey": settings.supabase_anon_key.get_secret_value()},
    )
    if response.status_code != 200:
        raise CheckFailed(f"Supabase answered {response.status_code}, expected 200")
    body = response.json()
    if not isinstance(body, dict) or "mailer_autoconfirm" not in body:
        raise CheckFailed("the reply has no mailer_autoconfirm field")
    if body["mailer_autoconfirm"] is not True:
        raise CheckFailed('turn off "Confirm email" in the Supabase dashboard')
    return "key accepted, email confirmation is off"


def check_secret_key(make_repo: Callable[[], AdminRepo]) -> str:
    try:
        repo = make_repo()
    except SupabaseException as error:
        raise CheckFailed(f"the supabase package rejected the key: {error}") from error
    rows = repo.ping()
    profiles = "read one profile" if rows else "profiles is readable but has no rows yet"
    return f"{profiles}, bucket '{RESUME_BUCKET}' found"


def check_groq(client: Groq, model: str) -> str:
    if model not in {item.id for item in client.models.list().data}:
        raise CheckFailed(f"key accepted, but GROQ_MODEL '{model}' is not in the models list")
    return f"key accepted, model '{model}' is available"


def check_embeddings(load_model: Callable[[], EmbeddingModel]) -> str:
    started = time.perf_counter()
    model = load_model()
    load_seconds = time.perf_counter() - started
    vector = next(iter(model.embed(["A short test sentence."])))
    if len(vector) != EMBEDDING_DIMENSIONS:
        raise CheckFailed(f"got {len(vector)} numbers, expected {EMBEDDING_DIMENSIONS}")
    return f"{len(vector)} numbers, model loaded in {load_seconds:.1f} s"


def load_embedding_model() -> EmbeddingModel:
    # Imported here because it pulls in onnxruntime, which other commands do not need.
    from fastembed import TextEmbedding

    return TextEmbedding(EMBEDDING_MODEL, cache_dir=str(EMBEDDING_CACHE_DIR))


def secret_values(settings: Settings) -> list[str]:
    secrets = (
        settings.supabase_anon_key,
        settings.supabase_service_role_key,
        settings.groq_api_key,
        settings.demo_recruiter_password,
        settings.demo_candidate_password,
    )
    return [secret.get_secret_value() for secret in secrets if secret is not None]


def redact(text: str, secrets: Iterable[str]) -> str:
    """Hide secrets, because some HTTP errors quote the header they failed on."""
    for secret in secrets:
        text = text.replace(secret, "***")
    return text


def run_checks(checks: Sequence[Check], secrets: Sequence[str]) -> bool:
    """Run every check, print one line for each, and return True if all passed."""
    all_passed = True
    for name, check in checks:
        try:
            status, detail = "OK", check()
        except CHECK_ERRORS as error:
            status, detail = "FAIL", f"{type(error).__name__}: {error}"
            all_passed = False
        print(f"{status:<5} {name}: {redact(detail, secrets)}", flush=True)
    return all_passed


def doctor() -> int:
    try:
        settings = get_settings()
    except SettingsError as error:
        print(f"FAIL  Settings: {error}")
        print("The other checks need these settings, so they did not run.")
        return 1
    print("OK    Settings: all required values are present")

    with httpx.Client(timeout=TIMEOUT_SECONDS) as http:
        checks: list[Check] = [
            ("Supabase anon key", lambda: check_anon_key(settings, http)),
            (
                "Supabase secret key",
                lambda: check_secret_key(lambda: AdminRepo(create_admin_client(settings))),
            ),
            (
                "Groq",
                lambda: check_groq(
                    Groq(
                        api_key=settings.groq_api_key.get_secret_value(),
                        timeout=TIMEOUT_SECONDS,
                    ),
                    settings.groq_model,
                ),
            ),
            ("Embeddings", lambda: check_embeddings(load_embedding_model)),
        ]
        return 0 if run_checks(checks, secret_values(settings)) else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="talentmatch")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="check the settings, keys and embedding model")
    parser.parse_args(argv)
    return doctor()
