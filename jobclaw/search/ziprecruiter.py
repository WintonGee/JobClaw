"""ZipRecruiter job search."""

import logging
from urllib.parse import quote_plus
from typing import Optional

from playwright.async_api import Browser

from .base import BaseSearcher, JobListing

logger = logging.getLogger(__name__)


class ZipRecruiterSearcher(BaseSearcher):
    """Search ZipRecruiter for jobs."""

    platform_name = "ziprecruiter"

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

        logger.info(f"ZipRecruiter: found {len(results)} jobs")
        return results

    async def _search_query(
        self, title: str, location: str, max_results: int
    ) -> list[JobListing]:
        jobs: list[JobListing] = []
        page = await self._new_page()

        try:
            query = quote_plus(title)
            loc_query = quote_plus(location)
            url = f"https://www.ziprecruiter.com/jobs-search?search={query}&location={loc_query}&days=14"

            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(2000)

            cards = await page.query_selector_all(
                "article.job_result, "
                "div.job_result_two_pane, "
                "li[class*='JobList']"
            )

            for card in cards[:max_results]:
                try:
                    job = await self._parse_card(card, title)
                    if job:
                        jobs.append(job)
                except Exception as e:
                    logger.debug(f"ZipRecruiter: failed to parse card: {e}")
                    continue

        except Exception as e:
            logger.warning(f"ZipRecruiter search failed for '{title}' in '{location}': {e}")
        finally:
            await page.context.close()

        return jobs

    async def _parse_card(self, card, source_query: str) -> Optional[JobListing]:
        """Parse a single ZipRecruiter job card."""
        title_el = await card.query_selector(
            "h2.job_title a, "
            "a[class*='job_link'], "
            "span[class*='title']"
        )
        company_el = await card.query_selector(
            "a.company_name, "
            "span[class*='company'], "
            "p.company_name"
        )
        location_el = await card.query_selector(
            "span.location, "
            "p.company_location"
        )

        if not title_el:
            return None

        title = (await title_el.inner_text()).strip()
        company = (await company_el.inner_text()).strip() if company_el else "Unknown"
        location = (await location_el.inner_text()).strip() if location_el else ""

        href = await title_el.get_attribute("href") or ""
        if not href:
            link_el = await card.query_selector("a[href*='ziprecruiter.com/c/']")
            href = await link_el.get_attribute("href") if link_el else ""

        if not href or not title:
            return None

        card_text = await card.inner_text()
        has_easy = "1-click apply" in card_text.lower() or "quick apply" in card_text.lower()

        return JobListing(
            title=title,
            company=company,
            url=href,
            platform="ziprecruiter",
            location=location,
            apply_method="easy_apply" if has_easy else "company_portal",
            has_easy_apply=has_easy,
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
        return ", ".join(parts) if parts else ""
