import asyncio
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from busc.engines.base import SearchEngine
from busc.models import (
    EngineBlocked,
    SearchRequest,
    SearchResult,
)
from busc.modes import score_result, shape_query
from busc.text import is_http_url, normalize_url


class EngineState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    BLOCKED = "blocked"
    TIMEOUT = "timeout"
    ERROR = "error"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class EngineStatus:
    engine: str
    state: EngineState
    count: int = 0
    error: str | None = None
    elapsed: float | None = None


@dataclass(frozen=True, slots=True)
class SearchSnapshot:
    results: tuple[SearchResult, ...]
    engines: tuple[EngineStatus, ...]
    done: bool


def merge_results(
    per_engine: Mapping[str, Sequence[SearchResult]],
    engine_order: Sequence[str],
) -> tuple[SearchResult, ...]:
    n = len(engine_order)
    if n == 0:
        return ()
    index_of = {name: i for i, name in enumerate(engine_order)}
    occurrences: dict[str, list[tuple[int, str, SearchResult]]] = {}
    for name in engine_order:
        for rank, result in enumerate(per_engine.get(name, ())):
            if not is_http_url(result.url):
                continue
            key = normalize_url(result.url)
            if not key:
                continue
            pos = rank * n + index_of[name]
            occurrences.setdefault(key, []).append((pos, name, result))

    built: list[tuple[SearchResult, int]] = []
    for key, occ in occurrences.items():
        rep_pos, _rep_engine, rep = min(occ, key=lambda o: o[0])
        engines = tuple(
            name
            for name in sorted({o[1] for o in occ}, key=lambda e: index_of[e])
        )
        score = max(o[2].score for o in occ)
        snippet = max(occ, key=lambda o: len(o[2].snippet))[2].snippet
        merged = replace(
            rep,
            normalized_url=key,
            engines=engines,
            score=score,
            snippet=snippet,
        )
        built.append((merged, rep_pos))
    built.sort(key=lambda item: (-item[0].score, item[1]))
    return tuple(item[0] for item in built)


class SearchRun:
    def __init__(
        self,
        request: SearchRequest,
        engines: Sequence[SearchEngine],
        *,
        on_update: Callable[[SearchSnapshot], None] | None = None,
        warnings: tuple[str, ...] = (),
    ) -> None:
        self.request = request
        self.warnings = warnings
        self._engines = list(engines)
        self._on_update = on_update
        self._statuses: list[EngineStatus] = [
            EngineStatus(engine=e.name, state=EngineState.PENDING) for e in self._engines
        ]
        self._index_of = {e.name: i for i, e in enumerate(self._engines)}
        self._results: dict[str, list[SearchResult]] = {}
        self._tasks: list[asyncio.Task[None]] = []
        self._started = False
        self._done = False
        self._snapshot = SearchSnapshot(
            results=(),
            engines=tuple(self._statuses),
            done=False,
        )

    @property
    def snapshot(self) -> SearchSnapshot:
        return self._snapshot

    def start(self) -> None:
        if self._started or self._done:
            return
        self._started = True
        self._tasks = [
            asyncio.create_task(self._run_engine(engine, idx))
            for idx, engine in enumerate(self._engines)
        ]

    async def wait(self) -> SearchSnapshot:
        if not self._started and not self._done:
            self.start()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        if not self._done:
            self._done = True
            self._publish()
        return self._snapshot

    async def cancel(self) -> None:
        if self._done:
            return
        for task in self._tasks:
            if not task.done():
                task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        for i, status in enumerate(self._statuses):
            if status.state in {EngineState.PENDING, EngineState.RUNNING}:
                self._statuses[i] = replace(
                    status,
                    state=EngineState.CANCELLED,
                    elapsed=status.elapsed if status.elapsed is not None else 0.0,
                )
        self._done = True
        self._publish()

    def _publish(self) -> None:
        per_engine: dict[str, Sequence[SearchResult]] = {}
        for name in self.request.engines:
            idx = self._index_of.get(name)
            if idx is None:
                continue
            status = self._statuses[idx]
            if status.state is EngineState.DONE:
                per_engine[name] = self._results.get(name, ())
        results = merge_results(per_engine, self.request.engines)
        self._snapshot = SearchSnapshot(
            results=results,
            engines=tuple(self._statuses),
            done=self._done,
        )
        if self._on_update is not None:
            self._on_update(self._snapshot)

    def _set_status(self, idx: int, status: EngineStatus) -> None:
        self._statuses[idx] = status
        self._publish()

    async def _run_engine(self, engine: SearchEngine, idx: int) -> None:
        name = engine.name
        started_at = time.monotonic()
        self._set_status(idx, EngineStatus(engine=name, state=EngineState.RUNNING))
        req = self.request
        state = EngineState.ERROR
        count = 0
        error: str | None = None
        try:
            shaped = shape_query(req.text, req.mode) if req.text is not None else None
            timeout = req.timeout
            async with asyncio.timeout(timeout):
                raw = await engine.search(shaped, image=req.image, limit=req.limit)
            approved: list[SearchResult] = []
            if req.text is not None:
                for result in raw:
                    note = score_result(req.text, result, req.mode, req.fuzzy_threshold)
                    if note is not None:
                        approved.append(replace(result, score=note, engines=(name,)))
            else:
                approved = [
                    replace(result, score=0.0, engines=(name,)) for result in raw
                ]
            self._results[name] = approved
            state = EngineState.DONE
            count = len(approved)
        except TimeoutError:
            state = EngineState.TIMEOUT
            error = f"tempo esgotado após {req.timeout:g} s"
        except EngineBlocked as exc:
            state = EngineState.BLOCKED
            error = str(exc)
        except asyncio.CancelledError:
            state = EngineState.CANCELLED
            raise
        except Exception as exc:
            state = EngineState.ERROR
            error = str(exc) or type(exc).__name__
        finally:
            elapsed = time.monotonic() - started_at
            self._set_status(
                idx,
                EngineStatus(
                    engine=name,
                    state=state,
                    count=count,
                    error=error,
                    elapsed=elapsed,
                ),
            )
