from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx

from . import config

PROXY_MODES = ("direct", "proxy", "auto")
NETWORK_ERRORS = (httpx.TimeoutException, httpx.TransportError)


def resolve_proxy_url(value: str | None = None) -> str:
    """Return the configured outbound proxy URL, or '' when none is set."""
    raw = config.OUTBOUND_PROXY_URL if value is None else value
    return str(raw or "").strip()


def normalize_proxy_mode(value: Any) -> str:
    """Normalize a source proxy mode; unknown/empty values mean direct."""
    mode = str(value or "").strip().lower()
    return mode if mode in PROXY_MODES else "direct"


def effective_proxy_mode(value: Any, proxy_url: str | None = None) -> str:
    """Resolve the mode actually used after applying the unset-proxy fallback."""
    mode = normalize_proxy_mode(value)
    if mode in ("proxy", "auto") and not resolve_proxy_url(proxy_url):
        return "direct"
    return mode


def is_network_error(exc: BaseException) -> bool:
    """True for transport/timeout failures that an auto source may retry via proxy."""
    return isinstance(exc, NETWORK_ERRORS)


def resolve_timeout(mode: Any, direct_timeout: Any = None, *,
                    proxy_url: str | None = None) -> Any:
    """Choose a timeout for the effective mode; proxy mode uses its own env timeout."""
    effective = effective_proxy_mode(mode, proxy_url)
    if effective == "proxy":
        sec = max(float(config.OUTBOUND_PROXY_TIMEOUT_SEC), 0.1)
        return httpx.Timeout(sec, connect=min(10.0, sec))
    if direct_timeout is not None:
        return direct_timeout
    return httpx.Timeout(30, connect=10)


def client_for_mode(
    mode: Any,
    *,
    proxy_url: str | None = None,
    timeout: Any = None,
    **kwargs: Any,
) -> httpx.AsyncClient:
    """Build an async client for direct/proxy/auto; never reads ambient env proxies."""
    effective = effective_proxy_mode(mode, proxy_url)
    proxy = resolve_proxy_url(proxy_url)
    kwargs["trust_env"] = False
    if effective == "proxy" and proxy:
        kwargs["proxy"] = proxy
    if timeout is None:
        timeout = resolve_timeout(effective, proxy_url=proxy)
    kwargs["timeout"] = timeout
    return httpx.AsyncClient(**kwargs)


@asynccontextmanager
async def open_client(
    mode: Any,
    *,
    proxy_url: str | None = None,
    timeout: Any = None,
    **kwargs: Any,
) -> AsyncIterator[httpx.AsyncClient]:
    """Async context manager around client_for_mode."""
    client = client_for_mode(mode, proxy_url=proxy_url, timeout=timeout, **kwargs)
    try:
        yield client
    finally:
        await client.aclose()


async def run_with_mode(
    mode: Any,
    func: Callable[[httpx.AsyncClient], Awaitable[Any]],
    *,
    proxy_url: str | None = None,
    timeout: Any = None,
    **client_kwargs: Any,
) -> Any:
    """Run func(client) according to mode.

    auto tries direct first and retries once through the proxy only on
    transport/timeout failures and only when a proxy URL is configured.
    Empty results or HTTP status errors are not retried.
    """
    normalized = normalize_proxy_mode(mode)
    proxy = resolve_proxy_url(proxy_url)
    if normalized == "auto" and proxy:
        async with open_client(
            "direct", proxy_url=proxy, timeout=timeout, **client_kwargs
        ) as client:
            try:
                return await func(client)
            except Exception as exc:
                if not is_network_error(exc):
                    raise
        async with open_client(
            "proxy", proxy_url=proxy, timeout=timeout, **client_kwargs
        ) as client:
            return await func(client)
    async with open_client(
        effective_proxy_mode(normalized, proxy),
        proxy_url=proxy,
        timeout=timeout,
        **client_kwargs,
    ) as client:
        return await func(client)
