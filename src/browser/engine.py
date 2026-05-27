"""
Action Engine — Playwright-based browser control.
Provides all browser actions as callable methods.
"""

import asyncio
import base64
import io
import json
import logging
from typing import Any, Optional

from PIL import Image
from playwright.async_api import async_playwright, Browser, Page, BrowserContext

logger = logging.getLogger("swiftclip.browser")


class ActionEngine:
    """Controls Chromium via Playwright. All methods are async."""

    def __init__(self, config: dict):
        self.config = config.get("browser", {})
        self._playwright = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._page: Optional[Page] = None
        self._pages: list[Page] = []

    async def start(self):
        """Launch Chromium with a dedicated profile."""
        self._playwright = await async_playwright().start()
        self._browser = await self._playwright.chromium.launch(
            headless=self.config.get("headless", False),
            args=["--disable-blink-features=AutomationControlled"]
        )
        self._context = await self._browser.new_context(
            viewport=self.config.get("viewport", {"width": 1280, "height": 720}),
            ignore_https_errors=True,
        )
        self._page = await self._context.new_page()
        self._pages = [self._page]
        logger.info("Chromium started — viewport %s", self.config.get("viewport"))

    async def stop(self):
        """Close everything."""
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        logger.info("Chromium stopped")

    @property
    def page(self) -> Page:
        return self._page

    # ── Navigation ──────────────────────────────────────────────

    async def navigate(self, url: str) -> dict:
        """Go to URL."""
        try:
            response = await self._page.goto(url, wait_until="domcontentloaded", timeout=self.config.get("timeout", 30000))
            return {"status": "ok", "url": self._page.url, "title": await self._page.title(), "status_code": response.status if response else None}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    async def go_back(self) -> dict:
        """Go back in history."""
        await self._page.go_back(wait_until="domcontentloaded")
        return {"status": "ok", "url": self._page.url}

    # ── Interaction ─────────────────────────────────────────────

    async def click(self, selector: Optional[str] = None, bbox: Optional[list] = None) -> dict:
        """Click an element by selector or bounding box [x, y, w, h]."""
        try:
            if bbox:
                # Click center of bounding box
                x, y, w, h = bbox
                cx, cy = x + w / 2, y + h / 2
                await self._page.mouse.click(cx, cy)
                return {"status": "ok", "method": "bbox", "position": [cx, cy]}
            elif selector:
                await self._page.click(selector, timeout=5000)
                return {"status": "ok", "method": "selector", "selector": selector}
            else:
                return {"status": "error", "message": "Provide selector or bbox"}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    async def type_text(self, selector: str, text: str, clear: bool = True) -> dict:
        """Type text into an element."""
        try:
            if clear:
                await self._page.fill(selector, "")
            await self._page.type(selector, text, delay=50)
            return {"status": "ok", "selector": selector, "text": text}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    async def press(self, key: str) -> dict:
        """Press a keyboard key."""
        await self._page.keyboard.press(key)
        return {"status": "ok", "key": key}

    async def scroll(self, direction: str = "down", amount: int = 300, selector: Optional[str] = None) -> dict:
        """Scroll page or container."""
        delta = amount if direction == "down" else -amount
        if selector:
            await self._page.evaluate(f'document.querySelector("{selector}").scrollBy(0, {delta})')
        else:
            await self._page.mouse.wheel(0, delta)
        return {"status": "ok", "direction": direction, "amount": amount}

    # ── Data extraction ─────────────────────────────────────────

    async def screenshot(self, full_page: bool = False, selector: Optional[str] = None) -> dict:
        """Take a screenshot, return as base64 + PIL Image."""
        try:
            if selector:
                element = await self._page.query_selector(selector)
                if not element:
                    return {"status": "error", "message": f"Element not found: {selector}"}
                buf = await element.screenshot()
            else:
                buf = await self._page.screenshot(full_page=full_page)

            b64 = base64.b64encode(buf).decode()
            image = Image.open(io.BytesIO(buf))
            return {"status": "ok", "base64": b64, "image": image, "size": image.size}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    async def get_text(self, selector: str, max_chars: int = 5000) -> dict:
        """Extract text from an element."""
        try:
            element = await self._page.query_selector(selector)
            if not element:
                return {"status": "error", "message": f"Element not found: {selector}"}
            text = await element.inner_text()
            return {"status": "ok", "text": text[:max_chars]}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    async def get_accessible_tree(self, max_depth: int = 10) -> dict:
        """Get accessibility tree of current page."""
        try:
            tree = await self._page.accessibility.snapshot()
            return {"status": "ok", "tree": self._trim_tree(tree, max_depth)}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    async def snapshot(self, selector: Optional[str] = None) -> dict:
        """Get simplified accessibility snapshot (Aria tree)."""
        try:
            tree = await self._page.accessibility.snapshot()
            if selector:
                tree = self._find_in_tree(tree, selector)
            simplified = self._simplify_tree(tree)
            return {"status": "ok", "tree": simplified, "url": self._page.url}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    async def query_dom(self, query: str, query_type: str = "css") -> dict:
        """Query DOM elements by CSS selector or XPath."""
        try:
            if query_type == "xpath":
                elements = await self._page.query_selector_all(f"xpath={query}")
            else:
                elements = await self._page.query_selector_all(query)
            
            results = []
            for i, el in enumerate(elements[:50]):  # Cap at 50
                tag = await el.evaluate("e => e.tagName.toLowerCase()")
                text = await el.inner_text()
                bbox = await el.bounding_box()
                results.append({
                    "index": i,
                    "tag": tag,
                    "text": text[:200] if text else "",
                    "bbox": list(bbox.values()) if bbox else None
                })
            return {"status": "ok", "count": len(results), "elements": results}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    async def execute_js(self, script: str) -> dict:
        """Execute JavaScript in the page."""
        try:
            result = await self._page.evaluate(script)
            return {"status": "ok", "result": result}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    # ── File upload ─────────────────────────────────────────────

    async def upload(self, selector: str, file_path: str) -> dict:
        """Upload a file to an input element."""
        try:
            element = await self._page.query_selector(selector)
            if not element:
                return {"status": "error", "message": f"Element not found: {selector}"}
            await element.set_input_files(file_path)
            return {"status": "ok", "selector": selector, "file": file_path}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    async def fill_form(self, fields: list[dict]) -> dict:
        """Fill multiple form fields at once. fields: [{selector, value}]"""
        results = []
        for field in fields:
            r = await self.type_text(field["selector"], field["value"])
            results.append(r)
        return {"status": "ok", "results": results}

    # ── Wait ────────────────────────────────────────────────────

    async def wait_for(self, selector: Optional[str] = None, text: Optional[str] = None, timeout: int = 10000) -> dict:
        """Wait for an element or text to appear."""
        try:
            if selector:
                await self._page.wait_for_selector(selector, timeout=timeout)
                return {"status": "ok", "found": "selector", "selector": selector}
            elif text:
                await self._page.wait_for_function(f'document.body.innerText.includes("{text}")', timeout=timeout)
                return {"status": "ok", "found": "text", "text": text}
            else:
                return {"status": "error", "message": "Provide selector or text"}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    # ── Tab management ──────────────────────────────────────────

    async def new_tab(self, url: str) -> dict:
        """Open a new tab."""
        page = await self._context.new_page()
        await page.goto(url, wait_until="domcontentloaded")
        self._pages.append(page)
        self._page = page
        return {"status": "ok", "tab_index": len(self._pages) - 1, "url": url}

    async def close_tab(self) -> dict:
        """Close current tab."""
        if len(self._pages) <= 1:
            return {"status": "error", "message": "Cannot close last tab"}
        await self._page.close()
        self._pages.remove(self._page)
        self._page = self._pages[-1]
        return {"status": "ok", "remaining_tabs": len(self._pages)}

    async def switch_tab(self, index: int) -> dict:
        """Switch to tab by index."""
        if 0 <= index < len(self._pages):
            self._page = self._pages[index]
            return {"status": "ok", "tab_index": index, "url": self._page.url}
        return {"status": "error", "message": f"Tab index {index} out of range (0-{len(self._pages)-1})"}

    # ── Helpers ─────────────────────────────────────────────────

    def _trim_tree(self, node: dict, max_depth: int, depth: int = 0) -> dict:
        """Trim accessibility tree to max_depth."""
        if not node or depth >= max_depth:
            return {}
        result = {k: v for k, v in node.items() if k != "children"}
        if "children" in node:
            result["children"] = [self._trim_tree(c, max_depth, depth + 1) for c in node["children"]]
        return result

    def _simplify_tree(self, node: dict) -> list:
        """Simplify accessibility tree to [{role, name, selector}]."""
        if not node:
            return []
        items = []
        self._walk_tree(node, items)
        return items

    def _walk_tree(self, node: dict, items: list, depth: int = 0):
        """Walk accessibility tree and collect interactive elements."""
        if not node:
            return
        role = node.get("role", "")
        name = node.get("name", "")
        
        # Only include meaningful elements
        if role in ("button", "link", "textbox", "combobox", "checkbox", "radio",
                     "menuitem", "tab", "heading", "alertdialog", "dialog",
                     "searchbox", "spinbutton", "slider", "switch"):
            items.append({
                "role": role,
                "name": name[:100] if name else "",
                "depth": depth
            })
        
        for child in node.get("children", []):
            self._walk_tree(child, items, depth + 1)

    def _find_in_tree(self, node: dict, selector: str) -> dict:
        """Find subtree matching selector text."""
        if not node:
            return {}
        name = node.get("name", "")
        if selector.lower() in name.lower():
            return node
        for child in node.get("children", []):
            result = self._find_in_tree(child, selector)
            if result:
                return result
        return {}

    # ── Tool registry ───────────────────────────────────────────

    @property
    def tools(self) -> dict:
        """Return dict of available tools with their signatures."""
        return {
            "navigate": {"description": "Go to URL", "params": {"url": "string"}},
            "click": {"description": "Click element", "params": {"selector": "string?", "bbox": "[x,y,w,h]?"}},
            "type": {"description": "Type text in field", "params": {"selector": "string", "text": "string", "clear": "bool?"}},
            "press": {"description": "Press keyboard key", "params": {"key": "string"}},
            "scroll": {"description": "Scroll page", "params": {"direction": "string", "amount": "int?", "selector": "string?"}},
            "screenshot": {"description": "Capture page", "params": {"full_page": "bool?"}},
            "get_text": {"description": "Extract text", "params": {"selector": "string", "max_chars": "int?"}},
            "get_accessible_tree": {"description": "Full accessibility tree", "params": {"max_depth": "int?"}},
            "snapshot": {"description": "Simplified aria tree", "params": {"selector": "string?"}},
            "query_dom": {"description": "Query DOM elements", "params": {"query": "string", "query_type": "string?"}},
            "execute_js": {"description": "Run JavaScript", "params": {"script": "string"}},
            "upload": {"description": "Upload file", "params": {"selector": "string", "file_path": "string"}},
            "fill_form": {"description": "Fill multiple fields", "params": {"fields": "[{selector, value}]"}},
            "wait_for": {"description": "Wait for element/text", "params": {"selector": "string?", "text": "string?", "timeout": "int?"}},
            "go_back": {"description": "Go back", "params": {}},
            "new_tab": {"description": "Open new tab", "params": {"url": "string"}},
            "close_tab": {"description": "Close current tab", "params": {}},
            "switch_tab": {"description": "Switch tab", "params": {"index": "int"}},
        }

    async def execute(self, tool: str, params: dict) -> dict:
        """Execute a tool by name."""
        method_map = {
            "navigate": self.navigate,
            "click": self.click,
            "type": self.type_text,
            "press": self.press,
            "scroll": self.scroll,
            "screenshot": self.screenshot,
            "get_text": self.get_text,
            "get_accessible_tree": self.get_accessible_tree,
            "snapshot": self.snapshot,
            "query_dom": self.query_dom,
            "execute_js": self.execute_js,
            "upload": self.upload,
            "fill_form": self.fill_form,
            "wait_for": self.wait_for,
            "go_back": self.go_back,
            "new_tab": self.new_tab,
            "close_tab": self.close_tab,
            "switch_tab": self.switch_tab,
        }

        method = method_map.get(tool)
        if not method:
            return {"status": "error", "message": f"Unknown tool: {tool}"}

        # Flatten params for methods that take positional args
        try:
            if tool == "navigate":
                return await method(params["url"])
            elif tool == "click":
                return await method(selector=params.get("selector"), bbox=params.get("bbox"))
            elif tool == "type":
                return await method(params["selector"], params["text"], params.get("clear", True))
            elif tool == "scroll":
                return await method(params.get("direction", "down"), params.get("amount", 300), params.get("selector"))
            elif tool == "screenshot":
                return await method(params.get("full_page", False), params.get("selector"))
            elif tool == "get_text":
                return await method(params["selector"], params.get("max_chars", 5000))
            elif tool == "get_accessible_tree":
                return await method(params.get("max_depth", 10))
            elif tool == "snapshot":
                return await method(params.get("selector"))
            elif tool == "query_dom":
                return await method(params["query"], params.get("query_type", "css"))
            elif tool == "execute_js":
                return await method(params["script"])
            elif tool == "upload":
                return await method(params["selector"], params["file_path"])
            elif tool == "fill_form":
                return await method(params["fields"])
            elif tool == "wait_for":
                return await method(params.get("selector"), params.get("text"), params.get("timeout", 10000))
            elif tool == "new_tab":
                return await method(params["url"])
            elif tool == "switch_tab":
                return await method(params["index"])
            else:
                return await method()
        except Exception as e:
            logger.error("Tool %s failed: %s", tool, e)
            return {"status": "error", "message": str(e)}
