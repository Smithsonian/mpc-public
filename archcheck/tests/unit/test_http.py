import io

import pytest
import requests
from conftest import FakeResponse, FakeTransport, make_client

from archcheck.adapters.base import (
    MAX_RANGE_BYTES,
    ArchiveAdapter,
    ArchiveAPIError,
    CredentialError,
    HttpClient,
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


FILE = "https://x.example/image.fits"


@pytest.mark.parametrize(
    ("start", "size"),
    [(-1, 1), (0, 0), (0, -1), (0, MAX_RANGE_BYTES + 1), (0.1, 1), (0, True)],
)
def test_bad_range_refused_before_request(start, size):
    t = FakeTransport()
    with pytest.raises(ValueError):
        make_client(t).request_range(FILE, start, size)
    assert not t.requests


def test_range_retry_and_redirect_keep_request_headers():
    content = b"\xff\x00\x01"
    replies = [
        FakeResponse(429, headers={"Retry-After": "7"}),
        FakeResponse(302, headers={"Location": "https://y.example/download"}),
        FakeResponse(
            206, content, {"Content-Range": "bytes 10-12/13", "Content-Length": "3"}
        ),
    ]
    t = FakeTransport(replies.copy())
    c = make_client(t)
    c.allowed_hosts = frozenset({"x.example", "y.example"})
    assert c.request_range(FILE, 10, 3) == content
    assert c.n_requests == 3 and 7.0 in c.sleeps
    assert all(r.closed for r in replies)
    assert t.requests[-1]["url"] == "https://y.example/download"
    for req in t.requests:
        assert req["method"] == "GET" and req["stream"]
        assert req["headers"]["User-Agent"].startswith("archcheck/")
        assert req["headers"]["Range"] == "bytes=10-12"
        assert req["headers"]["Accept-Encoding"] == "identity"


def test_range_redirect_checks_hosts():
    redirect = FakeResponse(302, headers={"Location": "https://other.example/data"})
    c = make_client(FakeTransport([redirect]))
    c.allowed_hosts = frozenset({"x.example"})
    with pytest.raises(ArchiveAPIError, match="allowed_hosts"):
        c.request_range(FILE, 0, 1)
    assert redirect.closed and c.n_requests == 1


@pytest.mark.parametrize(
    "reply",
    [
        FakeResponse(200),
        FakeResponse(416),
        FakeResponse(206, b"ab"),
        FakeResponse(206, b"ab", {"Content-Range": "bytes 0-1/6"}),
        FakeResponse(206, b"ab", {"Content-Range": "bytes 1-3/6"}),
        FakeResponse(206, b"ab", {"Content-Range": "bytes 1-2/2"}),
        FakeResponse(206, b"ab", {"Content-Range": "bytes 1-2/*"}),
        FakeResponse(
            206, b"ab", {"Content-Range": "bytes 1-2/6", "Content-Encoding": "gzip"}
        ),
        FakeResponse(
            206, b"ab", {"Content-Range": "bytes 1-2/6", "Content-Length": "3"}
        ),
        FakeResponse(206, b"a", {"Content-Range": "bytes 1-2/6"}),
        FakeResponse(206, b"abc", {"Content-Range": "bytes 1-2/6"}),
    ],
)
def test_range_rejects_wrong_or_missing_bytes(reply):
    with pytest.raises(ArchiveAPIError):
        make_client(FakeTransport([reply])).request_range(FILE, 1, 2)
    assert reply.closed


def test_range_restarts_an_interrupted_read():
    class Broken(FakeResponse):
        def iter_content(self, chunk_size):
            yield b"x"
            raise requests.Timeout()

    headers = {"Content-Range": "bytes 0-1/3"}
    first = Broken(206, headers=headers)
    c = make_client(FakeTransport([first, FakeResponse(206, b"ab", headers)]))
    assert c.request_range(FILE, 0, 2) == b"ab"
    assert first.closed and c.n_requests == 2


@pytest.mark.parametrize(("status", "bytes_read"), [(200, 0), (206, 4), (416, 0)])
def test_requests_transport_bounds_reads(monkeypatch, status, bytes_read):
    # Run the real requests session. Only replace its network connection.
    # A redirect body must also remain unread.
    class Stream(io.BytesIO):
        count = 0

        def read(self, n=-1):
            assert 0 < n <= 4
            chunk = super().read(n)
            self.count += len(chunk)
            return chunk

    redirect = Stream(b"unexpected redirect body")
    image = Stream(b"more bytes than requested")

    def serve(self, request, **kwargs):
        assert kwargs["stream"] and request.headers["Range"] == "bytes=0-2"
        resp = requests.Response()
        resp.request = request
        resp.url = request.url
        if request.url == FILE:
            resp.status_code = 302
            resp.headers["Location"] = "/data"
            resp.raw = redirect
        else:
            assert request.url == "https://x.example/data"
            resp.status_code = status
            resp.headers["Content-Range"] = "bytes 0-2/100"
            resp.raw = image
        return resp

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", serve)
    c = HttpClient(sleep=lambda _: None)
    with pytest.raises(ArchiveAPIError):
        c.request_range(FILE, 0, 3)
    assert c.n_requests == 2
    assert redirect.count == 0 and image.count == bytes_read
    assert redirect.closed and image.closed
