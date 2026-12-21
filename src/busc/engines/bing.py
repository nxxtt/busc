import base64
import binascii
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup

from busc.engines.base import EngineContext, SearchEngine
from busc.models import EngineBlocked, EngineKind, EngineParseError, SearchResult
from busc.registry import register
from busc.text import is_http_url

_BING_HOSTS = {"www.bing.com", "bing.com"}


def decode_bing_url(href: str) -> str | None:
    p = urlsplit(href)
    if p.hostname in _BING_HOSTS and p.path.startswith("/ck/"):
        u = parse_qs(p.query).get("u", [""])[0]
        if not u.startswith("a1"):
            return None
        s = u[2:] + "=" * (-len(u[2:]) % 4)
        try:
            target = base64.urlsafe_b64decode(s).decode("utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            return None
        return target if is_http_url(target) else None
    return href if is_http_url(href) else None


def parse_bing(html: str, limit: int) -> list[SearchResult]:
    soup = BeautifulSoup(html, "html.parser")
    blocks = soup.select("li.b_algo")
    results: list[SearchResult] = []
    for block in blocks[:limit]:
        a = block.select_one("h2 a[href]")
        if a is None:
            continue
        href = a.get("href")
        if not isinstance(href, str):
            continue
        url = decode_bing_url(href)
        if url is None:
            continue
        title = a.get_text(" ", strip=True)
        p = block.select_one(".b_caption p") or block.select_one("p")
        snippet = p.get_text(" ", strip=True) if p else ""
        results.append(SearchResult(url=url, title=title, snippet=snippet))
    if not results:
        if re.search(r"captcha|unusual traffic", html, re.I):
            raise EngineBlocked("Bing pediu verificação (CAPTCHA)")
        if "b_no" in html or "There are no results" in html:
            return []
        if not blocks:
            raise EngineParseError("não consegui interpretar a página do Bing")
    return results


@register
class BingEngine(SearchEngine):
    name = "bing"
    kind = EngineKind.TEXT
    needs_browser = False

    async def search(
        self,
        query: str | None,
        *,
        image: Path | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        resp = await self.ctx.http.get(
            "https://www.bing.com/search",
            params={"q": query, "count": limit, "setlang": "en"},
        )
        resp.raise_for_status()
        return parse_bing(resp.text, limit)
