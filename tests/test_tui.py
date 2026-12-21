import asyncio

import pytest
from textual.widgets import Checkbox, DataTable, Input, RadioButton, RadioSet, Static

from busc import registry
from busc.engines.base import SearchEngine
from busc.models import EngineBlocked, EngineKind, SearchMode, SearchResult
from busc.runtime import Session
from busc.tui import app as tui_app
from busc.tui.app import BuscApp

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture
def fakes(monkeypatch):
    reg = {}
    monkeypatch.setattr(registry, "_REGISTRY", reg)
    monkeypatch.setattr(registry, "_loaded", True)
    monkeypatch.setattr(registry, "_plugin_warnings", ())
    return reg


def engine(
    name,
    kind=EngineKind.TEXT,
    results=(),
    *,
    gate=None,
    started=None,
    cleanup=None,
    error=None,
):
    class Eng(SearchEngine):
        calls = []

        async def search(self, query, *, image=None, limit=10):
            Eng.calls.append((query, image, limit))
            if started:
                started.set()
            try:
                if gate:
                    await gate.wait()
                if error:
                    raise error
                return list(results)
            finally:
                if cleanup is not None:
                    cleanup.append(name)

    Eng.name = name
    Eng.kind = kind
    return Eng


class FakeBrowser:
    async def close(self):
        pass


async def settle(pilot):
    for _ in range(6):
        await pilot.pause()


def texto(app, selector):
    return str(app.query_one(selector, Static).render())


async def test_busca_mostra_tabela_status_e_detalhe(fakes):
    fakes["alpha"] = engine(
        "alpha",
        results=[
            SearchResult(
                url="https://a.com/1", title="Alpha um", snippet="trecho alpha"
            )
        ],
    )
    fakes["beta"] = engine(
        "beta", results=[SearchResult(url="https://b.com/1", title="Beta um")]
    )
    fakes["pict"] = engine(
        "pict",
        EngineKind.IMAGE,
        results=[SearchResult(url="https://img.com/1")],
    )
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(120, 40)) as pilot:
            inp = app.query_one("#query", Input)
            inp.value = "consulta"
            inp.focus()
            await pilot.press("enter")
            await settle(pilot)
            table = app.query_one("#results", DataTable)
            assert table.row_count == 2
            st = texto(app, "#status")
            assert "alpha" in st and "beta" in st and "1 resultado" in st
            table.focus()
            table.move_cursor(row=0)
            await pilot.pause()
            assert "Alpha um" in texto(app, "#detail") and "trecho alpha" in texto(
                app, "#detail"
            )


async def test_modos_e_motores_visiveis_sem_sobreposicao(fakes):
    fakes["alpha"] = engine("alpha")
    fakes["beta"] = engine("beta")
    fakes["gamma"] = engine("gamma")
    fakes["pict"] = engine("pict", EngineKind.IMAGE)
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            mode_box = app.query_one("#mode-box")
            engines_box = app.query_one("#engines-box")
            assert mode_box.region.x + mode_box.region.width <= engines_box.region.x
            assert engines_box.region.x + engines_box.region.width <= 100
            assert engines_box.region.width >= 30
            status = app.query_one("#status")
            for selector in ("#mode-word", "#engine-gamma"):
                widget = app.query_one(selector)
                assert (
                    widget.region.y + widget.region.height <= status.region.y
                )


async def test_clique_no_modo_marca_so_um(fakes):
    fakes["alpha"] = engine("alpha")
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(100, 30)) as pilot:
            await pilot.pause()
            mode_set = app.query_one("#mode", RadioSet)
            broad = app.query_one("#mode-broad", RadioButton)
            strict = app.query_one("#mode-strict", RadioButton)
            assert broad.value is True and strict.value is False
            await pilot.click("#mode-strict")
            await pilot.pause()
            assert strict.value is True and broad.value is False
            assert [
                b.id for b in mode_set.query(RadioButton) if b.value
            ] == ["mode-strict"]


async def test_setas_mudam_modo_e_busca_usa_modo_escolhido(fakes):
    alpha = engine(
        "alpha",
        results=[
            SearchResult(url="https://a.com/", title="Busca reversa", snippet="")
        ],
    )
    fakes["alpha"] = alpha
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(120, 40)) as pilot:
            app.query_one("#mode", RadioSet).focus()
            await pilot.press("down")
            await pilot.pause()
            assert app._selected_mode() is SearchMode.STRICT
            assert "STRICT" in texto(app, "#mode-help")
            await pilot.press("down")
            await pilot.pause()
            assert app._selected_mode() is SearchMode.FUZZY
            await pilot.press("up")
            await pilot.pause()
            assert app._selected_mode() is SearchMode.STRICT
            inp = app.query_one("#query", Input)
            inp.value = "busca reversa"
            inp.focus()
            await pilot.press("enter")
            await settle(pilot)
            assert alpha.calls == [('"busca reversa"', None, 10)]


async def test_motor_bloqueado_aparece_no_status(fakes):
    fakes["alpha"] = engine(
        "alpha", results=[SearchResult(url="https://a.com/1", title="A")]
    )
    fakes["beta"] = engine("beta", error=EngineBlocked("página anti-bot"))
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(120, 40)) as pilot:
            inp = app.query_one("#query", Input)
            inp.value = "x"
            inp.focus()
            await pilot.press("enter")
            await settle(pilot)
            st = texto(app, "#status")
            assert "bloqueado" in st and "página anti-bot" in st
            assert app.query_one("#results", DataTable).row_count == 1


async def test_esc_cancela_de_verdade_e_preserva_parciais(fakes):
    gate = asyncio.Event()
    started = asyncio.Event()
    cleanup = []
    fakes["alpha"] = engine(
        "alpha", results=[SearchResult(url="https://a.com/1", title="Alpha")]
    )
    fakes["lento"] = engine(
        "lento",
        results=[SearchResult(url="https://l.com/", title="Lento")],
        gate=gate,
        started=started,
        cleanup=cleanup,
    )
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(120, 40)) as pilot:
            inp = app.query_one("#query", Input)
            inp.value = "x"
            inp.focus()
            await pilot.press("enter")
            await asyncio.wait_for(started.wait(), 1)
            await settle(pilot)
            table = app.query_one("#results", DataTable)
            assert table.row_count == 1  # alpha já chegou
            await pilot.press("escape")
            await settle(pilot)
            assert cleanup == ["lento"]  # finally do motor rodou
            assert table.row_count == 1  # parciais continuam visíveis
            assert "cancelada" in texto(app, "#status")
            gate.set()
            inp.value = "outra"
            inp.focus()
            await pilot.press("enter")
            await settle(pilot)
            assert table.row_count == 2  # nova busca funciona


async def test_modo_imagem_troca_motores_e_desabilita_modo(fakes, tmp_path):
    fakes["alpha"] = engine(
        "alpha", results=[SearchResult(url="https://a.com/", title="A")]
    )
    pict = engine(
        "pict",
        EngineKind.IMAGE,
        results=[SearchResult(url="https://img.com/1", title="Match")],
    )
    fakes["pict"] = pict
    img = tmp_path / "foto.png"
    img.write_bytes(PNG)
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(120, 40)) as pilot:
            inp = app.query_one("#query", Input)
            inp.value = str(img)
            await pilot.pause()
            assert app.query_one("#engine-alpha", Checkbox).display is False
            assert app.query_one("#engine-pict", Checkbox).display is True
            assert app.query_one("#mode", RadioSet).disabled is True
            inp.focus()
            await pilot.press("enter")
            await settle(pilot)
            assert pict.calls == [(None, img, 10)]
            assert app.query_one("#results", DataTable).row_count == 1
            inp.value = "consulta"
            await pilot.pause()
            assert app.query_one("#engine-alpha", Checkbox).display is True
            assert app.query_one("#mode", RadioSet).disabled is False


async def test_file_uri_e_caminho_inexistente_ativam_modo_imagem(fakes, tmp_path):
    fakes["alpha"] = engine(
        "alpha", results=[SearchResult(url="https://a.com/", title="A")]
    )
    pict = engine(
        "pict",
        EngineKind.IMAGE,
        results=[SearchResult(url="https://img.com/1", title="Match")],
    )
    fakes["pict"] = pict
    img = tmp_path / "foto.png"
    img.write_bytes(PNG)
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(120, 40)) as pilot:
            inp = app.query_one("#query", Input)
            inp.value = img.as_uri()
            await pilot.pause()  # file:// existente
            assert app.query_one("#engine-pict", Checkbox).display is True
            assert app.query_one("#engine-alpha", Checkbox).display is False
            inp.value = str(tmp_path / "sumiu.png")
            inp.focus()
            await pilot.pause()  # intenção de imagem
            assert app.query_one("#engine-pict", Checkbox).display is True
            assert app.query_one("#engine-alpha", Checkbox).display is False
            await pilot.press("enter")
            await settle(pilot)
            assert "não encontrado" in texto(app, "#status")
            assert (
                pict.calls == []
                and app.query_one("#results", DataTable).row_count == 0
            )
            inp.value = "consulta"
            await pilot.pause()
            assert app.query_one("#engine-alpha", Checkbox).display is True
            assert app.query_one("#engine-pict", Checkbox).display is False


async def test_enter_abre_url_e_c_copia(fakes, monkeypatch):
    fakes["alpha"] = engine(
        "alpha",
        results=[
            SearchResult(url="https://a.com/1?utm_source=x", title="Alpha")
        ],
    )
    aberto, copiado = [], []
    monkeypatch.setattr(
        "busc.tui.app.webbrowser.open", lambda url: aberto.append(url) or True
    )
    async with Session(browser=FakeBrowser()) as session:
        app = BuscApp(session)
        async with app.run_test(size=(120, 40)) as pilot:
            inp = app.query_one("#query", Input)
            inp.value = "x"
            inp.focus()
            await pilot.press("enter")
            await settle(pilot)
            table = app.query_one("#results", DataTable)
            table.focus()
            table.move_cursor(row=0)
            await pilot.pause()
            await pilot.press("enter")
            await settle(pilot)
            assert aberto == ["https://a.com/1?utm_source=x"]
            monkeypatch.setattr(
                app, "copy_to_clipboard", lambda t: copiado.append(t)
            )
            await pilot.press("c")
            await settle(pilot)
            assert copiado == ["https://a.com/1?utm_source=x"]


async def test_q_e_shutdown_cancelam_busca_em_andamento(fakes):
    for tecla in ("q", None):
        gate = asyncio.Event()
        started = asyncio.Event()
        cleanup = []
        fakes["lento"] = engine(
            "lento", gate=gate, started=started, cleanup=cleanup
        )
        async with Session(browser=FakeBrowser()) as session:
            app = BuscApp(session)
            async with app.run_test(size=(120, 40)) as pilot:
                inp = app.query_one("#query", Input)
                inp.value = "x"
                inp.focus()
                await pilot.press("enter")
                await asyncio.wait_for(started.wait(), 1)
                await settle(pilot)
                if tecla == "q":
                    app.query_one("#results", DataTable).focus()
                    await pilot.press("q")
                else:
                    await app.shutdown()
                assert cleanup == ["lento"] and app._run is None


async def test_run_app_fecha_sessao_mesmo_com_erro(monkeypatch):
    fechou = []

    class Sess:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            fechou.append("sessao")

    class AppFake:
        def __init__(self, session):
            pass

        async def run_async(self):
            raise RuntimeError("falhou")

        async def shutdown(self):
            fechou.append("shutdown")

    monkeypatch.setattr(tui_app, "BuscApp", AppFake)
    with pytest.raises(RuntimeError):
        await tui_app._run_app(Sess())
    assert fechou == ["shutdown", "sessao"]
