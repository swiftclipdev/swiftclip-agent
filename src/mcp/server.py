"""
MCP Server — FastAPI WebSocket server for remote agent control.

Allows external agents (Claude, GPT, etc.) to control the browser via MCP protocol.
"""

import asyncio
import json
import logging
import secrets
import time
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

logger = logging.getLogger("swiftclip.mcp")


class Session:
    """Active MCP session."""
    def __init__(self, session_id: str, password: str, timeout_hours: int = 24):
        self.session_id = session_id
        self.password = password
        self.created_at = time.time()
        self.last_activity = time.time()
        self.timeout_seconds = timeout_hours * 3600
        self.action_count = 0
        self.websocket: Optional[WebSocket] = None

    @property
    def is_expired(self) -> bool:
        return time.time() - self.last_activity > self.timeout_seconds


class MCPServer:
    """MCP server exposing browser tools via WebSocket."""

    def __init__(self, engine, config: dict):
        self.engine = engine
        self.config = config.get("mcp_server", {})
        self.sessions: dict[str, Session] = {}
        self.running = False
        self.daily_quota = self.config.get("daily_action_quota", 2000)
        self._action_count_today = 0
        self._day_start = time.time()

        self.app = FastAPI(title="SwiftClip Agent MCP", version="1.0.0")
        self.app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
        self._setup_routes()

    def _setup_routes(self):
        @self.app.get("/mcp/tools/list")
        async def list_tools():
            return {"tools": [
                {"name": name, "description": info["description"], "parameters": info["params"]}
                for name, info in self.engine.tools.items()
            ]}

        @self.app.post("/mcp/sessions/create")
        async def create_session():
            session_id = secrets.token_hex(4).upper()  # e.g. "A3F2B1C0"
            password = secrets.token_urlsafe(16)
            session = Session(session_id, password, self.config.get("session_timeout_hours", 24))
            self.sessions[session_id] = session
            return {"session_id": session_id, "password": password, "ws_url": f"ws://{self.config.get('host', 'localhost')}:{self.config.get('port', 8765)}/ws/mcp"}

        @self.app.websocket("/ws/mcp")
        async def websocket_endpoint(ws: WebSocket):
            await ws.accept()
            try:
                # Auth
                auth = await ws.receive_json()
                session_id = auth.get("session_id")
                password = auth.get("password")
                
                session = self.sessions.get(session_id)
                if not session or session.password != password:
                    await ws.send_json({"type": "error", "message": "Invalid credentials"})
                    await ws.close()
                    return
                
                if session.is_expired:
                    await ws.send_json({"type": "error", "message": "Session expired"})
                    await ws.close()
                    return

                session.websocket = ws
                await ws.send_json({"type": "connected", "session_id": session_id, "tools": list(self.engine.tools.keys())})
                logger.info("MCP session connected: %s", session_id)

                # Tool call loop
                while True:
                    data = await ws.receive_json()
                    tool = data.get("tool")
                    params = data.get("params", {})
                    request_id = data.get("id", 0)

                    # Quota check
                    if self._check_day_reset():
                        self._action_count_today = 0
                        self._day_start = time.time()
                    
                    if self._action_count_today >= self.daily_quota:
                        await ws.send_json({"type": "error", "id": request_id, "message": "Daily quota exceeded"})
                        continue

                    # Execute
                    result = await self.engine.execute(tool, params)
                    self._action_count_today += 1
                    session.action_count += 1
                    session.last_activity = time.time()

                    await ws.send_json({"type": "result", "id": request_id, "tool": tool, "data": result})

            except WebSocketDisconnect:
                logger.info("MCP client disconnected")
            except Exception as e:
                logger.error("MCP error: %s", e)
                try:
                    await ws.send_json({"type": "error", "message": str(e)})
                except:
                    pass

        @self.app.get("/mcp/status")
        async def status():
            return {
                "running": self.running,
                "active_sessions": len([s for s in self.sessions.values() if s.websocket]),
                "daily_actions": self._action_count_today,
                "daily_quota": self.daily_quota,
            }

    def _check_day_reset(self) -> bool:
        """Check if we need to reset daily counter."""
        now = time.time()
        # Reset at midnight (simplified: 24h from first action)
        return (now - self._day_start) > 86400

    async def start(self):
        """Start the MCP server."""
        import uvicorn
        host = self.config.get("host", "localhost")
        port = self.config.get("port", 8765)
        self.running = True
        config = uvicorn.Config(self.app, host=host, port=port, log_level="warning")
        server = uvicorn.Server(config)
        logger.info("MCP server starting on ws://%s:%d", host, port)
        await server.serve()

    async def stop(self):
        """Stop the MCP server."""
        self.running = False
        for session in self.sessions.values():
            if session.websocket:
                await session.websocket.close()
        self.sessions.clear()
