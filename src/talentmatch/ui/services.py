"""Backend objects that every browser session shares. None of them holds a user's data."""

import streamlit as st

from talentmatch.core.embeddings import get_embedder
from talentmatch.core.llm import get_llm
from talentmatch.core.pipeline import Pipeline
from talentmatch.db.admin import get_admin_repo


@st.cache_resource(show_spinner=False)
def get_pipeline() -> Pipeline:
    """Built once per server, so the embedding model is loaded once."""
    return Pipeline(get_admin_repo(), get_llm(), get_embedder())
