from pathlib import Path

from busc.models import InvalidImage

MAGIC = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)
MAX_IMAGE_BYTES = 20 * 1024 * 1024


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
