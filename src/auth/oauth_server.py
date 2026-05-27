"""
OAuth Callback Server — Local HTTP server that captures Google OAuth redirect.

Flow:
1. App starts local server on port 18765
2. Opens browser to Google login page
3. User authenticates → Google redirects to localhost:18765/auth/callback#access_token=...
4. Server captures token, returns success page, stops
"""

import asyncio
import logging
import webbrowser
from html.parser import HTMLParser
from typing import Optional
from urllib.parse import parse_qs, urlparse

from aiohttp import web

logger = logging.getLogger("swiftclip.auth.oauth")

CLIENT_ID = "589204710553-qkglju88s8bo72oagdhiaj50k60pgdgc"
REDIRECT_PORT = 18765
REDIRECT_URI = f"http://localhost:{REDIRECT_PORT}/auth/callback"
SCOPE = "email profile"

SUCCESS_HTML = """<!DOCTYPE html>
<html><head><title>SwiftClip Agent — Connexion réussie</title>
<style>body{font-family:system-ui;background:#0f0f1a;color:#4ade80;
display:flex;align-items:center;justify-content:center;height:100vh;margin:0}
.box{text-align:center}h1{font-size:2em}p{color:#94a3b8}</style></head>
<body><div class="box"><h1>✅ Connecté !</h1>
<p>Vous pouvez fermer cette page et retourner à SwiftClip Agent.</p>
</div></body></html>"""

ERROR_HTML = """<!DOCTYPE html>
<html><head><title>SwiftClip Agent — Erreur</title>
<style>body{font-family:system-ui;background:#0f0f1a;color:#ef4444;
display:flex;align-items:center;justify-content:center;height:100vh;margin:0}
.box{text-align:center}h1{font-size:2em}p{color:#94a3b8}</style></head>
<body><div class="box"><h1>❌ Erreur</h1><p>{error}</p>
<p>Fermez cette page et réessayez.</p></div></body></html>"""


class OAuthCallbackServer:
    """Temporary HTTP server to capture OAuth callback."""

    def __init__(self):
        self._token: Optional[str] = None
        self._error: Optional[str] = None
        self._event = asyncio.Event()
        self._runner: Optional[web.AppRunner] = None

    async def start_and_wait(self, timeout: int = 300) -> Optional[str]:
        """
        Start local server, open browser, wait for token.
        Returns Google access token or None if failed/timeout.
        """
        app = web.Application()
        app.router.add_get("/auth/callback", self._handle_callback)
        app.router.add_get("/auth/login", self._handle_login)
        app.router.add_get("/auth/token", self._handle_token)

        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "localhost", REDIRECT_PORT)
        
        try:
            await site.start()
            logger.info("OAuth callback server started on port %d", REDIRECT_PORT)

            # Open browser to Google login
            login_url = self._build_login_url()
            webbrowser.open(login_url)
            logger.info("Browser opened for Google login")

            # Wait for callback or timeout
            try:
                await asyncio.wait_for(self._event.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                logger.error("OAuth login timed out (%ds)", timeout)
                return None

            return self._token

        except Exception as e:
            logger.error("OAuth server error: %s", e)
            return None
        finally:
            if self._runner:
                await self._runner.cleanup()

    async def _handle_callback(self, request: web.Request) -> web.Response:
        """Handle Google OAuth redirect. Token comes in URL fragment (#)."""
        # Google OAuth uses fragment (#access_token=...) which is client-side only
        # We serve a page that extracts the fragment and sends it to us via JS → /auth/token
        html = """<!DOCTYPE html><html><head><title>Authenticating...</title>
<style>body{font-family:system-ui;background:#0f0f1a;color:#e2e8f0;
display:flex;align-items:center;justify-content:center;height:100vh;margin:0}</style></head>
<body><p>Authentification en cours...</p>
<script>
const hash = window.location.hash.substring(1);
const params = new URLSearchParams(hash);
const token = params.get('access_token');
const error = params.get('error');
if (token) {
    fetch('/auth/token?access_token=' + encodeURIComponent(token));
} else if (error) {
    fetch('/auth/token?error=' + encodeURIComponent(error));
} else {
    document.body.innerHTML = '<p>❌ Aucun token reçu</p>';
}
</script></body></html>"""
        return web.Response(text=html, content_type="text/html")

    async def _handle_login(self, request: web.Request) -> web.Response:
        """Direct login endpoint — redirects to Google."""
        login_url = self._build_login_url()
        raise web.HTTPFound(login_url)

    async def _handle_token(self, request: web.Request) -> web.Response:
        """Receive extracted token from JS in callback page."""
        token = request.query.get("access_token")
        error = request.query.get("error")

        if token:
            self._token = token
            self._event.set()
            return web.Response(text=SUCCESS_HTML, content_type="text/html")
        else:
            self._error = error or "unknown"
            self._event.set()
            return web.Response(
                text=ERROR_HTML.format(error=error or "Unknown error"),
                content_type="text/html"
            )

    def _build_login_url(self) -> str:
        """Build Google OAuth authorization URL."""
        import secrets
        state = secrets.token_urlsafe(16)
        return (
            f"https://accounts.google.com/o/oauth2/v2/auth?"
            f"client_id={CLIENT_ID}&"
            f"redirect_uri={REDIRECT_URI}&"
            f"response_type=token&"
            f"scope={SCOPE.replace(' ', '%20')}&"
            f"state={state}&"
            f"prompt=select_account"
        )
