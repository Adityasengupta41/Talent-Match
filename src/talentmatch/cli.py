"""Command line entry point: `talentmatch doctor`, `rank`, `evaluate`, `warmup` and `smoke`."""

import argparse
import hashlib
import math
import re
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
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
from talentmatch.core.health import HEALTH_VERSION, health_report
from talentmatch.core.llm import LLM, ReviewedMatch, get_llm, write_verdicts
from talentmatch.core.models import (
    CandidateProfile,
    HealthReport,
    JobRubric,
    MatchResult,
    Weights,
)
from talentmatch.core.parsing import ParseFailed, parse_job, parse_resume
from talentmatch.core.pipeline import TOP_VERDICTS
from talentmatch.core.scoring import SCORING_VERSION, score
from talentmatch.db.admin import RESUME_BUCKET, AdminRepo, get_admin_repo
from talentmatch.logs import setup_logging

TIMEOUT_SECONDS = 20
# Holds personal details, so it must stay out of git. Delete it after changing a parse prompt.
PARSED_CACHE_DIR = PROJECT_ROOT / ".cache" / "parsed"
SEED_DIR = PROJECT_ROOT / "seed"
EVALUATION_REPORT = PROJECT_ROOT / "docs" / "evaluation.md"
PICKS_PER_JOB = 3
# Render's free plan stops an idle server, and starting it again can take over a minute.
COLD_START_SECONDS = 120
SMOKE_RETRY_SECONDS = 3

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


def warmup(load_model: Callable[[], EmbeddingModel] = load_embedding_model) -> int:
    """Download the embedding model during the build, so that no visitor waits for it."""
    try:
        print(f"OK    Embeddings: {check_embeddings(load_model)}")
    except CHECK_ERRORS as error:
        print(f"FAIL  Embeddings: {type(error).__name__}: {error}")
        return 1
    return 0


def smoke(
    url: str,
    http: httpx.Client,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Wait for a running app to wake up, then check that its page loads."""
    base = url.rstrip("/")
    deadline = clock() + COLD_START_SECONDS
    # The body counts too: while a server wakes up, its host may answer 200 with a waiting page.
    while (problem := _page_problem(http, f"{base}/_stcore/health", "ok")) is not None:
        if clock() + SMOKE_RETRY_SECONDS > deadline:
            print(f"FAIL  Health: {problem}, after waiting {COLD_START_SECONDS} s")
            return 1
        sleep(SMOKE_RETRY_SECONDS)
    print("OK    Health: the server answers")
    problem = _page_problem(http, f"{base}/", '<div id="root">')
    if problem is not None:
        print(f"FAIL  Page: {problem}")
        return 1
    print("OK    Page: the HTML loads")
    return 0


def _page_problem(http: httpx.Client, url: str, expected: str) -> str | None:
    try:
        response = http.get(url)
    except httpx.HTTPError as error:
        return f"{type(error).__name__}: {error}"
    if response.status_code != 200:
        return f"answered {response.status_code}, expected 200"
    return None if expected in response.text else "answered 200, but not with the app's own reply"


def _web_url(text: str) -> str:
    try:
        url = httpx.URL(text)
    except httpx.InvalidURL as error:
        raise argparse.ArgumentTypeError(str(error)) from error
    if url.scheme not in ("http", "https") or not url.host:
        raise argparse.ArgumentTypeError("give the full address, such as https://example.com")
    return text


def rank(
    jd: Path, folder: Path, llm: LLM, embedder: Embedder, cache_dir: Path = PARSED_CACHE_DIR
) -> int:
    """Print the resumes in a folder ranked for one job. Never touches Supabase."""
    files = _resume_files(folder)
    if not files:
        print(f"No PDF or DOCX files found in {folder}")
        return 1
    try:
        rubric = _cached_rubric(jd, llm, cache_dir)
    except (OSError, UnicodeDecodeError, ParseFailed) as error:
        print(f"Could not read {jd}: {error}")
        return 1

    results: dict[str, MatchResult] = {}
    reports: dict[str, HealthReport] = {}
    failed = []
    for number, path in enumerate(files, start=1):
        print(f"Reading {number} of {len(files)}: {path.name}", flush=True)
        try:
            profile, reports[path.name] = _cached_profile(path, llm, cache_dir)
        except (OSError, ExtractError, ParseFailed) as error:
            failed.append(f"{path.name}: {error}")
            continue
        results[path.name] = score(profile, rubric, Weights(), embedder)

    ranking = _best_first(results)
    print(f"\n{rubric.title}\n")
    _print_table(ranking)
    _print_flags(ranking, reports)
    top = {name: ReviewedMatch(result, reports[name]) for name, result in ranking[:TOP_VERDICTS]}
    for place, (name, verdict) in enumerate(write_verdicts(rubric, top, llm).items(), start=1):
        print(f"\n{place}. {name}\n   {verdict}")
    print(f"\nLLM calls: {llm.requests_sent}")
    if failed:
        print("\n".join(["", f"NOT RANKED, {len(failed)} files could not be read:", *failed]))
    return 1 if failed else 0


def _resume_files(folder: Path) -> list[Path]:
    # Word keeps a hidden "~$name.docx" next to every open document.
    return [
        path
        for path in (sorted(folder.iterdir()) if folder.is_dir() else [])
        if path.suffix.lower() in (".pdf", ".docx") and not path.name.startswith("~$")
    ]


def _best_first(results: Mapping[str, MatchResult]) -> list[tuple[str, MatchResult]]:
    return sorted(results.items(), key=lambda item: (-item[1].score, item[0]))


def _cached_rubric(jd: Path, llm: LLM, cache_dir: Path) -> JobRubric:
    text = jd.read_text(encoding="utf-8-sig")  # Notepad may add a marker
    return _cached(_rubric_path(text, cache_dir), JobRubric, lambda: parse_job(text, llm))


def _rubric_path(text: str, cache_dir: Path) -> Path:
    # In its own folder, so that everything directly in the cache is a resume.
    return cache_dir / "jobs" / f"{hashlib.sha256(text.encode()).hexdigest()}.json"


def _cached_profile(
    resume: Path, llm: LLM, cache_dir: Path
) -> tuple[CandidateProfile, HealthReport]:
    data = resume.read_bytes()
    extracted = extract_text(data, resume.name)
    path = cache_dir / f"{extracted.sha256}.json"
    profile = _cached(path, CandidateProfile, lambda: parse_resume(extracted.text, llm))
    return profile, health_report(data, extracted.inspection, profile)


def _cached[Model: BaseModel](path: Path, model: type[Model], parse: Callable[[], Model]) -> Model:
    saved = _load(path, model)
    if saved is not None:
        return saved
    parsed = parse()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(parsed.model_dump_json(indent=2), encoding="utf-8")
    return parsed


def saved_rubric(text: str, cache_dir: Path = PARSED_CACHE_DIR) -> JobRubric | None:
    """Return the saved parse of a job description, or None. Never asks the model."""
    return _load(_rubric_path(text, cache_dir), JobRubric)


def saved_profile(file_hash: str, cache_dir: Path = PARSED_CACHE_DIR) -> CandidateProfile | None:
    """Return the saved parse of the resume file with this hash, or None. Never asks the model."""
    return _load(cache_dir / f"{file_hash}.json", CandidateProfile)


def _load[Model: BaseModel](path: Path, model: type[Model]) -> Model | None:
    try:
        return model.model_validate_json(path.read_bytes())
    except (FileNotFoundError, ValidationError):
        return None


class EvaluationError(Exception):
    """The evaluation cannot run. The message says what is missing."""


@dataclass(frozen=True)
class JobEvaluation:
    """One job's ranking next to the picks of the answer key, best first."""

    job: str
    picks: list[str]
    ranking: list[tuple[str, MatchResult]]

    @property
    def names(self) -> list[str]:
        return [name for name, _ in self.ranking]


def overlap_at_3(picks: Sequence[str], ranking: Sequence[str]) -> int:
    return len(set(picks) & set(ranking[:3]))


def hit_at_5(picks: Sequence[str], ranking: Sequence[str]) -> bool:
    return picks[0] in ranking[:5]


def ndcg_at_5(picks: Sequence[str], ranking: Sequence[str]) -> float:
    """The picks are worth 3, 2 and 1. A place further down the ranking is worth less."""
    worth = {name: PICKS_PER_JOB - place for place, name in enumerate(picks)}

    def gain(names: Sequence[str]) -> float:
        return sum(worth.get(name, 0) / math.log2(i + 2) for i, name in enumerate(names[:5]))

    return gain(ranking) / gain(picks)


def biggest_loss(result: MatchResult, weights: Weights) -> str:
    """Name what cost the most points out of 100, with the points."""
    parts = result.components
    weighted = (
        weights.skills * parts.skills
        + weights.experience * parts.experience
        + weights.education * parts.education
    )
    losses = {
        "skills": weights.skills * (1 - parts.skills),
        "experience": weights.experience * (1 - parts.experience),
        "education": weights.education * (1 - parts.education),
        "must-have penalty": weighted * (1 - result.must_have_multiplier),
    }
    name = max(losses, key=losses.__getitem__)
    return f"{name} (-{100 * losses[name]:.1f} points)"


def read_expected(path: Path, jobs: Sequence[str], resumes: Sequence[str]) -> dict[str, list[str]]:
    """Read the picks for each job. Raises EvaluationError unless every job has 3 real files."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise EvaluationError(f"{path} is missing. Write your own top 3 per job there.") from None
    expected: dict[str, list[str]] = {}
    for section in re.split(r"^## +", text, flags=re.MULTILINE)[1:]:
        title, _, body = section.partition("\n")
        if title.strip() in jobs:
            expected[title.strip()] = re.findall(r"^\d+\. +(\S+)\s*$", body, flags=re.MULTILINE)
    for job in jobs:
        picks = expected.get(job, [])
        if len(picks) != PICKS_PER_JOB or len(set(picks)) != PICKS_PER_JOB:
            raise EvaluationError(f"{path} must name {PICKS_PER_JOB} different resumes for {job}")
        unknown = [name for name in picks if name not in resumes]
        if unknown:
            raise EvaluationError(f"{path} names files that do not exist: {', '.join(unknown)}")
    return expected


def evaluate(
    embedder: Embedder,
    seed_dir: Path = SEED_DIR,
    cache_dir: Path = PARSED_CACHE_DIR,
    report: Path = EVALUATION_REPORT,
) -> int:
    """Compare the rankings with the answer key. Uses saved parses only, so it costs no quota."""
    jds = sorted((seed_dir / "jds").glob("*.txt"))
    resumes = _resume_files(seed_dir / "resumes")
    try:
        if not jds or not resumes:
            raise EvaluationError(f"{seed_dir} needs job descriptions and resumes")
        expected = read_expected(
            seed_dir / "expected.md", [jd.name for jd in jds], [path.name for path in resumes]
        )
        rubrics, profiles = _saved_parses(jds, resumes, cache_dir)
    except EvaluationError as error:
        print(error)
        return 1

    weights = Weights()
    evaluations = []
    for job, rubric in rubrics.items():
        results = {name: score(p, rubric, weights, embedder) for name, p in profiles.items()}
        evaluations.append(JobEvaluation(job, expected[job], _best_first(results)))
    tables = _evaluation_tables(evaluations, weights)
    print(tables)
    read_on = [profile.read_on for profile in profiles.values()]
    text = _evaluation_report(tables, len(profiles), min(read_on), max(read_on))
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(text, encoding="utf-8")
    print(f"\nWritten to {report}")
    return 0


def _saved_parses(
    jds: Sequence[Path], resumes: Sequence[Path], cache_dir: Path
) -> tuple[dict[str, JobRubric], dict[str, CandidateProfile]]:
    rubrics = {jd.name: saved_rubric(jd.read_text(encoding="utf-8-sig"), cache_dir) for jd in jds}
    profiles = {
        path.name: saved_profile(hashlib.sha256(path.read_bytes()).hexdigest(), cache_dir)
        for path in resumes
    }
    missing = [name for name, parsed in (rubrics | profiles).items() if parsed is None]
    if missing:
        raise EvaluationError(
            f"No saved parse for {', '.join(missing)}. Run `talentmatch rank` on them first."
        )
    return rubrics, profiles


def lucky_picks(picks: Sequence[str], ranking: Sequence[tuple[str, MatchResult]]) -> list[str]:
    """Name the picks in the top 3 that share their score with a file just outside it.

    Equal scores are listed by file name, so another name could have cost the pick its place.
    """
    outside = {result.score for _, result in ranking[3:]}
    return [name for name, result in ranking[:3] if name in picks and result.score in outside]


def _tie_note(evaluations: Sequence[JobEvaluation]) -> str:
    lucky = [
        f"{name} ({item.job})"
        for item in evaluations
        for name in lucky_picks(item.picks, item.ranking)
    ]
    if not lucky:
        return "No pick owes its place in the top 3 to a tie."
    found = sum(overlap_at_3(item.picks, item.names) for item in evaluations)
    return (
        f"**Ties:** {len(lucky)} of these {found} picks share their score with a resume just "
        f"outside the top 3: {', '.join(lucky)}. Equal scores are listed by file name, so with "
        f"other names the overall overlap@3 could be as low as {found - len(lucky)}."
    )


def _evaluation_tables(evaluations: Sequence[JobEvaluation], weights: Weights) -> str:
    lines = ["| Job | overlap@3 | hit@5 | NDCG@5 |", "|---|---|---|---|"]
    overlaps, hits, ndcgs = [], [], []
    for item in evaluations:
        overlaps.append(overlap_at_3(item.picks, item.names))
        hits.append(hit_at_5(item.picks, item.names))
        ndcgs.append(ndcg_at_5(item.picks, item.names))
        lines.append(
            f"| {item.job} | {overlaps[-1]} of {PICKS_PER_JOB} | "
            f"{'yes' if hits[-1] else 'no'} | {ndcgs[-1]:.3f} |"
        )
    count = len(evaluations)
    lines += [
        f"| **Overall** | {sum(overlaps)} of {PICKS_PER_JOB * count} | {sum(hits)} of {count} | "
        f"{sum(ndcgs) / count:.3f} (mean) |",
        "",
        _tie_note(evaluations),
        "",
        "Top 5 of the system, with the place in the answer key in brackets:",
        "",
        "| Job | 1 | 2 | 3 | 4 | 5 |",
        "|---|---|---|---|---|---|",
    ]
    for item in evaluations:
        cells = [
            f"{name} {result.score:.2f}"
            + (f" (#{item.picks.index(name) + 1})" if name in item.picks else "")
            for name, result in item.ranking[:5]
        ]
        lines.append(f"| {' | '.join([item.job, *cells, *['-'] * (5 - len(cells))])} |")
    lines += [
        "",
        "Picks that the system ranked outside its top 3:",
        "",
        "| Job | Pick | System rank | Score | Biggest loss | Missing must-haves |",
        "|---|---|---|---|---|---|",
    ]
    misses = [
        f"| {item.job} | {name} (#{item.picks.index(name) + 1}) | {rank} | {result.score:.2f} | "
        f"{biggest_loss(result, weights)} | {', '.join(result.missing_must_have) or '-'} |"
        for item in evaluations
        for rank, (name, result) in enumerate(item.ranking, start=1)
        if rank > 3 and name in item.picks
    ]
    return "\n".join(lines + (misses or ["| - | none | - | - | - | - |"]))


def _evaluation_report(tables: str, resumes: int, first_read: date, last_read: date) -> str:
    read = f"{first_read}" if first_read == last_read else f"{first_read} to {last_read}"
    return f"""# Evaluation against the expected rankings

Written by `talentmatch evaluate`. Do not edit by hand: the next run replaces it.

- Date: {date.today()}
- `SCORING_VERSION`: {SCORING_VERSION}
- `HEALTH_VERSION`: {HEALTH_VERSION}. Health reports never change a score
- Resumes: {resumes}, parsed on {read}

## How the numbers are computed

- **overlap@3** counts how many of the answer key's top 3 are in the system's top 3. Their order
  does not matter.
- **hit@5** says whether the answer key's first pick is in the system's top 5. It looks at that one
  pick only.
- **NDCG@5** gives the key's picks a worth of 3, 2 and 1, divides each by log2(place + 1) of the
  place the system gave it, and adds up its top 5. The sum is divided by that of the ideal order,
  so 1.000 is a perfect ranking and 0.000 means that no pick is in the top 5.
- **Biggest loss** compares the points lost out of 100 to skills, experience, education and the
  penalty for must-haves that are missing or only similar. It names the largest of the four.

## Results

{tables}

## What this does and doesn't show

This is a small set of hand-made, fictional resumes. The answer key (`seed/expected.md`) was
prepared by the same assistant that wrote those resumes and was then reviewed by the project's
owner, so this is a sanity check, not independent proof. It can show that a change broke something
obvious. It cannot show that the scores are fair or accurate for real people, and with three jobs a
single candidate moves every number a lot.

A stronger evaluation would use real resumes, with their owners' consent, for real openings in
several fields. Several recruiters who did not build the system would rank them without seeing its
scores, and their agreement with each other would show how close to them any system can get.
"""


def _print_table(ranking: Sequence[tuple[str, MatchResult]]) -> None:
    width = max([len("File"), *(len(name) for name, _ in ranking)])
    print(f"{'#':>2}  {'File':<{width}}  {'Score':>6}  {'Label':<7}  Missing must-haves")
    for place, (name, result) in enumerate(ranking, start=1):
        missing = ", ".join(result.missing_must_have) or "-"
        print(f"{place:>2}  {name:<{width}}  {result.score:>6.2f}  {result.label:<7}  {missing}")


def _print_flags(
    ranking: Sequence[tuple[str, MatchResult]], reports: Mapping[str, HealthReport]
) -> None:
    """Print what the health checks found, for the files where they found something."""
    print("\nHealth checks")
    for place, (name, _) in enumerate(ranking, start=1):
        report = reports[name]
        found = [check.title for check in report.checks if check.status != "ok"]
        if found:
            print(f"{place:>2}  {name}: parse confidence {report.parse_confidence}")
            print("".join(f"      - {title}\n" for title in found), end="")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="talentmatch")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="check the settings, keys and embedding model")
    rank_parser = commands.add_parser("rank", help="rank a folder of resumes for one job")
    rank_parser.add_argument("--jd", type=Path, required=True, help="job description, a text file")
    rank_parser.add_argument("--resumes", type=Path, required=True, help="folder of PDF and DOCX")
    commands.add_parser("evaluate", help="compare the sample rankings with seed/expected.md")
    commands.add_parser("warmup", help="download the embedding model")
    smoke_parser = commands.add_parser("smoke", help="check that a running app answers")
    smoke_parser.add_argument("url", type=_web_url, help="such as http://localhost:8501")
    arguments = parser.parse_args(argv)
    setup_logging()
    # The Windows console may lack a character that a model or a resume uses.
    sys.stdout.reconfigure(errors="replace")
    if arguments.command == "doctor":
        return doctor()
    if arguments.command == "warmup":
        return warmup()
    if arguments.command == "smoke":
        with httpx.Client(timeout=TIMEOUT_SECONDS, follow_redirects=True) as http:
            return smoke(arguments.url, http)
    if arguments.command == "evaluate":
        return evaluate(get_embedder())
    try:
        return rank(arguments.jd, arguments.resumes, get_llm(), get_embedder())
    except SettingsError as error:
        print(error)
        return 1
