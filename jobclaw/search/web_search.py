"""General web search fallback for job discovery."""

import logging
from urllib.parse import quote_plus
from typing import Optional

from playwright.async_api import Browser
from bs4 import BeautifulSoup

from .base import BaseSearcher, JobListing

logger = logging.getLogger(__name__)


class WebSearcher(BaseSearcher):
    """Fallback: search Google for job listings on any site."""

    platform_name = "web_search"

    def __init__(self, browser: Optional[Browser] = None):
        super().__init__(browser)

    async def search(
        self,
        job_titles: list[str],
        locations: list[dict],
        keywords: list[str],
        max_results: int = 25,
    ) -> list[JobListing]:
        results: list[JobListing] = []
        seen_urls: set[str] = set()

        for title in job_titles[:2]:
            for loc in locations[:1]:
                if len(results) >= max_results:
                    break

                loc_str = self._format_location(loc)
                batch = await self._search_query(title, loc_str, max_results - len(results))
                for job in batch:
                    if job.unique_key not in seen_urls:
                        seen_urls.add(job.unique_key)
                        results.append(job)

                await self._rate_limit(4.0, 7.0)

        logger.info(f"Web Search: found {len(results)} jobs")
        return results

    async def _search_query(
        self, title: str, location: str, max_results: int
    ) -> list[JobListing]:
        jobs: list[JobListing] = []
        page = await self._new_page()

        try:
            # Search for job postings, excluding the main job boards we already search
            query = (
                f'"{title}" "{location}" '
                f'"apply" OR "careers" '
                f'-site:linkedin.com -site:indeed.com -site:glassdoor.com '
                f'-site:ziprecruiter.com'
            )
            url = f"https://www.google.com/search?q={quote_plus(query)}&num=20"

            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)

            content = await page.content()
            soup = BeautifulSoup(content, "html.parser")

            for result in soup.select("div.g, div[data-sokoban-container]"):
                if len(jobs) >= max_results:
                    break

                link_tag = result.select_one("a[href]")
                if not link_tag:
                    continue

                href = link_tag.get("href", "")
                if not href.startswith("http"):
                    continue

                title_tag = result.select_one("h3")
                title_text = title_tag.get_text(strip=True) if title_tag else ""

                snippet_tag = result.select_one("div.VwiC3b, span.st")
                snippet = snippet_tag.get_text(strip=True) if snippet_tag else ""

                if not title_text:
                    continue

                # Determine apply method from URL
                apply_method = self._detect_apply_method(href, snippet)

                jobs.append(JobListing(
                    title=title_text,
                    company=self._extract_domain(href),
                    url=href,
                    platform="web_search",
                    description=snippet,
                    apply_method=apply_method,
                    has_easy_apply=False,
                    source_query=title,
                ))

        except Exception as e:
            logger.warning(f"Web search failed for '{title}' in '{location}': {e}")
        finally:
            await page.context.close()

        return jobs

    def _extract_domain(self, url: str) -> str:
        """Extract a readable company name from domain."""
        try:
            from urllib.parse import urlparse
            parsed = urlparse(url)
            domain = parsed.hostname or ""
            # Remove common prefixes
            for prefix in ["www.", "jobs.", "careers.", "boards."]:
                if domain.startswith(prefix):
                    domain = domain[len(prefix):]
            # Take first part of domain
            name = domain.split(".")[0]
            return name.replace("-", " ").title()
        except Exception:
            return "Unknown"

    def _format_location(self, loc: dict) -> str:
        if loc.get("remote"):
            return "Remote"
        parts = []
        if loc.get("city"):
            parts.append(loc["city"])
        if loc.get("state"):
            parts.append(loc["state"])
        return ", ".join(parts) if parts else "San Francisco, CA"
