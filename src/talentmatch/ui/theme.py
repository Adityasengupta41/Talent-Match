"""Shared look of every page. Colours of the widgets are in `.streamlit/config.toml`."""

import streamlit as st

CSS = """
<style>
.stApp { font-family: Inter, "Segoe UI", system-ui, sans-serif; }
.card {
    background: #1a1f29;
    border: 1px solid #2c3442;
    border-radius: 12px;
    padding: 1.25rem 1.5rem;
}
.card h3 { margin: 0 0 0.35rem; padding: 0; font-size: 1.15rem; }
.card p { margin: 0; color: #aab3c5; }
.badge-apply, .badge-stretch, .badge-skip {
    display: inline-block;
    border-radius: 999px;
    padding: 0.15rem 0.7rem;
    font-size: 0.8rem;
    font-weight: 600;
}
.badge-apply { background: #12372a; color: #6ee7a8; }
.badge-stretch { background: #3d2f0d; color: #fcd34d; }
.badge-skip { background: #2c3442; color: #c3cad8; }
</style>
"""


def apply_theme() -> None:
    st.html(CSS)
