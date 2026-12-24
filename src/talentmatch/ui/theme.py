"""Shared look of every page. Colours of the widgets are in `.streamlit/config.toml`."""

import streamlit as st

CSS = """
<style>
.stApp { font-family: Inter, "Segoe UI", system-ui, sans-serif; }
.card, [class*="st-key-card-"] {
    background: #1a1f29;
    border: 1px solid #2c3442;
    border-radius: 14px;
    padding: 1.25rem 1.5rem;
}
.card h3, .card-head h3 { margin: 0 0 0.35rem; padding: 0; font-size: 1.15rem; }
.card p { margin: 0; color: #aab3c5; }
.muted { color: #aab3c5; font-size: 0.9rem; }
.badge-apply, .badge-stretch, .badge-skip, .badge-open, .badge-closed, .tag,
.badge-high, .badge-medium, .badge-low, .badge-warn {
    display: inline-block;
    border-radius: 999px;
    padding: 0.15rem 0.7rem;
    font-size: 0.8rem;
    font-weight: 600;
}
.badge-apply { background: #12372a; color: #6ee7a8; }
.badge-stretch { background: #3d2f0d; color: #fcd34d; }
.badge-skip { background: #2c3442; color: #c3cad8; }
.tag { background: #1d2a4d; color: #a9bcff; }
.card-head { display: flex; justify-content: space-between; gap: 1rem; align-items: flex-start; }
.card-score { text-align: right; white-space: nowrap; }
.card-score strong { font-size: 1.7rem; line-height: 1.1; }
.card-score small { color: #aab3c5; }
.facts { display: flex; flex-wrap: wrap; gap: 0.5rem 2rem; margin: 0.5rem 0 0.25rem; }
.facts span { display: block; color: #aab3c5; font-size: 0.8rem; }
.chip-title { color: #aab3c5; font-size: 0.8rem; margin: 0.8rem 0 0.35rem; }
.chips { display: flex; flex-wrap: wrap; gap: 0.4rem; align-items: flex-start; }
.chip {
    background: #232a37;
    border: 1px solid #343e50;
    border-radius: 10px;
    padding: 0.15rem 0.65rem;
    font-size: 0.85rem;
    max-width: 100%;
    overflow-wrap: anywhere;
}
.chip summary { cursor: pointer; list-style: none; }
.chip summary::-webkit-details-marker { display: none; }
.chip-good { background: #12302a; border-color: #1f5a47; color: #a7f3cf; }
.chip-must { background: #41191d; border-color: #7f2d35; color: #fecaca; }
.chip-nice { background: #33290f; border-color: #6b5417; color: #fde68a; }
.quote { margin: 0.35rem 0; color: #e8ebf2; font-style: italic; }
.quote span { display: block; color: #aab3c5; font-size: 0.75rem; font-style: normal; }
.badge-open { background: #12372a; color: #6ee7a8; }
.badge-closed { background: #2c3442; color: #c3cad8; }
.badge-high { background: #12372a; color: #6ee7a8; }
.badge-medium, .badge-warn { background: #3d2f0d; color: #fcd34d; }
.badge-low { background: #41191d; color: #fecaca; }
.card-head + .chips { margin-top: 0.6rem; }
.check { border-left: 3px solid #6b5417; padding-left: 0.8rem; margin-top: 0.9rem; }
.check-fail { border-color: #7f2d35; }
.note { border-left: 3px solid #6d8bff; padding: 0.1rem 0 0.1rem 0.8rem; margin-top: 0.9rem; }
.bars { display: grid; gap: 0.35rem; margin-top: 0.8rem; font-size: 0.85rem; }
.bars div { display: grid; grid-template-columns: 6rem 1fr 3rem; gap: 0.6rem; align-items: center; }
.bars i { display: block; height: 6px; border-radius: 3px; background: #2c3442; overflow: hidden; }
.bars i b { display: block; height: 100%; background: #6d8bff; }
.bars em { font-style: normal; color: #aab3c5; text-align: right; }
</style>
"""


def apply_theme() -> None:
    st.html(CSS)
