"""The candidate dashboard in AppTest, with the real data layer and pipeline over fakes."""

import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pymupdf
import pytest
import streamlit as st
from fakes import FakeSupabase
from pydantic import SecretStr
from samples import INJECTION, make_rubric
from streamlit.testing.v1 import AppTest
from test_pipeline import BatchLLM, FlatModel, hiding_pdf

from talentmatch.config import PROJECT_ROOT
from talentmatch.core.embeddings import Embedder
from talentmatch.core.llm import LLMUnavailable
from talentmatch.core.pipeline import Pipeline
from talentmatch.db import client as db
from talentmatch.db.admin import AdminRepo
from talentmatch.db.client import CLIENT_KEY, DataError
from talentmatch.ui import services

HOME = Path(PROJECT_ROOT / "app" / "Home.py")


class Site:
    """One candidate's browser on a server whose database lives in memory."""

    def __init__(self) -> None:
        self.supabase = FakeSupabase(role="candidate")
        self.supabase.auth.sign_in_with_password({"email": "asha@example.com"})
        self.db = self.supabase.memory
        self.llm = BatchLLM()
        self.pipeline = Pipeline(
            AdminRepo(self.db), self.llm, Embedder(FlatModel), lambda: self.db.now
        )

    def add_job(self, title: str, must: list[str], **changes: Any) -> str:
        row = self.db.defaults("jobs") | {
            "title": title,
            "company": "Riverside",
            "location": None,
            "rubric": make_rubric(must).model_dump(mode="json"),
            "weights": {"skills": 0.5, "experience": 0.3, "education": 0.2},
        }
        self.db.tables["jobs"].append(row | changes)
        return row["id"]

    def open(self) -> AppTest:
        app = AppTest.from_file(HOME, default_timeout=20)
        app.session_state[CLIENT_KEY] = self.supabase
        return app.run()


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Site:
    settings = SimpleNamespace(
        supabase_url="https://example.supabase.co", supabase_anon_key=SecretStr("anon-value")
    )
    monkeypatch.setattr(db, "get_settings", lambda: settings)
    site = Site()
    monkeypatch.setattr(services, "get_pipeline", lambda: site.pipeline)
    return site


def pdf(text: str) -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    if text:
        page.insert_text((72, 72), text)
    return document.tobytes()


def pick(app: AppTest, data: bytes, name: str = "cv.pdf") -> AppTest:
    return app.file_uploader[0].set_value((name, data, "application/pdf")).run()


def page_html(app: AppTest) -> str:
    return "".join(element.proto.body for element in app.get("html"))


def test_first_upload_shows_the_profile_with_its_proof(site: Site) -> None:
    app = site.open()
    assert "Upload your CV" in app.info[0].value
    pick(app, pdf("I do triage."))
    assert not app.exception
    assert [message.value for message in app.success] == ["Your CV is ready."]
    assert "<summary>triage</summary>" in page_html(app)
    assert "“triage”" in page_html(app)
    assert len(site.db.tables["resumes"]) == len(site.db.files) == 1


def test_the_health_card_reports_hidden_text(site: Site) -> None:
    app = pick(site.open(), hiding_pdf("I do triage."))
    assert not app.exception
    html = page_html(app)
    assert "Resume health" in html and "Hidden text found" in html
    assert INJECTION in html and "do not use this text" in html


def test_a_rerun_does_not_upload_again_and_the_same_file_is_a_no_op(site: Site) -> None:
    app = pick(site.open(), pdf("I do triage."))
    app.run()
    assert len(site.db.writes) == 2  # the new row and its parsed profile
    app.file_uploader[0].set_value(None).run()
    pick(app, next(iter(site.db.files.values())))
    assert app.info[0].value == "This is the CV you already uploaded."
    assert len(site.db.writes) == 2


def test_a_scan_keeps_the_old_cv_and_says_what_to_do(site: Site) -> None:
    app = pick(site.open(), pdf("I do triage."))
    before = [row["id"] for row in site.db.tables["resumes"]]
    pick(app, pdf(""))
    assert "no readable text" in app.error[0].value
    assert "previous CV is still in use" in app.error[0].value
    assert [row["id"] for row in site.db.tables["resumes"]] == before
    assert len(site.db.files) == 1
    assert "triage" in page_html(app)


def test_a_different_cv_replaces_the_old_one(site: Site) -> None:
    app = pick(site.open(), pdf("I do triage."))
    old = site.db.tables["resumes"][0]["id"]
    pick(app, pdf("I still do triage."))
    assert not app.error
    assert len(site.db.tables["resumes"]) == len(site.db.files) == 1
    assert site.db.tables["resumes"][0]["id"] != old


def test_try_again_reads_the_same_file_once_more(site: Site) -> None:
    site.llm.error = LLMUnavailable("busy")
    app = pick(site.open(), pdf("I do triage."))
    assert "try again" in app.error[0].value
    site.llm.error = None
    next(button for button in app.button if button.label == "Try again").click().run()
    assert [message.value for message in app.success] == ["Your CV is ready."]


def titles(app: AppTest) -> list[str]:
    """The job cards from top to bottom."""
    return re.findall(r'class="card-head"><div><h3>(.*?)</h3>', page_html(app))


def click(app: AppTest, label: str) -> AppTest:
    return next(button for button in app.button if button.label == label).click().run()


def test_jobs_are_ranked_with_label_gap_and_tip(site: Site) -> None:
    site.add_job("Surgeon", ["triage", "surgery", "anatomy"])
    site.add_job("Nurse", ["triage"])
    site.add_job("Closed job", ["triage"], is_open=False)
    app = pick(site.open(), pdf("I do triage."))
    assert not app.exception
    assert titles(app) == ["Nurse", "Surgeon"]
    html = page_html(app)
    assert 'badge-apply">Apply' in html and 'badge-skip">Skip' in html
    assert '<span class="chip chip-must">surgery</span>' in html
    assert "Text 1 of call 2." in html  # the tip for Surgeon, the only job with a gap


def test_a_job_posted_later_is_scored_once_on_the_next_visit(site: Site) -> None:
    pick(site.open(), pdf("I do triage."))
    site.add_job("Nurse", ["triage"])
    st.cache_data.clear()  # stands for the 30 seconds that a list is kept
    app = site.open()
    assert titles(app) == ["Nurse"]
    writes = len(site.db.writes)
    app.run()
    assert len(site.db.writes) == writes


def test_a_job_changed_and_changed_back_is_scored_each_time(site: Site) -> None:
    site.add_job("Nurse", ["triage"])
    app = pick(site.open(), pdf("I do triage."))
    first = site.db.tables["jobs"][0]["rubric"]
    other = make_rubric(["surgery"]).model_dump(mode="json")
    for rubric, label in ((other, "Skip"), (first, "Apply"), (other, "Skip")):
        site.db.tables["jobs"][0]["rubric"] = rubric
        st.cache_data.clear()
        assert f">{label}</span>" in page_html(app.run())


def test_known_jobs_stay_visible_when_scoring_fails(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    site.add_job("Nurse", ["triage"])
    app = pick(site.open(), pdf("I do triage."))
    site.add_job("Surgeon", ["surgery"])
    st.cache_data.clear()

    def fail(resume_id: str) -> None:
        raise DataError("down")

    monkeypatch.setattr(site.pipeline, "score_resume", fail)
    assert titles(app.run()) == ["Nurse"]
    assert "could not be updated" in app.warning[0].value


def test_apply_withdraw_and_apply_again(site: Site) -> None:
    job = site.add_job("Nurse", ["triage"])
    app = click(pick(site.open(), pdf("I do triage.")), "Apply")
    assert not app.exception
    assert "Applied ✓" in page_html(app)
    assert [row["job_id"] for row in site.db.tables["applications"]] == [job]
    assert site.db.tables["matches"][0]["verdict"]  # the recruiter's text is ready
    click(app, "Withdraw")
    assert "Applied ✓" not in page_html(app)
    assert site.db.tables["applications"] == []
    assert "Applied ✓" in page_html(click(app, "Apply"))


def test_filters_narrow_the_list(site: Site) -> None:
    site.add_job("Nurse", ["triage"])
    site.add_job("Surgeon", ["surgery"])
    app = pick(site.open(), pdf("I do triage."))
    app.text_input(key="job_search").set_value("surg").run()
    assert titles(app) == ["Surgeon"]
    app.toggle(key="applied_only").set_value(True).run()
    assert titles(app) == []
    assert "No job matches these filters." in [message.value for message in app.info]


def test_when_every_job_is_a_skip_the_page_names_the_common_gap(site: Site) -> None:
    site.add_job("Surgeon", ["surgery", "anatomy"])
    site.add_job("Lecturer", ["teaching", "Anatomy"])
    app = pick(site.open(), pdf("I do triage."))
    assert "No strong fit yet" in app.info[0].value
    assert any("Start here: " in text.value and "natomy" in text.value for text in app.text)
