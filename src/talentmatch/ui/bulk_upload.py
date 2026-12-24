"""The upload box for many resumes on a job's page."""

import streamlit as st

from talentmatch.core.extract import MAX_FILE_BYTES
from talentmatch.db.data import Data
from talentmatch.ui import services
from talentmatch.ui.bulk import (
    MAX_FILES,
    BulkOutcome,
    Pacer,
    add_files,
    estimate,
    new_hashes,
)
from talentmatch.ui.uploads import FILE_TYPES, NewFile

OUTCOME_KEY = "bulk_outcome"  # (job id, outcome of the last upload)
PICKER_KEY = "bulk_picker_number"  # a new number empties the picker
STATUS_NAMES = {"added": "✅ Added", "duplicate": "Duplicate", "failed": "⚠️ Failed"}


def bulk_upload(data: Data, job_id: str) -> bool:
    """Draw the box. Returns True right after an upload, when the job has new candidates."""
    state = st.session_state
    number = state.setdefault(PICKER_KEY, 0)
    picked = st.file_uploader(
        f"Resumes for this job (PDF or DOCX, up to {MAX_FILES} at once)",
        type=list(FILE_TYPES),
        accept_multiple_files=True,
        max_upload_size=MAX_FILE_BYTES // (1024 * 1024),
        key=f"bulk_files_{number}",
    )
    outcome_job, outcome = state.get(OUTCOME_KEY, (None, None))
    if outcome and outcome_job == job_id:
        _show_outcome(outcome)
    if not picked:
        return False
    if len(picked) > MAX_FILES:
        st.error(f"Please choose at most {MAX_FILES} files at once.")
        return False
    files = [NewFile(file.name, file.getvalue()) for file in picked]
    pipeline = services.get_pipeline()
    new = new_hashes(files, data.my_bulk_hashes(job_id))
    st.caption(estimate(len(new), len(pipeline.unread_files(new))))
    if not st.button("Add to this job", type="primary"):
        return False
    bar = st.progress(0.0)
    outcome = add_files(
        files,
        job_id,
        data,
        pipeline,
        Pacer(pipeline.llm_usage),
        lambda done, text: bar.progress(done / len(files), text),
    )
    state[OUTCOME_KEY] = (job_id, outcome)
    state[PICKER_KEY] = number + 1
    return True


def _show_outcome(outcome: BulkOutcome) -> None:
    if outcome.left:
        st.warning(
            f"Today's limit for reading new resumes is used up. {outcome.left} of the files are "
            "left. The files listed below are done. Upload the rest again tomorrow."
        )
    st.dataframe(
        [
            {"File": r.name, "Result": STATUS_NAMES[r.status], "Reason": r.reason}
            for r in outcome.results
        ],
        hide_index=True,
    )
