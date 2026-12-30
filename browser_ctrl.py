"""
Ultra-Fast Visual Browser Controller using Playwright (Chromium) + CDP Page.startScreencast.
Zero artificial sleeps, instant clicks/typing, and native push-based JPEG streaming.
"""
import asyncio
import base64
from typing import Any, Callable, Dict, Optional
from playwright.async_api import async_playwright, Browser, BrowserContext, Page, CDPSession


class BrowserController:
    def __init__(self, on_frame: Optional[Callable[[str, str, str], Any]] = None):
        self._pw = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._page: Optional[Page] = None
        self._cdp: Optional[CDPSession] = None
        self._start_lock = asyncio.Lock()
        self._on_frame = on_frame
        self.viewport = {"width": 1280, "height": 720}
        self.last_frame_b64: str = ""
        self.last_url: str = "about:blank"
        self.last_title: str = "Browser Idle"

    async def start(self):
        async with self._start_lock:
            if self._page is not None:
                return
            self._pw = await async_playwright().start()
            self._browser = await self._pw.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-setuid-sandbox",
                    "--disable-dev-shm-usage",
                    "--disable-gpu",
                    "--disable-extensions",
                    "--disable-background-networking",
                ],
            )
            self._context = await self._browser.new_context(
                viewport=self.viewport,
                user_agent=(
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
            )
            self._page = await self._context.new_page()
            self._cdp = await self._context.new_cdp_session(self._page)

            async def _handle_screencast_frame(params: Dict[str, Any]):
                b64 = params.get("data", "")
                sid = params.get("sessionId")
                if sid is not None and self._cdp is not None:
                    asyncio.create_task(
                        self._cdp.send("Page.screencastFrameAck", {"sessionId": sid})
                    )
                if b64:
                    self.last_frame_b64 = b64
                    if self._page is not None:
                        self.last_url = self._page.url
                    if self._on_frame:
                        res = self._on_frame(b64, self.last_url, self.last_title)
                        if asyncio.iscoroutine(res):
                            asyncio.create_task(res)

            self._cdp.on("Page.screencastFrame", lambda p: asyncio.create_task(_handle_screencast_frame(p)))
            await self._cdp.send(
                "Page.startScreencast",
                {
                    "format": "jpeg",
                    "quality": 55,
                    "maxWidth": 1024,
                    "maxHeight": 576,
                    "everyNthFrame": 1,
                },
            )

            await self._page.set_content(
                "<html><body style='background:#0b0f19;color:#e2e8f0;font-family:sans-serif;"
                "display:flex;align-items:center;justify-content:center;height:100vh;margin:0'>"
                "<div style='text-align:center'><h1>Colab Visual Agent Browser</h1>"
                "<p style='color:#38bdf8'>CDP Live Stream Activo — Respuesta Instantánea</p></div></body></html>"
            )
            self.last_title = "Colab Visual Agent Browser"
            await self.screenshot()

    async def stop(self):
        async with self._start_lock:
            if self._cdp:
                try:
                    await self._cdp.send("Page.stopScreencast")
                except Exception:
                    pass
            if self._browser:
                await self._browser.close()
            if self._pw:
                await self._pw.stop()
            self._cdp = None
            self._page = None
            self._context = None
            self._browser = None
            self._pw = None

    async def _ensure_started(self):
        if self._page is None:
            await self.start()

    async def screenshot(self) -> Dict[str, Any]:
        await self._ensure_started()
        assert self._page is not None
        raw = await self._page.screenshot(type="jpeg", quality=55)
        b64 = base64.b64encode(raw).decode("ascii")
        self.last_frame_b64 = b64
        self.last_url = self._page.url
        try:
            self.last_title = await self._page.title()
        except Exception:
            pass
        if self._on_frame:
            res = self._on_frame(b64, self.last_url, self.last_title)
            if asyncio.iscoroutine(res):
                await res
        return {"url": self.last_url, "title": self.last_title, "frame": b64}

    async def goto(self, url: str) -> Dict[str, Any]:
        await self._ensure_started()
        assert self._page is not None
        if not url.startswith(("http://", "https://", "about:")):
            url = "https://" + url
        await self._page.goto(url, wait_until="domcontentloaded", timeout=20000)
        self.last_url = self._page.url
        try:
            self.last_title = await self._page.title()
        except Exception:
            self.last_title = self.last_url
        text = await self._page.evaluate("() => document.body ? document.body.innerText.slice(0, 2500) : ''")
        return {"url": self.last_url, "title": self.last_title, "text_preview": text}

    async def click(self, x: float, y: float) -> Dict[str, Any]:
        await self._ensure_started()
        assert self._page is not None
        await self._page.mouse.click(x, y)
        self.last_url = self._page.url
        return {"ok": True, "url": self.last_url}

    async def click_selector(self, selector: str) -> Dict[str, Any]:
        await self._ensure_started()
        assert self._page is not None
        await self._page.click(selector, timeout=8000)
        self.last_url = self._page.url
        return {"ok": True, "url": self.last_url}

    async def type_text(self, text: str, press_enter: bool = False) -> Dict[str, Any]:
        await self._ensure_started()
        assert self._page is not None
        await self._page.keyboard.insert_text(text)
        if press_enter:
            await self._page.keyboard.press("Enter")
        return {"ok": True, "url": self._page.url}

    async def press_key(self, key: str) -> Dict[str, Any]:
        await self._ensure_started()
        assert self._page is not None
        await self._page.keyboard.press(key)
        return {"ok": True, "url": self._page.url}

    async def scroll(self, delta_y: int = 500) -> Dict[str, Any]:
        await self._ensure_started()
        assert self._page is not None
        await self._page.mouse.wheel(0, delta_y)
        return {"ok": True, "url": self._page.url}

    async def go_back(self) -> Dict[str, Any]:
        await self._ensure_started()
        assert self._page is not None
        await self._page.go_back(wait_until="domcontentloaded", timeout=10000)
        self.last_url = self._page.url
        return {"ok": True, "url": self.last_url}

    async def go_forward(self) -> Dict[str, Any]:
        await self._ensure_started()
        assert self._page is not None
        await self._page.go_forward(wait_until="domcontentloaded", timeout=10000)
        self.last_url = self._page.url
        return {"ok": True, "url": self.last_url}

    async def get_dom_summary(self) -> Dict[str, Any]:
        await self._ensure_started()
        assert self._page is not None
        info = await self._page.evaluate(
            """() => {
                const text = document.body ? document.body.innerText.slice(0, 3500) : '';
                const links = Array.from(document.querySelectorAll('a[href]')).slice(0, 20).map(a => ({
                    text: (a.innerText || '').trim().slice(0, 60),
                    href: a.href
                }));
                const inputs = Array.from(document.querySelectorAll('input, textarea, button')).slice(0, 20).map(el => ({
                    tag: el.tagName.toLowerCase(),
                    type: el.type || '',
                    placeholder: el.placeholder || '',
                    text: (el.innerText || el.value || '').trim().slice(0, 50),
                    id: el.id || '',
                    name: el.name || ''
                }));
                return { text, links, inputs };
            }"""
        )
        return {"url": self._page.url, "title": self.last_title, **info}
