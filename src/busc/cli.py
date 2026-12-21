import argparse
import asyncio
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from busc import registry
from busc.aggregate import EngineState, SearchSnapshot
from busc.images import detect_query
from busc.models import InvalidImage, SearchRequest, SearchResult, SearchMode, UsageError
from busc.runtime import Session

_STATUS_LABELS = {
    EngineState.BLOCKED: "bloqueado",
    EngineState.TIMEOUT: "tempo esgotado",
    EngineState.ERROR: "erro",
    EngineState.CANCELLED: "cancelado",
}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="busc")
    parser.add_argument("query", nargs="?", help="consulta de texto ou caminho de imagem")
    parser.add_argument("--image", help="arquivo de imagem para busca reversa")
    parser.add_argument(
        "--mode",
        choices=[mode.value for mode in SearchMode],
        default=SearchMode.BROAD.value,
    )
    parser.add_argument("--engines", help="motores separados por vírgula")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--fuzzy-threshold", type=int, default=80)
    parser.add_argument("--timeout", type=float, default=20.0)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--list-engines", action="store_true")
    return parser


def format_table(results: Sequence[SearchResult]) -> str:
    lines = [f"{'#':>2}  {'Título':<60}  {'Motores':<14}  URL"]
    for i, result in enumerate(results, start=1):
        title = result.title or "(sem título)"
        if len(title) > 60:
            title = title[:59] + "…"
        engines = ",".join(result.engines)
        lines.append(f"{i:>2}  {title:<60}  {engines:<14}  {result.url}")
    return "\n".join(lines)


async def _execute(
    session: Session,
    request: SearchRequest,
    *,
    on_update: Callable[[SearchSnapshot], None] | None = None,
) -> tuple[SearchSnapshot, tuple[str, ...]]:
    run = session.start(request, on_update=on_update)
    try:
        snapshot = await run.wait()
    except BaseException:
        await run.cancel()
        raise
    return snapshot, run.warnings


def main(argv: list[str] | None = None) -> int:
    raw = sys.argv[1:] if argv is None else list(argv)
    parser = _parser()
    args = parser.parse_args(raw)

    for warning in registry.load_plugins():
        print(f"aviso: {warning}", file=sys.stderr)

    if args.list_engines:
        for name, engine in sorted(registry.all_engines().items()):
            needs = "navegador" if engine.needs_browser else "http"
            print(f"{name}\t{engine.kind.value}\t{needs}")
        return 0

    if args.query is not None and args.image is not None:
        print("erro: informe uma consulta ou --image, não ambos", file=sys.stderr)
        return 2
    if args.limit < 1:
        print("erro: --limit deve ser pelo menos 1", file=sys.stderr)
        return 2
    if args.timeout <= 0:
        print("erro: --timeout deve ser positivo", file=sys.stderr)
        return 2
    if not 0 <= args.fuzzy_threshold <= 100:
        print("erro: --fuzzy-threshold deve estar entre 0 e 100", file=sys.stderr)
        return 2

    if args.query is None and args.image is None:
        if raw == [] and sys.stdout.isatty():
            from busc.tui import run_tui

            run_tui()
            return 0
        parser.print_help()
        return 2

    try:
        if args.image is not None:
            request = SearchRequest(
                image=Path(args.image),
                mode=SearchMode(args.mode),
                engines=_engine_names(args.engines),
                limit=args.limit,
                fuzzy_threshold=args.fuzzy_threshold,
                timeout=args.timeout,
            )
        else:
            query = detect_query(args.query or "")
            request = SearchRequest(
                text=query.text,
                image=query.image,
                mode=SearchMode(args.mode),
                engines=_engine_names(args.engines),
                limit=args.limit,
                fuzzy_threshold=args.fuzzy_threshold,
                timeout=args.timeout,
            )

        async def _go():
            async with Session() as session:
                return await _execute(session, request)

        snapshot, warnings = asyncio.run(_go())
    except (UsageError, InvalidImage) as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("busca interrompida", file=sys.stderr)
        return 130

    for warning in warnings:
        print(f"aviso: {warning}", file=sys.stderr)
    for status in snapshot.engines:
        label = _STATUS_LABELS.get(status.state)
        if label is not None:
            detail = f" — {status.error}" if status.error else ""
            print(f"{status.engine}: {label}{detail}", file=sys.stderr)

    if args.json:
        payload = [
            {
                "url": result.url,
                "title": result.title,
                "snippet": result.snippet,
                "engines": list(result.engines),
                "score": result.score,
            }
            for result in snapshot.results
        ]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    elif sys.stdout.isatty():
        print(format_table(snapshot.results))
    else:
        for result in snapshot.results:
            print(result.url)

    return 0 if any(status.state is EngineState.DONE for status in snapshot.engines) else 1


def _engine_names(value: str | None) -> tuple[str, ...]:
    if not value:
        return ()
    return tuple(name.strip() for name in value.split(",") if name.strip())


def entry() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass
    sys.exit(main())
