"""The recruiter dashboard in AppTest, with the real data layer and pipeline over fakes."""

import re

import pytest
import streamlit as st
from samples import (
    INJECTION,
    flagged_report,
    make_profile,
    make_report,
    make_rubric,
    stuffed_report,
)
from streamlit.testing.v1 import AppTest
from test_candidate_page import Site, click, page_html, pdf, site  # noqa: F401

from talentmatch.core.llm import LLMUnavailable
from talentmatch.core.models import EducationLevel
from talentmatch.db.admin import AdminRepo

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


def add_candidate(desk: Site, job: str, name: str | None, skills: list[str], applied: bool) -> None:
    person = f"user-{name}"
    row = desk.db.defaults("resumes") | {
        "candidate_id": person if applied else None,
        "job_id": None if applied else job,
        "uploaded_by": person,
        "file_path": f"{person}/cv.pdf",
        "file_hash": person,
        "parsed": make_profile(*skills, name=name).model_dump(mode="json"),
    }
    desk.db.tables["resumes"].append(row)
    if applied:
        desk.db.tables["applications"].append({"candidate_id": person, "job_id": job})


def names(app: AppTest) -> list[str]:
    """The candidate cards from top to bottom. The first card head is the job's own."""
    return re.findall(r'class="card-head"><div><h3>(.*?)</h3>', page_html(app))[1:]


@pytest.fixture
def ranked(desk: Site) -> Site:
    job = desk.add_job("Nurse", ["triage", "charting"], raw_jd="text")
    add_candidate(desk, job, "Asha", ["triage", "charting"], applied=True)
    add_candidate(desk, job, None, ["triage"], applied=False)
    for number in range(5):
        add_candidate(desk, job, f"Other {number}", ["cooking"], applied=False)
    return desk


def test_opening_a_job_scores_and_ranks_applicants_and_uploads(ranked: Site) -> None:
    app = click(ranked.open(), "Candidates")
    assert not app.exception
    assert names(app)[:2] == ["1. Asha", "2. Candidate #2"]
    assert len(names(app)) == 5
    html = page_html(app)
    assert "Applied via TalentMatch" in html and "Uploaded by you" in html
    assert "Text 1 of call 1." in html  # one batched call wrote all verdicts
    assert ranked.llm.schemas == ["NotesReply"]
    assert list(app.dataframe[0].value["#"]) == [6, 7]


def test_a_card_shows_the_flags_and_misread_cvs_are_listed_below(ranked: Site) -> None:
    resumes = ranked.db.tables["resumes"]
    resumes[0]["health"] = flagged_report().model_dump(mode="json")
    for row in resumes[1:]:
        row["health"] = make_report().model_dump(mode="json")
    resumes[-1]["health"] = make_report(parse_confidence="low").model_dump(mode="json")
    app = click(ranked.open(), "Candidates")
    assert not app.exception
    asha, _, others = page_html(app).partition("2. Candidate #2")
    assert "⚠ Hidden text removed" in asha and INJECTION in asha
    assert "⚠" not in others
    assert "Needs a human look" in [heading.value for heading in app.subheader]
    unsure = app.dataframe[0].value
    last = max(m["resume_id"] for m in ranked.db.tables["matches"])
    assert last == resumes[-1]["id"]
    assert list(unsure["Name"]) == ["Other 4"] and list(unsure["#"]) == [7]


def test_the_table_flags_cvs_below_the_cards(ranked: Site) -> None:
    resumes = ranked.db.tables["resumes"]
    for row in resumes:
        row["health"] = make_report().model_dump(mode="json")
    resumes[-2]["health"] = stuffed_report().model_dump(mode="json")
    resumes[-1]["health"] = flagged_report().model_dump(mode="json")
    app = click(ranked.open(), "Candidates")
    assert not app.exception
    assert "⚠" not in page_html(app)
    assert list(app.dataframe[0].value["Flags"]) == [
        "Possible keyword stuffing",
        "Hidden text removed, Text aimed at AI screeners",
    ]


def test_the_number_of_cards_can_be_changed(ranked: Site) -> None:
    app = click(ranked.open(), "Candidates")
    app.segmented_control(key="top_count").set_value(3).run()
    assert len(names(app)) == 3
    assert list(app.dataframe[0].value["#"]) == [4, 5, 6, 7]


def test_a_shortlist_survives_a_new_score_and_can_be_undone(ranked: Site) -> None:
    app = click(ranked.open(), "Candidates")
    app.toggle[0].set_value(True).run()
    (match,) = [m for m in ranked.db.tables["matches"] if m["status"] == "shortlisted"]
    assert match["resume_id"] == ranked.db.tables["resumes"][0]["id"]
    ranked.db.tables["jobs"][0]["rubric"]["must_have_skills"] = ["triage"]
    old_hash = match["breakdown"]["inputs_hash"]
    click(app, "Re-score")
    assert match["breakdown"]["inputs_hash"] != old_hash
    assert match["status"] == "shortlisted" and app.toggle[0].value is True
    app.toggle[0].set_value(False).run()
    assert match["status"] == "new"


def test_a_job_without_candidates_says_where_they_come_from(desk: Site) -> None:
    desk.add_job("Nurse", ["triage"], raw_jd="text")
    app = click(desk.open(), "Candidates")
    assert "Upload resumes above" in app.info[0].value


def test_only_weak_candidates_suggest_looser_must_haves(desk: Site) -> None:
    job = desk.add_job("Nurse", ["triage", "charting"], raw_jd="text")
    add_candidate(desk, job, "Asha", ["cooking"], applied=True)
    app = click(desk.open(), "Candidates")
    assert "too strict" in app.info[0].value


def test_view_cv_offers_a_signed_link(ranked: Site, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("talentmatch.db.data.get_admin_repo", lambda: AdminRepo(ranked.db))
    app = click(ranked.open(), "Candidates")
    assert ranked.db.signed == []
    click(app, "View CV")
    assert not app.exception
    assert ranked.db.signed == [("user-Asha/cv.pdf", 300)]
