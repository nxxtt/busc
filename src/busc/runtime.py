from collections.abc import Callable
from dataclasses import replace
from typing import Self

from busc.aggregate import SearchRun, SearchSnapshot
from busc.browser import BrowserManager
from busc.engines.base import EngineContext
from busc.http import make_client
from busc.images import read_image
from busc.models import (
    EngineKind,
    SearchMode,
    SearchRequest,
    UsageError,
)
from busc.registry import all_engines, resolve_engines


class Session:
    def __init__(self, *, browser: BrowserManager | None = None) -> None:
        self.http = make_client()
        self.browser = browser or BrowserManager()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()

    async def close(self) -> None:
        try:
            await self.browser.close()
        finally:
            await self.http.aclose()

    def start(
        self,
        request: SearchRequest,
        *,
        on_update: Callable[[SearchSnapshot], None] | None = None,
    ) -> SearchRun:
        if (request.text is None) == (request.image is None):
            raise UsageError(
                "informe uma consulta de texto ou uma imagem, não ambos"
            )
        kind = EngineKind.IMAGE if request.image is not None else EngineKind.TEXT
        if request.image is not None:
            read_image(request.image)
        names, warnings = resolve_engines(kind, request.engines)
        ctx = EngineContext(http=self.http, browser=self.browser)
        engines_map = all_engines()
        engines = [engines_map[n](ctx) for n in names]
        effective = replace(
            request,
            engines=names,
            mode=SearchMode.BROAD if kind is EngineKind.IMAGE else request.mode,
        )
        return SearchRun(
            effective, engines, on_update=on_update, warnings=warnings
        )
