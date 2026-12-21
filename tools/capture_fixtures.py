"""Captura fixtures reais para os testes offline (precisa de rede; não faz parte do pacote)."""

import asyncio
import re
from pathlib import Path

from busc.browser import BrowserManager

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
ALVOS = {
    "google.html": (
        "https://www.google.com/search?q=python+asyncio&hl=en&num=10",
        "a.zReHs, #captcha-form",
    ),
    "lens.html": (
        "https://lens.google.com/uploadbyurl?url=https%3A%2F%2Fen.wikipedia.org%2Fstatic%2Fimages%2Ficons%2Fwikipedia.png&hl=en",
        "a.zReHs, #captcha-form",
    ),
}


async def main() -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    bm = BrowserManager()
    try:
        for nome, (url, espera) in ALVOS.items():
            html = await bm.load_html(url, wait_for=espera, timeout=20.0)
            (FIXTURES / nome).write_text(html, encoding="utf-8")
            print(
                nome,
                len(html),
                "zReHs:",
                len(re.findall(r'class="[^"]*zReHs', html)),
                "captcha:",
                "captcha-form" in html,
            )
    finally:
        await bm.close()


if __name__ == "__main__":
    asyncio.run(main())
