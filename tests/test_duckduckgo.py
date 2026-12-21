import pytest

from busc.engines.base import EngineContext
from busc.engines.duckduckgo import DDG_WAIT, DuckDuckGoEngine, parse_ddg
from busc.models import EngineBlocked, EngineKind, EngineParseError
from busc.registry import all_engines

RESULTADOS = """
<html><body>
<div class="result results_links">
  <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fpage%3Fa%3D1&rut=abc">Example <b>Page</b></a>
  <a class="result__snippet">Primeiro trecho</a>
</div>
<div class="result results_links">
  <a class="result__a" href="https://direct.example/doc">Documento direto</a>
  <div class="result__snippet">Segundo trecho</div>
</div>
</body></html>
"""
BLOQUEIO = '<html><body><div class="anomaly-modal__title">Unfortunately, bots use DuckDuckGo too.</div></body></html>'


def test_parse_resultados_e_uddg():
    res = parse_ddg(RESULTADOS, 10)
    assert [r.url for r in res] == [
        "https://example.com/page?a=1",
        "https://direct.example/doc",
    ]
    assert res[0].title == "Example Page" and res[0].snippet == "Primeiro trecho"
    assert res[1].snippet == "Segundo trecho"
    assert len(parse_ddg(RESULTADOS, 1)) == 1


def test_parse_bloqueio_e_desconhecido():
    with pytest.raises(EngineBlocked, match="anti-bot"):
        parse_ddg(BLOQUEIO, 10)
    with pytest.raises(EngineParseError):
        parse_ddg("<html><body>nada</body></html>", 10)


def test_parse_ancoras_sem_link_util_nao_devolvem_lista_vazia():
    with pytest.raises(EngineParseError):
        parse_ddg(
            '<html><body><a class="result__a" href="javascript:alert(1)">X</a></body></html>',
            10,
        )


class FakeScope:
    def __init__(self, browser):
        self.browser = browser

    async def load_html(self, url, *, wait_for=None, timeout=12.0):
        self.browser.calls.append((url, wait_for))
        return self.browser.conteudo

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        self.browser.fechados += 1


class FakeBrowser:
    def __init__(self, conteudo):
        self.conteudo = conteudo
        self.calls = []
        self.fechados = 0

    def search(self):
        return FakeScope(self)


async def test_engine_url_e_render():
    browser = FakeBrowser(RESULTADOS)
    res = await DuckDuckGoEngine(EngineContext(http=None, browser=browser)).search(
        '"x y"', limit=7
    )
    assert len(res) == 2
    url, espera = browser.calls[0]
    assert (
        url.startswith("https://duckduckgo.com/?")
        and "q=%22x+y%22" in url
        and "ia=web" in url
        and "kl=us-en" in url
    )
    assert espera == DDG_WAIT and browser.fechados == 1


def test_registro():
    cls = all_engines()["duckduckgo"]
    assert cls.kind is EngineKind.TEXT and cls.needs_browser is True
