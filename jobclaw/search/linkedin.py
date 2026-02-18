"""LinkedIn job search (public, no login required for search)."""

import logging
from urllib.parse import quote_plus
from typing import Optional

from playwright.async_api import Browser

from .base import BaseSearcher, JobListing

logger = logging.getLogger(__name__)


class LinkedInSearcher(BaseSearcher):
    """Search LinkedIn jobs using public job search pages."""

    platform_name = "linkedin"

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

        for title in job_titles[:3]:
            for loc in locations[:2]:
                if len(results) >= max_results:
                    break

                loc_str = self._format_location(loc)
                batch = await self._search_query(title, loc_str, max_results - len(results))
                for job in batch:
                    if job.unique_key not in seen_urls:
                        seen_urls.add(job.unique_key)
                        results.append(job)

                await self._rate_limit()

        logger.info(f"LinkedIn: found {len(results)} jobs")
        return results

    async def _search_query(
        self, title: str, location: str, max_results: int
    ) -> list[JobListing]:
        """Run a single search query on LinkedIn."""
        jobs: list[JobListing] = []
        page = await self._new_page()

        try:
            # LinkedIn public job search URL
            # f_AL=true filters for Easy Apply
            query = quote_plus(title)
            loc_query = quote_plus(location)
            url = (
                f"https://www.linkedin.com/jobs/search/"
                f"?keywords={query}&location={loc_query}"
                f"&f_AL=true&position=1&pageNum=0"
            )

            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)

            # Scroll to load more jobs
            for _ in range(3):
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await page.wait_for_timeout(1000)

            # Parse job cards
            cards = await page.query_selector_all("div.base-card, li.result-card, div.job-search-card")
            if not cards:
                # Try alternative selectors
                cards = await page.query_selector_all("[data-entity-urn*='jobPosting']")

            for card in cards[:max_results]:
                try:
                    job = await self._parse_card(card, title)
                    if job:
                        jobs.append(job)
                except Exception as e:
                    logger.debug(f"LinkedIn: failed to parse card: {e}")
                    continue

        except Exception as e:
            logger.warning(f"LinkedIn search failed for '{title}' in '{location}': {e}")
        finally:
            await page.context.close()

        return jobs

    async def _parse_card(self, card, source_query: str) -> Optional[JobListing]:
        """Parse a single LinkedIn job card."""
        title_el = await card.query_selector(
            "h3.base-search-card__title, "
            "span.sr-only, "
            "h3.result-card__title, "
            "h3"
        )
        company_el = await card.query_selector(
            "h4.base-search-card__subtitle, "
            "a.result-card__subtitle-link, "
            "h4"
        )
        link_el = await card.query_selector(
            "a.base-card__full-link, "
            "a.result-card__full-card-link, "
            "a[href*='/jobs/view/']"
        )
        location_el = await card.query_selector(
            "span.job-search-card__location, "
            "span.result-card__location"
        )

        if not title_el or not link_el:
            return None

        title = (await title_el.inner_text()).strip()
        company = (await company_el.inner_text()).strip() if company_el else "Unknown"
        href = await link_el.get_attribute("href") or ""
        location = (await location_el.inner_text()).strip() if location_el else ""

        if not href or not title:
            return None

        # Clean up URL
        if href.startswith("/"):
            href = f"https://www.linkedin.com{href}"
        if "?" in href:
            href = href.split("?")[0]

        return JobListing(
            title=title,
            company=company,
            url=href,
            platform="linkedin",
            location=location,
            apply_method="easy_apply",  # f_AL=true filter means Easy Apply
            has_easy_apply=True,
            source_query=source_query,
        )

    def _format_location(self, loc: dict) -> str:
        if loc.get("remote"):
            return "Remote"
        parts = []
        if loc.get("city"):
            parts.append(loc["city"])
        if loc.get("state"):
            parts.append(loc["state"])
        return ", ".join(parts) if parts else "United States"
