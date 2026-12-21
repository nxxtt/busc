from __future__ import annotations

import importlib
import importlib.metadata
from collections.abc import Sequence
from typing import TYPE_CHECKING

from busc.models import EngineKind, UsageError

if TYPE_CHECKING:
    from busc.engines.base import SearchEngine

_REGISTRY: dict[str, type[SearchEngine]] = {}
_loaded: bool = False
_plugin_warnings: tuple[str, ...] = ()


def register(cls: type[SearchEngine]) -> type[SearchEngine]:
    _REGISTRY[cls.name] = cls
    return cls


def load_plugins() -> tuple[str, ...]:
    global _loaded, _plugin_warnings
    if _loaded:
        return _plugin_warnings
    importlib.import_module("busc.engines")
    from busc.engines.base import SearchEngine

    warnings: list[str] = []
    for ep in importlib.metadata.entry_points(group="busc.engines"):
        try:
            obj = ep.load()
            if isinstance(obj, type) and issubclass(obj, SearchEngine):
                if obj.name not in _REGISTRY:
                    register(obj)
        except Exception as exc:
            warnings.append(f"plugin {ep.name} falhou: {exc}")
    _plugin_warnings = tuple(warnings)
    _loaded = True
    return _plugin_warnings


def all_engines() -> dict[str, type[SearchEngine]]:
    load_plugins()
    return _REGISTRY


def plugin_warnings() -> tuple[str, ...]:
    return _plugin_warnings


def resolve_engines(
    kind: EngineKind,
    requested: Sequence[str] | None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    available = all_engines()
    warnings: list[str] = []
    if not requested:
        names = tuple(sorted(n for n, cls in available.items() if cls.kind is kind))
    else:
        selected: list[str] = []
        for name in requested:
            cls = available.get(name)
            if cls is None:
                raise UsageError(f"motor desconhecido: {name}")
            if cls.kind is not kind:
                what = "imagens" if cls.kind is EngineKind.IMAGE else "texto"
                warnings.append(f"{name} só busca {what} e foi ignorado")
                continue
            if name not in selected:
                selected.append(name)
        names = tuple(selected)
    if not names:
        raise UsageError("nenhum motor compatível")
    return names, tuple(warnings)
