import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

from busc.models import InvalidImage, UsageError

MAGIC = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)
MAX_IMAGE_BYTES = 20 * 1024 * 1024
IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif"})


@dataclass(frozen=True, slots=True)
class QueryInput:
    text: str | None = None
    image: Path | None = None


def _file_uri_path(text: str) -> Path:
    p = Path(unquote(urlsplit(text.strip()).path))
    if re.match(r"^[/\\][A-Za-z]:", str(p)):
        p = Path(str(p)[1:])
    return p


def _as_image_path(text: str) -> Path | None:
    s = text.strip()
    if not s:
        return None
    if s.lower().startswith("file://"):
        return _file_uri_path(s)
    p = Path(s).expanduser()
    return p if p.suffix.lower() in IMAGE_SUFFIXES else None


def looks_like_image(text: str) -> bool:
    return _as_image_path(text) is not None


def detect_query(text: str) -> QueryInput:
    s = text.strip()
    if not s:
        raise UsageError("consulta vazia")
    p = _as_image_path(s)
    if p is not None:
        if not p.is_file():
            raise InvalidImage(f"arquivo de imagem não encontrado: {p}")
        return QueryInput(image=p)
    return QueryInput(text=s)


def read_image(path: Path) -> tuple[str, bytes]:
    """Valida existência, tamanho (MAX_IMAGE_BYTES), assinatura; devolve (mime, bytes)."""
    if not path.is_file():
        raise InvalidImage(f"arquivo de imagem não encontrado: {path}")
    if path.stat().st_size > MAX_IMAGE_BYTES:
        raise InvalidImage("imagem maior que 20 MiB")
    data = path.read_bytes()
    mime: str | None = None
    for signature, kind in MAGIC:
        if data.startswith(signature):
            mime = kind
            break
    if mime is None and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        mime = "image/webp"
    if mime is None:
        raise InvalidImage(
            f"arquivo não é uma imagem suportada (JPEG/PNG/WebP/GIF): {path}"
        )
    return mime, data
