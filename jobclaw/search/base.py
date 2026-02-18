"""Base classes for job search."""

import asyncio
import random
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Optional

from playwright.async_api import Browser, Page

logger = logging.getLogger(__name__)

USER_AGENTS = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:133.0) Gecko/20100101 Firefox/133.0",
]


@dataclass
class JobListing:
    """A discovered job listing."""
    title: str
    company: str
    url: str
    platform: str
    description: str = ""
    location: str = ""
    apply_method: str = "unknown"  # easy_apply, indeed_apply, ats_native, company_portal, unknown
    has_easy_apply: bool = False
    salary: str = ""
    date_posted: str = ""
    source_query: str = ""

    @property
    def unique_key(self) -> str:
        """Normalized key for deduplication."""
        url = self.url.strip().rstrip("/").split("?")[0].lower()
        return url


class BaseSearcher(ABC):
    """Abstract base for platform-specific job searchers."""

    platform_name: str = "unknown"

    def __init__(self, browser: Optional[Browser] = None):
        self.browser = browser

    @abstractmethod
    async def search(
        self,
        job_titles: list[str],
        locations: list[dict],
        keywords: list[str],
        max_results: int = 25,
    ) -> list[JobListing]:
        """Search for jobs. Returns list of JobListing objects."""
        ...

    async def _rate_limit(self, min_seconds: float = 3.0, max_seconds: float = 5.0) -> None:
        """Random delay between page loads."""
        delay = random.uniform(min_seconds, max_seconds)
        await asyncio.sleep(delay)

    def _random_user_agent(self) -> str:
        """Return a random user agent string."""
        return random.choice(USER_AGENTS)

    async def _new_page(self) -> Page:
        """Create a new page with a random user agent."""
        if self.browser is None:
            raise RuntimeError(f"{self.platform_name}: No browser instance provided")
        context = await self.browser.new_context(
            user_agent=self._random_user_agent(),
            viewport={"width": 1280, "height": 800},
        )
        page = await context.new_page()
        return page

    def _detect_apply_method(self, url: str, page_text: str = "") -> str:
        """Detect the application method from the URL and page content."""
        url_lower = url.lower()

        # ATS platforms
        if "jobs.ashbyhq.com" in url_lower:
            return "ats_native"
        if "boards.greenhouse.io" in url_lower:
            return "ats_native"
        if "jobs.lever.co" in url_lower:
            return "ats_native"

        # Platform-specific
        if "linkedin.com" in url_lower:
            if "easy apply" in page_text.lower():
                return "easy_apply"
            return "company_portal"
        if "indeed.com" in url_lower:
            if "easily apply" in page_text.lower() or "apply now" in page_text.lower():
                return "indeed_apply"
            return "company_portal"

        return "company_portal"
