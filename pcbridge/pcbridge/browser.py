"""A separate Chromium that Claude can drive with Playwright (never your own browser, never your logins).

Off by default (`[browser] enabled = true` in pcbridge.toml). It uses its own profile folder under pcbridge_data/.
Anthropic's API/site host remains blocked, but the Claude chat website is allowed.
"""
from __future__ import annotations

import asyncio
import re
import unicodedata
from urllib.parse import unquote, urlsplit

from .safety import Blocked


ALWAYS_BLOCKED = ("anthropic.com",)   # claude.ai chat is intentionally allowed


def effective_blocked_hosts(configured) -> list[str]:
    """Configured hosts plus the always-blocked Anthropic host, lower-cased, no duplicates."""
    out = []
    for h in [*ALWAYS_BLOCKED, *(configured or [])]:
        h = (h or "").strip().lower().rstrip(".")
        if h and h not in out:
            out.append(h)
    return out


def url_host(url: str) -> str:
    """The host as Chrome would read it: \\ ends the host like /, %2E and full-width or ideographic dots are dots,
    and invisible format characters are dropped."""
    host = unquote(urlsplit(url.replace("\\", "/")).hostname or "")
    host = unicodedata.normalize("NFKC", host).replace("\u3002", ".")
    return "".join(c for c in host if unicodedata.category(c) != "Cf").lower().rstrip(".")


def host_blocked(url: str, blocked_hosts) -> bool:
    """True if the URL's host is, or is a subdomain of, any blocked host."""
    host = url_host(url)
    return any(host == b.lower() or host.endswith("." + b.lower()) for b in blocked_hosts if b)


def check_url(url: str, blocked_hosts) -> str:
    """Return a clean http(s) URL or raise Blocked."""
    url = (url or "").strip()
    if "://" not in url:
        if re.match(r"^[a-z][a-z0-9+.\-]*:(?!\d)", url, re.I):      # javascript:, data:, mailto: ... (but not host:8080)
            raise Blocked("Only http and https addresses can be opened.")
        url = "https://" + url
    try:
        parts = urlsplit(url)
        parts.port
    except ValueError:
        raise Blocked("That is not a valid web address.")
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise Blocked("Only http and https addresses can be opened.")
    if host_blocked(url, blocked_hosts):
        raise Blocked(f"Refused: {parts.hostname} is off limits for the browser tools.")
    return url


class Browser:
    def __init__(self, cfg):
        self.cfg = cfg
        self._pw = self._context = self._page = None
        self._lock = asyncio.Lock()

    @property
    def blocked_hosts(self):
        return effective_blocked_hosts(self.cfg.browser.blocked_hosts)

    async def page(self):
        async with self._lock:
            if self._page is not None and not self._page.is_closed():
                return self._page
            from playwright.async_api import async_playwright
            if self._pw is None:
                self._pw = await async_playwright().start()
            if self._context is None:
                profile = self.cfg.data_dir / "browser_profile"
                self._context = await self._pw.chromium.launch_persistent_context(
                    str(profile), headless=bool(self.cfg.browser.headless),
                    viewport={"width": 1280, "height": 800}, accept_downloads=False)
                await self._context.route("**/*", self._guard)
                self._context.on("page", self._on_new_page)
            pages = [p for p in self._context.pages if not p.is_closed()]
            self._page = pages[-1] if pages else await self._context.new_page()
            return self._page

    def _on_new_page(self, page):
        """A link opened a new tab or popup: follow it, so the next snapshot shows what the click led to."""
        self._page = page

    def tabs(self) -> list:
        return [p for p in self._context.pages if not p.is_closed()] if self._context is not None else []

    async def switch(self, index: int):
        """Make tab `index` (1-based, as browser_tabs prints it) current and bring it to the front."""
        tabs = self.tabs()
        if not 1 <= index <= len(tabs):
            raise Blocked(f"No tab {index}: there are {len(tabs)}. Call browser_tabs.")
        self._page = tabs[index - 1]
        await self._page.bring_to_front()
        return self._page

    def tab_count(self) -> int:
        return len(self._context.pages) if self._context is not None else 0

    async def follow_new_tab(self, before: int, wait_s: float = 1.0):
        """After a click: if a new tab appears within wait_s, make it current and let it load. Returns the current page."""
        for _ in range(int(wait_s / 0.05)):
            if self.tab_count() > before:
                break
            await asyncio.sleep(0.05)
        page = await self.page()
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=4000)
        except Exception:
            pass
        return page

    async def _guard(self, route):
        """Abort page navigations (also redirects and link clicks) that lead to a blocked host."""
        req = route.request
        if req.is_navigation_request() and host_blocked(req.url, self.blocked_hosts):
            await route.fulfill(status=403, content_type="text/html",
                                body="<html><body><h1>Blocked by pcbridge</h1>"
                                     "<p>This site is off limits for the automation browser.</p></body></html>")
        else:
            await route.continue_()

    async def close(self):
        async with self._lock:
            for obj in (self._context, self._pw):
                try:
                    if obj is not None:
                        await (obj.close() if obj is self._context else obj.stop())
                except Exception:
                    pass
            self._pw = self._context = self._page = None
