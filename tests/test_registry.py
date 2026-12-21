import importlib.metadata
import pytest
from busc.engines.base import EngineContext, SearchEngine
from busc.models import EngineKind, SearchResult, UsageError
import busc.registry as registry


@pytest.fixture
def clean(monkeypatch):
    monkeypatch.setattr(registry, "_REGISTRY", {})
    monkeypatch.setattr(registry, "_loaded", True)
    monkeypatch.setattr(registry, "_plugin_warnings", ())
    return registry


class Alpha(SearchEngine):
    name = "alpha"
    kind = EngineKind.TEXT

    async def search(self, query, *, image=None, limit=10):
        return []


class Beta(SearchEngine):
    name = "beta"
    kind = EngineKind.TEXT

    async def search(self, query, *, image=None, limit=10):
        return []


class Pict(SearchEngine):
    name = "pict"
    kind = EngineKind.IMAGE

    async def search(self, query, *, image=None, limit=10):
        return []


def test_register_e_padrao_alfabetico(clean):
    clean.register(Beta)
    clean.register(Alpha)
    clean.register(Pict)
    assert clean.resolve_engines(EngineKind.TEXT, None) == (("alpha", "beta"), ())
    assert clean.resolve_engines(EngineKind.TEXT, ()) == (("alpha", "beta"), ())
    assert clean.resolve_engines(EngineKind.IMAGE, None) == (("pict",), ())


def test_ordem_do_usuario_preservada(clean):
    clean.register(Alpha)
    clean.register(Beta)
    assert clean.resolve_engines(EngineKind.TEXT, ["beta", "alpha"]) == (("beta", "alpha"), ())


def test_tipo_incompativel_gera_aviso(clean):
    clean.register(Alpha)
    clean.register(Pict)
    assert clean.resolve_engines(EngineKind.TEXT, ["alpha", "pict"]) == (
        ("alpha",), ("pict só busca imagens e foi ignorado",))
    assert clean.resolve_engines(EngineKind.IMAGE, ["alpha", "pict"]) == (
        ("pict",), ("alpha só busca texto e foi ignorado",))
    with pytest.raises(UsageError, match="nenhum motor compatível"):
        clean.resolve_engines(EngineKind.TEXT, ["pict"])


def test_desconhecido_e_erro_de_uso(clean):
    clean.register(Alpha)
    with pytest.raises(UsageError, match="motor desconhecido: xyz"):
        clean.resolve_engines(EngineKind.TEXT, ["alpha", "xyz"])


def test_plugins_por_entry_point_e_falha_isolada(clean, monkeypatch):
    class Plugin(SearchEngine):
        name = "plugin"
        kind = EngineKind.TEXT

        async def search(self, query, *, image=None, limit=10):
            return []

    class EP:
        def __init__(self, name, load):
            self.name = name
            self._load = load

        def load(self):
            return self._load()

    def quebrado():
        raise RuntimeError("quebrou")

    monkeypatch.setattr(registry, "_loaded", False)
    monkeypatch.setattr(importlib.metadata, "entry_points", lambda **kw: [EP("exemplo", lambda: Plugin), EP("ruim", quebrado)])
    warnings = clean.load_plugins()
    assert "plugin" in clean.all_engines()
    assert any("ruim" in w and "quebrou" in w for w in warnings)
    assert clean.plugin_warnings() == warnings
    assert clean.load_plugins() == warnings  # idempotente, não recarrega


def test_register_devolve_classe(clean):
    assert clean.register(Alpha) is Alpha
