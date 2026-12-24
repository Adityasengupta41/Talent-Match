"""A job's ranked candidates, as the recruiter sees them."""

import streamlit as st

from talentmatch.db.client import DataError
from talentmatch.db.data import Candidate, Data
from talentmatch.ui import services
from talentmatch.ui.cards import REVIEW_MANUALLY, candidate_card
from talentmatch.ui.results import (
    all_weak,
    display_name,
    needs_human_look,
    ranking_csv,
    review_reasons,
    source_name,
)

TOP_CHOICES = [3, 4, 5]
# The job whose scores were brought up to date since its page was opened.
SCORED_KEY = "results_scored_job"
STATUS_ERROR_KEY = "results_status_error"


@st.cache_data(ttl=30, show_spinner=False)
def load_candidates(user_id: str, job_id: str, _data: Data) -> list[Candidate]:
    return _data.job_matches(job_id)


def clear_results() -> None:
    """Score the job again when its results are drawn next. Unchanged candidates cost nothing."""
    st.session_state.pop(SCORED_KEY, None)
    load_candidates.clear()


def results(data: Data, job_id: str) -> None:
    if st.session_state.get(SCORED_KEY) != job_id:
        _score(job_id)
    candidates = load_candidates(data.user.id, job_id, data)
    st.subheader("Candidates")
    if not candidates:
        st.info(
            "No candidates yet. Upload resumes above. People who apply through TalentMatch "
            "appear here by themselves."
        )
        return
    blind_banner(candidates)
    top = _toolbar(candidates, job_id)
    if all_weak(candidates):
        st.info("Every candidate is below 50. Check whether the must-haves are too strict.")
    if STATUS_ERROR_KEY in st.session_state:
        st.error(st.session_state.pop(STATUS_ERROR_KEY))
    for place, candidate in enumerate(candidates[:top], start=1):
        with st.container(key=f"card-{candidate.match_id}"):
            st.html(candidate_card(candidate, place))
            _candidate_buttons(candidate, data)
    human_look(candidates)
    if len(candidates) > top:
        st.subheader("Everyone else")
        _table(list(enumerate(candidates, start=1))[top:], key="other_candidates")


def blind_banner(candidates: list[Candidate]) -> None:
    if any(candidate.blind_mode for candidate in candidates):
        st.info(
            "Blind screening is on: identities are hidden until you shortlist and reveal.",
            icon=":material/visibility_off:",
        )


def human_look(candidates: list[Candidate]) -> None:
    """List every candidate whose CV may have been misread. Draws nothing if there are none."""
    unsure = needs_human_look(candidates)
    if unsure:
        st.subheader("Needs a human look")
        st.caption(f"{REVIEW_MANUALLY}, so the score may be wrong.")
        _table(unsure, key="human_look")


def _score(job_id: str) -> None:
    try:
        with st.spinner("Scoring candidates…"):
            services.get_pipeline().score_job(job_id)
    except DataError:
        st.warning("Some scores could not be updated. Press “Re-score” in a minute.")
    st.session_state[SCORED_KEY] = job_id
    load_candidates.clear()


def _toolbar(candidates: list[Candidate], job_id: str) -> int:
    """Return how many top candidates to show as cards."""
    with st.container(horizontal=True, vertical_alignment="bottom"):
        top = st.segmented_control(
            "Top candidates", TOP_CHOICES, default=TOP_CHOICES[-1], required=True, key="top_count"
        )
        if st.button("Re-score"):
            clear_results()
            st.rerun()
        st.download_button(
            "Download CSV",
            ranking_csv(candidates),
            file_name="talentmatch-ranking.csv",
            mime="text/csv",
            on_click="ignore",
        )
    return top


def _candidate_buttons(candidate: Candidate, data: Data) -> None:
    key = f"shortlist-{candidate.match_id}"
    # The database decides, or a second tab could undo what this one did.
    st.session_state[key] = candidate.status == "shortlisted"
    with st.container(horizontal=True, vertical_alignment="center"):
        st.toggle("Shortlist", key=key, on_change=_save_shortlist, args=(data, candidate, key))
        identity_buttons(candidate, data)


def identity_buttons(candidate: Candidate, data: Data) -> None:
    """Offer the CV, or on a hidden candidate the reveal, which needs a shortlisted one."""
    if candidate.is_hidden:
        if candidate.status == "shortlisted":
            reveal_button(candidate, data)
        return
    if st.button("View CV", key=f"cv-{candidate.match_id}"):
        st.link_button("Open CV (link works for 5 minutes)", data.cv_link(candidate.match_id))
    if candidate.blind_mode:
        st.caption(f"Revealed on {candidate.revealed_at:%d %b %Y}")


def reveal_button(candidate: Candidate, data: Data) -> None:
    with st.popover("Reveal identity"):
        st.write("This is recorded and can't be undone.")
        st.button(
            "Yes, reveal",
            key=f"reveal-{candidate.match_id}",
            type="primary",
            on_click=_save_reveal,
            args=(data, candidate),
        )


def _save_reveal(data: Data, candidate: Candidate) -> None:
    try:
        data.reveal(candidate.match_id)
    except DataError as error:
        st.session_state[STATUS_ERROR_KEY] = str(error)
    load_candidates.clear()


def _save_shortlist(data: Data, candidate: Candidate, key: str) -> None:
    try:
        data.set_match_status(candidate.match_id, "shortlisted" if st.session_state[key] else "new")
    except DataError as error:
        st.session_state[STATUS_ERROR_KEY] = str(error)
    load_candidates.clear()


def _table(placed: list[tuple[int, Candidate]], key: str) -> None:
    st.dataframe(
        [
            {
                "#": place,
                "Name": display_name(candidate, place),
                "Score": int(candidate.score),
                "Label": candidate.label,
                "Missing must-haves": ", ".join(candidate.missing_must_have),
                "Flags": ", ".join(review_reasons(candidate.health)),
                "Status": candidate.status,
                "Source": source_name(candidate),
            }
            for place, candidate in placed
        ],
        hide_index=True,
        key=key,
    )
