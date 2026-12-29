import io

import pytest
import requests
from conftest import FakeResponse, FakeTransport, make_client

from archcheck.adapters.base import (
    ArchiveAdapter,
    ArchiveAPIError,
    CredentialError,
    SourceUnavailable,
)


def test_retries_then_succeeds():
    t = FakeTransport([FakeResponse(500), FakeResponse(200, {"ok": 1})])
    c = make_client(t)
    assert c.request_json("GET", "https://x.example/a") == {"ok": 1}
    assert len(t.requests) == 2


def test_honours_retry_after():
    t = FakeTransport(
        [FakeResponse(429, headers={"Retry-After": "7"}), FakeResponse(200, {})]
    )
    c = make_client(t)
    c.request_json("GET", "https://x.example/a")
    assert 7.0 in c.sleeps


def test_persistent_5xx_raises_unavailable():
    t = FakeTransport([FakeResponse(503)], repeat_last=True)
    with pytest.raises(SourceUnavailable):
        make_client(t).request_json("GET", "https://x.example/a")
    assert len(t.requests) == 4


def test_timeout_raises_unavailable():
    t = FakeTransport([requests.Timeout()], repeat_last=True)
    with pytest.raises(SourceUnavailable, match="after 2 attempts"):
        make_client(t).request_json("GET", "https://x.example/a")
    # A slow query is sent once more, not three more times (review of #122).
    assert len(t.requests) == 2


def test_a_timeout_then_an_answer_succeeds():
    t = FakeTransport([requests.Timeout(), FakeResponse(200, {"ok": 1})])
    assert make_client(t).request_json("GET", "https://x.example/a") == {"ok": 1}


def test_each_adapter_sets_its_own_timeout():
    from archcheck.adapters.cadc_ssois import CadcSsoisAdapter
    from archcheck.adapters.noirlab_archive import NoirlabArchiveAdapter

    assert NoirlabArchiveAdapter().http.timeout_s == 180.0
    assert CadcSsoisAdapter().http.timeout_s == 60.0


@pytest.mark.parametrize("code", [401, 403])
def test_auth_errors(code):
    with pytest.raises(CredentialError):
        make_client(FakeTransport([FakeResponse(code)])).request_json(
            "GET", "https://x.example/a"
        )


def test_other_4xx_and_bad_body_are_api_errors():
    with pytest.raises(ArchiveAPIError):
        make_client(FakeTransport([FakeResponse(400, {})])).request_json(
            "GET", "https://x.example/a"
        )
    with pytest.raises(ArchiveAPIError):
        make_client(FakeTransport([FakeResponse(200, raw_text="<html>")])).request_json(
            "GET", "https://x.example/a"
        )


@pytest.mark.parametrize("name", ["Range", "range"])
def test_206_is_accepted_for_a_range_request_in_any_case(name):
    t = FakeTransport([FakeResponse(206, {"ok": 1})])
    got = make_client(t).request_json(
        "GET", "https://x.example/a", headers={name: "bytes=0-9"}
    )
    assert got == {"ok": 1}


@pytest.mark.parametrize("code", [204, 206])
def test_a_2xx_answer_other_than_200_is_an_api_error(code):
    # A partial answer looks complete, and missing rows would reject data.
    with pytest.raises(ArchiveAPIError, match=f"HTTP {code}"):
        make_client(FakeTransport([FakeResponse(code, {})])).request_json(
            "GET", "https://x.example/a"
        )


def test_user_agent_and_timeout_sent():
    t = FakeTransport([FakeResponse(200, {})])
    make_client(t).request_json("GET", "https://x.example/a")
    assert t.requests[0]["headers"]["User-Agent"].startswith("archcheck/")
    assert t.requests[0]["timeout"] > 0


def test_rate_limit_sleeps_between_requests():
    from archcheck.adapters.base import HttpClient

    sleeps = []
    now = [0.0]
    c = HttpClient(
        rate_limit_per_s=1.0,
        transport=FakeTransport([FakeResponse(200, {})], repeat_last=True),
        sleep=sleeps.append,
        clock=lambda: now[0],
    )
    c.request_json("GET", "https://x.example/a")
    c.request_json("GET", "https://x.example/a")
    assert sleeps and sleeps[0] == pytest.approx(1.0)


def test_error_messages_do_not_leak_headers():
    t = FakeTransport([FakeResponse(403)])
    with pytest.raises(CredentialError) as exc:
        make_client(t).request_json(
            "GET", "https://x.example/a", headers={"Authorization": "Bearer SECRET"}
        )
    assert "SECRET" not in str(exc.value)


def test_no_sleep_after_the_last_attempt():
    t = FakeTransport([FakeResponse(503)], repeat_last=True)
    c = make_client(t)
    with pytest.raises(SourceUnavailable):
        c.request_json("GET", "https://x.example/a")
    assert len(t.requests) == 4
    retry_waits = [s for s in c.sleeps if s >= 0.01]  # leave out the rate-limit waits
    assert retry_waits == [0.01, 0.02, 0.04]  # three waits between four attempts


def test_broken_download_raises_unavailable():
    t = FakeTransport([requests.exceptions.ChunkedEncodingError()], repeat_last=True)
    with pytest.raises(SourceUnavailable, match="ChunkedEncodingError"):
        make_client(t).request_json("GET", "https://x.example/a")


def test_allowed_hosts_refuses_other_hosts_before_sending():
    t = FakeTransport([FakeResponse(200, {})])
    c = make_client(t)
    c.allowed_hosts = frozenset({"x.example"})
    with pytest.raises(ArchiveAPIError, match="allowed_hosts"):
        c.request_json("GET", "https://y.example/a", headers={"Authorization": "x"})
    assert t.requests == []
    assert c.request_json("GET", "https://x.example/a") == {}


def test_redirect_to_an_allowed_host_is_followed_as_get():
    t = FakeTransport(
        [
            FakeResponse(303, headers={"Location": "/results/1"}),
            FakeResponse(200, {"ok": 1}),
        ]
    )
    c = make_client(t)
    c.allowed_hosts = frozenset({"x.example"})
    assert c.request_json("POST", "https://x.example/sync", params={"q": 1}) == {
        "ok": 1
    }
    second = t.requests[1]
    assert (second["method"], second["url"]) == ("GET", "https://x.example/results/1")
    assert second["params"] is None


def test_redirect_to_another_host_is_refused_before_sending():
    # The token in the headers must never reach a host the adapter did not name.
    t = FakeTransport(
        [FakeResponse(302, headers={"Location": "https://evil.example/a"})]
    )
    c = make_client(t)
    c.allowed_hosts = frozenset({"x.example"})
    with pytest.raises(ArchiveAPIError, match="allowed_hosts"):
        c.request_json("GET", "https://x.example/a", headers={"X-Token": "t"})
    assert len(t.requests) == 1


def test_redirect_from_https_to_http_is_refused_before_sending():
    # Following it would send the token unencrypted, even on the same host.
    t = FakeTransport([FakeResponse(302, headers={"Location": "http://x.example/a"})])
    c = make_client(t)
    c.allowed_hosts = frozenset({"x.example"})
    with pytest.raises(ArchiveAPIError, match="https to"):
        c.request_json("GET", "https://x.example/a", headers={"X-Token": "t"})
    assert len(t.requests) == 1


def test_redirect_without_location_or_in_a_loop_is_an_api_error():
    with pytest.raises(ArchiveAPIError, match="without a Location"):
        make_client(FakeTransport([FakeResponse(302)])).request_json(
            "GET", "https://x.example/a"
        )
    loop = FakeTransport(
        [FakeResponse(302, headers={"Location": "/a"})], repeat_last=True
    )
    with pytest.raises(ArchiveAPIError, match="redirects"):
        make_client(loop).request_json("GET", "https://x.example/a")


TOKEN = {"Authorization": "Bearer secret"}


@pytest.mark.parametrize("header", ["Authorization", "X-Api-Key", "X-Auth-Token"])
def test_token_is_never_sent_over_plain_http(header):
    transport = FakeTransport([FakeResponse(200, {})])
    client = make_client(transport)
    with pytest.raises(ArchiveAPIError):
        client.request_json("GET", "http://a.example/q", headers={header: "secret"})
    assert transport.requests == []


@pytest.mark.parametrize("param", ["token", "api_key"])
def test_token_in_the_query_is_never_sent_over_plain_http(param):
    transport = FakeTransport([FakeResponse(200, {})])
    with pytest.raises(ArchiveAPIError):
        make_client(transport).request_json(
            "GET", "http://a.example/q", params={param: "secret"}
        )
    assert transport.requests == []


def test_token_stays_on_a_redirect_within_the_same_host():
    transport = FakeTransport(
        [FakeResponse(303, headers={"Location": "/results/1"}), FakeResponse(200, {})]
    )
    make_client(transport).request_json("GET", "https://a.example/q", headers=TOKEN)
    assert transport.requests[1]["headers"]["Authorization"] == "Bearer secret"


def test_token_is_not_forwarded_to_another_host_on_redirect():
    transport = FakeTransport(
        [
            FakeResponse(302, headers={"Location": "https://b.example/q"}),
            FakeResponse(200, {}),
        ]
    )
    client = make_client(transport)
    client.allowed_hosts = frozenset({"a.example", "b.example"})
    client.request_json("GET", "https://a.example/q", headers=TOKEN)
    assert "Authorization" not in transport.requests[1]["headers"]


class HostA(ArchiveAdapter):
    name = "a"
    obscodes = frozenset({"T01"})
    time_scale = "UTC"
    time_convention = "MID"
    allowed_hosts = frozenset({"a.example"})

    def _query(self, obscode, window, region):
        raise AssertionError("never asked")

    def _exposure(self, row, obscode, region):
        raise AssertionError("never asked")


class HostB(HostA):
    allowed_hosts = frozenset({"b.example"})


def test_adapters_cannot_share_a_client_with_other_hosts():
    shared = make_client(FakeTransport([]))
    HostA(http=shared)
    with pytest.raises(ValueError, match="Give each adapter its own client"):
        HostB(http=shared)


class _Clock:
    """A fake clock, moved on by the fake bodies as they are read."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _real_response(body: bytes, clock: _Clock, step: float) -> requests.Response:
    """A real requests.Response whose body trickles in, one byte per read."""

    class Raw(io.BytesIO):
        def read(self, n=-1):
            clock.now += step
            return super().read(1)

    resp = requests.Response()
    resp.status_code = 200
    resp.headers["Content-Type"] = "application/json"
    resp.raw = Raw(body)
    resp.url = "https://x.example/a"
    return resp


def _slow_client(t, clock):
    c = make_client(t)
    c.clock = clock
    c.max_download_s = 10.0
    return c


def test_json_that_trickles_past_the_overall_limit_is_a_timeout():
    # Each byte arrives well within timeout_s, but the whole read takes too long.
    clock = _Clock()
    body = b'{"rows": [1, 2, 3, 4, 5, 6, 7, 8, 9]}'
    t = FakeTransport(
        [_real_response(body, clock, 1.0), _real_response(body, clock, 1.0)]
    )
    c = _slow_client(t, clock)
    with pytest.raises(SourceUnavailable, match="DownloadTooSlow after 2 attempts"):
        c.request_json("GET", "https://x.example/a")
    # It counts as a timeout, so it is sent once more, not three more times.
    assert len(t.requests) == 2 and all(r["stream"] for r in t.requests)


def test_json_streamed_within_the_overall_limit_is_decoded():
    clock = _Clock()
    t = FakeTransport([_real_response(b'{"rows": [1, 2]}', clock, 0.1)])
    assert _slow_client(t, clock).request_json("GET", "https://x.example/a") == {
        "rows": [1, 2]
    }


def test_the_overall_limit_starts_before_the_request_is_sent():
    # A slow answer to the request itself uses up part of the time.
    clock = _Clock()

    class SlowStart(FakeTransport):
        def __call__(self, method, url, **kwargs):
            clock.now += 9.5
            return super().__call__(method, url, **kwargs)

    body = b'{"rows": [1, 2]}'
    t = SlowStart([_real_response(body, clock, 0.1), _real_response(body, clock, 0.1)])
    with pytest.raises(SourceUnavailable, match="DownloadTooSlow"):
        _slow_client(t, clock).request_json("GET", "https://x.example/a")


def test_default_overall_limit():
    from archcheck.adapters.base import HttpClient

    assert HttpClient().max_download_s == 300.0


def test_every_answer_is_closed_after_use():
    answers = [FakeResponse(500), FakeResponse(200, {"ok": 1})]
    make_client(FakeTransport(list(answers))).request_json("GET", "https://x.example/a")
    assert all(a.closed for a in answers)


def test_request_bytes_returns_the_body():
    t = FakeTransport([FakeResponse(200, b"SIMPLE  =")])
    assert make_client(t).request_bytes("https://x.example/f", params={"hdus": 3}) == (
        b"SIMPLE  ="
    )
    assert t.requests[0]["params"] == {"hdus": 3}


def test_an_answer_longer_than_the_limit_is_refused():
    clock = _Clock()
    t = FakeTransport([_real_response(b"x" * 200, clock, 0.0)])
    c = _slow_client(t, clock)
    c.max_body_bytes = 100
    with pytest.raises(ArchiveAPIError, match="longer than 100 bytes"):
        c.request_bytes("https://x.example/a")
    # Refused at once, not retried.
    assert len(t.requests) == 1


def test_requests_transport_never_reads_a_redirect_body(monkeypatch):
    # A redirect's body could be a whole image: requests must not read it.
    read = []

    class Raw(io.BytesIO):
        def read(self, n=-1):
            read.append(n)
            return super().read(n)

    def fake_send(self, request, **kwargs):
        resp = requests.Response()
        resp.status_code = 302
        resp.headers["Location"] = "https://x.example/b"
        resp.raw = Raw(b"x" * 1000)
        resp.url = request.url
        resp.request = request
        return resp

    monkeypatch.setattr(requests.Session, "send", fake_send)
    from archcheck.adapters.base import _requests_transport

    resp = _requests_transport("GET", "https://x.example/a", stream=True, timeout=5)
    assert resp.status_code == 302 and read == []
