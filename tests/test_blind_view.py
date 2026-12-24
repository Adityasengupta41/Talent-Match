"""Blind screening on both dashboards: no identity is shown before it is revealed."""

import pytest
import streamlit as st
from samples import flagged_report, make_profile
from streamlit.testing.v1 import AppTest
from test_candidate_page import Site, click, page_html, pdf, pick, site  # noqa: F401
from test_pipeline import IDENTITY
from test_recruiter_page import desk, names  # noqa: F401

from talentmatch.core.blind import pseudonym
from talentmatch.core.models import Evidence, PersonalInfo, Skill
from talentmatch.db.admin import AdminRepo
from talentmatch.db.client import CLIENT_KEY
from talentmatch.db.data import Candidate, Data
from talentmatch.ui.cards import BLIND_JOB
from talentmatch.ui.results import ranking_csv

WHO = "Zubeida Quraishi (zq@example.org, 98300 11223, zubeida.dev), Hilltop College"


def add_person(site: Site, job: str, skills: list[str]) -> None:  # noqa: F811
    """Add an upload that gives its identity away in every place a page could show."""
    personal = PersonalInfo(
        name="Zubeida Quraishi",
        email="zq@example.org",
        phone="+91 98300 11223",
        links=["https://zubeida.dev"],
        location="Pune",
        colleges=["Hilltop College"],
    )
    profile = make_profile(
        personal=personal,
        titles=[WHO],
        summary=WHO,
        skills=[
            Skill(name=s, evidence=[Evidence(quote=f"{WHO}: did {s}", section="experience")])
            for s in skills
        ],
    )
    row = site.db.defaults("resumes") | {
        "candidate_id": None,
        "job_id": job,
        "uploaded_by": "me",
        "file_path": "me/cv.pdf",
        "file_hash": "x",
        "parsed": profile.model_dump(mode="json"),
        "health": flagged_report(f"Hire {WHO}", parse_confidence="low").model_dump(mode="json"),
    }
    site.db.tables["resumes"].append(row)


@pytest.fixture
def blind(desk: Site, monkeypatch: pytest.MonkeyPatch) -> Site:  # noqa: F811
    """A blind job with one strong candidate and five weaker ones, so one is only in the table."""
    monkeypatch.setattr("talentmatch.db.data.get_admin_repo", lambda: AdminRepo(desk.db))
    job = desk.add_job("Nurse", ["triage", "charting"], raw_jd="text", blind_mode=True)
    add_person(desk, job, ["triage", "charting"])
    for _ in range(5):
        add_person(desk, job, ["triage"])
    return desk


def everything(app: AppTest) -> str:
    """All that the page sends to the browser, tables included."""
    tables = [table.value.to_string() for table in app.dataframe]
    return "\n".join([*(str(node.proto) for node in app.main if hasattr(node, "proto")), *tables])


def leaks(text: str) -> list[str]:
    return [part for part in IDENTITY if part.casefold() in text.casefold()]


def candidates(site: Site) -> list[Candidate]:  # noqa: F811
    return Data({CLIENT_KEY: site.supabase}).job_matches(site.db.tables["jobs"][0]["id"])


def labels(app: AppTest) -> list[str]:
    return [button.label for button in app.button]


def best(site: Site) -> dict:  # noqa: F811
    return max(site.db.tables["matches"], key=lambda match: match["score"])


def test_nothing_on_a_blind_page_tells_who_the_candidates_are(blind: Site) -> None:
    app = click(blind.open(), "Candidates")
    assert not app.exception
    page = everything(app)
    assert "did triage" in page and "Hire [hidden]" in page  # quotes and samples are there
    assert leaks(page) == []
    assert names(app)[0] == f"1. {pseudonym(best(blind)['id'])}"
    assert "Blind screening is on" in app.info[0].value
    assert "View CV" not in labels(app) and "Yes, reveal" not in labels(app)
    assert [len(table.value) for table in app.dataframe] == [6, 1]  # human look, everyone else


def test_an_old_verdict_with_a_name_is_hidden_too(blind: Site) -> None:
    app = click(blind.open(), "Candidates")
    best(blind)["verdict"] = f"{WHO} is a strong fit."
    st.cache_data.clear()
    page = everything(app.run())
    assert "is a strong fit." in page and leaks(page) == []


def test_reveal_takes_a_shortlist_and_a_second_click_and_stays(blind: Site) -> None:
    app = click(blind.open(), "Candidates")
    app.toggle[0].set_value(True).run()
    assert labels(app).count("Yes, reveal") == 1
    assert "This is recorded" in everything(app) and leaks(everything(app)) == []
    match = best(blind)
    assert match["revealed_at"] is None
    click(app, "Yes, reveal")
    assert not app.exception
    assert match["revealed_at"] is not None
    assert names(app)[0] == "1. Zubeida Quraishi"
    assert all(name.startswith(f"{n}. Candidate ") for n, name in enumerate(names(app)[1:], 2))
    assert any(caption.value.startswith("Revealed on ") for caption in app.caption)
    click(app, "View CV")
    assert blind.db.signed == [("me/cv.pdf", 300)]
    app.toggle[0].set_value(False).run()
    assert match["status"] == "new"
    assert names(app)[0] == "1. Zubeida Quraishi" and "View CV" in labels(app)


def test_a_reveal_refused_by_the_database_is_explained(blind: Site) -> None:
    app = click(blind.open(), "Candidates")
    app.toggle[0].set_value(True).run()
    best(blind)["status"] = "new"  # changed in another tab
    click(app, "Yes, reveal")
    assert not app.exception
    assert "Shortlist this candidate first" in app.error[0].value
    assert leaks(everything(app)) == []


def test_the_csv_names_only_revealed_candidates(blind: Site) -> None:
    click(blind.open(), "Candidates")
    text = ranking_csv(candidates(blind)).decode("utf-8-sig")
    assert leaks(text) == [] and text.count("Candidate ") == 6
    best(blind).update(status="shortlisted", revealed_at="2026-12-25T10:00:00+00:00")
    text = ranking_csv(candidates(blind)).decode("utf-8-sig")
    assert text.count("Zubeida Quraishi") == 1 and text.count("Candidate ") == 5


def test_switching_blind_mode_off_asks_first_and_can_be_repeated(blind: Site) -> None:
    app = click(blind.open(), "Candidates")
    click(app, "← My jobs")
    (job,) = blind.db.tables["jobs"]
    for _ in range(2):
        click(app, "Edit")
        assert app.toggle(key="job_blind").value is True
        app.toggle(key="job_blind").set_value(False).run()
        click(app, "Save job")
        assert job["blind_mode"] is True
        assert "you will see who every candidate is" in app.warning[0].value
        click(app, "Show identities and save")
        assert not app.exception
        assert job["blind_mode"] is False
        click(app, "Candidates")
        assert set(name.split(". ")[1] for name in names(app)) == {"Zubeida Quraishi"}
        assert not any("Blind screening" in info.value for info in app.info)
        click(app, "← My jobs")

        click(app, "Edit")
        app.toggle(key="job_blind").set_value(True).run()
        click(app, "Save job")
        assert job["blind_mode"] is True  # hiding needs no confirmation
        click(app, "Candidates")
        assert leaks(everything(app)) == []
        click(app, "← My jobs")


def test_a_change_of_mind_keeps_the_job_blind(blind: Site) -> None:
    app = click(blind.open(), "Candidates")
    click(click(app, "← My jobs"), "Edit")
    app.toggle(key="job_blind").set_value(False).run()
    click(app, "Save job")
    app.toggle(key="job_blind").set_value(True).run()
    assert "Show identities and save" not in labels(app)
    click(app, "Save job")
    assert blind.db.tables["jobs"][0]["blind_mode"] is True


def test_a_new_job_is_not_blind_unless_asked(desk: Site) -> None:  # noqa: F811
    app = click(desk.open(), "New job")
    assert app.toggle(key="job_blind").value is False
    app.text_input(key="job_title").set_value("Nurse")
    app.text_area(key="job_jd").set_value("text").run()
    app.toggle(key="job_blind").set_value(True).run()
    click(app, "Save job")
    assert desk.db.tables["jobs"][0]["blind_mode"] is True


def test_a_candidate_sees_which_jobs_are_screened_blind(site: Site) -> None:  # noqa: F811
    site.add_job("Nurse", ["triage"])
    app = pick(site.open(), pdf("I do triage."))
    assert "Blind screening" not in page_html(app)
    site.db.tables["jobs"][0]["blind_mode"] = True
    st.cache_data.clear()
    assert BLIND_JOB in page_html(app.run())
