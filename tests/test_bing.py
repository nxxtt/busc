import base64
from pathlib import Path

import httpx
import pytest
import respx

from busc.engines.base import EngineContext
from busc.engines.bing import BingEngine, decode_bing_url, parse_bing
from busc.models import EngineBlocked, EngineKind, EngineParseError
from busc.registry import all_engines

FIXTURE = Path(__file__).parent / "fixtures" / "bing.html"


def bing_ck(target: str) -> str:
    u = base64.urlsafe_b64encode(target.encode()).decode().rstrip("=")
    return f"https://www.bing.com/ck/a?!&&p=abc&u=a1{u}&ntb=1"


def test_decode_bing_url():
    alvo = "https://docs.python.org/3/library/asyncio.html?a=1"
    assert decode_bing_url(bing_ck(alvo)) == alvo
    assert decode_bing_url("https://example.com/x") == "https://example.com/x"
    assert decode_bing_url("https://www.bing.com/ck/a?u=a1%%%") is None
    assert decode_bing_url(bing_ck("javascript:alert(1)")) is None


def test_parse_fixture_real():
    html = FIXTURE.read_text(encoding="utf-8", errors="ignore")
    res = parse_bing(html, 10)
    assert 5 <= len(res) <= 10
    assert all(
        r.url.startswith("https://") and "bing.com/ck/" not in r.url for r in res
    )
    assert all(r.title and "<strong>" not in r.title for r in res)
    assert len({r.url for r in res}) == len(res)
    assert len(parse_bing(html, 3)) == 3


def test_parse_bloqueio_vazio_e_desconhecido():
    with pytest.raises(EngineBlocked):
        parse_bing(
            '<html><body><form id="captcha-form">captcha</form></body></html>', 10
        )
    assert (
        parse_bing(
            '<ol id="b_results"><li class="b_no">There are no results</li></ol>', 10
        )
        == []
    )
    with pytest.raises(EngineParseError):
        parse_bing("<html><body>nada</body></html>", 10)


def test_parse_layout_mudado_nao_devolve_lista_vazia():
    with pytest.raises(EngineParseError):
        parse_bing(
            '<ol id="b_results"><li class="b_algo"><div>novo</div></li></ol>', 10
        )
    with pytest.raises(EngineParseError):
        parse_bing(
            '<ol><li class="b_algo"><h2><a href="https://www.bing.com/ck/a?u=a1%%%">x</a></h2></li></ol>',
            10,
        )


@respx.mock
async def test_engine_usa_consulta_moldada_e_limite():
    html = FIXTURE.read_text(encoding="utf-8", errors="ignore")
    rota = respx.get(url__startswith="https://www.bing.com/search").mock(
        return_value=httpx.Response(200, text=html)
    )
    async with httpx.AsyncClient() as client:
        eng = BingEngine(EngineContext(http=client, browser=None))
        res = await eng.search('"busca reversa"', limit=4)
    assert len(res) == 4
    req = rota.calls[0].request
    assert req.url.params["q"] == '"busca reversa"' and req.url.params["count"] == "4"


def test_registro_do_bing():
    cls = all_engines()["bing"]
    assert cls.kind is EngineKind.TEXT and cls.needs_browser is False
