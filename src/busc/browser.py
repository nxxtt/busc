import asyncio
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from playwright.async_api import (
    Browser,
    BrowserContext,
    Error as PlaywrightError,
    Page,
    Playwright,
    Route,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)

from busc.models import BrowserUnavailable

CHANNELS: tuple[str | None, ...] = (
    ("msedge", "chrome", None) if sys.platform == "win32" else ("chrome", None)
)


async def _start_playwright() -> Playwright:
    return await async_playwright().start()


async def wait_and_content(
    page: Page,
    url: str,
    *,
    wait_for: str | None = None,
    timeout: float = 12.0,
) -> str:
    await page.goto(url, wait_until="domcontentloaded", timeout=timeout * 1000)
    if wait_for:
        try:
            await page.wait_for_selector(wait_for, timeout=timeout * 1000)
        except PlaywrightTimeoutError:
            pass
    return await page.content()


class BrowserSession:
    def __init__(self, context: BrowserContext) -> None:
        self._context = context

    @asynccontextmanager
    async def page(self, *, block_resources: bool = True) -> AsyncIterator[Page]:
        page = await self._context.new_page()
        try:
            if block_resources:

                async def handler(route: Route) -> None:
                    if route.request.resource_type in {"image", "media", "font"}:
                        await route.abort()
                    else:
                        await route.continue_()

                await page.route("**/*", handler)
        except BaseException:
            try:
                await page.close()
            except Exception:
                pass
            raise
        try:
            yield page
        finally:
            try:
                await page.close()
            except Exception:
                pass

    async def load_html(
        self,
        url: str,
        *,
        wait_for: str | None = None,
        timeout: float = 12.0,
    ) -> str:
        async with self.page() as page:
            return await wait_and_content(page, url, wait_for=wait_for, timeout=timeout)


class BrowserManager:
    def __init__(
        self,
        *,
        playwright_factory: Callable[[], Awaitable[Playwright]] = _start_playwright,
    ) -> None:
        self._playwright_factory = playwright_factory
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._lock = asyncio.Lock()

    async def _ensure_started(self) -> Browser:
        async with self._lock:
            if self._browser is not None:
                return self._browser
            try:
                if self._pw is None:
                    self._pw = await self._playwright_factory()
                for channel in CHANNELS:
                    try:
                        browser = await self._pw.chromium.launch(
                            headless=True, channel=channel
                        )
                    except PlaywrightError:
                        continue
                    self._browser = browser
                    return browser
                raise BrowserUnavailable(
                    "Nenhum navegador disponível. Instale o Chrome/Edge ou execute: "
                    "uv run playwright install chromium"
                )
            except BaseException:
                await self._cleanup()
                raise

    async def _cleanup(self) -> None:
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:
                pass
        if self._pw is not None:
            try:
                await self._pw.stop()
            except Exception:
                pass
        self._browser = None
        self._pw = None

    @asynccontextmanager
    async def search(self) -> AsyncIterator[BrowserSession]:
        browser = await self._ensure_started()
        context = await browser.new_context(locale="en-US")
        try:
            yield BrowserSession(context)
        finally:
            try:
                await context.close()
            except Exception:
                pass

    async def load_html(
        self,
        url: str,
        *,
        wait_for: str | None = None,
        timeout: float = 12.0,
    ) -> str:
        async with self.search() as sessao:
            return await sessao.load_html(url, wait_for=wait_for, timeout=timeout)

    async def close(self) -> None:
        async with self._lock:
            await self._cleanup()
