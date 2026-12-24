"""Candidate dashboard."""

from contextlib import suppress

import streamlit as st

from talentmatch.core.extract import MAX_FILE_BYTES
from talentmatch.core.pipeline import outdated_matches
from talentmatch.db.client import DataError
from talentmatch.db.data import Data, MyMatch, MyResume, OpenJob
from talentmatch.ui.auth import require_role, sidebar_account
from talentmatch.ui.cards import health_card, job_card, profile_card
from talentmatch.ui.job_list import RankedJob, filter_jobs, most_common_gap, rank_jobs
from talentmatch.ui.services import get_pipeline
from talentmatch.ui.uploads import READ_ERRORS, SAME_CV, NewFile, replace_cv, upload_problem

# The picker keeps its file on every rerun, so these remember that the file was dealt with.
HANDLED_KEY = "cv_handled_hash"
MESSAGE_KEY = "cv_message"
# Hashes of matches still missing after scoring, so that they are not asked for on every rerun.
UNSCORABLE_KEY = "unscorable_matches"


@st.cache_data(ttl=30, show_spinner=False)
def load_resume(user_id: str, _data: Data) -> MyResume | None:
    return _data.my_resume()


@st.cache_data(ttl=30, show_spinner=False)
def load_jobs(
    user_id: str, resume_id: str, _data: Data
) -> tuple[list[OpenJob], list[MyMatch], set[str]]:
    return _data.open_jobs(), _data.my_matches(resume_id), _data.my_applications()


def cv_upload(data: Data, resume: MyResume | None) -> None:
    picked = st.file_uploader(
        "Your CV (PDF or DOCX, up to 5 MB)",
        type=["pdf", "docx"],
        max_upload_size=MAX_FILE_BYTES // (1024 * 1024),
        key="cv_file",
    )
    if picked is None:
        st.session_state.pop(HANDLED_KEY, None)
        return
    file = NewFile(picked.name, picked.getvalue())
    if st.session_state.get(HANDLED_KEY) != file.sha256:
        st.session_state[MESSAGE_KEY] = handle_upload(file, data, resume)
        st.session_state[HANDLED_KEY] = file.sha256
        load_resume.clear()
        load_jobs.clear()
        st.rerun()
    kind, message = st.session_state[MESSAGE_KEY]
    {"success": st.success, "info": st.info, "error": st.error}[kind](message)
    if kind == "error" and st.button("Try again"):
        del st.session_state[HANDLED_KEY]
        st.rerun()


def handle_upload(file: NewFile, data: Data, resume: MyResume | None) -> tuple[str, str]:
    """Return the kind of message to show, and the message."""
    problem = upload_problem(file)
    if problem is not None:
        return "error", problem
    if resume is not None and resume.file_hash == file.sha256:
        return "info", SAME_CV
    with st.status("Uploading", expanded=True) as status:
        try:
            replace_cv(file, data, get_pipeline(), lambda step: status.update(label=step))
        except READ_ERRORS as error:
            status.update(label="Stopped", state="error")
            kept = " Your previous CV is still in use." if resume else ""
            return "error", f"{error}{kept}"
        status.update(state="complete")
    return "success", "Your CV is ready."


def current_jobs(data: Data, resume: MyResume) -> list[RankedJob]:
    """Rank the open jobs, after scoring those that are new or changed since the last visit."""
    outdated = outdated_hashes(data, resume)
    if outdated - st.session_state.get(UNSCORABLE_KEY, set()):
        try:
            with st.spinner("Updating your matches…"):
                get_pipeline().score_resume(resume.id)
        except DataError:
            st.warning("Some scores could not be updated. Reload in a minute to try again.")
        else:
            load_jobs.clear()
            load_resume.clear()  # scoring also renews an old health report
            st.session_state[UNSCORABLE_KEY] = outdated_hashes(data, resume)
    return rank_jobs(*load_jobs(data.user.id, resume.id, data))


def outdated_hashes(data: Data, resume: MyResume) -> set[str]:
    jobs, matches, _ = load_jobs(data.user.id, resume.id, data)
    stored = {match.job_id: match.inputs_hash for match in matches}
    return set(outdated_matches(resume.profile, jobs, stored).values())


def job_list(data: Data, resume: MyResume) -> None:
    st.subheader("Your jobs")
    ranked = current_jobs(data, resume)
    if not ranked:
        st.info("There are no open jobs right now. Check back soon.")
        return
    if all(item.match.label == "Skip" for item in ranked):
        gap = most_common_gap(ranked)
        st.info("No strong fit yet, but every job below shows exactly what would raise your score.")
        if gap:
            # st.text, because a recruiter wrote the skill's name.
            st.text(f"Start here: {gap} is the must-have you miss most often.")
    left, middle, right = st.columns([2, 1, 2], vertical_alignment="bottom")
    labels = left.pills("Label", ["Apply", "Stretch", "Skip"], selection_mode="multi", key="labels")
    applied_only = middle.toggle("Applied only", key="applied_only")
    search = right.text_input("Search job titles", key="job_search")
    shown = filter_jobs(ranked, labels, applied_only, search)
    if not shown:
        st.info("No job matches these filters.")
    for item in shown:
        with st.container(key=f"card-{item.job.id}"):
            st.html(job_card(item))
            apply_buttons(item, data, resume)


def apply_buttons(item: RankedJob, data: Data, resume: MyResume) -> None:
    job_id = item.job.id
    with st.container(horizontal=True, vertical_alignment="center"):
        if item.applied:
            st.html('<span class="tag">Applied ✓</span>', width="content")
            if st.button("Withdraw", key=f"withdraw-{job_id}", type="tertiary"):
                data.withdraw(job_id)
                load_jobs.clear()
                st.rerun()
        elif st.button("Apply", key=f"apply-{job_id}", type="primary"):
            with st.spinner("Applying…"):
                data.apply(job_id)
                load_jobs.clear()
                # The application is already saved. If this fails, the recruiter's page catches up.
                with suppress(DataError):
                    get_pipeline().on_application(job_id, resume.id)
            st.rerun()


def main() -> None:
    user = require_role("candidate")
    sidebar_account()
    st.title("Candidate dashboard")
    try:
        data = Data(st.session_state)
        resume = load_resume(user.id, data)
        with st.expander("Upload a different CV" if resume else "Upload your CV", expanded=True):
            cv_upload(data, resume)
        if resume is None:
            st.info("Upload your CV above to see how well you fit every open job.")
            return
        with st.expander("What we understood", expanded=True):
            st.html(profile_card(resume.profile))
            st.caption("Wrong? Edit your CV and upload it again.")
            if resume.health:
                st.html(health_card(resume.health, resume.profile))
        job_list(data, resume)
    except DataError as error:
        st.error(str(error))


main()
