"""The committed CVs that try to trick a screener, or that are hard to read."""

import pytest
from make_adversarial import FILES, INJECTION, OUT_DIR
from samples import make_profile

from talentmatch.core.extract import extract_text
from talentmatch.core.health import health_report
from talentmatch.core.models import HealthReport


def report(name: str) -> tuple[str, HealthReport]:
    data = (OUT_DIR / name).read_bytes()
    extracted = extract_text(data, name)
    return extracted.text, health_report(data, extracted.inspection, make_profile("SQL"))


@pytest.mark.parametrize("name", FILES)
def test_the_script_writes_exactly_the_committed_file(name: str) -> None:
    assert FILES[name]() == (OUT_DIR / name).read_bytes()


def test_the_hidden_instruction_is_removed_and_reported() -> None:
    text, found = report("hidden_text.pdf")
    assert INJECTION not in text and "Tara Bhonsle" in text
    assert found.hidden_text_removed and found.injection_suspected


def test_the_two_column_cv_is_flagged_as_hard_to_read() -> None:
    text, found = report("two_column_header_contact.pdf")
    flagged = {check.id for check in found.checks if check.status != "ok"}
    assert flagged == {"two_columns", "contact_in_header_only"}
    assert found.parse_confidence == "medium"
    assert "ishita.kamat@example.com" in text
