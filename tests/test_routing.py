import subprocess
import sys

import pytest

from talentmatch.ui.routing import home_page, resolve_page


@pytest.mark.parametrize(
    ("role", "page"), [(None, "login"), ("candidate", "candidate"), ("recruiter", "recruiter")]
)
def test_sidebar_lists_only_the_visitors_own_page(role: str | None, page: str) -> None:
    assert home_page(role) == page


@pytest.mark.parametrize(
    ("role", "requested", "opened"),
    [
        (None, "login", "login"),
        (None, "candidate", "login"),
        (None, "recruiter", "login"),
        ("candidate", "login", "candidate"),
        ("candidate", "candidate", "candidate"),
        ("candidate", "recruiter", "recruiter"),
        ("recruiter", "login", "recruiter"),
        ("recruiter", "recruiter", "recruiter"),
        ("recruiter", "candidate", "candidate"),
    ],
)
def test_which_page_opens(role: str | None, requested: str, opened: str) -> None:
    assert resolve_page(role, requested) == opened


def test_routing_does_not_need_streamlit() -> None:
    code = "import sys, talentmatch.ui.routing; sys.exit('streamlit' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], timeout=60).returncode == 0
