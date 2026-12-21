from pathlib import Path

import pytest

from busc.engines import google as g
from busc.engines.base import EngineContext
from busc.engines.google import (
    GOOGLE_WAIT,
    GoogleEngine,
    finalize_google_links,
    parse_google_dom,
)
from busc.models import EngineBlocked, EngineKind, EngineParseError, SearchResult
from busc.registry import all_engines

FIXTURE = Path(__file__).parent / "fixtures" / "google.html"


def html():
    return FIXTURE.read_text(encoding="utf-8", errors="ignore")


def test_parse_fixture_real():
    res = parse_google_dom(html(), 10)
    assert 5 <= len(res) <= 10
    assert all(r.url.startswith("https://") for r in res)
    assert all(r.title for r in res)
    assert sum(bool(r.snippet) for r in res) >= len(res) // 2
    assert len({r.url for r in res}) == len(res)
    assert len(parse_google_dom(html(), 2)) == 2


def test_parse_link_goto_relativo():
    pagina = (
        '<a class="zReHs" href="/goto?url=abc"><h3>Resultado</h3></a>'
    )
    res = parse_google_dom(pagina, 10)
    assert [r.url for r in res] == ["https://www.google.com/goto?url=abc"]


def test_parse_bloqueio_vazio_e_desconhecido():
    with pytest.raises(EngineBlocked):
        parse_google_dom(
            '<html><body><form id="captcha-form"></form></body></html>', 10
        )
    assert (
        parse_google_dom('<div id="search">did not match any documents</div>', 10)
        == []
    )
    with pytest.raises(EngineParseError, match="Google"):
        parse_google_dom("<html><body>shell</body></html>", 10)


def test_parse_layout_mudado_nao_devolve_lista_vazia():
    with pytest.raises(EngineParseError, match="Google"):
        parse_google_dom(
            '<a class="zReHs" href="https://example.com"><span>sem titulo</span></a>',
            10,
        )
    with pytest.raises(EngineParseError, match="Google"):
        parse_google_dom(
            '<a class="zReHs" href="javascript:alert(1)"><h3>Titulo</h3></a>', 10
        )


async def test_finalize_resolve_so_goto_e_descarta_falhas(monkeypatch):
    chamadas = []

    async def fake(urls, client):
        chamadas.append(list(urls))
        return {
            u: None if "b" in u else "https://ok.example/" + str(i)
            for i, u in enumerate(urls)
        }

    monkeypatch.setattr(g, "resolve_goto_urls", fake)
    entrada = [
        SearchResult(url="https://www.google.com/goto?url=a", title="A"),
        SearchResult(url="https://www.google.com/goto?url=b", title="B"),
        SearchResult(url="https://direto.example/", title="D"),
    ]
    saida = await finalize_google_links(entrada, client=None)
    assert [r.url for r in saida] == ["https://ok.example/0", "https://direto.example/"]
    assert saida[0].title == "A"
    assert chamadas == [
        ["https://www.google.com/goto?url=a", "https://www.google.com/goto?url=b"]
    ]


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


async def test_engine_monta_url_renderiza_e_resolve(monkeypatch):
    async def fake(urls, client):
        return {u: f"https://dest.example/{i}" for i, u in enumerate(urls)}

    monkeypatch.setattr(g, "resolve_goto_urls", fake)
    pagina = "".join(
        f'<a class="zReHs" href="/goto?url={i}"><h3>R{i}</h3></a>' for i in range(6)
    )
    browser = FakeBrowser(pagina)
    res = await GoogleEngine(EngineContext(http=None, browser=browser)).search(
        '"busca reversa"', limit=5
    )
    assert len(res) == 5 and all(r.url.startswith("https://dest.example/") for r in res)
    url, espera = browser.calls[0]
    assert (
        url.startswith("https://www.google.com/search?q=%22busca+reversa%22")
        and "hl=en" in url
        and "num=5" in url
    )
    assert espera == GOOGLE_WAIT
    assert browser.fechados == 1


def test_registro():
    cls = all_engines()["google"]
    assert cls.kind is EngineKind.TEXT and cls.needs_browser is True
