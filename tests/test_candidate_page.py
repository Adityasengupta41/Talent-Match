"""The candidate dashboard in AppTest, with the real data layer and pipeline over fakes."""

from pathlib import Path
from types import SimpleNamespace

import pymupdf
import pytest
from fakes import FakeSupabase
from pydantic import SecretStr
from streamlit.testing.v1 import AppTest
from test_pipeline import BatchLLM, FlatModel

from talentmatch.config import PROJECT_ROOT
from talentmatch.core.embeddings import Embedder
from talentmatch.core.llm import LLMUnavailable
from talentmatch.core.pipeline import Pipeline
from talentmatch.db import client as db
from talentmatch.db.admin import AdminRepo
from talentmatch.db.client import CLIENT_KEY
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


def test_a_rerun_does_not_upload_again_and_the_same_file_is_a_no_op(site: Site) -> None:
    app = pick(site.open(), pdf("I do triage."))
    app.run()
    assert len(site.db.writes) == 2  # the new row and its parsed profile
    app.file_uploader[0].set_value(None).run()
    pick(app, next(iter(site.db.files.values())))
    assert [message.value for message in app.info] == ["This is the CV you already uploaded."]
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
