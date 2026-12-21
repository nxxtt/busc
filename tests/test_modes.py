import pytest
from rapidfuzz import fuzz
from busc.models import SearchMode, SearchResult
from busc.modes import shape_query, score_result, strip_outer_quotes


def R(title="", snippet="", url="https://example.com/x"):
    return SearchResult(url=url, title=title, snippet=snippet)


def test_shape_por_modo():
    assert shape_query("  busca reversa ", SearchMode.BROAD) == "busca reversa"
    assert shape_query("busca reversa", SearchMode.FUZZY) == "busca reversa"
    assert shape_query("busca reversa", SearchMode.SUBSTR) == "busca reversa"
    assert shape_query("busca reversa", SearchMode.STRICT) == '"busca reversa"'
    assert shape_query('"busca reversa"', SearchMode.STRICT) == '"busca reversa"'
    assert shape_query("busca reversa", SearchMode.WORD) == '"busca" "reversa"'
    assert shape_query("busca", SearchMode.WORD) == '"busca"'


def test_strip_aspas_externas():
    assert strip_outer_quotes('  "busca reversa" ') == "busca reversa"
    assert strip_outer_quotes('"c++ 20"') == "c++ 20"
    assert strip_outer_quotes("busca reversa") == "busca reversa"
    assert strip_outer_quotes('""') == ""
    assert strip_outer_quotes('"') == '"'


def test_shape_strict_nao_duplica_aspas():
    assert shape_query('"busca reversa"', SearchMode.STRICT) == '"busca reversa"'
    assert shape_query('""busca""', SearchMode.STRICT) == '""busca""'


def test_broad_sempre_passa_com_zero():
    assert score_result("qualquer", R(title="nada a ver"), SearchMode.BROAD) == 0.0


@pytest.mark.parametrize("titulo,esperado", [
    ("Como fazer busca reversa de imagens", 1.0),
    ("BUSCA   REVERSA agora", 1.0),
    ("buscas reversas", None),
    ("busca de reversa", None),
    ("busca reversa", 1.0),
])
def test_strict_frase_com_fronteira_nas_pontas(titulo, esperado):
    assert score_result("busca reversa", R(title=titulo), SearchMode.STRICT) == esperado


def test_strict_pontuacao_interna_e_acento():
    assert score_result("c++ 20", R(title="Guia de c++ 20"), SearchMode.STRICT) == 1.0
    assert score_result("c++", R(title="c++11"), SearchMode.STRICT) is None
    assert score_result("informacao", R(title="Informação pública"), SearchMode.STRICT) is None


def test_strict_consulta_entre_aspas_ignora_so_o_par_externo():
    assert score_result('"busca reversa"', R(title="Como fazer busca reversa"), SearchMode.STRICT) == 1.0
    assert score_result('"c++ 20"', R(title="Guia de c++ 20"), SearchMode.STRICT) == 1.0
    assert score_result('"""busca"""', R(title="busca"), SearchMode.STRICT) is None
    assert score_result('""', R(title="qualquer"), SearchMode.STRICT) is None


def test_substr_dentro_de_palavra():
    assert score_result("async", R(title="Asyncio em Python"), SearchMode.SUBSTR) == 1.0
    assert score_result("informacao", R(title="Informação"), SearchMode.SUBSTR) is None


def test_word_palavras_inteiras_ordem_livre_sem_acento():
    assert score_result("imagem reversa", R(title="Reversa: imagem!"), SearchMode.WORD) == 1.0
    assert score_result("imagem reversa", R(title="Reversa de imagens"), SearchMode.WORD) is None
    assert score_result("informacao", R(snippet="Informação pública"), SearchMode.WORD) == 1.0


def test_fuzzy_pontua_e_ignora_acento():
    exato = score_result("busca reversa", R(title="Como fazer busca reversa de imagens"), SearchMode.FUZZY)
    assert exato == pytest.approx(1.0)
    typo = score_result("busca revrsa", R(title="Busca reversa"), SearchMode.FUZZY)
    assert typo is not None and 0.8 <= typo < 1.0
    assert score_result("busca revrsa", R(title="Busca reversa"), SearchMode.FUZZY, fuzzy_threshold=100) is None
    assert score_result("informacao", R(title="Informação"), SearchMode.FUZZY) == pytest.approx(1.0)
    assert score_result("gato dormindo", R(title="Busca reversa"), SearchMode.FUZZY) is None


def test_vazio_e_url_ignorada():
    for modo in (SearchMode.STRICT, SearchMode.SUBSTR, SearchMode.WORD, SearchMode.FUZZY):
        assert score_result("   ", R(title="qualquer"), modo) is None
    assert score_result("example.com", R(url="https://example.com/a"), SearchMode.SUBSTR) is None
    assert score_result("example.com", R(url="https://example.com/a"), SearchMode.BROAD) == 0.0
