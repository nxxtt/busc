import asyncio
import ipaddress
import socket
from collections.abc import Sequence
from urllib.parse import urljoin, urlsplit

import httpx

from busc.text import is_http_url

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


def make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        },
        timeout=httpx.Timeout(10.0, connect=5.0),
        follow_redirects=True,
    )


async def is_public_url(url: str) -> bool:
    try:
        parsed = urlsplit(url.strip())
        scheme = parsed.scheme.lower()
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        return False
    if scheme not in {"http", "https"} or not host:
        return False
    host = host.lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".localhost"):
        return False
    if port is None:
        port = 443 if scheme == "https" else 80
    ip_host = host.strip("[]")
    try:
        ip = ipaddress.ip_address(ip_host)
    except ValueError:
        pass
    else:
        return ip.is_global and not ip.is_multicast
    try:
        addrs = await asyncio.to_thread(
            socket.getaddrinfo, host, port, type=socket.SOCK_STREAM
        )
    except (OSError, ValueError):
        return False
    if not addrs:
        return False
    for addr in addrs:
        raw = str(addr[4][0]).split("%", 1)[0]
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            return False
        if not ip.is_global or ip.is_multicast:
            return False
    return True


async def resolve_goto_urls(
    urls: Sequence[str],
    client: httpx.AsyncClient,
    *,
    concurrency: int = 4,
    timeout: float = 5.0,
    max_hops: int = 5,
) -> dict[str, str | None]:
    unique = list(dict.fromkeys(urls))
    sem = asyncio.Semaphore(concurrency)

    async def follow(start: str) -> str | None:
        if not is_http_url(start) or not await is_public_url(start):
            return None
        current = start
        for hop in range(max_hops + 1):
            resp = await client.get(current, follow_redirects=False)
            if resp.status_code == 200:
                return current
            if resp.status_code not in _REDIRECT_STATUSES:
                return None
            location = resp.headers.get("location")
            if not location:
                return None
            nxt = urljoin(current, location)
            if hop == max_hops or not is_http_url(nxt) or not await is_public_url(nxt):
                return None
            current = nxt
        return None

    async def resolve_one(url: str) -> str | None:
        try:
            async with asyncio.timeout(timeout):
                async with sem:
                    return await follow(url)
        except (TimeoutError, httpx.HTTPError, ValueError):
            return None

    if not unique:
        return {}
    resolved = await asyncio.gather(*(resolve_one(url) for url in unique))
    return dict(zip(unique, resolved, strict=True))
