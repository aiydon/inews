from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import httpx
import pytest

from server import config, net


def _http_status_error() -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://example.test/data")
    response = httpx.Response(503, request=request)
    return httpx.HTTPStatusError("bad status", request=request, response=response)


class FakeAsyncClient:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.closed = False

    async def aclose(self):
        self.closed = True


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "direct"),
        ("", "direct"),
        ("   ", "direct"),
        ("unknown", "direct"),
        ("direct", "direct"),
        ("  DIRECT  ", "direct"),
        ("proxy", "proxy"),
        ("  Proxy ", "proxy"),
        ("AUTO", "auto"),
    ],
)
def test_normalize_proxy_mode(value, expected, monkeypatch):
    monkeypatch.setattr(config, "OUTBOUND_PROXY_URL", "http://proxy.example:8080")
    assert net.normalize_proxy_mode(value) == expected


def test_effective_proxy_mode_proxy_falls_back_to_direct_when_unset(monkeypatch):
    monkeypatch.setattr(config, "OUTBOUND_PROXY_URL", "")
    assert net.effective_proxy_mode("proxy") == "direct"

    monkeypatch.setattr(config, "OUTBOUND_PROXY_URL", "http://proxy.example:8080")
    assert net.effective_proxy_mode("proxy") == "proxy"


def test_effective_proxy_mode_respects_explicit_proxy_url(monkeypatch):
    monkeypatch.setattr(config, "OUTBOUND_PROXY_URL", "")
    assert net.effective_proxy_mode("proxy", proxy_url="http://explicit.example:3128") == "proxy"
    assert net.effective_proxy_mode("proxy", proxy_url="   ") == "direct"


def test_effective_proxy_mode_auto_falls_back_to_direct_without_proxy(monkeypatch):
    monkeypatch.setattr(config, "OUTBOUND_PROXY_URL", "")
    assert net.effective_proxy_mode("auto") == "direct"
    assert net.effective_proxy_mode("direct") == "direct"

    monkeypatch.setattr(config, "OUTBOUND_PROXY_URL", "http://proxy.example:8080")
    assert net.effective_proxy_mode("auto") == "auto"
    assert net.effective_proxy_mode("auto", proxy_url="   ") == "direct"
    assert net.effective_proxy_mode("auto", proxy_url="http://explicit.example:3128") == "auto"


def test_resolve_proxy_url_strips_and_prefers_argument(monkeypatch):
    monkeypatch.setattr(config, "OUTBOUND_PROXY_URL", "  http://env.example:8080  ")
    assert net.resolve_proxy_url() == "http://env.example:8080"
    assert net.resolve_proxy_url("  http://arg.example:3128 ") == "http://arg.example:3128"
    assert net.resolve_proxy_url("") == ""

    monkeypatch.setattr(config, "OUTBOUND_PROXY_URL", None)
    assert net.resolve_proxy_url() == ""


def test_is_network_error_only_matches_transport_and_timeout():
    request = httpx.Request("GET", "https://example.test")
    assert net.is_network_error(httpx.TimeoutException("timed out", request=request))
    assert net.is_network_error(httpx.ConnectError("refused", request=request))
    assert net.is_network_error(httpx.TransportError("transport"))
    assert not net.is_network_error(_http_status_error())
    assert not net.is_network_error(ValueError("other"))


def test_client_for_mode_direct_disables_env_proxy(monkeypatch):
    captured: list[dict] = []

    def fake_async_client(**kwargs):
        captured.append(kwargs)
        return FakeAsyncClient(**kwargs)

    monkeypatch.setattr(net.httpx, "AsyncClient", fake_async_client)
    monkeypatch.setattr(config, "OUTBOUND_PROXY_URL", "http://proxy.example:8080")

    client = net.client_for_mode("direct", timeout=12.5)

    assert isinstance(client, FakeAsyncClient)
    assert len(captured) == 1
    kwargs = captured[0]
    assert kwargs["trust_env"] is False
    assert "proxy" not in kwargs
    assert kwargs["timeout"] == 12.5


def test_client_for_mode_proxy_uses_configured_proxy(monkeypatch):
    captured: list[dict] = []

    def fake_async_client(**kwargs):
        captured.append(kwargs)
        return FakeAsyncClient(**kwargs)

    monkeypatch.setattr(net.httpx, "AsyncClient", fake_async_client)
    monkeypatch.setattr(config, "OUTBOUND_PROXY_URL", "  http://proxy.example:8080  ")
    monkeypatch.setattr(config, "OUTBOUND_PROXY_TIMEOUT_SEC", 7.0)

    client = net.client_for_mode("proxy")

    assert isinstance(client, FakeAsyncClient)
    assert len(captured) == 1
    kwargs = captured[0]
    assert kwargs["trust_env"] is False
    assert kwargs["proxy"] == "http://proxy.example:8080"
    assert isinstance(kwargs["timeout"], httpx.Timeout)
    assert kwargs["timeout"].connect == 7.0


def test_client_for_mode_proxy_without_url_falls_back_direct(monkeypatch):
    captured: list[dict] = []

    def fake_async_client(**kwargs):
        captured.append(kwargs)
        return FakeAsyncClient(**kwargs)

    monkeypatch.setattr(net.httpx, "AsyncClient", fake_async_client)
    monkeypatch.setattr(config, "OUTBOUND_PROXY_URL", "")

    net.client_for_mode("proxy", timeout=5.0)

    assert len(captured) == 1
    kwargs = captured[0]
    assert kwargs["trust_env"] is False
    assert "proxy" not in kwargs
    assert kwargs["timeout"] == 5.0


def test_open_client_closes_client_on_success_and_error(monkeypatch):
    created: list[FakeAsyncClient] = []

    def fake_async_client(**kwargs):
        client = FakeAsyncClient(**kwargs)
        created.append(client)
        return client

    monkeypatch.setattr(net.httpx, "AsyncClient", fake_async_client)
    monkeypatch.setattr(config, "OUTBOUND_PROXY_URL", "")

    async def run_success():
        async with net.open_client("direct", timeout=1.0) as client:
            assert client is created[0]
            assert not client.closed
        return client

    client = asyncio.run(run_success())
    assert client.closed

    async def run_failure():
        with pytest.raises(RuntimeError):
            async with net.open_client("direct", timeout=1.0):
                raise RuntimeError("boom")

    asyncio.run(run_failure())
    assert len(created) == 2
    assert created[1].closed


def _patch_open_client(monkeypatch):
    calls: list[dict] = []
    clients: list[FakeAsyncClient] = []

    @asynccontextmanager
    async def fake_open_client(mode, *, proxy_url=None, timeout=None, **kwargs):
        client = FakeAsyncClient(mode=mode, proxy_url=proxy_url, **kwargs)
        calls.append({"mode": mode, "proxy_url": proxy_url, "timeout": timeout})
        clients.append(client)
        try:
            yield client
        finally:
            await client.aclose()

    monkeypatch.setattr(net, "open_client", fake_open_client)
    return calls, clients


@pytest.mark.parametrize(
    "error",
    [
        httpx.TimeoutException("timed out"),
        httpx.TransportError("transport failure"),
        httpx.ConnectError("refused"),
    ],
)
def test_auto_retries_network_errors_through_proxy(monkeypatch, error):
    calls, clients = _patch_open_client(monkeypatch)
    monkeypatch.setattr(config, "OUTBOUND_PROXY_URL", "http://proxy.example:8080")
    seen: list[FakeAsyncClient] = []

    async def func(client):
        seen.append(client)
        if len(seen) == 1:
            raise error
        return "from-proxy"

    result = asyncio.run(
        net.run_with_mode("auto", func, proxy_url="http://proxy.example:8080")
    )

    assert result == "from-proxy"
    assert [call["mode"] for call in calls] == ["direct", "proxy"]
    assert [call["proxy_url"] for call in calls] == [
        "http://proxy.example:8080",
        "http://proxy.example:8080",
    ]
    assert seen == clients
    assert all(client.closed for client in clients)


def test_auto_does_not_retry_http_status_error(monkeypatch):
    calls, _ = _patch_open_client(monkeypatch)
    error = _http_status_error()

    async def func(client):
        raise error

    with pytest.raises(httpx.HTTPStatusError) as excinfo:
        asyncio.run(
            net.run_with_mode("auto", func, proxy_url="http://proxy.example:8080")
        )

    assert excinfo.value is error
    assert [call["mode"] for call in calls] == ["direct"]


@pytest.mark.parametrize("empty", [None, [], "", {}])
def test_auto_does_not_retry_empty_result(monkeypatch, empty):
    calls, _ = _patch_open_client(monkeypatch)

    async def func(client):
        return empty

    result = asyncio.run(
        net.run_with_mode("auto", func, proxy_url="http://proxy.example:8080")
    )

    assert result == empty
    assert [call["mode"] for call in calls] == ["direct"]


def test_auto_without_proxy_runs_direct_once_and_propagates_network_error(monkeypatch):
    calls, _ = _patch_open_client(monkeypatch)
    error = httpx.ConnectError("refused")

    async def func(client):
        raise error

    with pytest.raises(httpx.ConnectError) as excinfo:
        asyncio.run(net.run_with_mode("auto", func, proxy_url=""))

    assert excinfo.value is error
    assert [call["mode"] for call in calls] == ["direct"]


def test_proxy_mode_does_not_retry_network_error(monkeypatch):
    calls, _ = _patch_open_client(monkeypatch)
    error = httpx.TimeoutException("timed out")

    async def func(client):
        raise error

    with pytest.raises(httpx.TimeoutException) as excinfo:
        asyncio.run(
            net.run_with_mode("proxy", func, proxy_url="http://proxy.example:8080")
        )

    assert excinfo.value is error
    assert [call["mode"] for call in calls] == ["proxy"]
