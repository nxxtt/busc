from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

import httpx

from busc.models import EngineKind, SearchResult

if TYPE_CHECKING:
    from busc.browser import BrowserManager


@dataclass
class EngineContext:
    http: httpx.AsyncClient
    browser: "BrowserManager"


class SearchEngine(ABC):
    name: ClassVar[str]
    kind: ClassVar[EngineKind]
    needs_browser: ClassVar[bool] = False

    def __init__(self, ctx: EngineContext) -> None:
        self.ctx = ctx

    @abstractmethod
    async def search(
        self,
        query: str | None,
        *,
        image: Path | None = None,
        limit: int = 10,
    ) -> list[SearchResult]:
        raise NotImplementedError
