from samples import make_profile

from talentmatch.ui.cards import profile_card


def test_text_from_a_cv_cannot_add_html() -> None:
    profile = make_profile("<script>", name="<img src=x>", titles=["<b>Boss</b>"])
    html = profile_card(profile)
    assert "<img" not in html and "<b>Boss" not in html and "<script>" not in html
    assert "&lt;script&gt;" in html


def test_the_profile_card_shows_each_skill_with_its_proof() -> None:
    html = profile_card(make_profile("SQL"))
    assert "<summary>SQL</summary>" in html
    assert "“Used SQL daily”<span>Experience</span>" in html
