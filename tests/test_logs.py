import hashlib
import logging
import random
import uuid

import pytest
from fakes import FakeLLM, MemorySupabase
from test_pipeline import FlatModel, pdf, rubric

from talentmatch.core.embeddings import Embedder
from talentmatch.core.llm import NotesReply
from talentmatch.core.pipeline import Pipeline
from talentmatch.db.admin import AdminRepo
from talentmatch.logs import mask, setup_logging

NAME, EMAIL, PHONE = "Asha Rao", "asha.rao@example.com", "+91 98765 43210"
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.c2lnbmF0dXJl-x"


def set_up_like_a_fresh_process() -> None:
    """Without the handlers that pytest adds. Not a fixture: pytest adds them again after those."""
    logging.getLogger().handlers.clear()
    setup_logging()


@pytest.mark.parametrize(
    "secret",
    [
        EMAIL,
        "first+tag@mail.example.co.in",
        PHONE,
        "9876543210",
        "98765-43210",
        "(033) 2456-7890",
        "sb_secret_Ab1-cd_2",
        "sb_publishable_Ab1",
        "gsk_abc123",
        JWT,
        "0123456789abcdef0123456789abcdef",
    ],
)
def test_personal_details_and_keys_are_masked(secret: str) -> None:
    assert mask(f"before {secret}, after") == "before ***, after"


def test_a_bearer_token_of_any_shape_is_masked() -> None:
    assert mask("Authorization: Bearer abc") == "Authorization: Bearer ***"


def test_the_values_of_a_refused_row_are_masked() -> None:
    details = f"Failing row contains (7, {NAME}, null)."
    assert mask(details) == "Failing row contains (***)."
    assert mask(f"Key (full_name)=({NAME}) already exists.") == (
        "Key (full_name)=(***) already exists."
    )


def test_ids_and_plain_numbers_stay_readable() -> None:
    numbers = random.Random(7)
    ids = [str(uuid.UUID(int=numbers.getrandbits(128), version=4)) for _ in range(5_000)]
    ids += ["12345678-1234-4234-8234-123456789012"]
    assert [id_ for id_ in ids if mask(f"resume {id_} read") != f"resume {id_} read"] == []
    text = "Groq answered 429 after 3 tries, 8000 tokens, 2026-12-24, score 74.99"
    assert mask(text) == text


def test_a_run_of_the_pipeline_logs_no_personal_details(
    capsys: pytest.CaptureFixture[str],
) -> None:
    set_up_like_a_fresh_process()
    skill = {"name": "triage", "evidence": [{"quote": "Did triage", "section": "experience"}]}
    contact = {"name": NAME, "email": EMAIL, "phone": PHONE, "location": None}
    llm = FakeLLM(
        {
            "personal": contact | {"links": [], "colleges": []},
            "skill_lists": [],
            "used_skills": [skill],
            "work_periods": [],
            "stated_years_experience": 2,
            "education_level": "bachelor",
            "education_in_progress": False,
            "titles": [],
            "summary": "",
        }
    )
    db = MemorySupabase()
    data = pdf(f"{NAME} {EMAIL} {PHONE} Did triage")
    db.files["user/cv.pdf"] = data
    row = {"id": "r1", "candidate_id": "user", "uploaded_by": "user", "job_id": None}
    row |= {"file_path": "user/cv.pdf", "file_hash": hashlib.sha256(data).hexdigest()}
    db.tables["resumes"].append(row | {"raw_text": None, "parsed": None, "embedding": None})
    weights = {"skills": 0.5, "experience": 0.3, "education": 0.2}
    job = {"id": "j1", "is_open": True, "blind_mode": False, "weights": weights}
    job |= {"rubric": rubric(["triage", "suturing"])}
    # A second, unreadable job makes the repository log a warning.
    db.tables["jobs"] += [job, job | {"id": "j2", "rubric": {"title": NAME}}]
    pipeline = Pipeline(AdminRepo(db), llm, Embedder(FlatModel))
    pipeline.process_resume("r1")
    assert db.tables["resumes"][0]["parsed"]["personal"]["email"] == EMAIL
    llm._reply = {"notes": []}
    pipeline.score_resume("r1")
    assert llm.calls[-1].schema is NotesReply

    logged = capsys.readouterr().err
    assert "Skipped row j2" in logged
    for detail in (NAME, "Asha", EMAIL, PHONE, "98765"):
        assert detail not in logged


def test_a_crash_report_is_masked_even_from_a_logger_with_its_own_handler(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Streamlit reports a crashed page this way."""
    set_up_like_a_fresh_process()
    logger = logging.getLogger("test_logs.like_streamlit")
    logger.propagate = False
    logger.addHandler(logging.StreamHandler())
    try:
        raise ValueError(f"could not mail {EMAIL} or call {PHONE}")
    except ValueError as error:
        logger.error("Crashed for %s", EMAIL, exc_info=error)
    logged = capsys.readouterr().err
    assert "Crashed for ***" in logged
    assert "ValueError: could not mail *** or call ***" in logged
    assert EMAIL not in logged


def test_setting_up_twice_logs_each_message_once(capsys: pytest.CaptureFixture[str]) -> None:
    set_up_like_a_fresh_process()
    setup_logging()
    logging.getLogger("talentmatch.test").info("once only")
    assert capsys.readouterr().err.count("once only") == 1


def test_the_level_is_set_even_if_there_is_a_handler_already() -> None:
    root = logging.getLogger()
    root.handlers[:] = [logging.NullHandler()]
    root.setLevel(logging.WARNING)
    setup_logging()
    assert root.level == logging.INFO
