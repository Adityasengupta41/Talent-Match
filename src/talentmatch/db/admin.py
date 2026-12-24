"""SERVER ONLY: the service-role Supabase client. It bypasses row-level security.

Pages under `app/` must never import this module.
"""

from supabase import Client, ClientOptions, create_client

from talentmatch.config import Settings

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
