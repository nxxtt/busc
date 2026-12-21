import os
import struct
import zlib

import pytest

from busc.models import SearchRequest
from busc.runtime import Session

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("BUSC_LIVE") != "1", reason="defina BUSC_LIVE=1"
    ),
]


def png_gradiente(w=64, h=64) -> bytes:
    raw = b"".join(
        b"\x00"
        + bytes(
            v
            for x in range(w)
            for v in ((x * 4) % 256, (y * 4) % 256, 128)
        )
        for y in range(h)
    )

    def chunk(t, d):
        c = t + d
        return (
            struct.pack(">I", len(d))
            + c
            + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


async def test_busca_real_texto():
    async with Session() as s:
        snap = await s.start(
            SearchRequest(
                text="python asyncio",
                engines=("bing", "google", "duckduckgo"),
                limit=5,
                timeout=30.0,
            )
        ).wait()
    st = {e.engine: e for e in snap.engines}
    print({k: (v.state.value, v.count, v.error) for k, v in st.items()})
    assert st["bing"].state.value == "done" and st["bing"].count >= 1
    assert st["google"].state.value in ("done", "blocked")
    assert any(r.url.startswith("http") for r in snap.results)


async def test_busca_real_imagem(tmp_path):
    img = tmp_path / "gradiente.png"
    img.write_bytes(png_gradiente())
    async with Session() as s:
        snap = await s.start(
            SearchRequest(image=img, limit=5, timeout=40.0)
        ).wait()
    print(
        [
            (e.engine, e.state.value, e.count, e.error)
            for e in snap.engines
        ]
    )
    assert snap.engines[0].engine == "lens"
    assert snap.engines[0].state.value in ("done", "blocked")
