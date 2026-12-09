"""Offline test helpers.

The main helper is a transport that replays prepared responses and records requests.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from archcheck.adapters.base import HttpClient

CASSETTES = Path(__file__).parent / "adapters" / "cassettes"


def cassette(adapter: str, name: str) -> Any:
    return json.loads((CASSETTES / adapter / f"{name}.json").read_text())


@dataclass
class FakeResponse:
    status_code: int
    body: Any = None
    headers: dict[str, str] = field(default_factory=dict)
    raw_text: str | None = None

    @property
    def text(self) -> str:
        return self.raw_text if self.raw_text is not None else json.dumps(self.body)

    def json(self) -> Any:
        if self.raw_text is not None:
            return json.loads(self.raw_text)
        return self.body


@dataclass
class FakeTransport:
    """Each call takes the next item from the list: a FakeResponse, or an exception to raise."""

    queue: list[Any] = field(default_factory=list)
    repeat_last: bool = False
    requests: list[dict[str, Any]] = field(default_factory=list)

    def __call__(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.requests.append({"method": method, "url": url, **kwargs})
        item = (
            self.queue[0]
            if (self.repeat_last and len(self.queue) == 1)
            else self.queue.pop(0)
        )
        if isinstance(item, BaseException):
            raise item
        return item


def make_client(transport: FakeTransport) -> HttpClient:
    sleeps: list[float] = []
    client = HttpClient(
        rate_limit_per_s=1000.0,
        transport=transport,
        sleep=sleeps.append,
        backoff_s=0.01,
    )
    client.sleeps = sleeps  # type: ignore[attr-defined]
    return client


@pytest.fixture
def ok_two() -> FakeResponse:
    return FakeResponse(200, cassette("noirlab_archive", "find_two_exposures"))


@pytest.fixture
def ok_empty() -> FakeResponse:
    return FakeResponse(200, cassette("noirlab_archive", "find_empty"))
