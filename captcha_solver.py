"""
Automated hCaptcha solver for Suno generate flows.

Uses gui-wf/Botright (PR#167 merged) for:
- Browser stealth: fingerprint randomization, canvas spoofing, anti-detection
- hCaptcha solving: built-in ONNX CLIP models via page.solve_hcaptcha()
- Proxy support: built-in authenticated proxy passthrough

No Gemini API key needed — everything runs locally with ONNX models.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger("suno-manager")

BASE_DIR = Path(__file__).resolve().parent
DEBUG_DIR = BASE_DIR / "logs" / "captcha_debug"
DEBUG_DIR.mkdir(parents=True, exist_ok=True)


def _parse_cookie_string(raw: str) -> list[dict]:
    cookies = []
    for part in raw.split("; "):
        if "=" not in part:
            continue
        name, value = part.split("=", 1)
        cookies.append({
            "name": name,
            "value": value,
            "domain": ".suno.com",
            "path": "/",
            "sameSite": "Lax",
        })
    return cookies


class CaptchaSolver:
    """Automated hCaptcha token acquisition using Botright's built-in solver.

    Botright (gui-wf fork) provides:
    - page.solve_hcaptcha() — ONNX CLIP-based solving, no external API needed
    - Automatic browser fingerprint masking (canvas, webdriver, plugins)
    - Authenticated proxy passthrough
    """

    def __init__(self, suno_client):
        self.suno_client = suno_client
        self._cached_token: Optional[str] = None
        self._token_time: float = 0
        self._token_ttl: float = 120
        self._solving: bool = False
        self._solve_event: Optional[asyncio.Event] = None

    @property
    def is_solving(self) -> bool:
        return self._solving

    @property
    def has_valid_token(self) -> bool:
        if not self._cached_token:
            return False
        return (time.time() - self._token_time) < self._token_ttl

    async def check_captcha_required(self) -> bool:
        """Check if Suno requires captcha for generation."""
        try:
            await self.suno_client.ensure_generation_context()
            data = await self.suno_client._request(
                "POST",
                "/api/c/check",
                json={"ctype": "generation"},
                timeout=10,
                android_profile=True,
            )
            required = data.get("required", False)
            logger.info(f"CAPTCHA check: required={required}")
            return required
        except Exception as e:
            logger.warning(f"CAPTCHA check failed: {e} — assuming required")
            return True

    async def get_token(self, force: bool = False) -> Optional[str]:
        """Get a valid captcha token.

        Returns cached token if valid, otherwise solves a new one.
        Returns None if captcha is not required."""
        if not force and self.has_valid_token:
            logger.info("Using cached CAPTCHA token")
            return self._cached_token

        if not force:
            required = await self.check_captcha_required()
            if not required:
                logger.info("CAPTCHA not required for generation")
                self._cached_token = None
                return None

        if self._solving and self._solve_event:
            logger.info("CAPTCHA solve already in progress, waiting...")
            try:
                await asyncio.wait_for(self._solve_event.wait(), timeout=self._token_ttl + 30)
            except asyncio.TimeoutError:
                logger.warning("CAPTCHA solve wait timed out")
                return None
            return self._cached_token

        return await self._solve_captcha()

    async def _solve_captcha(self) -> Optional[str]:
        self._solving = True
        self._solve_event = asyncio.Event()
        try:
            token = await asyncio.wait_for(self._browser_solve(), timeout=180)
            if token:
                self._cached_token = token
                self._token_time = time.time()
                logger.info(f"CAPTCHA token acquired ({len(token)} chars)")
            return token
        except asyncio.TimeoutError:
            logger.error("CAPTCHA browser solve timed out after 180s")
            return None
        except Exception as exc:
            logger.error(f"CAPTCHA solve failed: {type(exc).__name__}: {exc}")
            return None
        finally:
            self._solving = False
            if self._solve_event:
                self._solve_event.set()

    async def _browser_solve(self) -> Optional[str]:
        """Main solver using Botright's built-in hCaptcha solving.

        Flow:
        1. Create Botright session (auto-stealth browser)
        2. Inject Suno session cookies
        3. Navigate to suno.com/create
        4. Trigger hCaptcha challenge (click Create)
        5. page.solve_hcaptcha() — Botright handles everything
        6. Return captcha token
        """
        import botright

        raw_cookie = self.suno_client._serialize_cookies()
        fresh_session_token, refreshed_cookie = self.suno_client.refresh_browser_session_token(raw_cookie)
        cookies = _parse_cookie_string(refreshed_cookie)

        # Build proxy string for Botright
        proxy_str = self._build_botright_proxy()

        botright_client = await botright.Botright(headless=True)
        try:
            browser_kwargs = {}
            if proxy_str:
                browser_kwargs["proxy"] = proxy_str

            browser = await botright_client.new_browser(**browser_kwargs)
            context = await browser.new_context(locale="en-US")
            page = await context.new_page()

            # Inject Suno session cookies
            await context.add_cookies(cookies)
            page.set_default_timeout(60000)
            page.set_default_navigation_timeout(90000)

            # Navigate to Suno create page
            try:
                await page.goto(
                    "https://suno.com/create",
                    referer="https://www.google.com/",
                    wait_until="domcontentloaded",
                    timeout=90000,
                )
            except Exception:
                logger.warning("Direct create navigation failed, trying homepage first")
                await page.goto(
                    "https://suno.com",
                    wait_until="domcontentloaded",
                    timeout=90000,
                )
                await page.wait_for_timeout(3000)
                create_link = page.locator('a[href="/create"]').first
                if await create_link.is_visible():
                    await create_link.click()
                    try:
                        await page.wait_for_url("**/create", timeout=30000)
                    except Exception:
                        pass
                else:
                    await page.goto(
                        "https://suno.com/create",
                        wait_until="domcontentloaded",
                        timeout=90000,
                    )

            try:
                await page.wait_for_load_state("networkidle", timeout=30000)
            except Exception:
                logger.debug("networkidle timeout, continuing")

            await self._close_popups(page)
            await page.wait_for_timeout(2000)

            # Check if we're logged in (no "Log in" button)
            await self._ensure_logged_in(page)

            # Trigger hCaptcha by typing prompt and clicking Create
            await self._trigger_create_button(page)
            await page.wait_for_timeout(3000)

            # Botright's built-in solver — handles everything automatically
            logger.info("Starting Botright solve_hcaptcha()...")
            try:
                captcha_token = await asyncio.wait_for(
                    page.solve_hcaptcha(),
                    timeout=120,
                )
            except asyncio.TimeoutError:
                logger.error("Botright solve_hcaptcha timed out after 120s")
                return None

            if captcha_token:
                logger.info(f"Botright returned captcha token ({len(captcha_token)} chars)")
                self.suno_client.token = fresh_session_token
                self.suno_client._token_refreshed_at = asyncio.get_event_loop().time()
            else:
                logger.warning("Botright solve_hcaptcha returned empty token")

            return captcha_token or None

        finally:
            await botright_client.close()

    def _build_botright_proxy(self) -> str | None:
        """Build proxy string in Botright format: user:pass@host:port."""
        proxy = self.suno_client.proxy_url
        if not proxy:
            return None
        from urllib.parse import urlparse
        parsed = urlparse(proxy)
        if parsed.hostname and parsed.port:
            if parsed.username and parsed.password:
                return f"{parsed.username}:{parsed.password}@{parsed.hostname}:{parsed.port}"
            return f"{parsed.hostname}:{parsed.port}"
        return proxy  # pass through as-is for socks5:// etc.

    async def _close_popups(self, page):
        """Close any popups/dialogs that block interaction."""
        selectors = [
            'button[aria-label="Close"]',
            '[aria-label="close"]',
            '[aria-label="Dismiss"]',
            'button:has-text("Got it")',
            'button:has-text("Accept")',
            'button:has-text("OK")',
        ]
        for selector in selectors:
            try:
                locator = page.locator(selector).first
                if await locator.is_visible(timeout=2000):
                    await locator.click(force=True)
                    await page.wait_for_timeout(500)
            except Exception:
                pass

    async def _ensure_logged_in(self, page):
        """Check if we're logged in; if not, try to recover."""
        login_selectors = [
            'button:has-text("Log in")',
            'button:has-text("Sign in")',
            'a:has-text("Log in")',
        ]
        for selector in login_selectors:
            try:
                if await page.locator(selector).first.is_visible(timeout=3000):
                    logger.warning("Login button detected — session may be expired")
                    return
            except Exception:
                pass
        logger.info("Logged-in state confirmed")

    async def _trigger_create_button(self, page):
        """Type a prompt and click Create to trigger hCaptcha challenge."""
        # Type prompt in textarea
        prompt_selectors = [
            'textarea[data-testid="lyrics-textarea"]',
            ".custom-textarea",
            'textarea[placeholder*="lyrics" i]',
            'textarea[placeholder*="song" i]',
            'textarea[placeholder*="prompt" i]',
            "textarea",
            '[contenteditable="true"]',
            'div[role="textbox"]',
        ]
        for selector in prompt_selectors:
            try:
                locator = page.locator(selector).first
                if await locator.is_visible(timeout=5000):
                    await locator.click(force=True)
                    await page.wait_for_timeout(300)
                    await locator.fill("A short instrumental lo-fi piano track")
                    await page.wait_for_timeout(500)
                    logger.info("Prompt typed")
                    break
            except Exception:
                continue

        # Click Create button
        button_selectors = [
            'button[aria-label="Create"]',
            'button:has-text("Create")',
            '[role="button"]:has-text("Create")',
            'button[aria-label*="Generate" i]',
        ]
        for selector in button_selectors:
            try:
                button = page.locator(selector).first
                if await button.is_visible(timeout=5000):
                    await button.click(force=True)
                    logger.info("Create button clicked")
                    return
            except Exception:
                continue

        logger.warning("Could not find Create button — hCaptcha may not trigger")

    def invalidate_token(self):
        self._cached_token = None
        self._token_time = 0
        logger.info("CAPTCHA token invalidated")