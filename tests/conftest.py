import httpx
import pytest
import streamlit as st


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that would reach a real service. Supabase and Groq both use httpx."""

    def refuse(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"a test tried to reach {request.url.host}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)


@pytest.fixture(autouse=True)
def empty_page_cache() -> None:
    """Page tests share one process and one user id, so they would see each other's data."""
    st.cache_data.clear()
