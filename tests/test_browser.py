import asyncio

import pytest
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from busc.browser import CHANNELS, BrowserManager, wait_and_content
from busc.models import BrowserUnavailable


class FakeRequest:
    def __init__(self, resource_type):
        self.resource_type = resource_type


class FakeRoute:
    def __init__(self, resource_type):
        self.request = FakeRequest(resource_type)
        self.acao = None

    async def abort(self):
        self.acao = "abort"

    async def continue_(self):
        self.acao = "continue"


class FakePage:
    def __init__(self, *, html="<html>ok</html>", wait_timeout=False):
        self.html = html
        self.wait_timeout = wait_timeout
        self.acoes = []
        self.handlers = []
        self.closed = False

    async def route(self, pattern, handler):
        self.handlers.append(handler)

    async def goto(self, url, **kw):
        self.acoes.append(("goto", url, kw))

    async def wait_for_selector(self, selector, **kw):
        self.acoes.append(("wait", selector))
        if self.wait_timeout:
            raise PlaywrightTimeoutError("tempo")

    async def content(self):
        return self.html

    async def close(self):
        self.closed = True


class FakeContext:
    def __init__(self, page_factory, **kw):
        self.page_factory = page_factory
        self.pages = []
        self.closed = False
        self.kwargs = kw

    async def new_page(self):
        p = self.page_factory()
        self.pages.append(p)
        return p

    async def close(self):
        self.closed = True


class FakeBrowser:
    def __init__(self, page_factory):
        self.page_factory = page_factory
        self.contexts = []
        self.closed = False

    async def new_context(self, **kw):
        ctx = FakeContext(self.page_factory, **kw)
        self.contexts.append(ctx)
        return ctx

    async def close(self):
        self.closed = True


class FakeChromium:
    def __init__(self, browser, fail=()):
        self.browser = browser
        self.fail = set(fail)
        self.tried = []

    async def launch(self, channel=None, **kw):
        self.tried.append(channel)
        if channel in self.fail:
            raise PlaywrightError(f"sem canal {channel}")
        return self.browser


class FakePW:
    def __init__(self, chromium):
        self.chromium = chromium
        self.stopped = False

    async def stop(self):
        self.stopped = True


def montar(factory=None, *, fail=()):
    browser = FakeBrowser(factory or (lambda: FakePage()))
    chromium = FakeChromium(browser, fail)
    pw = FakePW(chromium)

    async def pw_factory():
        return pw

    return BrowserManager(playwright_factory=pw_factory), pw, chromium, browser


async def test_fallback_de_canal_reuso_e_contexto_por_busca():
    bm, pw, chromium, browser = montar(fail={CHANNELS[0]})
    async with bm.search():
        pass
    assert chromium.tried == list(CHANNELS[:2])
    ctx = browser.contexts[0]
    assert ctx.closed and ctx.kwargs["locale"] == "en-US"
    async with bm.search():
        pass
    assert chromium.tried == list(CHANNELS[:2])
    assert len(browser.contexts) == 2 and browser.contexts[1].closed
    assert browser.contexts[1] is not ctx
    await bm.close()
    await bm.close()
    assert browser.closed and pw.stopped


async def test_paginas_da_mesma_busca_compartilham_contexto():
    bm, pw, chromium, browser = montar()
    async with bm.search() as sessao:
        async with sessao.page() as p1:
            async with sessao.page() as p2:
                assert p1 is not p2
    ctx = browser.contexts[0]
    assert len(browser.contexts) == 1 and len(ctx.pages) == 2
    assert ctx.closed and all(p.closed for p in ctx.pages)


async def test_sem_navegador_erro_acionavel():
    bm, pw, *_ = montar(fail=set(CHANNELS))
    with pytest.raises(BrowserUnavailable, match="playwright install chromium"):
        async with bm.search():
            pass
    assert pw.stopped


async def test_load_html_ignora_timeout_do_seletor_e_bloqueia_recursos():
    page = FakePage(wait_timeout=True)
    bm, pw, chromium, browser = montar(lambda: page)
    assert (
        await bm.load_html("https://x.example/", wait_for="a.zReHs", timeout=3.0)
        == "<html>ok</html>"
    )
    assert page.acoes[0][1] == "https://x.example/" and page.acoes[0][2]["timeout"] == 3000
    assert page.acoes[1] == ("wait", "a.zReHs")
    handler = page.handlers[0]
    img, js = FakeRoute("image"), FakeRoute("script")
    await handler(img)
    await handler(js)
    assert img.acao == "abort" and js.acao == "continue"
    assert page.closed and browser.contexts[0].closed


async def test_cancelamento_fecha_pagina_e_contexto():
    bm, pw, chromium, browser = montar()
    with pytest.raises(asyncio.CancelledError):
        async with bm.search() as sessao:
            async with sessao.page():
                raise asyncio.CancelledError
    ctx = browser.contexts[0]
    assert ctx.pages[0].closed and ctx.closed


async def test_cancelamento_durante_lancamento_nao_vaza_navegador():
    class ChromiumLento:
        async def launch(self, channel=None, **kw):
            await asyncio.sleep(10)

    pw = FakePW(ChromiumLento())

    async def factory():
        return pw

    bm = BrowserManager(playwright_factory=factory)
    task = asyncio.create_task(bm.load_html("https://x.example/"))
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert pw.stopped
