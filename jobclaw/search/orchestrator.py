"""Search orchestrator — runs all searchers, deduplicates, filters."""

import asyncio
import logging
from pathlib import Path
from typing import Optional

from playwright.async_api import async_playwright, Browser

from .base import JobListing, BaseSearcher
from .linkedin import LinkedInSearcher
from .indeed import IndeedSearcher
from .glassdoor import GlassdoorSearcher
from .ziprecruiter import ZipRecruiterSearcher
from .wellfound import WellfoundSearcher
from .ats_boards import ATSBoardSearcher
from .web_search import WebSearcher
from .exa_search import ExaDiscoverySearcher, enrich_with_descriptions, enrich_ashby_descriptions
from ..tracking import get_applied_urls

logger = logging.getLogger(__name__)

PLATFORM_SEARCHERS: dict[str, type[BaseSearcher]] = {
    "linkedin": LinkedInSearcher,
    "indeed": IndeedSearcher,
    "glassdoor": GlassdoorSearcher,
    "ziprecruiter": ZipRecruiterSearcher,
    "wellfound": WellfoundSearcher,
    "ashby": ATSBoardSearcher,
    "greenhouse": ATSBoardSearcher,
    "lever": ATSBoardSearcher,
    "general_web": WebSearcher,
}


async def run_search(
    job_titles: list[str],
    locations: list[dict],
    keywords: list[str],
    platforms: list[str],
    applications_file: Path,
    max_results_per_platform: int = 25,
    skip_company_portals: bool = True,
    exa_api_key: str = "",
) -> list[JobListing]:
    """
    Run search across all specified platforms, deduplicate, and filter.

    Returns a list of unique JobListing objects, excluding already-applied URLs.
    """
    already_applied = get_applied_urls(applications_file)
    all_jobs: list[JobListing] = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        try:
            # Build searcher instances (deduplicate ATS searcher)
            searchers: list[BaseSearcher] = []
            seen_classes: set[type] = set()

            for platform in platforms:
                cls = PLATFORM_SEARCHERS.get(platform)
                if cls is None:
                    logger.warning(f"Unknown platform: {platform}")
                    continue
                if cls in seen_classes:
                    continue
                seen_classes.add(cls)
                searchers.append(cls(browser=browser))

            # Run all searchers concurrently
            tasks = [
                searcher.search(
                    job_titles=job_titles,
                    locations=locations,
                    keywords=keywords,
                    max_results=max_results_per_platform,
                )
                for searcher in searchers
            ]

            results = await asyncio.gather(*tasks, return_exceptions=True)

            for result in results:
                if isinstance(result, Exception):
                    logger.error(f"Searcher failed: {result}")
                    continue
                all_jobs.extend(result)

        finally:
            await browser.close()

    # Run Exa discovery outside the browser context (no browser needed)
    if exa_api_key and "exa_ats" in platforms:
        exa_searcher = ExaDiscoverySearcher(api_key=exa_api_key)
        try:
            exa_jobs = await exa_searcher.search(
                job_titles=job_titles,
                locations=locations,
                keywords=keywords,
                max_results=max_results_per_platform,
            )
            all_jobs.extend(exa_jobs)
        except Exception as e:
            logger.error(f"Exa discovery failed: {e}")

    # Deduplicate
    deduplicated = _deduplicate(all_jobs)

    # Filter out already-applied
    filtered = [
        job for job in deduplicated
        if job.unique_key not in already_applied
    ]

    # Optionally filter out company portal jobs
    if skip_company_portals:
        before = len(filtered)
        filtered = [
            job for job in filtered
            if job.apply_method != "company_portal"
        ]
        skipped = before - len(filtered)
        if skipped:
            logger.info(f"Filtered out {skipped} company portal jobs")

    # Enrich missing descriptions via Exa (Greenhouse + Lever) and Ashby GraphQL
    if exa_api_key:
        await enrich_with_descriptions(filtered, api_key=exa_api_key)
    await enrich_ashby_descriptions(filtered)

    logger.info(
        f"Search complete: {len(all_jobs)} total → {len(deduplicated)} unique → {len(filtered)} after filters"
    )
    return filtered


def _deduplicate(jobs: list[JobListing]) -> list[JobListing]:
    """Deduplicate jobs by URL."""
    seen: dict[str, JobListing] = {}
    for job in jobs:
        key = job.unique_key
        if key not in seen:
            seen[key] = job
        else:
            # Prefer the listing with more info (longer description)
            if len(job.description) > len(seen[key].description):
                seen[key] = job
    return list(seen.values())
