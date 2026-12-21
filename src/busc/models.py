from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class SearchMode(StrEnum):
    BROAD = "broad"
    STRICT = "strict"
    FUZZY = "fuzzy"
    SUBSTR = "substr"
    WORD = "word"


class EngineKind(StrEnum):
    TEXT = "text"
    IMAGE = "image"


@dataclass(frozen=True, slots=True)
class SearchRequest:
    text: str | None = None
    image: Path | None = None
    mode: SearchMode = SearchMode.BROAD
    engines: tuple[str, ...] = ()
    limit: int = 10
    fuzzy_threshold: int = 80
    timeout: float = 20.0


@dataclass(frozen=True, slots=True)
class SearchResult:
    url: str
    title: str = ""
    snippet: str = ""
    normalized_url: str = ""
    engines: tuple[str, ...] = ()
    score: float = 0.0


class BuscError(Exception):
    pass


class UsageError(BuscError):
    pass


class InvalidImage(BuscError):
    pass


class BrowserUnavailable(BuscError):
    pass


class EngineBlocked(BuscError):
    pass


class EngineParseError(BuscError):
    pass
