"""Which page a visitor may see. Pure decisions, so this module does not import Streamlit."""

from typing import Literal

from talentmatch.db.client import Role

PageName = Literal["login", "candidate", "recruiter"]


def home_page(role: Role | None) -> PageName:
    """The one page listed in the sidebar for this visitor. `None` means logged out."""
    return role or "login"


def resolve_page(role: Role | None, requested: PageName) -> PageName:
    """Decide which page to open when a visitor asks for `requested`.

    The other role's dashboard is not redirected: that page explains why it is blocked.
    """
    if role is None or requested == "login":
        return home_page(role)
    return requested
