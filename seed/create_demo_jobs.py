"""Post the sample job descriptions as the demo recruiter. Running it again posts nothing twice.

Run from the project folder:  uv run python seed/create_demo_jobs.py
"""

import hashlib
import re
import sys
from collections.abc import Callable
from pathlib import Path

from supabase import AuthError

from talentmatch.cli import PARSED_CACHE_DIR
from talentmatch.config import PROJECT_ROOT, SettingsError
from talentmatch.core.llm import get_llm
from talentmatch.core.models import JobRubric
from talentmatch.core.parsing import ParseFailed, parse_job
from talentmatch.db.admin import AdminRepo, get_admin_repo
from talentmatch.db.client import DataError

RECRUITER_EMAIL = "demo-recruiter@talentmatch.dev"
JDS = PROJECT_ROOT / "seed" / "jds"


def create_demo_jobs(repo: AdminRepo, folder: Path, read_rubric: Callable[[str], JobRubric]) -> int:
    """Return the exit code."""
    recruiter_id = repo.user_id(RECRUITER_EMAIL)
    if recruiter_id is None:
        print("The demo recruiter does not exist. Run seed/create_demo_users.py first.")
        return 1
    posted = repo.job_titles(recruiter_id)
    for path in sorted(folder.glob("*.txt")):
        text = path.read_text(encoding="utf-8-sig")
        title = text.strip().splitlines()[0].strip()
        if title in posted:
            print(f"{title}: already posted, skipped")
            continue
        company, location = _field("Company|Hospital", text), _field("Location", text)
        repo.add_job(recruiter_id, title, company, location, text, read_rubric(text))
        print(f"{title}: posted")
    return 0


def cached_rubric(text: str) -> JobRubric:
    """Use the rubric that `talentmatch rank` stored for this text, or ask the model."""
    name = hashlib.sha256(text.encode()).hexdigest()
    path = PARSED_CACHE_DIR / "jobs" / f"{name}.json"
    if path.exists():
        return JobRubric.model_validate_json(path.read_bytes())
    return parse_job(text, get_llm())


def _field(names: str, text: str) -> str:
    """Read a line such as "Company: Kredible Finance (fictional)", without the brackets."""
    line = re.search(rf"^(?:{names}):\s*([^(\n]+)", text, re.MULTILINE)
    return line[1].strip() if line else ""


def main() -> int:
    try:
        return create_demo_jobs(get_admin_repo(), JDS, cached_rubric)
    except (SettingsError, ParseFailed, DataError) as error:
        print(error)
    except AuthError as error:
        print(f"Supabase refused the request: {error.message}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
