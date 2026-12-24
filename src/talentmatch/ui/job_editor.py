"""The form in which a recruiter creates or edits a job."""

import pandas as pd
import streamlit as st

from talentmatch.core.models import EducationLevel, JobRubric, Weights
from talentmatch.core.parsing import EMPTY_RUBRIC, MAX_TEXT_CHARACTERS, ParseFailed
from talentmatch.db.data import JobDraft, MyJob
from talentmatch.ui import services
from talentmatch.ui.cards import EDUCATION_NAMES
from talentmatch.ui.job_form import (
    ALIASES,
    COLUMNS,
    MUST,
    NEED,
    NICE,
    SKILL,
    lines,
    skill_rows,
    skills_from_rows,
    slider_values,
    weights_from_sliders,
)

WEIGHT_NAMES = ("skills", "experience", "education")
# The skills table, and a number that changes to make Streamlit forget the old edits.
ROWS_KEY, TABLE_KEY = "job_skill_rows", "job_table_number"
WEIGHTS_KEY = "job_saved_weights"
DRAFT_KEY = "job_new_draft"
PROBLEM_KEY = "job_draft_problem"
# Whether the saved job is blind, and whether the recruiter was asked about showing identities.
WAS_BLIND_KEY, ASKED_KEY = "job_was_blind", "job_asked_to_show"


def open_editor(job: MyJob | None) -> None:
    """Fill the form with a job, or empty it for a new one. Call it before the form is drawn."""
    state = st.session_state
    state["job_title"] = job.title if job else ""
    state["job_company"] = job.company if job else ""
    state["job_location"] = job.location if job else ""
    state["job_jd"] = job.raw_jd if job else ""
    state["job_blind"] = state[WAS_BLIND_KEY] = job.blind_mode if job else False
    state.pop(ASKED_KEY, None)
    state[WEIGHTS_KEY] = job.weights if job else Weights()
    _set_sliders(state[WEIGHTS_KEY])
    state.pop(DRAFT_KEY, None)
    state.pop(PROBLEM_KEY, None)
    _fill_rubric((job and job.rubric) or EMPTY_RUBRIC)


def job_editor() -> JobDraft | None:
    """Draw the form. Returns the job once the recruiter saves it without mistakes."""
    state = st.session_state
    if DRAFT_KEY in state:  # set on the last run, because drawn widgets cannot be changed
        rubric = state.pop(DRAFT_KEY)
        _fill_rubric(rubric)
        state["job_title"] = state["job_title"] or rubric.title
        state["job_location"] = state["job_location"] or rubric.location or ""

    st.text_input("Job title", key="job_title")
    left, right = st.columns(2)
    left.text_input("Company", key="job_company")
    right.text_input("Location", key="job_location")
    st.text_area("Job description", key="job_jd", height=260)
    if len(state["job_jd"]) > MAX_TEXT_CHARACTERS:
        st.caption(f"Only the first {MAX_TEXT_CHARACTERS:,} characters are read for the rubric.")
    _draft_button()
    _rubric_fields()
    weights = _weight_sliders()
    st.toggle("Blind screening", key="job_blind")
    st.caption(
        "Hides names, contact details, links and colleges until you shortlist and reveal someone."
    )
    if not _save_confirmed():
        return None
    if not state["job_title"].strip() or not state["job_jd"].strip():
        st.error("Please enter a job title and the job description.")
        return None
    if weights is None:
        st.error("At least one weight must be above zero.")
        return None
    return _job_draft(weights)


def _save_confirmed() -> bool:
    """Draw the save button. Switching blind screening off takes a second click.

    It is asked for jobs without candidates too: the page's count may be older than an upload.
    """
    state = st.session_state
    saved = st.button("Save job", type="primary")
    if state["job_blind"] or not state[WAS_BLIND_KEY]:
        state.pop(ASKED_KEY, None)
        return saved
    if saved:
        state[ASKED_KEY] = True
    if ASKED_KEY not in state:
        return False
    st.warning("Without blind screening, you will see who every candidate is.")
    return st.button("Show identities and save")


def _draft_button() -> None:
    state = st.session_state
    st.caption("Drafting replaces the rubric below. Check it before you save.")
    if st.button("Draft rubric", disabled=not state["job_jd"].strip()):
        state.pop(PROBLEM_KEY, None)
        try:
            with st.spinner("Reading the job description…"):
                state[DRAFT_KEY] = services.get_pipeline().draft_rubric(state["job_jd"])
        except ParseFailed as error:
            state[PROBLEM_KEY] = f"{error} You can also fill in the rubric yourself."
        st.rerun()
    if PROBLEM_KEY in state:
        st.warning(state[PROBLEM_KEY])


def _rubric_fields() -> None:
    state = st.session_state
    st.subheader("Rubric")
    state["job_table"] = st.data_editor(
        state[ROWS_KEY],
        key=f"job_table_{state[TABLE_KEY]}",
        num_rows="dynamic",
        hide_index=True,
        column_config={
            SKILL: st.column_config.TextColumn(width="medium"),
            NEED: st.column_config.SelectboxColumn(options=[MUST, NICE], default=MUST),
            ALIASES: st.column_config.TextColumn(
                width="large", help="Other names that count as the same skill, with commas between"
            ),
        },
    )
    st.caption("Add skills in the last row. Change “Need” to move a skill to the other list.")
    left, right = st.columns(2)
    left.number_input("Minimum years of experience", 0.0, 50.0, step=0.5, key="job_years")
    right.selectbox(
        "Required education",
        list(EducationLevel),
        format_func=lambda level: EDUCATION_NAMES[level] if level else "No requirement",
        key="job_education",
    )
    st.checkbox("Internships count in full as experience", key="job_internships")
    st.text_area("Deal-breakers, one per line (shown to you, not scored)", key="job_deal_breakers")


def _weight_sliders() -> Weights | None:
    st.subheader("What matters most")
    for column, name in zip(st.columns(3), WEIGHT_NAMES, strict=True):
        column.slider(name.capitalize(), 0, 100, key=f"job_weight_{name}")
    sliders = {name: st.session_state[f"job_weight_{name}"] for name in WEIGHT_NAMES}
    weights = weights_from_sliders(sliders, st.session_state[WEIGHTS_KEY])
    if weights:
        shares = weights.model_dump().items()
        st.caption("Counts as: " + " · ".join(f"{name} {share:.0%}" for name, share in shares))
    st.button("Reset to 50 / 30 / 20", on_click=_set_sliders, args=(Weights(),))
    return weights


def _set_sliders(weights: Weights) -> None:
    for name, value in slider_values(weights).items():
        st.session_state[f"job_weight_{name}"] = value


def _fill_rubric(rubric: JobRubric) -> None:
    state = st.session_state
    state[ROWS_KEY] = pd.DataFrame(skill_rows(rubric), columns=COLUMNS, dtype="object")
    state[TABLE_KEY] = state.get(TABLE_KEY, 0) + 1
    state["job_years"] = min(float(rubric.min_years_experience), 50.0)
    state["job_education"] = rubric.required_education_level
    state["job_internships"] = rubric.internships_count
    state["job_deal_breakers"] = "\n".join(rubric.deal_breakers)


def _job_draft(weights: Weights) -> JobDraft:
    state = st.session_state
    title, location = state["job_title"].strip(), state["job_location"].strip()
    skills = skills_from_rows(state["job_table"].to_dict("records"))
    return JobDraft(
        title=title,
        company=state["job_company"].strip(),
        location=location,
        raw_jd=state["job_jd"].strip(),
        rubric=JobRubric(
            title=title,
            must_have_skills=skills.must_have,
            nice_to_have_skills=skills.nice_to_have,
            min_years_experience=state["job_years"],
            internships_count=state["job_internships"],
            required_education_level=state["job_education"],
            location=location or None,
            deal_breakers=lines(state["job_deal_breakers"]),
            skill_aliases=skills.aliases,
        ),
        weights=weights,
        blind_mode=state["job_blind"],
    )
