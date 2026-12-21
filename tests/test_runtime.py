import pytest

from busc import registry
from busc.aggregate import SearchRun
from busc.engines.base import SearchEngine
from busc.models import (
    EngineKind,
    InvalidImage,
    SearchMode,
    SearchRequest,
    SearchResult,
    UsageError,
)
from busc.runtime import Session

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


class FakeBrowser:
    def __init__(self):
        self.closed = False

    async def close(self):
        self.closed = True


@pytest.fixture
def fakes(monkeypatch):
    reg = {}
    monkeypatch.setattr(registry, "_REGISTRY", reg)
    monkeypatch.setattr(registry, "_loaded", True)
    monkeypatch.setattr(registry, "_plugin_warnings", ())
    return reg


def fake_cls(name, kind=EngineKind.TEXT, results=(), error=None):
    class Eng(SearchEngine):
        async def search(self, query, *, image=None, limit=10):
            self.last = (query, image, limit)
            if error:
                raise error
            return list(results)

    Eng.name = name
    Eng.kind = kind
    return Eng


async def test_start_instancia_e_executa(fakes):
    fakes["alpha"] = fake_cls(
        "alpha", results=[SearchResult(url="https://a.com/")]
    )
    fakes["pict"] = fake_cls(
        "pict", EngineKind.IMAGE, results=[SearchResult(url="https://img.com/")]
    )
    async with Session(browser=FakeBrowser()) as s:
        run = s.start(SearchRequest(text="x"))
        assert isinstance(run, SearchRun) and run.request.engines == ("alpha",)
        snap = await run.wait()
        assert [r.url for r in snap.results] == ["https://a.com/"]


async def test_start_avisa_tipo_incompativel_e_valida(fakes, tmp_path):
    fakes["alpha"] = fake_cls(
        "alpha", results=[SearchResult(url="https://a.com/")]
    )
    fakes["pict"] = fake_cls(
        "pict", EngineKind.IMAGE, results=[SearchResult(url="https://img.com/")]
    )
    img = tmp_path / "foto.png"
    img.write_bytes(PNG)
    async with Session(browser=FakeBrowser()) as s:
        run = s.start(SearchRequest(text="x", engines=("alpha", "pict")))
        assert run.request.engines == ("alpha",)
        assert run.warnings == ("pict só busca imagens e foi ignorado",)
        run = s.start(
            SearchRequest(image=img, mode=SearchMode.STRICT, engines=())
        )
        assert run.request.engines == ("pict",)
        assert run.request.mode is SearchMode.BROAD
        snap = await run.wait()
        assert [r.url for r in snap.results] == ["https://img.com/"]
        with pytest.raises(UsageError):
            s.start(SearchRequest())
        with pytest.raises(UsageError):
            s.start(SearchRequest(text="x", image=img))
        with pytest.raises(UsageError, match="motor desconhecido"):
            s.start(SearchRequest(text="x", engines=("zzz",)))
        ruim = tmp_path / "r.png"
        ruim.write_bytes(b"xxx")
        with pytest.raises(InvalidImage):
            s.start(SearchRequest(image=ruim))


async def test_session_fecha_navegador_e_http():
    browser = FakeBrowser()
    async with Session(browser=browser) as s:
        assert not s.http.is_closed
    assert browser.closed and s.http.is_closed


async def test_builtins_registrados():
    registry.load_plugins()
    esperado = {
        "bing": (EngineKind.TEXT, False),
        "duckduckgo": (EngineKind.TEXT, True),
        "google": (EngineKind.TEXT, True),
        "lens": (EngineKind.IMAGE, True),
    }
    for nome, (kind, navegador) in esperado.items():
        cls = registry.all_engines()[nome]
        assert cls.kind is kind and cls.needs_browser is navegador
