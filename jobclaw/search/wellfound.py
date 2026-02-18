"""Wellfound (AngelList Talent) job search."""

import logging
from urllib.parse import quote_plus
from typing import Optional

from playwright.async_api import Browser

from .base import BaseSearcher, JobListing

logger = logging.getLogger(__name__)


class WellfoundSearcher(BaseSearcher):
    """Search Wellfound for startup jobs."""

    platform_name = "wellfound"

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
            if len(results) >= max_results:
                break

            batch = await self._search_query(title, max_results - len(results))
            for job in batch:
                if job.unique_key not in seen_urls:
                    seen_urls.add(job.unique_key)
                    results.append(job)

            await self._rate_limit()

        logger.info(f"Wellfound: found {len(results)} jobs")
        return results

    async def _search_query(self, title: str, max_results: int) -> list[JobListing]:
        jobs: list[JobListing] = []
        page = await self._new_page()

        try:
            query = quote_plus(title)
            url = f"https://wellfound.com/role/r/{query.lower().replace('+', '-')}"

            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(3000)

            # Scroll to load more
            for _ in range(2):
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await page.wait_for_timeout(1500)

            cards = await page.query_selector_all(
                "div[class*='styles_result'], "
                "div.job-listing, "
                "div[data-test='job-listing']"
            )

            for card in cards[:max_results]:
                try:
                    job = await self._parse_card(card, title)
                    if job:
                        jobs.append(job)
                except Exception as e:
                    logger.debug(f"Wellfound: failed to parse card: {e}")
                    continue

        except Exception as e:
            logger.warning(f"Wellfound search failed for '{title}': {e}")
        finally:
            await page.context.close()

        return jobs

    async def _parse_card(self, card, source_query: str) -> Optional[JobListing]:
        """Parse a single Wellfound job card."""
        title_el = await card.query_selector(
            "a[class*='jobTitle'], "
            "h4 a, "
            "a[href*='/jobs/']"
        )
        company_el = await card.query_selector(
            "a[class*='company'], "
            "h3 a, "
            "a[href*='/company/']"
        )
        location_el = await card.query_selector(
            "span[class*='location'], "
            "div[class*='location']"
        )

        if not title_el:
            return None

        title = (await title_el.inner_text()).strip()
        company = (await company_el.inner_text()).strip() if company_el else "Unknown"
        location = (await location_el.inner_text()).strip() if location_el else ""

        href = await title_el.get_attribute("href") or ""
        if href.startswith("/"):
            href = f"https://wellfound.com{href}"

        if not href or not title:
            return None

        return JobListing(
            title=title,
            company=company,
            url=href,
            platform="wellfound",
            location=location,
            apply_method="easy_apply",  # Wellfound has native apply
            has_easy_apply=True,
            source_query=source_query,
        )
