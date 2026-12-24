"""Entry point: log in or sign up, then go to the dashboard for the user's role."""

import streamlit as st

from talentmatch.db.client import AuthError, sign_in, sign_up
from talentmatch.logs import setup_logging
from talentmatch.ui.auth import session_user
from talentmatch.ui.routing import PageName, home_page, resolve_page
from talentmatch.ui.theme import apply_theme

setup_logging()

MIN_PASSWORD_LENGTH = 8
ROLE_DESCRIPTIONS = {
    "recruiter": "Post a job and see the best-fitting candidates.",
    "candidate": "Upload your CV and see which open jobs fit you.",
}


def sign_up_problem(
    full_name: str, email: str, password: str, confirmation: str, role: str | None
) -> str | None:
    """Return what the visitor must fix before we contact Supabase, or None."""
    if not full_name or not email:
        return "Please enter your name and email."
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use a password with at least {MIN_PASSWORD_LENGTH} characters."
    if password != confirmation:
        return "The two passwords do not match."
    if role is None:
        return "Please choose Recruiter or Candidate."
    return None


def log_in_form() -> None:
    with st.form("log_in"):
        email = st.text_input("Email", key="log_in_email").strip()
        password = st.text_input("Password", type="password", key="log_in_password")
        submitted = st.form_submit_button("Log in", type="primary")
    if not submitted:
        return
    if not email or not password:
        st.error("Please enter your email and password.")
        return
    try:
        sign_in(st.session_state, email, password)
    except AuthError as error:
        st.error(str(error))
        return
    st.rerun()


def sign_up_form() -> None:
    with st.form("sign_up"):
        full_name = st.text_input("Full name", key="sign_up_name").strip()
        email = st.text_input("Email", key="sign_up_email").strip()
        password = st.text_input(
            "Password",
            type="password",
            key="sign_up_password",
            help=f"At least {MIN_PASSWORD_LENGTH} characters.",
        )
        confirmation = st.text_input(
            "Confirm password", type="password", key="sign_up_confirmation"
        )
        role = st.radio(
            "I am a",
            list(ROLE_DESCRIPTIONS),
            index=None,
            format_func=str.capitalize,
            captions=list(ROLE_DESCRIPTIONS.values()),
            key="sign_up_role",
        )
        submitted = st.form_submit_button("Create account", type="primary")
    if not submitted:
        return
    problem = sign_up_problem(full_name, email, password, confirmation, role)
    if problem is not None:
        st.error(problem)
        return
    try:
        sign_up(st.session_state, email, password, full_name, role)
    except AuthError as error:
        st.error(str(error))
        return
    st.rerun()


def login_page() -> None:
    st.title("TalentMatch")
    st.write("Resume and job matching that shows its reasons.")
    log_in_tab, sign_up_tab = st.tabs(["Log in", "Sign up"])
    with log_in_tab:
        log_in_form()
    with sign_up_tab:
        sign_up_form()
    st.caption("For your security, refreshing the page signs you out.")


def main() -> None:
    st.set_page_config(page_title="TalentMatch")
    apply_theme()
    user = session_user()
    role = user.role if user else None

    # Every page is registered so that a blocked one can explain itself, but only the
    # visitor's own page is listed in the sidebar.
    listed = home_page(role)
    pages: dict[PageName, st.Page] = {
        name: st.Page(
            source,
            title=title,
            url_path=name,
            default=name == "login",
            visibility="visible" if name == listed else "hidden",
        )
        for name, source, title in (
            ("login", login_page, "Login"),
            ("candidate", "pages/candidate.py", "Candidate dashboard"),
            ("recruiter", "pages/recruiter.py", "Recruiter dashboard"),
        )
    }
    selected = st.navigation(list(pages.values()))
    requested = next(name for name, page in pages.items() if page is selected)
    target = resolve_page(role, requested)
    if target != requested:
        st.switch_page(pages[target])
    selected.run()


main()
