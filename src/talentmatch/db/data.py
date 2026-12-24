"""The only module pages use for data.

Every query runs as the signed-in user, so row-level security applies. The role checks here
come on top of it, not instead of it.
"""

import logging
from dataclasses import replace

from talentmatch.db.client import (
    QUERY_ERRORS,
    USER_KEY,
    Role,
    SessionUser,
    State,
    current_user,
    fetch_profile,
    get_user_client,
)

logger = logging.getLogger(__name__)


class DataError(Exception):
    """A read or write failed. The message is plain and safe to show to a visitor."""


class Data:
    """Data access for the user logged in to this browser session."""

    def __init__(self, state: State) -> None:
        user = current_user(state)
        if user is None:
            raise PermissionError("Please log in first.")
        self.user = user
        self._state = state
        self._client = get_user_client(state)

    def require_role(self, role: Role) -> None:
        if self.user.role != role:
            raise PermissionError(
                f"Only a {role} can do this. You are logged in as a {self.user.role}."
            )

    def profile(self) -> SessionUser:
        """Read the user's own profile fresh from the database."""
        try:
            profile = fetch_profile(self._client, self.user.id, self.user.email)
        except QUERY_ERRORS as error:
            logger.warning("Could not read the profile: %s", error)
            raise DataError("We could not load your profile. Try again in a minute.") from error
        if profile is None:
            raise DataError("Your profile was not found.")
        return profile

    def update_full_name(self, name: str) -> SessionUser:
        full_name = name.strip()
        if not full_name:
            raise ValueError("Please enter your name.")
        try:
            response = (
                self._client.table("profiles")
                .update({"full_name": full_name})
                .eq("id", self.user.id)
                .execute()
            )
        except QUERY_ERRORS as error:
            logger.warning("Could not update the name: %s", error)
            raise DataError("We could not save your name. Try again in a minute.") from error
        # Row-level security hides a refused update as "no rows changed".
        if not response.data:
            raise DataError("We could not save your name.")
        self.user = replace(self.user, full_name=full_name)
        self._state[USER_KEY] = self.user
        return self.user
