import asyncio
import socket
import httpx
import pytest
import respx
import busc.http as http


@pytest.fixture
def publico(monkeypatch):
    checadas = []

    async def fake(url):
        checadas.append(url)
        return "interno" not in url

    monkeypatch.setattr(http, "is_public_url", fake)
    return checadas


def fake_gai(*ips):
    def gai(host, port, **kw):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]
    return gai


@pytest.mark.parametrize("url,esperado", [
    ("https://93.184.216.34/x", True),
    ("http://127.0.0.1/", False),
    ("http://10.0.0.1/", False),
    ("http://192.168.1.10/", False),
    ("http://169.254.169.254/latest", False),
    ("http://[::1]/", False),
    ("http://[fc00::1]/", False),
    ("http://224.0.0.1/", False),
    ("http://239.255.255.250/", False),
    ("http://[ff02::1]/", False),
    ("http://localhost:8080/", False),
    ("ftp://93.184.216.34/", False),
    ("file:///etc/passwd", False),
])
async def test_is_public_url_literais_e_esquema(url, esperado):
    assert await http.is_public_url(url) is esperado


async def test_is_public_url_resolve_hostname(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", fake_gai("93.184.216.34"))
    assert await http.is_public_url("https://example.com/") is True
    monkeypatch.setattr(socket, "getaddrinfo", fake_gai("93.184.216.34", "10.0.0.5"))
    assert await http.is_public_url("https://example.com/") is False
    monkeypatch.setattr(socket, "getaddrinfo", fake_gai("224.0.0.1"))
    assert await http.is_public_url("https://example.com/") is False

    def boom(*a, **k):
        raise socket.gaierror("falhou")

    monkeypatch.setattr(socket, "getaddrinfo", boom)
    assert await http.is_public_url("https://example.com/") is False


async def test_make_client():
    async with http.make_client() as client:
        assert client.headers["user-agent"] == http.USER_AGENT
        assert client.headers["accept-language"].startswith("en-US")


@respx.mock
async def test_resolve_segue_saltos_e_valida_cada_um(publico):
    respx.get("https://www.google.com/goto?url=abc").mock(
        return_value=httpx.Response(302, headers={"Location": "https://meio.example/r"}))
    respx.get("https://meio.example/r").mock(
        return_value=httpx.Response(301, headers={"Location": "https://dest.com/a"}))
    respx.get("https://dest.com/a").mock(return_value=httpx.Response(200))
    async with http.make_client() as client:
        out = await http.resolve_goto_urls(["https://www.google.com/goto?url=abc"], client)
    assert out == {"https://www.google.com/goto?url=abc": "https://dest.com/a"}
    assert publico == [
        "https://www.google.com/goto?url=abc", "https://meio.example/r", "https://dest.com/a"]


@respx.mock(assert_all_called=False)
async def test_resolve_descarta_privado_sem_requisitar(publico, respx_mock):
    respx_mock.get("https://www.google.com/goto?url=abc").mock(
        return_value=httpx.Response(302, headers={"Location": "https://interno.example/x"}))
    rota = respx_mock.get("https://interno.example/x").mock(return_value=httpx.Response(200))
    async with http.make_client() as client:
        out = await http.resolve_goto_urls(["https://www.google.com/goto?url=abc"], client)
    assert out == {"https://www.google.com/goto?url=abc": None}
    assert not rota.called


@respx.mock(assert_all_called=False)
async def test_resolve_limites_e_falhas(publico, respx_mock):
    respx_mock.get("https://ok.example/direto").mock(return_value=httpx.Response(200))
    respx_mock.get("https://ok.example/file").mock(
        return_value=httpx.Response(302, headers={"Location": "file:///etc/passwd"}))
    for i in range(6):
        respx_mock.get(f"https://ok.example/h{i}").mock(
            return_value=httpx.Response(302, headers={"Location": f"https://ok.example/h{i+1}"}))
    respx_mock.get("https://ok.example/h6").mock(return_value=httpx.Response(200))
    respx_mock.get("https://ok.example/erro").mock(side_effect=httpx.ConnectError("x"))
    async with http.make_client() as client:
        out = await http.resolve_goto_urls([
            "https://ok.example/direto", "https://ok.example/file", "https://ok.example/h0",
            "https://ok.example/erro"], client)
    assert out == {
        "https://ok.example/direto": "https://ok.example/direto",
        "https://ok.example/file": None, "https://ok.example/h0": None, "https://ok.example/erro": None}


@respx.mock
async def test_resolve_timeout_individual(publico):
    async def lento(request):
        await asyncio.sleep(1)
        return httpx.Response(200)

    respx.get("https://ok.example/lento").mock(side_effect=lento)
    async with http.make_client() as client:
        out = await http.resolve_goto_urls(["https://ok.example/lento"], client, timeout=0.05)
    assert out == {"https://ok.example/lento": None}


@respx.mock
async def test_resolve_limita_concorrencia(publico):
    estado = {"agora": 0, "pico": 0}

    async def handler(request):
        estado["agora"] += 1
        estado["pico"] = max(estado["pico"], estado["agora"])
        await asyncio.sleep(0.02)
        estado["agora"] -= 1
        return httpx.Response(200)

    respx.get(url__regex=r"https://ok\.example/\d+").mock(side_effect=handler)
    urls = [f"https://ok.example/{i}" for i in range(8)]
    async with http.make_client() as client:
        out = await http.resolve_goto_urls(urls, client)
    assert all(out[u] == u for u in urls)
    assert 1 < estado["pico"] <= 4
