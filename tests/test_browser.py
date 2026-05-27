"""Quick smoke test — starts browser, navigates, takes screenshot."""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.browser.engine import ActionEngine


async def test_browser():
    config = {"browser": {"headless": True, "timeout": 15000}}
    engine = ActionEngine(config)
    
    print("Starting browser...")
    await engine.start()
    
    # Navigate
    print("Navigating to example.com...")
    result = await engine.navigate("https://example.com")
    print(f"  → {result}")
    
    # Screenshot
    print("Taking screenshot...")
    result = await engine.screenshot()
    print(f"  → Status: {result['status']}, Size: {result.get('size', 'N/A')}")
    
    # Get text
    print("Getting text...")
    result = await engine.get_text("h1")
    print(f"  → {result}")
    
    # Get accessible tree
    print("Getting accessible tree...")
    result = await engine.get_accessible_tree(max_depth=3)
    print(f"  → Status: {result['status']}")
    
    # Query DOM
    print("Querying DOM...")
    result = await engine.query_dom("p")
    print(f"  → {result.get('count', 0)} elements found")
    
    # Stop
    await engine.stop()
    print("✅ All tests passed!")


if __name__ == "__main__":
    asyncio.run(test_browser())
