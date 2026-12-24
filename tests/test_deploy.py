"""The commands that a deployment uses: `talentmatch warmup` and `talentmatch smoke`."""

from collections.abc import Callable

import httpx
import pytest

from talentmatch import cli
from talentmatch.config import EMBEDDING_CACHE_DIR, EMBEDDING_DIMENSIONS, PROJECT_ROOT

PAGE = '<html><body><div id="root"></div></body></html>'


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def run_smoke(reply: Callable[[httpx.Request], httpx.Response], clock: Clock) -> int:
    with httpx.Client(transport=httpx.MockTransport(reply)) as http:
        return cli.smoke("https://app.example/", http, clock, clock.sleep)


def test_smoke_waits_for_a_cold_start(capsys: pytest.CaptureFixture[str]) -> None:
    clock = Clock()

    def reply(request: httpx.Request) -> httpx.Response:
        if clock.now < 30:
            raise httpx.ConnectError("not up yet")
        if clock.now < 60:
            return httpx.Response(200, text="<html>Your service is waking up</html>")
        return httpx.Response(200, text="ok" if request.url.path == "/_stcore/health" else PAGE)

    assert run_smoke(reply, clock) == 0
    assert clock.now == 60
    assert capsys.readouterr().out.count("OK ") == 2


def test_smoke_gives_up_after_the_cold_start_time(capsys: pytest.CaptureFixture[str]) -> None:
    clock = Clock()
    assert run_smoke(lambda request: httpx.Response(503), clock) == 1
    assert 110 < clock.now <= cli.COLD_START_SECONDS
    assert "FAIL  Health: answered 503" in capsys.readouterr().out


def test_smoke_fails_if_only_the_health_check_works(capsys: pytest.CaptureFixture[str]) -> None:
    def reply(request: httpx.Request) -> httpx.Response:
        healthy = request.url.path == "/_stcore/health"
        return httpx.Response(200, text="ok") if healthy else httpx.Response(404)

    assert run_smoke(reply, Clock()) == 1
    assert "FAIL  Page: answered 404" in capsys.readouterr().out


@pytest.mark.parametrize("url", ["localhost:8501", "example.com", "ftp://example.com"])
def test_smoke_refuses_an_incomplete_address(url: str) -> None:
    with pytest.raises(SystemExit):
        cli.main(["smoke", url])


def test_warmup_reports_success_and_failure(capsys: pytest.CaptureFixture[str]) -> None:
    class Model:
        def embed(self, documents: list[str]) -> list[list[float]]:
            return [[0.0] * EMBEDDING_DIMENSIONS for _ in documents]

    def broken() -> Model:
        raise ValueError("could not download")

    assert cli.warmup(Model) == 0
    assert cli.warmup(broken) == 1
    output = capsys.readouterr().out
    assert "OK    Embeddings: 384 numbers" in output
    assert "FAIL  Embeddings: ValueError: could not download" in output


def test_the_model_is_kept_inside_the_project() -> None:
    """Render keeps only the project folder between the build and the running server."""
    assert EMBEDDING_CACHE_DIR.is_relative_to(PROJECT_ROOT)
