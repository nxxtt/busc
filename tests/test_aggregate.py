import asyncio
from dataclasses import replace
from pathlib import Path
import pytest
from busc.aggregate import EngineState, SearchRun, merge_results
from busc.engines.base import SearchEngine
from busc.models import EngineBlocked, EngineKind, SearchMode, SearchRequest, SearchResult


class FakeEngine(SearchEngine):
    kind = EngineKind.TEXT

    def __init__(self, name, results=(), *, error=None, delay=0.0, gate=None, kind=EngineKind.TEXT, cleanup=None):
        self.name = name
        self.kind = kind
        self._results = list(results)
        self._error = error
        self._delay = delay
        self._gate = gate
        self._cleanup = cleanup
        self.last = None

    async def search(self, query, *, image=None, limit=10):
        self.last = (query, image, limit)
        try:
            if self._gate:
                await self._gate.wait()
            if self._delay:
                await asyncio.sleep(self._delay)
            if self._error:
                raise self._error
            return list(self._results)
        finally:
            if self._cleanup is not None:
                self._cleanup.append(self.name)


def R(url, title="", snippet="", score=0.0):
    return SearchResult(url=url, title=title, snippet=snippet, score=score)


def test_merge_rodizio_dedupe_e_representante():
    merged = merge_results({
        "a": [R("https://example.com/x"), R("https://example.com/y?utm_source=a")],
        "b": [R("https://www.example.com/y/"), R("https://example.com/z")],
    }, ["a", "b"])
    assert [m.url for m in merged] == [
        "https://example.com/x", "https://www.example.com/y/", "https://example.com/z"]
    y = merged[1]
    assert y.engines == ("a", "b") and y.normalized_url == "https://example.com/y"


def test_merge_relevancia_antes_de_diversidade():
    merged = merge_results({
        "a": [R("https://a.com/1", score=0.9), R("https://a.com/2", score=0.8)],
        "b": [R("https://b.com/1", score=0.95)],
    }, ["a", "b"])
    assert [m.url for m in merged] == ["https://b.com/1", "https://a.com/1", "https://a.com/2"]


def test_merge_funde_campos_e_descarta_urls_invalidas():
    p1 = SearchResult(url="https://ex.com/p", title="T1", snippet="curto", score=0.5)
    p2 = SearchResult(url="https://ex.com/p?utm_source=z", title="T2", snippet="trecho bem mais longo", score=0.9)
    merged = merge_results({"a": [p1, R("javascript:alert(1)"), R("ftp://x/y")], "b": [p2]}, ["a", "b"])
    assert len(merged) == 1
    m = merged[0]
    assert (m.url, m.title, m.snippet, m.score, m.engines) == (
        "https://ex.com/p", "T1", "trecho bem mais longo", 0.9, ("a", "b"))


async def test_run_molda_consulta_filtra_e_ordena():
    eng = FakeEngine("alpha", [
        SearchResult(url="https://x.com/1", title="gato dormindo"),
        SearchResult(url="https://x.com/2", title="Como fazer busca reversa"),
    ])
    run = SearchRun(SearchRequest(text="busca reversa", mode=SearchMode.STRICT, engines=("alpha",)), [eng])
    snap = await run.wait()
    assert eng.last == ('"busca reversa"', None, 10)
    assert [r.url for r in snap.results] == ["https://x.com/2"]
    assert snap.results[0].engines == ("alpha",) and snap.results[0].score == 1.0
    assert snap.done and snap.engines[0].state is EngineState.DONE and snap.engines[0].count == 1


async def test_run_em_paralelo_e_chamadas_parciais():
    gate = asyncio.Event()
    updates = []
    a = FakeEngine("a", [R("https://a.com/")], gate=gate)
    b = FakeEngine("b", [R("https://b.com/")], gate=gate)
    run = SearchRun(SearchRequest(text="x", engines=("a", "b")), [a, b], on_update=updates.append)
    run.start()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert run.snapshot.results == ()
    gate.set()
    snap = await run.wait()
    assert [r.url for r in snap.results] == ["https://a.com/", "https://b.com/"]
    assert updates and updates[-1].done


async def test_run_isolamento_de_falhas():
    classes = [
        FakeEngine("ok", [R("https://ok.com/")]),
        FakeEngine("bloq", error=EngineBlocked("página anti-bot")),
        FakeEngine("erro", error=ValueError("boom")),
        FakeEngine("lento", [R("https://tarde.com/")], delay=1.0),
    ]
    run = SearchRun(SearchRequest(text="x", engines=("ok", "bloq", "erro", "lento"), timeout=0.05), classes)
    snap = await run.wait()
    st = {s.engine: s for s in snap.engines}
    assert st["ok"].state is EngineState.DONE and st["ok"].count == 1
    assert st["bloq"].state is EngineState.BLOCKED and st["bloq"].error == "página anti-bot"
    assert st["erro"].state is EngineState.ERROR and st["erro"].error == "boom"
    assert st["lento"].state is EngineState.TIMEOUT and "tempo esgotado" in st["lento"].error
    assert [r.url for r in snap.results] == ["https://ok.com/"]
    assert snap.done


async def test_run_cancel_efetivo_e_limpeza():
    gate = asyncio.Event()
    cleanup = []
    eng = FakeEngine("lento", [R("https://tarde.com/")], gate=gate, cleanup=cleanup)
    run = SearchRun(SearchRequest(text="x", engines=("lento",)), [eng])
    run.start()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert run.snapshot.engines[0].state is EngineState.RUNNING
    await run.cancel()
    snap = await run.wait()
    assert cleanup == ["lento"]
    assert snap.done and snap.engines[0].state is EngineState.CANCELLED
    await run.cancel()


async def test_run_imagem_ignora_modo_e_nao_filtra():
    eng = FakeEngine("pict", [R("https://img.com/a", title="")], kind=EngineKind.IMAGE)
    req = SearchRequest(image=Path("foto.png"), mode=SearchMode.STRICT, engines=("pict",))
    snap = await SearchRun(req, [eng]).wait()
    assert eng.last == (None, Path("foto.png"), 10)
    assert [r.url for r in snap.results] == ["https://img.com/a"] and snap.results[0].score == 0.0
