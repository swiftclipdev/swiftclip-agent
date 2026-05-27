"""
License Manager — Validates SwiftClip licenses via existing Cloudflare KV infrastructure.

Flow:
1. User enters license key (e.g. SWIFT-BFSZIW6A-PRO-CLIP)
2. App authenticates via Google OAuth → verified email
3. License key + email sent to swiftclip-license.workers.dev
4. Response: {valid, tier, products[], expires_at}

Existing infrastructure:
- License API: https://swiftclip-license.swiftclip.workers.dev
- Auth API: https://swiftclip-auth.swiftclip.workers.dev
- OAuth Web Client ID: 589204710553-qkglju88s8bo72oagdhiaj50k60pgdgc
"""

import json
import logging
import time
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, field

import aiohttp

from src.auth.oauth_server import OAuthCallbackServer

logger = logging.getLogger("swiftclip.auth")

LICENSE_API = "https://swiftclip-license.swiftclip.workers.dev"
AUTH_API = "https://swiftclip-auth.swiftclip.workers.dev"

# Tiers
TIER_FREE = "free"
TIER_PRO = "pro"
TIER_BUSINESS = "business"

# Quotas per tier
QUOTAS = {
    TIER_FREE: {"daily_tasks": 5, "daily_mcp_actions": 2000},
    TIER_PRO: {"daily_tasks": -1, "daily_mcp_actions": -1},  # unlimited
    TIER_BUSINESS: {"daily_tasks": -1, "daily_mcp_actions": -1},
}

# Products that grant Agent access
AGENT_PRODUCTS = ["swiftclip-agent", "all-access"]


@dataclass
class LicenseInfo:
    """Validated license information."""
    valid: bool = False
    tier: str = TIER_FREE
    email: str = ""
    key: str = ""
    products: list = field(default_factory=list)
    expires_at: Optional[float] = None
    validated_at: float = 0.0

    @property
    def is_pro(self) -> bool:
        return self.tier in (TIER_PRO, TIER_BUSINESS)

    @property
    def is_expired(self) -> bool:
        if not self.expires_at:
            return False
        return time.time() > self.expires_at

    @property
    def has_agent_access(self) -> bool:
        if not self.valid:
            return False
        if self.is_expired:
            return False
        return any(p in self.products for p in AGENT_PRODUCTS) or "all" in self.products

    @property
    def daily_task_limit(self) -> int:
        return QUOTAS.get(self.tier, QUOTAS[TIER_FREE])["daily_tasks"]

    @property
    def daily_mcp_limit(self) -> int:
        return QUOTAS.get(self.tier, QUOTAS[TIER_FREE])["daily_mcp_actions"]


class LicenseManager:
    """Manages license validation and caching."""

    def __init__(self, config: dict):
        self.config = config.get("license", {})
        self.license: LicenseInfo = LicenseInfo()
        self._cache_path = Path.home() / ".swiftclip" / "license.json"
        self._google_token: Optional[str] = None
        self._oauth_server = OAuthCallbackServer()

    async def initialize(self):
        """Try to load cached license."""
        try:
            if self._cache_path.exists():
                with open(self._cache_path) as f:
                    data = json.load(f)
                self.license = LicenseInfo(**data)
                if self.license.is_expired:
                    logger.info("Cached license expired, re-validation needed")
                    self.license.valid = False
                else:
                    logger.info("License loaded from cache: %s (%s)", self.license.tier, self.license.email)
        except Exception as e:
            logger.warning("Failed to load cached license: %s", e)

    async def validate_license(self, license_key: str, google_token: str) -> LicenseInfo:
        """
        Validate a license key with the SwiftClip license server.
        
        Args:
            license_key: e.g. "SWIFT-BFSZIW6A-PRO-CLIP"
            google_token: OAuth Google access token (for email verification)
        
        Returns:
            LicenseInfo with validation result
        """
        try:
            async with aiohttp.ClientSession() as session:
                # 1. Get verified email from Google OAuth
                email = await self._get_verified_email(session, google_token)
                if not email:
                    self.license = LicenseInfo(valid=False)
                    return self.license

                # 2. Validate license key
                resp = await session.post(
                    f"{LICENSE_API}/validate",
                    json={"key": license_key, "email": email}
                )
                data = await resp.json()

                if data.get("valid"):
                    self.license = LicenseInfo(
                        valid=True,
                        tier=data.get("tier", TIER_PRO),
                        email=email,
                        key=license_key,
                        products=data.get("products", []),
                        expires_at=data.get("expires_at"),
                        validated_at=time.time(),
                    )
                    self._save_cache()
                    logger.info("License validated: %s (%s)", self.license.tier, email)
                else:
                    self.license = LicenseInfo(valid=False, email=email)
                    logger.warning("License invalid: %s", data.get("error", "unknown"))

        except Exception as e:
            logger.error("License validation failed: %s", e)
            self.license = LicenseInfo()

        return self.license

    async def activate_free(self, google_token: str) -> LicenseInfo:
        """Activate free tier with Google sign-in (no license key needed)."""
        try:
            async with aiohttp.ClientSession() as session:
                email = await self._get_verified_email(session, google_token)
                if email:
                    self.license = LicenseInfo(
                        valid=True,
                        tier=TIER_FREE,
                        email=email,
                        products=["swiftclip-agent"],
                        validated_at=time.time(),
                    )
                    self._save_cache()
                    logger.info("Free tier activated: %s", email)
        except Exception as e:
            logger.error("Free activation failed: %s", e)
        return self.license

    async def _get_verified_email(self, session: aiohttp.ClientSession, google_token: str) -> Optional[str]:
        """Get verified email from Google OAuth token."""
        try:
            resp = await session.get(
                "https://www.googleapis.com/oauth2/v3/tokeninfo",
                params={"access_token": google_token}
            )
            data = await resp.json()
            if data.get("email_verified"):
                return data["email"]
            logger.warning("Email not verified")
        except Exception as e:
            logger.error("Google token verification failed: %s", e)
        return None

    def _save_cache(self):
        """Save license to local cache."""
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._cache_path, "w") as f:
                json.dump({
                    "valid": self.license.valid,
                    "tier": self.license.tier,
                    "email": self.license.email,
                    "key": self.license.key,
                    "products": self.license.products,
                    "expires_at": self.license.expires_at,
                    "validated_at": self.license.validated_at,
                }, f, indent=2)
        except Exception as e:
            logger.error("Failed to save license cache: %s", e)

    def check_quota(self, task_count: int = 0, mcp_count: int = 0) -> bool:
        """Check if action is within quota."""
        limit = self.license.daily_task_limit
        if limit > 0 and task_count >= limit:
            return False
        
        mcp_limit = self.license.daily_mcp_limit
        if mcp_limit > 0 and mcp_count >= mcp_limit:
            return False
        
        return True

    async def login_google(self, timeout: int = 300) -> Optional[str]:
        """
        Full Google OAuth flow for desktop app:
        1. Start local callback server on port 18765
        2. Open default browser (any browser) to Google login
        3. User authenticates → Google redirects to localhost
        4. JS in callback page extracts token → sends to /auth/token
        5. Server captures token → returns it
        
        Works with ANY browser (Chrome, Firefox, Edge, Safari...)
        Returns Google access token or None.
        """
        token = await self._oauth_server.start_and_wait(timeout=timeout)
        if token:
            self._google_token = token
            logger.info("Google login successful")
        else:
            logger.error("Google login failed")
        return token

    async def login_and_activate_free(self) -> LicenseInfo:
        """One-step: Google login → free tier activation."""
        token = await self.login_google()
        if not token:
            return LicenseInfo()
        return await self.activate_free(token)

    async def login_and_validate(self, license_key: str) -> LicenseInfo:
        """One-step: Google login → license validation."""
        token = await self.login_google()
        if not token:
            return LicenseInfo()
        return await self.validate_license(license_key, token)

    def logout(self):
        """Clear license."""
        self.license = LicenseInfo()
        try:
            if self._cache_path.exists():
                self._cache_path.unlink()
        except:
            pass
        logger.info("License cleared")
