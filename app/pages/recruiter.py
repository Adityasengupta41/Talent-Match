"""Recruiter dashboard."""

from contextlib import suppress

import streamlit as st

from talentmatch.db.client import DataError
from talentmatch.db.data import Data, MyJob
from talentmatch.ui.auth import require_role, sidebar_account
from talentmatch.ui.bulk_upload import bulk_upload
from talentmatch.ui.cards import my_job_card
from talentmatch.ui.job_editor import job_editor, open_editor
from talentmatch.ui.results_view import clear_results, results
from talentmatch.ui.services import get_pipeline

# The id of the job being edited, or NEW_JOB. Without it, the page shows the list of jobs.
EDITING_KEY = "editing_job"
NEW_JOB = "new"
# The id of the job whose candidates are shown.
OPEN_KEY = "open_job"


@st.cache_data(ttl=30, show_spinner=False)
def load_jobs(user_id: str, _data: Data) -> list[MyJob]:
    return _data.my_jobs()


def jobs_view(data: Data) -> None:
    if st.button("New job", type="primary"):
        edit(None)
    jobs = load_jobs(data.user.id, data)
    if not jobs:
        st.info("You have no jobs yet. Press “New job” and paste a job description to start.")
    for job in jobs:
        with st.container(key=f"card-{job.id}"):
            st.html(my_job_card(job))
            job_buttons(job, data)


def job_buttons(job: MyJob, data: Data) -> None:
    with st.container(horizontal=True):
        if st.button("Candidates", key=f"candidates-{job.id}", type="primary"):
            st.session_state[OPEN_KEY] = job.id
            clear_results()
            st.rerun()
        if st.button("Edit", key=f"edit-{job.id}"):
            edit(job)
        if st.button("Close job" if job.is_open else "Reopen job", key=f"open-{job.id}"):
            data.set_job_open(job.id, not job.is_open)
            load_jobs.clear()
            st.rerun()


def edit(job: MyJob | None) -> None:
    open_editor(job)
    st.session_state[EDITING_KEY] = job.id if job else NEW_JOB
    st.rerun()


def editor_view(data: Data, job_id: str) -> None:
    if st.button("← My jobs"):
        show_jobs()
    st.subheader("New job" if job_id == NEW_JOB else "Edit job")
    draft = job_editor()
    if draft is None:
        return
    with st.spinner("Saving and scoring candidates…"):
        if job_id == NEW_JOB:
            job_id = data.create_job(draft)
        else:
            data.update_job(job_id, draft)
        # The job is already saved, and scores are brought up to date again later.
        with suppress(DataError):
            get_pipeline().score_job(job_id)
    load_jobs.clear()
    show_jobs()


def candidates_view(data: Data, job_id: str) -> None:
    if st.button("← My jobs"):
        show_jobs()
    job = next((job for job in load_jobs(data.user.id, data) if job.id == job_id), None)
    if job is None:
        st.info("This job no longer exists.")
        return
    st.html(my_job_card(job))
    with st.expander("Upload resumes", expanded=True):
        if bulk_upload(data, job_id):
            clear_results()
            load_jobs.clear()
            st.rerun()
    results(data, job_id)


def show_jobs() -> None:
    st.session_state.pop(EDITING_KEY, None)
    st.session_state.pop(OPEN_KEY, None)
    st.rerun()


def main() -> None:
    require_role("recruiter")
    sidebar_account()
    st.title("Recruiter dashboard")
    try:
        data = Data(st.session_state)
        if EDITING_KEY in st.session_state:
            editor_view(data, st.session_state[EDITING_KEY])
        elif OPEN_KEY in st.session_state:
            candidates_view(data, st.session_state[OPEN_KEY])
        else:
            jobs_view(data)
    except DataError as error:
        st.error(str(error))


main()
