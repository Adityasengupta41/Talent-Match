"""The recruiter dashboard in AppTest, with the real data layer and pipeline over fakes."""

import pytest
import streamlit as st
from samples import make_rubric
from streamlit.testing.v1 import AppTest
from test_candidate_page import Site, click, page_html, pdf, site  # noqa: F401

from talentmatch.core.llm import LLMUnavailable
from talentmatch.core.models import EducationLevel

WEIGHTS = {"skills": 0.5, "experience": 0.3, "education": 0.2}


@pytest.fixture
def desk(site: Site) -> Site:  # noqa: F811
    site.supabase.rows[0]["role"] = "recruiter"
    return site


def fill(app: AppTest, title: str = "Nurse", jd: str = "We need triage.") -> AppTest:
    app.text_input(key="job_title").set_value(title)
    return app.text_area(key="job_jd").set_value(jd).run()


def test_a_new_recruiter_is_told_how_to_start(desk: Site) -> None:
    app = desk.open()
    assert not app.exception
    assert "You have no jobs yet" in app.info[0].value


def test_a_job_is_drafted_checked_and_saved(desk: Site) -> None:
    desk.llm.rubric = {"title": "Staff Nurse", "skills": ["triage", "phlebotomy"]}
    app = fill(click(desk.open(), "New job"), title="")
    click(app, "Draft rubric")
    assert not app.exception
    assert app.text_input(key="job_title").value == "Staff Nurse"
    app.slider(key="job_weight_skills").set_value(100)
    app.slider(key="job_weight_experience").set_value(100)
    app.slider(key="job_weight_education").set_value(0).run()
    assert "skills 50% · experience 50% · education 0%" in " ".join(c.value for c in app.caption)
    click(app, "Save job")
    assert not app.exception
    (job,) = desk.db.tables["jobs"]
    assert job["title"] == "Staff Nurse"
    assert job["rubric"]["must_have_skills"] == ["triage", "phlebotomy"]
    assert job["weights"] == {"skills": 0.5, "experience": 0.5, "education": 0.0}
    assert "Staff Nurse" in page_html(app) and "0 candidates" in page_html(app)


def test_a_failed_draft_leaves_the_rubric_to_the_recruiter(desk: Site) -> None:
    desk.llm.error = LLMUnavailable("busy")
    app = click(fill(click(desk.open(), "New job")), "Draft rubric")
    assert "fill in the rubric yourself" in app.warning[0].value
    app.number_input(key="job_years").set_value(2.0)
    app.selectbox(key="job_education").set_value(EducationLevel.DIPLOMA)
    app.text_area(key="job_deal_breakers").set_value("Night shifts\n")
    click(app, "Save job")
    rubric = desk.db.tables["jobs"][0]["rubric"]
    assert rubric["min_years_experience"] == 2
    assert rubric["required_education_level"] == EducationLevel.DIPLOMA
    assert rubric["deal_breakers"] == ["Night shifts"]


@pytest.mark.parametrize(("title", "jd"), [("", "text"), ("Nurse", " ")])
def test_title_and_description_are_required(desk: Site, title: str, jd: str) -> None:
    app = click(fill(click(desk.open(), "New job"), title, jd), "Save job")
    assert "enter a job title and the job description" in app.error[0].value
    assert desk.db.tables["jobs"] == []


def test_all_weights_at_zero_are_refused_and_reset_repairs_them(desk: Site) -> None:
    app = fill(click(desk.open(), "New job"))
    for name in WEIGHTS:
        app.slider(key=f"job_weight_{name}").set_value(0)
    click(app, "Save job")
    assert "At least one weight" in app.error[0].value
    click(app, "Reset to 50 / 30 / 20")
    click(app, "Save job")
    assert desk.db.tables["jobs"][0]["weights"] == WEIGHTS


def test_saving_an_untouched_job_changes_nothing(desk: Site) -> None:
    aliases = {"triage": ["patient sorting"], "Excel": []}
    rubric = make_rubric(["triage"], ["Excel"], title="Nurse", skill_aliases=aliases)
    stored = rubric.model_dump(mode="json")
    uneven = {"skills": 0.375, "experience": 0.375, "education": 0.25}
    desk.add_job("Nurse", [], raw_jd="We need triage.", rubric=stored, weights=uneven)
    click(click(desk.open(), "Edit"), "Save job")
    (job,) = desk.db.tables["jobs"]
    assert job["rubric"] == stored
    assert job["weights"] == uneven


def test_closing_and_reopening_a_job(desk: Site) -> None:
    desk.add_job("Nurse", ["triage"], raw_jd="text")
    app = click(desk.open(), "Close job")
    assert desk.db.tables["jobs"][0]["is_open"] is False
    assert ">Closed</span>" in page_html(app)
    click(app, "Reopen job")
    assert desk.db.tables["jobs"][0]["is_open"] is True


def test_another_recruiters_job_is_not_listed(desk: Site) -> None:
    desk.add_job("Secret", ["triage"], raw_jd="text", recruiter_id="someone-else")
    st.cache_data.clear()
    assert "Secret" not in page_html(desk.open())


def test_resumes_are_added_and_a_second_upload_is_all_duplicates(desk: Site) -> None:
    desk.add_job("Nurse", ["triage"], raw_jd="text")
    files = [
        ("a.pdf", pdf("I do triage."), "application/pdf"),
        ("scan.pdf", pdf(""), "application/pdf"),
    ]
    app = click(desk.open(), "Candidates")
    app.file_uploader[0].set_value(files).run()
    assert any("2 new resumes, about 2 minutes" in caption.value for caption in app.caption)
    click(app, "Add to this job")
    assert not app.exception
    table = app.dataframe[0].value
    assert list(table["File"]) == ["a.pdf", "scan.pdf"]
    assert "Added" in table["Result"][0] and "no readable text" in table["Reason"][1]
    assert "1 candidate " in page_html(app)
    (row,) = desk.db.tables["resumes"]
    assert row["candidate_id"] is None
    app.file_uploader[0].set_value(files[:1]).run()
    assert any("Nothing new to add" in caption.value for caption in app.caption)
    click(app, "Add to this job")
    assert list(app.dataframe[0].value["Result"]) == ["Duplicate"]
    assert len(desk.db.tables["resumes"]) == 1
