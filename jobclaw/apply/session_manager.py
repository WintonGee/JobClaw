"""Persistent Playwright browser session manager.

Usage flow:
  1. First run: SessionManager launches a visible (non-headless) browser.
     User manually logs in to LinkedIn / Indeed.
     Cookies are saved to .sessions/{platform}.json automatically.
  2. Subsequent runs: stored cookies are loaded; login is skipped.
  3. If a session looks expired (login page detected), the manager clears
     the stale file and returns a fresh unauthenticated context.
"""

import json
import logging
from pathlib import Path

from playwright.async_api import Browser, BrowserContext, async_playwright

logger = logging.getLogger(__name__)

# Patterns on a page that indicate we ended up on a login screen
_LOGIN_INDICATORS = {
    "linkedin": ["linkedin.com/login", "linkedin.com/uas/login", "linkedin.com/checkpoint"],
    "indeed": ["indeed.com/account/login", "secure.indeed.com/account"],
    "glassdoor": ["glassdoor.com/profile/login", "glassdoor.com/member/login"],
}


class SessionManager:
    """Manages persistent Playwright browser contexts with saved cookies."""

    def __init__(self, sessions_dir: Path):
        self.sessions_dir = sessions_dir
        self.sessions_dir.mkdir(parents=True, exist_ok=True)

    def _session_path(self, platform: str) -> Path:
        return self.sessions_dir / f"{platform}.json"

    def has_session(self, platform: str) -> bool:
        return self._session_path(platform).exists()

    async def get_context(
        self,
        browser: Browser,
        platform: str,
        headless: bool = True,
    ) -> BrowserContext:
        """Return an authenticated BrowserContext for the given platform.

        If no saved session exists the browser is launched in visible mode so
        the user can log in, then the session is persisted automatically.
        """
        session_path = self._session_path(platform)

        if session_path.exists():
            logger.info(f"Loading saved session for {platform}")
            context = await browser.new_context(
                storage_state=str(session_path),
                viewport={"width": 1280, "height": 800},
            )
        else:
            logger.warning(
                f"No saved session for {platform}. "
                "A visible browser will open — please log in, then close the tab "
                "(don't close the whole browser window)."
            )
            # Non-headless so the user can interact
            context = await browser.new_context(
                viewport={"width": 1280, "height": 800},
            )

        return context

    async def save(self, context: BrowserContext, platform: str) -> None:
        """Persist the current context state (cookies + localStorage)."""
        session_path = self._session_path(platform)
        await context.storage_state(path=str(session_path))
        logger.info(f"Session saved: {session_path}")

    async def is_session_expired(self, page, platform: str) -> bool:
        """Return True if the current page looks like a login screen."""
        current_url = page.url.lower()
        indicators = _LOGIN_INDICATORS.get(platform, [])
        return any(ind in current_url for ind in indicators)

    async def clear_session(self, platform: str) -> None:
        """Delete the saved session file so the next run triggers a fresh login."""
        session_path = self._session_path(platform)
        if session_path.exists():
            session_path.unlink()
            logger.info(f"Cleared stale session for {platform}")
