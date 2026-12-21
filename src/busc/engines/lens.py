import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from busc.engines.base import EngineContext, SearchEngine
from busc.engines.google import (
    GOOGLE_WAIT,
    finalize_google_links,
    parse_google_dom,
)
from busc.images import read_image
from busc.models import EngineKind, EngineParseError, InvalidImage, SearchResult
from busc.registry import register

LENS_UPLOAD_URL = "https://lens.google.com/v3/upload"
LENS_HOSTS = frozenset({"www.google.com", "lens.google.com"})
MAX_LENS_REDIRECTS = 5

_REDIRECTS = {301, 302, 303, 307, 308}


async def lens_search_html(
    ctx: EngineContext, image: Path, *, timeout: float = 15.0
) -> str:
    mime, data = read_image(image)
    upload = f"{LENS_UPLOAD_URL}?stcs={int(time.time() * 1000)}"
    resp = await ctx.http.post(
        upload,
        files={"encoded_image": (image.name, data, mime)},
        follow_redirects=False,
    )
    for _ in range(MAX_LENS_REDIRECTS):
        if resp.status_code not in _REDIRECTS:
            break
        location = resp.headers.get("location")
        nxt = urljoin(str(resp.url), location or "")
        p = urlsplit(nxt)
        if (
            not location
            or p.scheme != "https"
            or (p.hostname or "").lower() not in LENS_HOSTS
        ):
            raise EngineParseError("Google Lens redirecionou para um endereço inesperado")
        resp = await ctx.http.get(nxt, follow_redirects=False)
    else:
        raise EngineParseError("Google Lens redirecionou para um endereço inesperado")
    final = str(resp.url)
    p = urlsplit(final)
    if (
        resp.status_code >= 400
        or p.scheme != "https"
        or (p.hostname or "").lower() not in LENS_HOSTS
    ):
        raise EngineParseError("Google Lens redirecionou para um endereço inesperado")
    async with ctx.browser.search() as sessao:
        return await sessao.load_html(final, wait_for=GOOGLE_WAIT, timeout=timeout)


@register
class LensEngine(SearchEngine):
    name = "lens"
    kind = EngineKind.IMAGE
    needs_browser = True

    async def search(
        self,
        query: str | None,
        *,
        image: Path | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        if image is None:
            raise InvalidImage("busca de imagem requer um arquivo")
        html = await lens_search_html(self.ctx, image)
        return await finalize_google_links(
            parse_google_dom(html, limit, source="Google Lens"), self.ctx.http
        )
