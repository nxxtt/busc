import json
import sys

import pytest

from busc import cli, registry
from busc.engines.base import SearchEngine
from busc.models import (
    EngineBlocked,
    EngineKind,
    SearchRequest,
    SearchResult,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture
def fakes(monkeypatch):
    reg = {}
    monkeypatch.setattr(registry, "_REGISTRY", reg)
    monkeypatch.setattr(registry, "_loaded", True)
    monkeypatch.setattr(registry, "_plugin_warnings", ())
    return reg


def text_engine(name, results=(), error=None):
    class Eng(SearchEngine):
        calls = []

        async def search(self, query, *, image=None, limit=10):
            Eng.calls.append((query, image, limit))
            if error:
                raise error
            return list(results)

    Eng.name = name
    Eng.kind = EngineKind.TEXT
    return Eng


def image_engine(name, results=()):
    class Eng(SearchEngine):
        calls = []

        async def search(self, query, *, image=None, limit=10):
            Eng.calls.append((query, image, limit))
            return list(results)

    Eng.name = name
    Eng.kind = EngineKind.IMAGE
    return Eng


A = SearchResult(
    url="https://a.com/1?utm_source=x", title="Busca reversa A", snippet="trecho A"
)
B = SearchResult(url="https://a.com/2", title="Busca reversa B")


def test_json_consulta_moldada_e_campos(fakes, capsys):
    alpha = text_engine("alpha", [A, B])
    fakes["alpha"] = alpha
    code = cli.main(
        ["busca reversa", "--mode", "strict", "--engines", "alpha", "--json"]
    )
    assert code == 0
    assert alpha.calls == [('"busca reversa"', None, 10)]
    dados = json.loads(capsys.readouterr().out)
    assert dados[0] == {
        "url": "https://a.com/1?utm_source=x",
        "title": "Busca reversa A",
        "snippet": "trecho A",
        "engines": ["alpha"],
        "score": 1.0,
    }
    assert set(dados[0]) == {"url", "title", "snippet", "engines", "score"}


def test_saida_simples_quando_nao_e_terminal(fakes, capsys):
    fakes["alpha"] = text_engine("alpha", [A, B])
    assert (
        cli.main(["busca reversa", "--mode", "strict", "--engines", "alpha"]) == 0
    )
    out = capsys.readouterr().out.splitlines()
    assert out == [A.url, B.url]


def test_format_table():
    tabela = cli.format_table([A])
    assert A.url in tabela and "Busca reversa A" in tabela and "alpha" not in tabela


def test_falha_de_motor_nao_derruba_busca(fakes, capsys):
    fakes["alpha"] = text_engine("alpha", [A])
    fakes["beta"] = text_engine("beta", error=EngineBlocked("página anti-bot"))
    assert (
        cli.main(["busca reversa", "--mode", "strict", "--engines", "alpha,beta"])
        == 0
    )
    out, err = capsys.readouterr()
    assert (
        A.url in out and "beta" in err and "bloqueado" in err and "página anti-bot" in err
    )


def test_todos_falham_sai_com_um(fakes, capsys):
    fakes["beta"] = text_engine("beta", error=RuntimeError("boom"))
    assert cli.main(["x", "--mode", "broad", "--engines", "beta"]) == 1
    assert "erro" in capsys.readouterr().err


def test_imagem_posicional_e_por_flag(fakes, tmp_path, capsys):
    pict = image_engine("pict", [SearchResult(url="https://img.com/1", title="Match")])
    fakes["pict"] = pict
    img = tmp_path / "foto.png"
    img.write_bytes(PNG)
    assert cli.main([str(img), "--json"]) == 0
    assert pict.calls[-1] == (None, img, 10)
    json.loads(capsys.readouterr().out)
    assert cli.main(["--image", str(img), "--json"]) == 0
    assert pict.calls[-1] == (None, img, 10)
    json.loads(capsys.readouterr().out)


def test_erros_de_uso(fakes, tmp_path, capsys, monkeypatch):
    fakes["alpha"] = text_engine("alpha", [A])
    fakes["pict"] = image_engine("pict")
    img = tmp_path / "foto.png"
    img.write_bytes(PNG)
    assert cli.main(["x", "--image", str(img)]) == 2
    assert (
        cli.main([str(tmp_path / "sumiu.png")]) == 2
        and "não encontrado" in capsys.readouterr().err
    )
    assert (
        cli.main(["x", "--engines", "zzz"]) == 2
        and "motor desconhecido" in capsys.readouterr().err
    )
    assert cli.main(["x", "--limit", "0"]) == 2
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    assert cli.main([]) == 2 and "usage" in capsys.readouterr().out.lower()


def test_sem_argumentos_em_terminal_abre_tui(fakes, monkeypatch):
    chamou = []
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr("busc.tui.run_tui", lambda: chamou.append(True))
    monkeypatch.setattr(sys, "argv", ["busc"])
    assert cli.main() == 0 and chamou == [True]


def test_list_engines(fakes, capsys):
    fakes["alpha"] = text_engine("alpha", [A])
    fakes["pict"] = image_engine("pict")
    assert cli.main(["--list-engines"]) == 0
    out = capsys.readouterr().out
    assert "alpha" in out and "pict" in out and "text" in out and "image" in out


async def test_execute_cancela_em_interrupcao():
    chamado = []

    class RunFake:
        warnings = ()

        async def wait(self):
            raise KeyboardInterrupt

        async def cancel(self):
            chamado.append(True)

    class SessFake:
        def start(self, request, *, on_update=None):
            return RunFake()

    with pytest.raises(KeyboardInterrupt):
        await cli._execute(SessFake(), SearchRequest(text="x"))
    assert chamado == [True]
