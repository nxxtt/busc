import re
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup

from busc.engines.base import EngineContext, SearchEngine
from busc.http import resolve_goto_urls
from busc.models import (
    EngineBlocked,
    EngineKind,
    EngineParseError,
    SearchResult,
)
from busc.registry import register
from busc.text import is_http_url

GOOGLE_WAIT = "a.zReHs, #captcha-form"
GOTO_PREFIX = "https://www.google.com/goto?"


def parse_google_dom(
    html: str, limit: int, *, source: str = "Google"
) -> list[SearchResult]:
    soup = BeautifulSoup(html, "html.parser")
    anchors = soup.select("a.zReHs[href]")
    if not anchors:
        if re.search(r"captcha|unusual traffic|before you continue", html, re.I):
            raise EngineBlocked(
                f"{source} pediu verificação (CAPTCHA) ou consentimento"
            )
        if re.search(r"did not match any documents|no visual matches|didn't find any", html, re.I):
            return []
        raise EngineParseError(f"não consegui interpretar a página do {source}")
    results: list[SearchResult] = []
    for a in anchors:
        if len(results) >= limit:
            break
        h3 = a.find("h3")
        title = h3.get_text(" ", strip=True) if h3 else ""
        if not title:
            continue
        href = a.get("href")
        if not isinstance(href, str):
            continue
        if href.startswith("/goto?"):
            url = "https://www.google.com" + href
        elif href.startswith("http"):
            url = href
        else:
            continue
        card = a.find_parent("div", class_="MjjYud")
        s = card.select_one("div.VwiC3b") if card else None
        snippet = s.get_text(" ", strip=True) if s else ""
        results.append(SearchResult(url=url, title=title, snippet=snippet))
    return results


async def finalize_google_links(
    results: Sequence[SearchResult], client: httpx.AsyncClient
) -> list[SearchResult]:
    gotos = list(
        dict.fromkeys(r.url for r in results if r.url.startswith(GOTO_PREFIX))
    )
    mapa = await resolve_goto_urls(gotos, client) if gotos else {}
    out: list[SearchResult] = []
    for r in results:
        if r.url.startswith(GOTO_PREFIX):
            alvo = mapa.get(r.url)
            if alvo is None:
                continue
            out.append(replace(r, url=alvo))
        elif is_http_url(r.url):
            out.append(r)
    return out


@register
class GoogleEngine(SearchEngine):
    name = "google"
    kind = EngineKind.TEXT
    needs_browser = True

    async def search(
        self,
        query: str | None,
        *,
        image: Path | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        url = "https://www.google.com/search?" + urlencode(
            {"q": query or "", "hl": "en", "num": limit}
        )
        async with self.ctx.browser.search() as sessao:
            html = await sessao.load_html(url, wait_for=GOOGLE_WAIT, timeout=12.0)
        return await finalize_google_links(
            parse_google_dom(html, limit), self.ctx.http
        )
