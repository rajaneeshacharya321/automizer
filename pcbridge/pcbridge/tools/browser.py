"""Browser tools (Playwright, separate Chromium). Only advertised when `[browser] enabled = true`."""
from mcp.server.mcpserver import Image

import re

from ..browser import Browser, check_url

OPENS_TAB_JS = """el => {
  const a = el.closest('a[href], area[href], form');
  const t = (a && (a.getAttribute('target') || '')).toLowerCase();
  return !!t && t !== '_self' && t !== '_parent' && t !== '_top';
}"""
KEY_RE = re.compile(r"^([A-Za-z]+\+){0,3}[A-Za-z0-9]{1,12}$")   # 'Enter', 'Control+Shift+T', 'a'; no free text


def register(server, ctx):
    cfg = ctx.cfg.browser
    if not cfg.enabled:
        return
    br = ctx.browser = Browser(ctx.cfg)

    async def settle(page):
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=4000)
        except Exception:
            pass

    async def where(page):
        return f"{page.url}\ntitle: {await page.title()}"

    @server.tool()
    async def browser_open(url: str) -> str:
        """Open an http(s) address in the separate automation browser (not the user's own browser). Then call
        browser_snapshot to read the page."""
        url = check_url(url, br.blocked_hosts)
        async with ctx.action("browser_open", detail={"url": url[:200]}):
            page = await br.page()
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=20000)
            except Exception as e:
                return f"Could not open the page: {str(e).splitlines()[0][:200]}"
            return await where(page)

    @server.tool()
    async def browser_snapshot(target: str = "") -> str:
        """Text outline of the current page (roles, names, links, fields). Use the names in browser_click/browser_type.
        target (optional) limits it to one part of the page, e.g. 'main', 'role=navigation', 'css=#results'."""
        async with ctx.action("browser_snapshot"):
            page = await br.page()
            try:
                snap = await page.locator(target or "body").first.aria_snapshot(timeout=5000)
            except Exception as e:
                return f"Could not read '{target}': {str(e).splitlines()[0][:200]}"
        limit = int(cfg.max_snapshot_chars)
        cut = ("\n(cut off; pass target= to read one part of the page, e.g. 'main')" if len(snap) > limit else "")
        return f"{await where(page)}\n\n{snap[:limit]}{cut}"

    @server.tool()
    async def browser_click(target: str) -> str:
        """Click an element. target is a Playwright selector: 'text=Sign in', 'role=button[name="Save"]',
        'css=#submit' or a plain CSS selector. The first match is used."""
        async with ctx.action("browser_click", is_input=True, detail={"selector": target[:120]}):
            page = await br.page()
            before = br.tab_count()
            loc = page.locator(target).first
            try:
                opens_tab = await loc.evaluate(OPENS_TAB_JS, timeout=5000)
            except Exception:
                opens_tab = False
            try:
                await loc.click(timeout=5000)
            except Exception as e:
                return f"Could not click '{target}': {str(e).splitlines()[0][:200]}"
            await settle(page)
            # a link with target=_blank: wait for its tab; anything else: only a short look for JS popups
            new = await br.follow_new_tab(before, wait_s=2.0 if opens_tab else 0.15)
            note = " (opened a new tab, now showing it)" if new is not page else ""
            return f"clicked{note}\n" + await where(new)

    @server.tool()
    async def browser_type(target: str, text: str, submit: bool = False) -> str:
        """Fill a text field (same selectors as browser_click). submit=True presses Enter afterwards.
        Password fields are refused: ask the user to type those."""
        async with ctx.action("browser_type", is_input=True,
                              detail={"selector": target[:120], "text": text[:200] if ctx.cfg.safety.log_typed_text
                                      else f"<{len(text)} chars>"}):
            page = await br.page()
            loc = page.locator(target).first
            try:
                if (await loc.get_attribute("type", timeout=5000) or "").lower() == "password":
                    return "Refused: that is a password field. Ask the user to type it."
                await loc.fill(text, timeout=5000)
                if submit:
                    await loc.press("Enter")
            except Exception as e:
                return f"Could not type into '{target}': {str(e).splitlines()[0][:200]}"
            await settle(page)
            return "typed" + (" and submitted" if submit else "")

    @server.tool()
    async def browser_screenshot() -> list:
        """Screenshot of the automation browser's page (the page only, not your desktop)."""
        async with ctx.action("browser_screenshot"):
            page = await br.page()
            data = await page.screenshot(type="jpeg", quality=int(ctx.cfg.screen.quality))
        return [Image(data=data, format="jpeg"), await where(page)]

    @server.tool()
    async def browser_select(target: str, option: str) -> str:
        """Choose an option in a dropdown (<select>) by its visible text. Same selectors as browser_click."""
        async with ctx.action("browser_select", is_input=True, detail={"selector": target[:120], "option": option[:80]}):
            page = await br.page()
            try:
                chosen = await page.locator(target).first.select_option(label=option, timeout=5000)
            except Exception as e:
                return f"Could not select '{option}' in '{target}': {str(e).splitlines()[0][:200]}"
            await settle(page)
            return f"selected {option} (value {', '.join(chosen)})"

    @server.tool()
    async def browser_back() -> str:
        """Go back one page in the current tab."""
        async with ctx.action("browser_back"):
            page = await br.page()
            try:
                await page.go_back(wait_until="domcontentloaded", timeout=10000)
            except Exception as e:
                return f"Could not go back: {str(e).splitlines()[0][:200]}"
            return await where(page)

    @server.tool()
    async def browser_press(key: str) -> str:
        """Press a key in the current page, e.g. 'Enter', 'Escape', 'PageDown', 'Tab', 'Control+A'."""
        if not KEY_RE.match(key or ""):
            return "Use a Playwright key name like 'Enter', 'PageDown' or 'Control+A'."
        async with ctx.action("browser_press", is_input=True, detail={"key": key}):
            page = await br.page()
            before = br.tab_count()
            try:
                await page.keyboard.press(key)
            except Exception as e:
                return f"Could not press {key}: {str(e).splitlines()[0][:200]}"
            await settle(page)
            new = await br.follow_new_tab(before, wait_s=0.2)
            return f"pressed {key}\n" + await where(new)

    @server.tool()
    async def browser_tabs() -> str:
        """List the automation browser's tabs (1-based). The current one is marked with *."""
        async with ctx.action("browser_tabs"):
            await br.page()
            cur = br._page
            rows = [f"{'*' if p is cur else ' '} {i}. {(await p.title())[:60]}  {p.url[:120]}"
                    for i, p in enumerate(br.tabs(), 1)]
        return "\n".join(rows) or "No tabs open."

    @server.tool()
    async def browser_switch_tab(index: int) -> str:
        """Make tab `index` (from browser_tabs) the current one."""
        async with ctx.action("browser_switch_tab", detail={"index": index}):
            await br.page()
            page = await br.switch(int(index))
            return await where(page)

    @server.tool()
    async def browser_close() -> str:
        """Close the automation browser."""
        async with ctx.action("browser_close"):
            await br.close()
        return "closed"
