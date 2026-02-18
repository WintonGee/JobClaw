"""ATS board search via Google dorks (Ashby, Greenhouse, Lever)."""

import logging
from urllib.parse import quote_plus
from typing import Optional

from playwright.async_api import Browser
from bs4 import BeautifulSoup

from .base import BaseSearcher, JobListing

logger = logging.getLogger(__name__)

ATS_SITES = {
    "ashby": "site:jobs.ashbyhq.com",
    "greenhouse": "site:boards.greenhouse.io",
    "lever": "site:jobs.lever.co",
}


class ATSBoardSearcher(BaseSearcher):
    """Search ATS boards (Ashby, Greenhouse, Lever) via Google dorks."""

    platform_name = "ats_boards"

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
        per_ats_limit = max(5, max_results // 3)

        for ats_name, site_filter in ATS_SITES.items():
            for title in job_titles[:2]:
                if len(results) >= max_results:
                    break

                batch = await self._google_search(
                    ats_name, site_filter, title, per_ats_limit
                )
                for job in batch:
                    if job.unique_key not in seen_urls:
                        seen_urls.add(job.unique_key)
                        results.append(job)

                await self._rate_limit(4.0, 7.0)

        logger.info(f"ATS Boards: found {len(results)} jobs")
        return results

    async def _google_search(
        self, ats_name: str, site_filter: str, title: str, max_results: int
    ) -> list[JobListing]:
        jobs: list[JobListing] = []
        page = await self._new_page()

        try:
            query = f'{site_filter} "{title}"'
            url = f"https://www.google.com/search?q={quote_plus(query)}&num=20"

            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)

            # Parse Google search results
            content = await page.content()
            soup = BeautifulSoup(content, "html.parser")

            for result in soup.select("div.g, div[data-sokoban-container]"):
                if len(jobs) >= max_results:
                    break

                link_tag = result.select_one("a[href]")
                if not link_tag:
                    continue

                href = link_tag.get("href", "")
                if not self._is_ats_url(href, ats_name):
                    continue

                title_tag = result.select_one("h3")
                title_text = title_tag.get_text(strip=True) if title_tag else ""

                snippet_tag = result.select_one("div.VwiC3b, span.st")
                snippet = snippet_tag.get_text(strip=True) if snippet_tag else ""

                if not title_text:
                    continue

                company = self._extract_company(href, ats_name)

                jobs.append(JobListing(
                    title=title_text,
                    company=company,
                    url=href,
                    platform=ats_name,
                    description=snippet,
                    apply_method="ats_native",
                    has_easy_apply=False,
                    source_query=title,
                ))

        except Exception as e:
            logger.warning(f"ATS search failed for '{ats_name}' '{title}': {e}")
        finally:
            await page.context.close()

        return jobs

    def _is_ats_url(self, url: str, ats_name: str) -> bool:
        url_lower = url.lower()
        if ats_name == "ashby":
            return "jobs.ashbyhq.com" in url_lower
        if ats_name == "greenhouse":
            return "boards.greenhouse.io" in url_lower
        if ats_name == "lever":
            return "jobs.lever.co" in url_lower
        return False

    def _extract_company(self, url: str, ats_name: str) -> str:
        """Extract company name from ATS URL."""
        try:
            parts = url.split("/")
            if ats_name == "ashby":
                # jobs.ashbyhq.com/company-name
                idx = [i for i, p in enumerate(parts) if "ashbyhq.com" in p]
                if idx:
                    return parts[idx[0] + 1].replace("-", " ").title()
            elif ats_name == "greenhouse":
                # boards.greenhouse.io/company-name
                idx = [i for i, p in enumerate(parts) if "greenhouse.io" in p]
                if idx:
                    return parts[idx[0] + 1].replace("-", " ").title()
            elif ats_name == "lever":
                # jobs.lever.co/company-name
                idx = [i for i, p in enumerate(parts) if "lever.co" in p]
                if idx:
                    return parts[idx[0] + 1].replace("-", " ").title()
        except (IndexError, ValueError):
            pass
        return "Unknown"
