"""The signed-in user's Supabase client: one per browser session, never shared.

`state` is `st.session_state` in the app and a plain dict in tests, so this module does not
import Streamlit.
"""

import logging
from collections.abc import MutableMapping
from dataclasses import dataclass
from typing import Any, Literal, get_args

import httpx
from supabase import AuthApiError as SupabaseAuthApiError
from supabase import AuthError as SupabaseAuthError
from supabase import (
    AuthInvalidCredentialsError,
    AuthSessionMissingError,
    Client,
    ClientOptions,
    PostgrestAPIError,
    create_client,
)

from talentmatch.config import get_settings

logger = logging.getLogger(__name__)

Role = Literal["recruiter", "candidate"]
State = MutableMapping[str, Any]

CLIENT_KEY = "_talentmatch_client"
USER_KEY = "_talentmatch_user"
TIMEOUT_SECONDS = 20

EMAIL_TAKEN_CODES = ("user_already_exists", "email_exists")
QUERY_ERRORS = (PostgrestAPIError, httpx.HTTPError)


class DataError(Exception):
    """A read or write failed. The message is plain and safe to show to a visitor."""


class AuthError(Exception):
    """Login or sign-up failed. The message is plain and safe to show to a visitor."""

    plain_message = "Something went wrong with your account. Check your details and try again."

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.plain_message)


class InvalidCredentials(AuthError):
    plain_message = "Wrong email or password."


class EmailTaken(AuthError):
    plain_message = "This email is already registered. Log in instead."


class WeakPassword(AuthError):
    plain_message = "This password is too weak. Use a longer one that is harder to guess."


@dataclass(frozen=True)
class SessionUser:
    id: str
    email: str
    role: Role
    full_name: str


def check_role(role: str) -> None:
    """Refuse unknown roles, because the database would silently turn them into `candidate`."""
    if role not in get_args(Role):
        raise ValueError(f"role must be one of {', '.join(get_args(Role))}")


def get_user_client(state: State) -> Client:
    """Return this browser session's client, creating it on first use."""
    if CLIENT_KEY not in state:
        settings = get_settings()
        state[CLIENT_KEY] = create_client(
            settings.supabase_url,
            settings.supabase_anon_key.get_secret_value(),
            # Auto-refresh keeps a timer thread per visitor alive after the tab is closed.
            # `current_user` refreshes the session on demand instead.
            ClientOptions(auto_refresh_token=False, postgrest_client_timeout=TIMEOUT_SECONDS),
        )
    return state[CLIENT_KEY]


def sign_up(state: State, email: str, password: str, full_name: str, role: Role) -> SessionUser:
    """Create an account and log in. A database trigger creates the `profiles` row."""
    check_role(role)
    client = get_user_client(state)
    state.pop(USER_KEY, None)
    try:
        response = client.auth.sign_up(
            {
                "email": email,
                "password": password,
                "options": {"data": {"role": role, "full_name": full_name}},
            }
        )
    except SupabaseAuthError as error:
        raise _translate(error) from error
    if response.session is None:
        raise AuthError("Check your inbox to confirm your email, then log in.")
    return _remember_user(state, client, response.session.user)


def sign_in(state: State, email: str, password: str) -> SessionUser:
    client = get_user_client(state)
    state.pop(USER_KEY, None)
    try:
        response = client.auth.sign_in_with_password({"email": email, "password": password})
    except SupabaseAuthError as error:
        raise _translate(error) from error
    if response.session is None:
        raise AuthError()
    return _remember_user(state, client, response.session.user)


def sign_out(state: State) -> None:
    """Forget the user here even if Supabase cannot be reached."""
    client = state.pop(CLIENT_KEY, None)
    state.pop(USER_KEY, None)
    if client is None:
        return
    try:
        # The default scope would log this account out on every other device too.
        client.auth.sign_out({"scope": "local"})
    except SupabaseAuthError as error:
        logger.warning("Supabase sign-out failed: %s", error.message)


def current_user(state: State) -> SessionUser | None:
    """Return the logged-in user, refreshing an expired session, or None."""
    client = state.get(CLIENT_KEY)
    if client is None:
        return None
    try:
        session = client.auth.get_session()
    except SupabaseAuthError as error:
        if not _session_is_over(error):
            raise _translate(error) from error
        session = None
    if session is None:
        state.pop(CLIENT_KEY, None)
        state.pop(USER_KEY, None)
        return None
    return state.get(USER_KEY) or _remember_user(state, client, session.user)


def fetch_profile(client: Client, user_id: str, email: str) -> SessionUser | None:
    """Read one `profiles` row. Raises one of QUERY_ERRORS if the query fails."""
    response = (
        client.table("profiles").select("role, full_name").eq("id", user_id).limit(1).execute()
    )
    if not response.data:
        return None
    row = response.data[0]
    return SessionUser(id=user_id, email=email, role=row["role"], full_name=row["full_name"])


def _remember_user(state: State, client: Client, auth_user: Any) -> SessionUser:
    try:
        user = fetch_profile(client, auth_user.id, auth_user.email or "")
    except QUERY_ERRORS as error:
        logger.warning("Could not read the profile: %s", error)
        raise AuthError("We could not load your profile. Try again in a minute.") from error
    if user is None:
        logger.warning("User %s has no profiles row", auth_user.id)
        raise AuthError("Your account has no profile. Please contact support.")
    state[USER_KEY] = user
    return user


def _session_is_over(error: SupabaseAuthError) -> bool:
    """True if Supabase refused the session, False for outages and rate limits."""
    if isinstance(error, AuthSessionMissingError):
        return True
    return isinstance(error, SupabaseAuthApiError) and error.status in (400, 401, 403, 404)


def _translate(error: SupabaseAuthError) -> AuthError:
    logger.warning("Supabase auth error (%s): %s", error.code, error.message)
    if isinstance(error, AuthInvalidCredentialsError) or error.code == "invalid_credentials":
        return InvalidCredentials()
    if error.code in EMAIL_TAKEN_CODES:
        return EmailTaken()
    if error.code == "weak_password":
        return WeakPassword()
    return AuthError()
