"""Login guards and the account box, shared by all pages."""

from typing import NoReturn

import streamlit as st
from streamlit.errors import StreamlitPageNotFoundError

from talentmatch.db.client import AuthError, Role, SessionUser, current_user, sign_out


def session_user() -> SessionUser | None:
    """Return the logged-in user, or stop the page with a retry button during an outage."""
    try:
        return current_user(st.session_state)
    except AuthError as error:
        st.error(str(error))
        if st.button("Try again"):
            st.rerun()
        st.stop()


def go_to_login() -> NoReturn:
    """Hand over to Home.py, which shows the login page to logged-out visitors.

    A freshly started server runs files in `pages/` without Home.py until Home.py has run
    once. Only then is "Home.py" a page to switch to; later it runs first on every rerun.
    """
    try:
        st.switch_page("Home.py")
    except StreamlitPageNotFoundError:
        st.rerun()


def require_login() -> SessionUser:
    user = session_user()
    if user is None:
        go_to_login()
    return user


def require_role(role: Role) -> SessionUser:
    """Return the user if they have this role, or stop the page with an explanation."""
    user = require_login()
    if user.role != role:
        st.error(f"This page is for {role}s only. You are logged in as a {user.role}.")
        if st.button("Go to my dashboard", type="primary"):
            st.switch_page(f"pages/{user.role}.py")
        st.stop()
    return user


def sidebar_account() -> None:
    user = require_login()
    with st.sidebar:
        # st.text, because the name is typed by the user and must not be read as Markdown.
        st.text(user.full_name or user.email)
        st.caption(user.role.capitalize())
        if st.button("Log out", width="stretch"):
            sign_out(st.session_state)
            st.rerun()
