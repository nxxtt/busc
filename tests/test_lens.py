from pathlib import Path

import httpx
import pytest
import respx

from busc.engines import lens as lens_mod
from busc.engines.base import EngineContext
from busc.engines.google import GOOGLE_WAIT
from busc.engines.lens import (
    LENS_UPLOAD_URL,
    MAX_LENS_REDIRECTS,
    LensEngine,
    lens_search_html,
)
from busc.models import EngineKind, EngineParseError, InvalidImage
from busc.registry import all_engines

FIXTURE = Path(__file__).parent / "fixtures" / "lens.html"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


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


@respx.mock
async def test_upload_e_render(tmp_path):
    img = tmp_path / "foto.png"
    img.write_bytes(PNG)
    respx.post(url__startswith=LENS_UPLOAD_URL).mock(
        return_value=httpx.Response(
            302, headers={"Location": "https://www.google.com/search?vsrid=xyz"}
        )
    )
    final = respx.get("https://www.google.com/search?vsrid=xyz").mock(
        return_value=httpx.Response(200, text="ok")
    )
    browser = FakeBrowser("<html>lens</html>")
    async with httpx.AsyncClient() as client:
        html = await lens_search_html(EngineContext(http=client, browser=browser), img)
    assert html == "<html>lens</html>" and final.called
    corpo = respx.calls[0].request.content
    assert b'name="encoded_image"' in corpo and b"foto.png" in corpo
    assert browser.calls[0] == ("https://www.google.com/search?vsrid=xyz", GOOGLE_WAIT)
    assert browser.fechados == 1


@respx.mock(assert_all_called=False)
async def test_upload_para_host_inesperado_falha_sem_requisitar(tmp_path, respx_mock):
    img = tmp_path / "foto.png"
    img.write_bytes(PNG)
    respx_mock.post(url__startswith=LENS_UPLOAD_URL).mock(
        return_value=httpx.Response(302, headers={"Location": "https://evil.example/x"})
    )
    evil = respx_mock.get("https://evil.example/x").mock(
        return_value=httpx.Response(200, text="x")
    )
    browser = FakeBrowser("nunca")
    async with httpx.AsyncClient() as client:
        with pytest.raises(EngineParseError):
            await lens_search_html(EngineContext(http=client, browser=browser), img)
    assert not evil.called and browser.calls == [] and browser.fechados == 0


@respx.mock(assert_all_called=False)
async def test_cadeia_de_redirecionamentos_valida_cada_salto(tmp_path, respx_mock):
    img = tmp_path / "foto.png"
    img.write_bytes(PNG)
    respx_mock.post(url__startswith=LENS_UPLOAD_URL).mock(
        return_value=httpx.Response(
            302, headers={"Location": "https://lens.google.com/ok"}
        )
    )
    respx_mock.get("https://lens.google.com/ok").mock(
        return_value=httpx.Response(
            302, headers={"Location": "http://www.google.com/inseguro"}
        )
    )
    inseguro = respx_mock.get("http://www.google.com/inseguro").mock(
        return_value=httpx.Response(200, text="x")
    )
    browser = FakeBrowser("nunca")
    async with httpx.AsyncClient() as client:
        with pytest.raises(EngineParseError):
            await lens_search_html(EngineContext(http=client, browser=browser), img)
    assert not inseguro.called and browser.calls == []


@respx.mock(assert_all_called=False)
async def test_excesso_de_saltos_falha_sem_requisitar(tmp_path, respx_mock):
    img = tmp_path / "foto.png"
    img.write_bytes(PNG)
    respx_mock.post(url__startswith=LENS_UPLOAD_URL).mock(
        return_value=httpx.Response(
            302, headers={"Location": "https://lens.google.com/0"}
        )
    )
    for i in range(MAX_LENS_REDIRECTS):
        respx_mock.get(f"https://lens.google.com/{i}").mock(
            return_value=httpx.Response(
                302, headers={"Location": f"https://lens.google.com/{i + 1}"}
            )
        )
    alem = respx_mock.get(f"https://lens.google.com/{MAX_LENS_REDIRECTS}").mock(
        return_value=httpx.Response(200, text="x")
    )
    async with httpx.AsyncClient() as client:
        with pytest.raises(EngineParseError):
            await lens_search_html(
                EngineContext(http=client, browser=FakeBrowser("nunca")), img
            )
    assert not alem.called


async def test_imagem_invalida_falha_antes_da_rede(tmp_path):
    ruim = tmp_path / "x.png"
    ruim.write_bytes(b"nao e imagem")
    with pytest.raises(InvalidImage):
        await lens_search_html(EngineContext(http=None, browser=None), ruim)


async def test_engine_parseia_fixture_real(monkeypatch):
    async def fake_html(ctx, image, *, timeout=15.0):
        return FIXTURE.read_text(encoding="utf-8", errors="ignore")

    monkeypatch.setattr(lens_mod, "lens_search_html", fake_html)
    res = await LensEngine(EngineContext(http=None, browser=None)).search(
        None, image=Path("foto.png"), limit=10
    )
    assert 5 <= len(res) <= 10 and all(
        r.url.startswith("https://") for r in res
    )
    assert (
        len(
            await LensEngine(EngineContext(http=None, browser=None)).search(
                None, image=Path("foto.png"), limit=3
            )
        )
        == 3
    )


async def test_engine_resolve_goto(monkeypatch):
    async def fake_resolve(urls, client):
        return {u: f"https://match.example/{i}" for i, u in enumerate(urls)}

    async def fake_html(ctx, image, *, timeout=15.0):
        return "".join(
            f'<a class="zReHs" href="/goto?url={i}"><h3>R{i}</h3></a>'
            for i in range(4)
        )

    monkeypatch.setattr("busc.engines.google.resolve_goto_urls", fake_resolve)
    monkeypatch.setattr(lens_mod, "lens_search_html", fake_html)
    res = await LensEngine(EngineContext(http=None, browser=None)).search(
        None, image=Path("foto.png"), limit=10
    )
    assert [r.url for r in res] == [f"https://match.example/{i}" for i in range(4)]


def test_registro():
    cls = all_engines()["lens"]
    assert cls.kind is EngineKind.IMAGE and cls.needs_browser is True
