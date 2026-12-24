"""Create the two demo accounts. Running it again changes nothing.

Run from the project folder:  uv run python seed/create_demo_users.py
"""

import sys

from supabase import AuthError

from talentmatch.config import Settings, SettingsError, get_settings
from talentmatch.db.admin import AdminRepo, get_admin_repo


def create_demo_users(settings: Settings, repo: AdminRepo) -> None:
    recruiter_password = settings.demo_recruiter_password
    candidate_password = settings.demo_candidate_password
    missing = [
        name
        for name, value in (
            ("DEMO_RECRUITER_PASSWORD", recruiter_password),
            ("DEMO_CANDIDATE_PASSWORD", candidate_password),
        )
        if value is None
    ]
    if missing:
        raise SettingsError(f"Add these to .env first: {', '.join(missing)}")

    for email, password, role, full_name in (
        ("demo-recruiter@talentmatch.dev", recruiter_password, "recruiter", "Demo Recruiter"),
        ("demo-candidate@talentmatch.dev", candidate_password, "candidate", "Demo Candidate"),
    ):
        created = repo.create_user(email, password.get_secret_value(), role, full_name)
        print(f"{email}: {'created' if created else 'already exists, left unchanged'}")


def main() -> int:
    try:
        create_demo_users(get_settings(), get_admin_repo())
    except SettingsError as error:
        print(error)
        return 1
    except AuthError as error:
        print(f"Supabase refused the request: {error.message}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
