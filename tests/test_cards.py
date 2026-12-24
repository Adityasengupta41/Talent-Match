import pytest
from samples import INJECTION, flagged_report, make_profile, make_report, stuffed_report

from talentmatch.core.models import Evidence, HealthCheck, Skill
from talentmatch.ui.cards import REVIEW_MANUALLY, health_card, profile_card, review_flags


def test_text_from_a_cv_cannot_add_html() -> None:
    profile = make_profile("<script>", name="<img src=x>", titles=["<b>Boss</b>"])
    html = profile_card(profile)
    assert "<img" not in html and "<b>Boss" not in html and "<script>" not in html
    assert "&lt;script&gt;" in html


def test_the_profile_card_shows_each_skill_with_its_proof() -> None:
    html = profile_card(make_profile("SQL"))
    assert "<summary>SQL</summary>" in html
    assert "“Used SQL daily”<span>Experience</span>" in html


def test_the_health_card_shows_each_problem_with_its_fix() -> None:
    columns = HealthCheck(
        id="two_columns",
        status="warn",
        title="Two columns",
        detail="Side by side.",
        fix="Use one column.",
        samples=[],
    )
    fine = HealthCheck(
        id="no_dates", status="ok", title="Dates found", detail="", fix=None, samples=[]
    )
    report = make_report(checks=[columns, fine], parse_confidence="medium")
    html = health_card(report, make_profile("SQL"))
    for text in ("Parse confidence: medium", "Two columns", "Side by side.", "Use one column."):
        assert text in html
    assert "Dates found" not in html and "Listed, not demonstrated" not in html
    assert "No problems found." in health_card(make_report(), make_profile("SQL"))


def test_the_health_card_names_skills_that_are_only_listed() -> None:
    listed = Skill(name="Excel", evidence=[Evidence(quote="Python, Excel, R", section="skills")])
    profile = make_profile("SQL")
    profile.skills.append(listed)
    _, _, row = health_card(make_report(), profile).partition("Listed, not demonstrated")
    assert "show it in a project or job" in row
    assert "<summary>Excel</summary>" in row and "SQL" not in row


def test_the_health_card_says_hidden_text_was_not_used_and_shows_it() -> None:
    html = health_card(flagged_report(), make_profile("SQL"))
    assert "Your profile and your scores do not use this text" in html
    assert f"“{INJECTION}”" in html


def test_review_flags_show_what_was_found() -> None:
    html = review_flags(flagged_report())
    assert "⚠ Hidden text removed" in html and "⚠ Text aimed at AI screeners" in html
    assert "<details" in html and INJECTION in html
    assert "Parse confidence: high" in html and REVIEW_MANUALLY not in html
    assert REVIEW_MANUALLY in review_flags(make_report(parse_confidence="low"))
    clean = review_flags(make_report())
    assert "⚠" not in clean and "<details" not in clean
    assert review_flags(None) == ""


def test_a_recruiter_is_warned_about_keyword_stuffing() -> None:
    html = review_flags(stuffed_report())
    assert "⚠ Possible keyword stuffing" in html
    assert "Many skills are only listed: 36 skills are listed." in html
    assert "&lt;b&gt;" in review_flags(stuffed_report("<b>"))
    fine = stuffed_report()
    fine.checks[0].status = "ok"
    assert "stuffing" not in review_flags(fine) and "listed" not in review_flags(fine)


@pytest.mark.parametrize("render", [review_flags, lambda r: health_card(r, make_profile("SQL"))])
def test_hidden_text_cannot_add_html(render) -> None:
    html = render(flagged_report("<img src=x>"))
    assert "<img" not in html and "&lt;img" in html
