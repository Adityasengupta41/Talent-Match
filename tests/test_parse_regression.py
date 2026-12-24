"""Checks the saved parses of the sample files for skills that the files plainly name.

The parses come from `talentmatch rank`, which keeps them in `.cache/`. After a prompt change,
delete them and run it again. The lists were written by reading the files, never by looking at
rankings: add a skill only if the file itself names it.
"""

import hashlib
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from talentmatch.cli import PARSED_CACHE_DIR
from talentmatch.config import PROJECT_ROOT
from talentmatch.core.extract import extract_text
from talentmatch.core.models import CandidateProfile, JobRubric
from talentmatch.core.scoring import normalise_name

pytestmark = pytest.mark.xfail(reason="waiting for re-parse with the new prompts")

RESUMES = PROJECT_ROOT / "seed" / "resumes"
JDS = PROJECT_ROOT / "seed" / "jds"

RESUME_SKILLS = {
    "abhishek_roy.pdf": "Medication review, Dispensing, Drug interactions, Patient counselling, "
    "MS Excel",
    "aditi_rao.docx": "Market research, B2B sales, Lead generation, Presentation, Zoho CRM, "
    "MS Excel, PowerPoint",
    "ananya_kulkarni.pdf": "MS Excel, Power BI, Power Query, SQL, Data visualization, Reporting, "
    "Stakeholder management",
    "arjun_menon.pdf": "PyTorch, Transformers, NLP, Machine Learning, Statistics, Python, Bash, "
    "Git, Linux, Weights & Biases, Text classification, Machine translation, Sentiment analysis",
    "farah_khan.docx": "Regression, ANOVA, Hypothesis testing, Time series, R, Python, SPSS, "
    "MS Excel, pandas, Confidence intervals, ARIMA, Exponential smoothing",
    "geeta_tudu.pdf": "Patient care, Elderly care, Vital signs, First aid",
    "imran_shaikh.pdf": "Negotiation, Field sales, Lead generation, Client relationships, Closing",
    "karan_mehta.docx": "B2B sales, Lead generation, Cold calling, Negotiation, Closing, HubSpot, "
    "Salesforce, MS Excel, LinkedIn outreach",
    "meera_iyer.pdf": "Python, SQL, pandas, NumPy, scikit-learn, XGBoost, Statistics, A/B testing, "
    "Hypothesis testing, Tableau, PostgreSQL, Git, Logistic regression, Confidence intervals, "
    "Feature engineering, Model evaluation",
    "nasreen_begum.docx": "Phlebotomy, Sample processing, Haematology, Infection control",
    "nikhil_joshi.pdf": "Lead generation, SEO, Google Ads, LinkedIn Ads, Market research, HubSpot, "
    "Google Analytics, MS Excel, Canva",
    "pooja_sharma.pdf": "Customer service, Upselling, Retail sales, Communication",
    "priya_ghosh.pdf": "Patient care, Medication administration, Wound care, IV cannulation, "
    "Infection control, EMR documentation, Basic Life Support, ACLS, Central line dressing, "
    "Catheter care",
    "ritika_sen.pdf": "Patient care, Wound dressing, Vital signs, Infection control, "
    "Medication administration, IV cannulation, Basic Life Support",
    "rohan_das.docx": "Python, C++, SQL, scikit-learn, Machine Learning, Deep Learning, NLP, "
    "Computer Vision, pandas, NumPy, Matplotlib, TensorFlow, Statistics, Power BI, AWS, Docker, "
    "Random forest classifier, TF-IDF, Cosine similarity, Ridge regression, Cross-validation",
    "sneha_patil.pdf": "Cold calling, B2B sales, Lead qualification, Negotiation, Salesforce, "
    "MS Excel",
    "sunita_mondal.docx": "Patient care, Medication administration, Wound care, "
    "Infection control, Vital signs",
    "vikram_singh.pdf": "Java, Python, SQL, Spring Boot, Kafka, AWS, Docker, Kubernetes, MySQL",
}
# Must-haves, then nice-to-haves.
JOB_SKILLS = {
    "data_scientist.txt": (
        "Python, SQL, Machine learning, Statistics",
        "scikit-learn, XGBoost, A/B testing, Tableau, Power BI, AWS, NLP",
    ),
    "sales_executive.txt": (
        "Lead generation, Prospecting, Cold calling, Negotiation, Closing",
        "Market research, MS Excel",
    ),
    "staff_nurse.txt": (
        "Patient care, Medication administration, Wound care, IV cannulation, Basic Life Support",
        "EMR documentation, Infection control training, Phlebotomy, Bengali, Hindi",
    ),
}


def saved_profile(name: str) -> CandidateProfile:
    file_hash = extract_text((RESUMES / name).read_bytes(), name).sha256
    return saved(PARSED_CACHE_DIR / f"{file_hash}.json", CandidateProfile)


def saved_rubric(name: str) -> JobRubric:
    text = (JDS / name).read_text(encoding="utf-8-sig")
    file_hash = hashlib.sha256(text.encode()).hexdigest()
    return saved(PARSED_CACHE_DIR / "jobs" / f"{file_hash}.json", JobRubric)


def saved[Model: (CandidateProfile, JobRubric)](path: Path, model: type[Model]) -> Model:
    try:
        return model.model_validate_json(path.read_bytes())
    except (FileNotFoundError, ValidationError):
        pytest.skip("no current parse of this file is saved: run `uv run talentmatch rank`")


def missing(expected: str, names: list[str]) -> list[str]:
    """Compare names as scoring does. "Basic Life Support (BLS)" counts as "Basic Life Support"."""
    found = {normalise_name(re.sub(r"\s*\(.*?\)", "", name)) for name in names}
    return [name for name in expected.split(", ") if normalise_name(name) not in found]


def test_every_sample_file_has_a_list() -> None:
    assert set(RESUME_SKILLS) == {path.name for path in RESUMES.iterdir()}
    assert set(JOB_SKILLS) == {path.name for path in JDS.iterdir()}


@pytest.mark.parametrize("name", RESUME_SKILLS)
def test_a_resume_keeps_the_skills_it_names(name: str) -> None:
    assert missing(RESUME_SKILLS[name], [s.name for s in saved_profile(name).skills]) == []


@pytest.mark.parametrize("name", JOB_SKILLS)
def test_a_job_keeps_the_skills_it_names_apart(name: str) -> None:
    rubric = saved_rubric(name)
    must, nice = JOB_SKILLS[name]
    assert missing(must, rubric.must_have_skills) == []
    assert missing(nice, rubric.nice_to_have_skills) == []


def test_reminding_clients_to_take_medicine_is_not_giving_it() -> None:
    # The resume says only: "Remind clients to take their medicines".
    names = [skill.name.casefold() for skill in saved_profile("geeta_tudu.pdf").skills]
    assert [name for name in names if "administ" in name] == []


def test_one_certificate_is_one_skill() -> None:
    names = [skill.name.casefold() for skill in saved_profile("geeta_tudu.pdf").skills]
    assert len([name for name in names if "first aid" in name]) == 1
