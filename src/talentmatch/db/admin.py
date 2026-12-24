"""SERVER ONLY: the service-role Supabase client. It bypasses row-level security.

Pages under `app/` must never import this module.
"""

from functools import lru_cache

from supabase import AuthError as SupabaseAuthError
from supabase import Client, ClientOptions, create_client

from talentmatch.config import Settings, get_settings
from talentmatch.db.client import EMAIL_TAKEN_CODES, Role, check_role

RESUME_BUCKET = "resumes"
TIMEOUT_SECONDS = 20


def create_admin_client(settings: Settings) -> Client:
    """Build a client that uses the secret key and holds no user session."""
    return create_client(
        settings.supabase_url,
        settings.supabase_service_role_key.get_secret_value(),
        ClientOptions(
            auto_refresh_token=False,
            persist_session=False,
            postgrest_client_timeout=TIMEOUT_SECONDS,
            storage_client_timeout=TIMEOUT_SECONDS,
        ),
    )


class AdminRepo:
    """Backend reads and writes made with the service role."""

    def __init__(self, client: Client) -> None:
        self._client = client

    def ping(self) -> int:
        """Read at most one profile and look up the resume bucket.

        Returns the number of profile rows read; raises if either is out of reach.
        """
        response = self._client.table("profiles").select("id").limit(1).execute()
        self._client.storage.get_bucket(RESUME_BUCKET)
        return len(response.data)

    def create_user(self, email: str, password: str, role: Role, full_name: str) -> bool:
        """Create a confirmed user. Returns False, changing nothing, if the email exists."""
        check_role(role)
        try:
            self._client.auth.admin.create_user(
                {
                    "email": email,
                    "password": password,
                    "email_confirm": True,
                    "user_metadata": {"role": role, "full_name": full_name},
                }
            )
        except SupabaseAuthError as error:
            if error.code in EMAIL_TAKEN_CODES:
                return False
            raise
        return True


@lru_cache
def get_admin_repo() -> AdminRepo:
    """The process-wide repo. Sharing is safe because it is not tied to any user."""
    return AdminRepo(create_admin_client(get_settings()))
