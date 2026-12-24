"""Recruiter dashboard."""

import streamlit as st

from talentmatch.ui.auth import require_role, sidebar_account

require_role("recruiter")
sidebar_account()

st.title("Recruiter dashboard")
st.html('<div class="card"><h3>Welcome</h3><p>Your dashboard is coming in Block 4.</p></div>')
