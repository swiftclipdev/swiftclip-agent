"""
SwiftClip Agent — Entry point.

Usage:
    python -m src.main              # GUI mode
    python -m src.main --mcp        # MCP server mode
    python -m src.main --headless   # Headless mode (no browser window)
"""

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("swiftclip")


def load_config() -> dict:
    """Load config from config/default.json."""
    config_path = Path(__file__).parent.parent / "config" / "default.json"
    if config_path.exists():
        with open(config_path) as f:
            return json.load(f)
    return {}


async def run_gui(config: dict):
    """Run with PyQt6 GUI."""
    from PyQt6.QtWidgets import QApplication
    
    from src.browser.engine import ActionEngine
    from src.agent.llm import LLMManager
    from src.agent.core import AgentCore
    from src.ui.main_window import MainWindow

    app = QApplication(sys.argv)

    # Initialize engine
    engine = ActionEngine(config)
    await engine.start()
    logger.info("Browser engine started")

    # Initialize LLM
    llm = LLMManager(config)
    await llm.initialize()
    if not llm.is_ready:
        logger.error("No LLM available. Install Ollama or configure API key.")
        logger.info("  → ollama pull gemma4:26b-a4b-it-q4_K_M")
        sys.exit(1)

    # Initialize agent
    agent = AgentCore(engine, llm, config)

    # Show window
    window = MainWindow(agent, engine, config)
    window.show()

    try:
        sys.exit(app.exec())
    finally:
        agent.stop()
        await engine.stop()


async def run_mcp(config: dict):
    """Run MCP server only (no GUI)."""
    from src.browser.engine import ActionEngine
    from src.mcp.server import MCPServer

    engine = ActionEngine(config)
    await engine.start()

    server = MCPServer(engine, config)
    
    logger.info("Starting SwiftClip Agent in MCP server mode...")
    try:
        await server.start()
    except KeyboardInterrupt:
        pass
    finally:
        await server.stop()
        await engine.stop()


def main():
    parser = argparse.ArgumentParser(description="SwiftClip Agent")
    parser.add_argument("--mcp", action="store_true", help="Start MCP server only")
    parser.add_argument("--headless", action="store_true", help="Run browser headless")
    args = parser.parse_args()

    config = load_config()
    if args.headless:
        config.setdefault("browser", {})["headless"] = True

    if args.mcp:
        asyncio.run(run_mcp(config))
    else:
        asyncio.run(run_gui(config))


if __name__ == "__main__":
    main()
