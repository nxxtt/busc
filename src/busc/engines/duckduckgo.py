import re
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from bs4 import BeautifulSoup

from busc.engines.base import EngineContext, SearchEngine
from busc.models import EngineBlocked, EngineKind, EngineParseError, SearchResult
from busc.registry import register
from busc.text import is_http_url

DDG_WAIT = "a.result__a"


def parse_ddg(html: str, limit: int) -> list[SearchResult]:
    soup = BeautifulSoup(html, "html.parser")
    anchors = soup.select("a.result__a")
    if not anchors:
        low = html.lower()
        if (
            "anomaly-modal" in low
            or "bots use duckduckgo too" in low
            or "anomalydetectionblock" in low
        ):
            raise EngineBlocked("DuckDuckGo exibiu página anti-bot")
        raise EngineParseError("não consegui interpretar a página do DuckDuckGo")
    results: list[SearchResult] = []
    for a in anchors:
        if len(results) >= limit:
            break
        raw_href = a.get("href")
        href = raw_href if isinstance(raw_href, str) else ""
        url = urljoin("https://duckduckgo.com/", href)
        qs = parse_qs(urlsplit(url).query)
        if "uddg" in qs:
            url = qs["uddg"][0]
        if not is_http_url(url):
            continue
        title = a.get_text(" ", strip=True)
        card = a.find_parent("div", class_=re.compile(r"\bresult\b"))
        s = (
            card.select_one(".result__snippet, [data-result='snippet']")
            if card
            else None
        )
        snippet = s.get_text(" ", strip=True) if s else ""
        results.append(SearchResult(url=url, title=title, snippet=snippet))
    return results


@register
class DuckDuckGoEngine(SearchEngine):
    name = "duckduckgo"
    kind = EngineKind.TEXT
    needs_browser = True

    async def search(
        self,
        query: str | None,
        *,
        image: Path | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        params = {"q": query or "", "ia": "web", "kl": "us-en"}
        url = "https://duckduckgo.com/?" + urlencode(params)
        async with self.ctx.browser.search() as sessao:
            html = await sessao.load_html(url, wait_for=DDG_WAIT, timeout=6.0)
        return parse_ddg(html, limit)
