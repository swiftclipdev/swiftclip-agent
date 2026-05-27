# SwiftClip Agent

Desktop AI agent for web automation — Local Gemma 4 + Chromium + MCP server.

## Features

- **Mode Local** : Gemma 4 26B A4B (local, thinking mode, vision)
- **Mode Serveur** : MCP server for remote agent control (Claude, GPT, etc.)
- **Chromium intégré** : Playwright with full CDP control
- **Anti-bégaiement** : Loop detection + thinking channel self-correction

## Quick Start

```bash
# Install dependencies
pip install -r requirements.txt

# Install Playwright Chromium
playwright install chromium

# Install Ollama + Gemma 4
ollama pull gemma4:26b-a4b-it-q4_K_M

# Run
python -m src.main
```

## Requirements

- Python 3.11+
- GPU with 4GB+ VRAM (RTX 3060+)
- 8GB+ RAM

## Architecture

```
┌─────────────┐     ┌─────────────┐
│  UI (PyQt6) │     │  MCP Server │
│  Mode Local │     │  WebSocket  │
└──────┬──────┘     └──────┬──────┘
       └──────┬────────────┘
              ↓
       ┌──────────────┐
       │  Orchestrator │
       └──────┬───────┘
              ↓
    ┌─────────────────┐
    │  Agent (Gemma 4) │ ← thinking + function calling
    └────────┬────────┘
             ↓
    ┌─────────────────┐
    │  Action Engine  │ ← Playwright (CDP)
    └────────┬────────┘
             ↓
    ┌─────────────────┐
    │  Chromium       │
    └─────────────────┘
```

## License

Apache 2.0 — SwiftClip © 2026
