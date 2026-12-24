"""Candidate dashboard."""

import streamlit as st

from talentmatch.ui.auth import require_role, sidebar_account

require_role("candidate")
sidebar_account()

st.title("Candidate dashboard")
st.html('<div class="card"><h3>Welcome</h3><p>Your dashboard is coming in Block 3.</p></div>')
