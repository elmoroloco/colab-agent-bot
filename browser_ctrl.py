"""
Visual Browser Controller using Playwright (Chromium).
Provides real browser automation + live JPEG screenshots for the web UI.
"""
import asyncio
import base64
from typing import Any, Callable, Dict, Optional
from playwright.async_api import async_playwright, Browser, BrowserContext, Page


class BrowserController:
    def __init__(self, on_frame: Optional[Callable[[str, str, str], Any]] = None):
        self._pw = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._page: Optional[Page] = None
        self._lock = asyncio.Lock()
        self._on_frame = on_frame
        self.viewport = {"width": 1280, "height": 720}
        self.last_frame_b64: str = ""
        self.last_url: str = "about:blank"
        self.last_title: str = "Browser Idle"

    async def start(self):
        async with self._lock:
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
            await self._page.set_content(
                "<html><body style='background:#0b0f19;color:#e2e8f0;font-family:sans-serif;"
                "display:flex;align-items:center;justify-content:center;height:100vh;margin:0'>"
                "<div style='text-align:center'><h1>Colab Visual Agent Browser</h1>"
                "<p style='color:#94a3b8'>Ready for navigation, clicks, and live control.</p></div></body></html>"
            )
            await self._capture_locked()

    async def stop(self):
        async with self._lock:
            if self._browser:
                await self._browser.close()
            if self._pw:
                await self._pw.stop()
            self._page = None
            self._context = None
            self._browser = None
            self._pw = None

    async def _ensure_started(self):
        if self._page is None:
            await self.start()

    async def _capture_locked(self) -> str:
        if self._page is None:
            return ""
        raw = await self._page.screenshot(type="jpeg", quality=72)
        b64 = base64.b64encode(raw).decode("ascii")
        self.last_frame_b64 = b64
        self.last_url = self._page.url
        try:
            self.last_title = await self._page.title()
        except Exception:
            self.last_title = ""
        if self._on_frame:
            res = self._on_frame(b64, self.last_url, self.last_title)
            if asyncio.iscoroutine(res):
                await res
        return b64

    async def screenshot(self) -> Dict[str, Any]:
        await self._ensure_started()
        async with self._lock:
            b64 = await self._capture_locked()
            return {"url": self.last_url, "title": self.last_title, "frame": b64}

    async def goto(self, url: str) -> Dict[str, Any]:
        await self._ensure_started()
        if not url.startswith(("http://", "https://", "about:")):
            url = "https://" + url
        async with self._lock:
            await self._page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(0.4)
            await self._capture_locked()
            text = await self._page.evaluate("() => document.body ? document.body.innerText.slice(0, 3000) : ''")
            return {"url": self.last_url, "title": self.last_title, "text_preview": text}

    async def click(self, x: float, y: float) -> Dict[str, Any]:
        await self._ensure_started()
        async with self._lock:
            await self._page.mouse.click(x, y)
            await asyncio.sleep(0.35)
            await self._capture_locked()
            return {"ok": True, "url": self.last_url, "title": self.last_title}

    async def click_selector(self, selector: str) -> Dict[str, Any]:
        await self._ensure_started()
        async with self._lock:
            await self._page.click(selector, timeout=10000)
            await asyncio.sleep(0.35)
            await self._capture_locked()
            return {"ok": True, "url": self.last_url, "title": self.last_title}

    async def type_text(self, text: str, press_enter: bool = False) -> Dict[str, Any]:
        await self._ensure_started()
        async with self._lock:
            await self._page.keyboard.type(text, delay=20)
            if press_enter:
                await self._page.keyboard.press("Enter")
                await asyncio.sleep(0.5)
            await self._capture_locked()
            return {"ok": True, "url": self.last_url}

    async def press_key(self, key: str) -> Dict[str, Any]:
        await self._ensure_started()
        async with self._lock:
            await self._page.keyboard.press(key)
            await asyncio.sleep(0.3)
            await self._capture_locked()
            return {"ok": True, "url": self.last_url}

    async def scroll(self, delta_y: int = 500) -> Dict[str, Any]:
        await self._ensure_started()
        async with self._lock:
            await self._page.mouse.wheel(0, delta_y)
            await asyncio.sleep(0.25)
            await self._capture_locked()
            return {"ok": True, "url": self.last_url}

    async def go_back(self) -> Dict[str, Any]:
        await self._ensure_started()
        async with self._lock:
            await self._page.go_back(wait_until="domcontentloaded", timeout=15000)
            await asyncio.sleep(0.3)
            await self._capture_locked()
            return {"ok": True, "url": self.last_url, "title": self.last_title}

    async def go_forward(self) -> Dict[str, Any]:
        await self._ensure_started()
        async with self._lock:
            await self._page.go_forward(wait_until="domcontentloaded", timeout=15000)
            await asyncio.sleep(0.3)
            await self._capture_locked()
            return {"ok": True, "url": self.last_url, "title": self.last_title}

    async def get_dom_summary(self) -> Dict[str, Any]:
        await self._ensure_started()
        async with self._lock:
            info = await self._page.evaluate(
                """() => {
                    const text = document.body ? document.body.innerText.slice(0, 4000) : '';
                    const links = Array.from(document.querySelectorAll('a[href]')).slice(0, 25).map(a => ({
                        text: (a.innerText || '').trim().slice(0, 60),
                        href: a.href
                    }));
                    const inputs = Array.from(document.querySelectorAll('input, textarea, button')).slice(0, 25).map(el => ({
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
            return {"url": self.last_url, "title": self.last_title, **info}
