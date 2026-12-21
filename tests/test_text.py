import pytest

from busc.text import normalize, fold_accents, tokens, is_http_url, normalize_url


def test_normalize_colapsa_espacos_e_caixa():
    assert normalize("  Busca\u00a0 REVERSA\tde  Imagens ") == "busca reversa de imagens"


def test_fold_accents():
    assert fold_accents("Informação AÇÃO ç") == "informacao acao c"


def test_tokens():
    assert tokens("Olá, mundo! c++") == ["olá", "mundo", "c"]


@pytest.mark.parametrize("url,esperado", [
    ("https://example.com/a", True),
    ("http://example.com", True),
    ("ftp://example.com", False),
    ("javascript:alert(1)", False),
    ("/relativo", False),
])
def test_is_http_url(url, esperado):
    assert is_http_url(url) is esperado


def test_normalize_url_remove_rastreio_e_ordena():
    assert normalize_url("HTTPS://WWW.Example.com:443/Path/?utm_source=x&b=2&a=1&fbclid=z#frag") \
        == "https://example.com/Path?a=1&b=2"


def test_normalize_url_raiz_e_porta_padrao():
    assert normalize_url("http://example.com:80/") == "http://example.com/"
    assert normalize_url("https://example.com:8443/a/") == "https://example.com:8443/a"


def test_normalize_url_remove_so_rastreadores():
    assert normalize_url("https://example.com/a?utm_medium=x") == "https://example.com/a"
    assert normalize_url("https://example.com/a?page=2&ref=home") == "https://example.com/a?page=2&ref=home"


def test_normalize_url_invalida():
    assert normalize_url("mailto:a@b.com") == ""
    assert normalize_url("nada") == ""
    assert normalize_url("ftp://example.com/x") == ""
