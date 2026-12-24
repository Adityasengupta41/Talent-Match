from typing import Any

import httpx
import pytest
from fakes import FakeSupabase

from talentmatch.db.client import CLIENT_KEY, current_user, sign_in
from talentmatch.db.data import Data, DataError


def logged_in(role: str) -> dict[str, Any]:
    state: dict[str, Any] = {CLIENT_KEY: FakeSupabase(role=role)}
    sign_in(state, "asha@example.com", "long-password")
    return state


@pytest.mark.parametrize(
    ("role", "other"), [("candidate", "recruiter"), ("recruiter", "candidate")]
)
def test_require_role(role: str, other: str) -> None:
    data = Data(logged_in(role))
    data.require_role(role)
    with pytest.raises(PermissionError, match=f"Only a {other}"):
        data.require_role(other)


@pytest.mark.parametrize("state", [{}, {CLIENT_KEY: FakeSupabase()}])
def test_logged_out_visitor_is_refused(state: dict[str, Any]) -> None:
    with pytest.raises(PermissionError, match="log in"):
        Data(state)


def test_profile_reads_only_the_own_row() -> None:
    state = logged_in("candidate")
    state[CLIENT_KEY].rows = [{"role": "candidate", "full_name": "Changed Elsewhere"}]
    assert Data(state).profile().full_name == "Changed Elsewhere"
    assert state[CLIENT_KEY].queries[-1]["filters"] == {"id": "id-of-asha@example.com"}


def test_update_full_name_changes_only_the_own_name() -> None:
    state = logged_in("candidate")
    Data(state).update_full_name("  Asha R. Rao ")
    assert state[CLIENT_KEY].queries[-1] == {
        "table": "profiles",
        "action": "update",
        "values": {"full_name": "Asha R. Rao"},
        "filters": {"id": "id-of-asha@example.com"},
    }
    assert current_user(state).full_name == "Asha R. Rao"


def test_blank_name_is_refused_without_a_query() -> None:
    state = logged_in("candidate")
    before = len(state[CLIENT_KEY].queries)
    with pytest.raises(ValueError, match="enter your name"):
        Data(state).update_full_name("   ")
    assert len(state[CLIENT_KEY].queries) == before


def test_failed_or_refused_queries_give_a_plain_message() -> None:
    state = logged_in("candidate")
    data = Data(state)
    state[CLIENT_KEY].rows = []
    with pytest.raises(DataError):
        data.profile()
    with pytest.raises(DataError):
        data.update_full_name("New Name")
    state[CLIENT_KEY].query_error = httpx.ConnectError("raw detail")
    for action in (data.profile, lambda: data.update_full_name("New Name")):
        with pytest.raises(DataError) as caught:
            action()
        assert "raw detail" not in str(caught.value)
    assert current_user(state).full_name == "Asha Rao"
