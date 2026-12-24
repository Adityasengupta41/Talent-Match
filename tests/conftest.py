import logging
from collections.abc import Iterator

import httpx
import pytest


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail any test that would reach a real service. Supabase and Groq both use httpx."""

    def refuse(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"a test tried to reach {request.url.host}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)


@pytest.fixture(autouse=True)
def logging_restored() -> Iterator[None]:
    """Undo `setup_logging`, which the command line calls."""
    root, httpx_logger = logging.getLogger(), logging.getLogger("httpx")
    before = logging.getLogRecordFactory(), root.level, root.handlers[:], httpx_logger.level
    yield
    logging.setLogRecordFactory(before[0])
    root.setLevel(before[1])
    root.handlers[:] = before[2]
    httpx_logger.setLevel(before[3])
