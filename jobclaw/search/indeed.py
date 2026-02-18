"""Indeed job search."""

import logging
from urllib.parse import quote_plus
from typing import Optional

from playwright.async_api import Browser

from .base import BaseSearcher, JobListing

logger = logging.getLogger(__name__)


class IndeedSearcher(BaseSearcher):
    """Search Indeed for jobs."""

    platform_name = "indeed"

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

        logger.info(f"Indeed: found {len(results)} jobs")
        return results

    async def _search_query(
        self, title: str, location: str, max_results: int
    ) -> list[JobListing]:
        jobs: list[JobListing] = []
        page = await self._new_page()

        try:
            query = quote_plus(title)
            loc_query = quote_plus(location)
            # sc=0kf%3Aattr(DSQF7)%3B filters for "Easily apply"
            url = (
                f"https://www.indeed.com/jobs?q={query}&l={loc_query}"
                f"&sc=0kf%3Aattr(DSQF7)%3B&fromage=14&sort=date"
            )

            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)

            # Parse job cards
            cards = await page.query_selector_all(
                "div.job_seen_beacon, "
                "div.jobsearch-ResultsList div.result, "
                "td.resultContent"
            )
            if not cards:
                cards = await page.query_selector_all("li.css-5lfssm, div[data-jk]")

            for card in cards[:max_results]:
                try:
                    job = await self._parse_card(card, page, title)
                    if job:
                        jobs.append(job)
                except Exception as e:
                    logger.debug(f"Indeed: failed to parse card: {e}")
                    continue

        except Exception as e:
            logger.warning(f"Indeed search failed for '{title}' in '{location}': {e}")
        finally:
            await page.context.close()

        return jobs

    async def _parse_card(self, card, page, source_query: str) -> Optional[JobListing]:
        """Parse a single Indeed job card."""
        title_el = await card.query_selector(
            "h2.jobTitle a, "
            "a[data-jk], "
            "h2.jobTitle span"
        )
        company_el = await card.query_selector(
            "span[data-testid='company-name'], "
            "span.companyName, "
            "span.company"
        )
        location_el = await card.query_selector(
            "div[data-testid='text-location'], "
            "div.companyLocation"
        )

        if not title_el:
            return None

        title = (await title_el.inner_text()).strip()
        company = (await company_el.inner_text()).strip() if company_el else "Unknown"
        location = (await location_el.inner_text()).strip() if location_el else ""

        # Get URL
        link_el = await card.query_selector("a[data-jk], h2.jobTitle a, a[href*='/viewjob']")
        href = ""
        if link_el:
            href = await link_el.get_attribute("href") or ""
            jk = await link_el.get_attribute("data-jk")
            if jk and not href:
                href = f"https://www.indeed.com/viewjob?jk={jk}"
            elif href.startswith("/"):
                href = f"https://www.indeed.com{href}"

        if not href or not title:
            return None

        # Check for "Easily apply" badge
        card_text = await card.inner_text()
        has_easy = "easily apply" in card_text.lower()

        return JobListing(
            title=title,
            company=company,
            url=href,
            platform="indeed",
            location=location,
            apply_method="indeed_apply" if has_easy else "company_portal",
            has_easy_apply=has_easy,
            source_query=source_query,
        )

    def _format_location(self, loc: dict) -> str:
        if loc.get("remote"):
            return "remote"
        parts = []
        if loc.get("city"):
            parts.append(loc["city"])
        if loc.get("state"):
            parts.append(loc["state"])
        return ", ".join(parts) if parts else ""
