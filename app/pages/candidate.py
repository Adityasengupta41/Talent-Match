"""Candidate dashboard."""

import streamlit as st

from talentmatch.db.client import DataError
from talentmatch.db.data import Data, MyResume
from talentmatch.ui.auth import require_role, sidebar_account
from talentmatch.ui.cards import profile_card
from talentmatch.ui.services import get_pipeline
from talentmatch.ui.uploads import READ_ERRORS, SAME_CV, NewFile, replace_cv, upload_problem

# The picker keeps its file on every rerun, so these remember that the file was dealt with.
HANDLED_KEY = "cv_handled_hash"
MESSAGE_KEY = "cv_message"
MAX_UPLOAD_MB = 5


@st.cache_data(ttl=30, show_spinner=False)
def load_resume(user_id: str, _data: Data) -> MyResume | None:
    return _data.my_resume()


def cv_upload(data: Data, resume: MyResume | None) -> None:
    picked = st.file_uploader(
        "Your CV (PDF or DOCX, up to 5 MB)",
        type=["pdf", "docx"],
        max_upload_size=MAX_UPLOAD_MB,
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


def main() -> None:
    user = require_role("candidate")
    sidebar_account()
    st.title("Candidate dashboard")
    try:
        data = Data(st.session_state)
        resume = load_resume(user.id, data)
        with st.expander("Upload a different CV" if resume else "Upload your CV", expanded=True):
            cv_upload(data, resume)
    except DataError as error:
        st.error(str(error))
        return
    if resume is None:
        st.info("Upload your CV above to see how well you fit every open job.")
        return
    st.subheader("What we understood")
    st.html(profile_card(resume.profile))
    st.caption("Wrong? Edit your CV and upload it again.")


main()
