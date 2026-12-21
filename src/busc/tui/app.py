from __future__ import annotations

import asyncio
import webbrowser
from typing import ClassVar

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.coordinate import Coordinate
from textual.reactive import reactive
from textual.widgets import (
    Button,
    Checkbox,
    DataTable,
    Footer,
    Input,
    RadioButton,
    RadioSet,
    Static,
)

from busc import registry
from busc.aggregate import EngineState, EngineStatus, SearchRun, SearchSnapshot
from busc.engines.base import SearchEngine
from busc.images import detect_query, looks_like_image
from busc.models import (
    EngineKind,
    InvalidImage,
    SearchRequest,
    SearchResult,
    SearchMode,
    UsageError,
)
from busc.runtime import Session
from busc.text import is_http_url

MODO_AJUDA: dict[SearchMode, str] = {
    SearchMode.BROAD: "BROAD — consulta como digitada, sem filtro local.",
    SearchMode.STRICT: (
        "STRICT — frase exata entre aspas; filtro exige a frase inteira"
        " (maiúsculas ignoradas)."
    ),
    SearchMode.FUZZY: "FUZZY — tolera erros de digitação; similaridade mínima 80.",
    SearchMode.SUBSTR: (
        "SUBSTR — a frase como substring literal, inclusive dentro de palavras."
    ),
    SearchMode.WORD: (
        "WORD — todos os termos como palavras inteiras, em qualquer ordem."
    ),
}


def _status_label(status: EngineStatus) -> str:
    match status.state:
        case EngineState.DONE:
            return f"{status.count} resultado(s) · {(status.elapsed or 0.0):.1f} s"
        case EngineState.PENDING:
            return "aguardando"
        case EngineState.RUNNING:
            return "consultando…"
        case EngineState.BLOCKED:
            return f"bloqueado — {status.error}"
        case EngineState.TIMEOUT:
            return f"tempo esgotado — {status.error}"
        case EngineState.ERROR:
            return f"erro — {status.error}"
        case EngineState.CANCELLED:
            return "cancelado"


class _ModeRadioSet(RadioSet):
    def action_next_button(self) -> None:
        super().action_next_button()
        if self._pressed_button is not None:
            self.action_toggle_button()

    def action_previous_button(self) -> None:
        super().action_previous_button()
        if self._pressed_button is not None:
            self.action_toggle_button()


class BuscApp(App[None]):
    CSS_PATH = "app.tcss"
    BINDINGS = [
        Binding("escape", "cancel_search", "Cancelar", priority=True),
        Binding("c", "copy_url", "Copiar URL"),
        Binding("q", "quit", "Sair"),
    ]

    image_mode: reactive[bool] = reactive(False)

    def __init__(self, session: Session) -> None:
        super().__init__()
        self._session = session
        self._run: SearchRun | None = None
        self._search_task: asyncio.Task[None] | None = None
        self._engine_classes: dict[str, type[SearchEngine]] = {}
        self._last: SearchSnapshot | None = None
        self._highlighted: SearchResult | None = None

    def compose(self) -> ComposeResult:
        engines = sorted(registry.all_engines().items())
        self._engine_classes = dict(engines)
        with Horizontal(id="bar"):
            yield Input(placeholder="consulta ou caminho de imagem", id="query")
            yield Button("Buscar", id="search")
        with Horizontal(id="options"):
            with Vertical(id="mode-box"):
                with _ModeRadioSet(id="mode"):
                    for mode in SearchMode:
                        yield RadioButton(
                            mode.value.upper(),
                            value=mode is SearchMode.BROAD,
                            id=f"mode-{mode.value}",
                        )
                yield Static("", id="mode-help")
            with Vertical(id="engines-box"):
                yield Static("Texto", id="text-engines-label", classes="rotulo")
                for name, engine in engines:
                    if engine.kind is EngineKind.TEXT:
                        yield self._engine_checkbox(name, engine, "text-engine")
                yield Static("Imagem", id="image-engines-label", classes="rotulo")
                for name, engine in engines:
                    if engine.kind is EngineKind.IMAGE:
                        yield self._engine_checkbox(name, engine, "image-engine")
        yield Static("", id="status")
        yield DataTable(id="results", cursor_type="row")
        yield Static("", id="detail")
        yield Footer()

    @staticmethod
    def _engine_checkbox(
        name: str, engine: type[SearchEngine], css_class: str
    ) -> Checkbox:
        label = name + (" · navegador" if engine.needs_browser else "")
        return Checkbox(
            label,
            value=True,
            id=f"engine-{name}",
            classes=css_class,
        )

    def on_mount(self) -> None:
        table = self.query_one("#results", DataTable)
        table.add_columns("#", "Título", "Motores", "URL")
        self._apply_image_mode()
        self.query_one("#query", Input).focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        self.image_mode = looks_like_image(event.value)

    def watch_image_mode(self, value: bool) -> None:
        self._apply_image_mode()

    def _apply_image_mode(self) -> None:
        self.query_one("#text-engines-label").display = not self.image_mode
        self.query_one("#image-engines-label").display = self.image_mode
        for name, engine in self._engine_classes.items():
            widget = self.query_one(f"#engine-{name}")
            if self.image_mode:
                widget.display = engine.kind is EngineKind.IMAGE
            else:
                widget.display = engine.kind is EngineKind.TEXT
        self.query_one("#mode", RadioSet).disabled = self.image_mode
        self._update_mode_help()

    def _selected_mode(self) -> SearchMode:
        radio = self.query_one("#mode", RadioSet)
        pressed = radio.pressed_button
        if pressed is None or pressed.id is None:
            return SearchMode.BROAD
        return SearchMode(pressed.id.removeprefix("mode-"))

    def _update_mode_help(self) -> None:
        help_widget = self.query_one("#mode-help", Static)
        if self.image_mode:
            help_widget.update("Modo não se aplica a imagens (roda como BROAD).")
        else:
            help_widget.update(MODO_AJUDA[self._selected_mode()])

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        self._update_mode_help()

    async def on_input_submitted(self, event: Input.Submitted) -> None:
        await self.action_search()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        await self.action_search()

    def _set_status(self, text: str) -> None:
        self.query_one("#status", Static).update(text)

    async def action_search(self) -> None:
        value = self.query_one("#query", Input).value
        if not value.strip():
            self._set_status("digite uma consulta ou o caminho de uma imagem")
            return
        try:
            query = detect_query(value)
        except (UsageError, InvalidImage) as exc:
            self._set_status(f"erro: {exc}")
            return

        kind = EngineKind.IMAGE if query.image is not None else EngineKind.TEXT
        selected = tuple(
            name
            for name, engine in self._engine_classes.items()
            if engine.kind is kind
            and self.query_one(f"#engine-{name}", Checkbox).value
        )
        if not selected:
            self._set_status("selecione ao menos um motor")
            return
        mode = SearchMode.BROAD if kind is EngineKind.IMAGE else self._selected_mode()

        await self._cancel_current()
        table = self.query_one("#results", DataTable)
        table.clear()
        self.query_one("#detail", Static).update("")
        self._highlighted = None
        self._last = None

        request = SearchRequest(
            text=query.text,
            image=query.image,
            mode=mode,
            engines=selected,
            limit=10,
        )
        try:
            run = self._session.start(request, on_update=self._apply_snapshot)
        except (UsageError, InvalidImage) as exc:
            self._set_status(f"erro: {exc}")
            return
        self._run = run
        self._search_task = asyncio.create_task(self._finish(run))

    async def _finish(self, run: SearchRun) -> None:
        try:
            await run.wait()
        finally:
            if self._run is run:
                self._run = None

    def _apply_snapshot(self, snapshot: SearchSnapshot) -> None:
        self._last = snapshot
        lines = [
            f"{status.engine} · {_status_label(status)}"
            for status in snapshot.engines
        ]
        status_text = "  |  ".join(lines)
        if self._run is not None and self._run.warnings:
            prefix = "  |  ".join(
                f"aviso: {warning}" for warning in self._run.warnings
            )
            status_text = f"{prefix}  |  {status_text}" if status_text else prefix
        self._set_status(status_text)

        table = self.query_one("#results", DataTable)
        current_key: str | None = None
        if table.row_count and table.cursor_row >= 0:
            current_key = table.coordinate_to_cell_key(
                Coordinate(table.cursor_row, 0)
            ).row_key.value
        table.clear()
        for i, result in enumerate(snapshot.results):
            table.add_row(
                str(i + 1),
                result.title or "(sem título)",
                ",".join(result.engines),
                result.url,
                key=result.normalized_url,
            )
        if current_key is not None:
            for index, result in enumerate(snapshot.results):
                if result.normalized_url == current_key:
                    table.move_cursor(row=index)
                    break

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if self._last is None:
            return
        key = event.row_key.value
        for result in self._last.results:
            if result.normalized_url == key:
                self._highlighted = result
                self.query_one("#detail", Static).update(
                    f"{result.title}\n{result.url}\n{result.snippet}"
                )
                return

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if self._highlighted is not None and is_http_url(self._highlighted.url):
            webbrowser.open(self._highlighted.url)

    def action_copy_url(self) -> None:
        if self._highlighted is not None:
            self.copy_to_clipboard(self._highlighted.url)
            self._set_status("URL copiada")

    async def action_cancel_search(self) -> None:
        if self._run is None:
            return
        self._set_status("cancelando…")
        await self._cancel_current()
        self._set_status("busca cancelada")

    async def _cancel_current(self) -> None:
        run = self._run
        task = self._search_task
        if run is not None:
            await run.cancel()
        if task is not None:
            await task
        self._run = None
        self._search_task = None

    async def action_quit(self) -> None:
        await self.shutdown()
        self.exit()

    async def shutdown(self) -> None:
        await self._cancel_current()
        if self._search_task is not None and not self._search_task.done():
            self._search_task.cancel()
            try:
                await self._search_task
            except asyncio.CancelledError:
                pass


async def _run_app(session: Session) -> None:
    async with session:
        app = BuscApp(session)
        try:
            await app.run_async()
        finally:
            await app.shutdown()


def run_tui() -> None:
    asyncio.run(_run_app(Session()))
