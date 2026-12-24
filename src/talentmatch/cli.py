"""Command line entry point: `talentmatch doctor` and `talentmatch rank`."""

import argparse
import hashlib
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

import httpx
from groq import Groq, GroqError
from pydantic import BaseModel, ValidationError
from supabase import PostgrestAPIError, StorageException, SupabaseException

from talentmatch.config import (
    EMBEDDING_DIMENSIONS,
    PROJECT_ROOT,
    Settings,
    SettingsError,
    get_settings,
)
from talentmatch.core.embeddings import (
    Embedder,
    EmbeddingModel,
    get_embedder,
    load_embedding_model,
)
from talentmatch.core.extract import ExtractError, extract_text
from talentmatch.core.llm import LLM, get_llm, write_verdicts
from talentmatch.core.models import CandidateProfile, JobRubric, MatchResult, Weights
from talentmatch.core.parsing import ParseFailed, parse_job, parse_resume
from talentmatch.core.pipeline import TOP_VERDICTS
from talentmatch.core.scoring import score
from talentmatch.db.admin import RESUME_BUCKET, AdminRepo, get_admin_repo

TIMEOUT_SECONDS = 20
# Holds personal details, so it must stay out of git. Delete it after changing a parse prompt.
PARSED_CACHE_DIR = PROJECT_ROOT / ".cache" / "parsed"

Check = tuple[str, Callable[[], str]]


class CheckFailed(Exception):
    """A doctor check got an answer, but not the one the app needs."""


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
            ("Supabase secret key", lambda: check_secret_key(get_admin_repo)),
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


def rank(
    jd: Path, folder: Path, llm: LLM, embedder: Embedder, cache_dir: Path = PARSED_CACHE_DIR
) -> int:
    """Print the resumes in a folder ranked for one job. Never touches Supabase."""
    # Word keeps a hidden "~$name.docx" next to every open document.
    files = [
        path
        for path in (sorted(folder.iterdir()) if folder.is_dir() else [])
        if path.suffix.lower() in (".pdf", ".docx") and not path.name.startswith("~$")
    ]
    if not files:
        print(f"No PDF or DOCX files found in {folder}")
        return 1
    try:
        rubric = _cached_rubric(jd, llm, cache_dir)
    except (OSError, UnicodeDecodeError, ParseFailed) as error:
        print(f"Could not read {jd}: {error}")
        return 1

    results: dict[str, MatchResult] = {}
    failed = []
    for number, path in enumerate(files, start=1):
        print(f"Reading {number} of {len(files)}: {path.name}", flush=True)
        try:
            profile = _cached_profile(path, llm, cache_dir)
        except (OSError, ExtractError, ParseFailed) as error:
            failed.append(f"{path.name}: {error}")
            continue
        results[path.name] = score(profile, rubric, Weights(), embedder)

    ranking = sorted(results.items(), key=lambda item: (-item[1].score, item[0]))
    print(f"\n{rubric.title}\n")
    _print_table(ranking)
    top = dict(ranking[:TOP_VERDICTS])
    for place, (name, verdict) in enumerate(write_verdicts(rubric, top, llm).items(), start=1):
        print(f"\n{place}. {name}\n   {verdict}")
    print(f"\nLLM calls: {llm.requests_sent}")
    if failed:
        print("\n".join(["", f"NOT RANKED, {len(failed)} files could not be read:", *failed]))
    return 1 if failed else 0


def _cached_rubric(jd: Path, llm: LLM, cache_dir: Path) -> JobRubric:
    text = jd.read_text(encoding="utf-8-sig")  # Notepad may add a marker
    name = hashlib.sha256(text.encode()).hexdigest()
    # In its own folder, so that everything directly in the cache is a resume.
    path = cache_dir / "jobs" / f"{name}.json"
    return _cached(path, JobRubric, lambda: parse_job(text, llm))


def _cached_profile(resume: Path, llm: LLM, cache_dir: Path) -> CandidateProfile:
    extracted = extract_text(resume.read_bytes(), resume.name)
    path = cache_dir / f"{extracted.sha256}.json"
    return _cached(path, CandidateProfile, lambda: parse_resume(extracted.text, llm))


def _cached[Model: BaseModel](path: Path, model: type[Model], parse: Callable[[], Model]) -> Model:
    try:
        return model.model_validate_json(path.read_bytes())
    except (FileNotFoundError, ValidationError):
        parsed = parse()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(parsed.model_dump_json(indent=2), encoding="utf-8")
    return parsed


def _print_table(ranking: Sequence[tuple[str, MatchResult]]) -> None:
    width = max([len("File"), *(len(name) for name, _ in ranking)])
    print(f"{'#':>2}  {'File':<{width}}  {'Score':>6}  {'Label':<7}  Missing must-haves")
    for place, (name, result) in enumerate(ranking, start=1):
        missing = ", ".join(result.missing_must_have) or "-"
        print(f"{place:>2}  {name:<{width}}  {result.score:>6.2f}  {result.label:<7}  {missing}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="talentmatch")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="check the settings, keys and embedding model")
    rank_parser = commands.add_parser("rank", help="rank a folder of resumes for one job")
    rank_parser.add_argument("--jd", type=Path, required=True, help="job description, a text file")
    rank_parser.add_argument("--resumes", type=Path, required=True, help="folder of PDF and DOCX")
    arguments = parser.parse_args(argv)
    # The Windows console may lack a character that a model or a resume uses.
    sys.stdout.reconfigure(errors="replace")
    if arguments.command == "doctor":
        return doctor()
    try:
        return rank(arguments.jd, arguments.resumes, get_llm(), get_embedder())
    except SettingsError as error:
        print(error)
        return 1
