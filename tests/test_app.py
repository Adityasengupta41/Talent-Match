"""Runs the real pages in Streamlit's AppTest with a fake Supabase client."""

from types import SimpleNamespace
from typing import Any

import pytest
import streamlit as st
from fakes import FakeSupabase
from pydantic import SecretStr
from streamlit.runtime.pages_manager import PagesManager
from streamlit.testing.v1 import AppTest
from supabase import AuthApiError, AuthRetryableError

from talentmatch.config import PROJECT_ROOT
from talentmatch.db import client as db
from talentmatch.db.client import CLIENT_KEY

HOME = PROJECT_ROOT / "app" / "Home.py"
OTHER = {"candidate": "recruiter", "recruiter": "candidate"}


@pytest.fixture(autouse=True)
def no_real_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pages must get the fake even when they build a new client, and never read .env."""
    settings = SimpleNamespace(
        supabase_url="https://example.supabase.co", supabase_anon_key=SecretStr("anon-value")
    )
    monkeypatch.setattr(db, "get_settings", lambda: settings)
    monkeypatch.setattr(db, "create_client", lambda *args: FakeSupabase.current)


@pytest.fixture(autouse=True, params=["fresh server", "running server"])
def server_state(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Until Home.py has run once, a server opens files in `pages/` without it.

    AppTest starts every run in that fresh state, so the running state is forced here.
    """
    if request.param == "running server":
        monkeypatch.setattr(PagesManager, "is_pages_directory_enabled", False)


def open_app(fake: FakeSupabase) -> AppTest:
    FakeSupabase.current = fake
    app = AppTest.from_file(HOME, default_timeout=20)
    app.session_state[CLIENT_KEY] = fake
    return app.run()


def logged_in(role: str) -> AppTest:
    fake = FakeSupabase(role=role)
    fake.auth.sign_in_with_password({"email": "asha@example.com"})
    return open_app(fake)


def click(app: AppTest, label: str) -> AppTest:
    return next(button for button in app.button if button.label == label).click().run()


def fill_sign_up(app: AppTest, **changes: Any) -> AppTest:
    values = {
        "name": "Asha Rao",
        "email": "asha@example.com",
        "password": "long-password",
        "confirmation": "long-password",
        "role": "candidate",
    } | changes
    for field in ("name", "email", "password", "confirmation"):
        app.text_input(key=f"sign_up_{field}").input(values[field])
    app.radio(key="sign_up_role").set_value(values["role"])
    return click(app, "Create account")


def assert_dashboard(app: AppTest, role: str) -> None:
    assert not app.exception
    assert [title.value for title in app.title] == [f"{role.capitalize()} dashboard"]
    assert not app.error


def assert_login(app: AppTest) -> None:
    assert not app.exception
    assert [title.value for title in app.title] == ["TalentMatch"]
    assert [tab.label for tab in app.tabs] == ["Log in", "Sign up"]


def test_logged_out_visitor_sees_login_and_the_refresh_note() -> None:
    app = open_app(FakeSupabase())
    assert_login(app)
    assert "For your security, refreshing the page signs you out." in [
        caption.value for caption in app.caption
    ]


@pytest.mark.parametrize("page", ["candidate", "recruiter"])
def test_dashboard_url_without_a_session_goes_to_login(page: str) -> None:
    """A typed URL starts a new session, so this is what a visitor gets after typing one."""
    app = open_app(FakeSupabase())
    assert_login(app.switch_page(f"pages/{page}.py").run())


@pytest.mark.parametrize("role", ["candidate", "recruiter"])
def test_log_in_opens_the_right_dashboard_and_log_out_returns(role: str) -> None:
    app = open_app(FakeSupabase(role=role))
    app.text_input(key="log_in_email").input(" asha@example.com ")
    app.text_input(key="log_in_password").input("long-password")
    click(app, "Log in")
    assert_dashboard(app, role)
    assert app.sidebar.text[0].value == "Asha Rao"
    assert app.sidebar.caption[0].value == role.capitalize()
    click(app, "Log out")
    assert_login(app)
    assert CLIENT_KEY not in app.session_state


@pytest.mark.parametrize(
    ("role", "listed"),
    [
        (None, ["Login"]),
        ("candidate", ["Candidate dashboard"]),
        ("recruiter", ["Recruiter dashboard"]),
    ],
)
def test_sidebar_lists_only_pages_the_visitor_may_use(
    monkeypatch: pytest.MonkeyPatch, role: str | None, listed: list[str]
) -> None:
    seen: list[list[str]] = []
    real_navigation = st.navigation

    def spy(pages: list[Any]) -> Any:
        seen.append([page.title for page in pages if page.visibility == "visible"])
        return real_navigation(pages)

    monkeypatch.setattr(st, "navigation", spy)
    app = logged_in(role) if role else open_app(FakeSupabase())
    assert not app.exception
    assert seen
    assert all(titles == listed for titles in seen)


@pytest.mark.parametrize("role", ["candidate", "recruiter"])
def test_sign_up_goes_straight_to_the_dashboard(role: str) -> None:
    fake = FakeSupabase(role=role)
    app = fill_sign_up(open_app(fake), role=role)
    assert_dashboard(app, role)
    name, body = next(call for call in fake.auth.calls if call[0] == "sign_up")
    assert body["options"]["data"] == {"role": role, "full_name": "Asha Rao"}


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"name": " "}, "name and email"),
        ({"email": ""}, "name and email"),
        ({"password": "seven77", "confirmation": "seven77"}, "at least 8"),
        ({"confirmation": "other-password"}, "do not match"),
        ({"role": None}, "choose Recruiter or Candidate"),
    ],
)
def test_sign_up_mistakes_never_reach_supabase(changes: dict[str, Any], message: str) -> None:
    fake = FakeSupabase()
    app = fill_sign_up(open_app(fake), **changes)
    assert_login(app)
    assert message in app.error[0].value
    assert "sign_up" not in [name for name, _ in fake.auth.calls]


def test_auth_errors_show_the_friendly_message() -> None:
    fake = FakeSupabase()
    app = open_app(fake)

    def refuse(body: dict[str, Any]) -> None:
        raise AuthApiError("raw detail", 422, "user_already_exists")

    fake.auth.sign_up = refuse
    fill_sign_up(app)
    assert_login(app)
    assert [error.value for error in app.error] == [
        "This email is already registered. Log in instead."
    ]


@pytest.mark.parametrize("role", ["candidate", "recruiter"])
def test_other_roles_page_is_blocked_with_a_way_back(role: str) -> None:
    app = logged_in(role)
    assert_dashboard(app, role)
    app.switch_page(f"pages/{OTHER[role]}.py").run()
    assert not app.exception
    assert [error.value for error in app.error] == [
        f"This page is for {OTHER[role]}s only. You are logged in as a {role}."
    ]
    assert not app.title
    assert_dashboard(click(app, "Go to my dashboard"), role)


def test_session_that_ends_on_a_dashboard_goes_to_login() -> None:
    fake = FakeSupabase(role="recruiter")
    fake.auth.sign_in_with_password({"email": "asha@example.com"})
    app = open_app(fake)
    assert_dashboard(app, "recruiter")
    fake.auth.session = None
    assert_login(app.run())


def test_outage_offers_a_retry_instead_of_logging_out() -> None:
    fake = FakeSupabase(role="recruiter")
    fake.auth.sign_in_with_password({"email": "asha@example.com"})
    fake.auth.error = AuthRetryableError("raw detail", 0)
    app = open_app(fake)
    assert not app.exception
    assert not app.title
    assert "raw detail" not in app.error[0].value
    fake.auth.error = None
    assert_dashboard(click(app, "Try again"), "recruiter")
