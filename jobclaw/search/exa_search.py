"""Exa-powered job discovery and description enrichment.

Two responsibilities:

1. ExaDiscoverySearcher — finds jobs at companies NOT in our hardcoded ATS list.
   Searches Exa across jobs.ashbyhq.com, boards.greenhouse.io, jobs.lever.co with
   neural search. Fetches job description text in the same API call (no extra cost
   per request, only $0.001/page for content). No browser needed.

2. enrich_with_descriptions — given a list of JobListings with empty descriptions,
   fetches the text via Exa get_contents. Used after all searchers run so that the
   scorer gets real descriptions instead of empty strings.

Cost estimate (1 daily run, 50 apps target):
  ~6 search queries × $0.005   = $0.030  (search)
  ~75 content pages × $0.001   = $0.075  (text in search results)
  ~50 enrichment pages × $0.001 = $0.050  (get_contents for no-description jobs)
  ─────────────────────────────────────────
  Daily total: ~$0.155   →   ~$4.65 / month
"""

import asyncio
import logging
import re
from datetime import datetime, timedelta
from typing import Optional

from .base import BaseSearcher, JobListing

logger = logging.getLogger(__name__)

# ATS domains Exa can index (Ashby pages are React SPAs — Exa returns sparse text)
_GREENHOUSE_DOMAINS = ["boards.greenhouse.io", "job-boards.greenhouse.io"]
_LEVER_DOMAINS = ["jobs.lever.co"]
_ASHBY_DOMAINS = ["jobs.ashbyhq.com"]

_ALL_ATS_DOMAINS = _GREENHOUSE_DOMAINS + _LEVER_DOMAINS + _ASHBY_DOMAINS

# How many days back to search for freshness
_FRESHNESS_DAYS = 21

# Max description chars fetched per job (controls cost + scorer token use)
_DESC_MAX_CHARS = 2500


# ── Title / company parsing ───────────────────────────────────────────────────

def _parse_greenhouse_title(raw_title: str) -> tuple[str, str]:
    """'Job Application for {role} at {company}' → (role, company)"""
    m = re.match(r"(?:Job Application for\s+)?(.+?)\s+at\s+(.+)", raw_title, re.IGNORECASE)
    if m:
        return m.group(1).strip(), m.group(2).strip()
    return raw_title, ""


def _parse_ashby_title(raw_title: str) -> tuple[str, str]:
    """'{role} @ {company} - Jobs'  or  '{role} @ {company}'  → (role, company)"""
    cleaned = re.sub(r"\s*-\s*Jobs?\s*$", "", raw_title, flags=re.IGNORECASE).strip()
    if "@" in cleaned:
        parts = cleaned.split("@", 1)
        return parts[0].strip(), parts[1].strip()
    return cleaned, ""


def _parse_lever_title(raw_title: str) -> tuple[str, str]:
    """'{company} - {role}'  or just '{role}'  → (role, company)"""
    if " - " in raw_title:
        parts = raw_title.split(" - ", 1)
        return parts[1].strip(), parts[0].strip()
    return raw_title, ""


def _detect_ats_and_parse(url: str, raw_title: str) -> tuple[str, str, str]:
    """
    Returns (role, company, platform) from URL + raw Exa title.
    platform is one of: ashby, greenhouse, lever
    """
    u = url.lower()
    if "ashbyhq.com" in u:
        role, company = _parse_ashby_title(raw_title)
        return role, company, "ashby"
    if "greenhouse.io" in u:
        role, company = _parse_greenhouse_title(raw_title)
        return role, company, "greenhouse"
    if "lever.co" in u:
        role, company = _parse_lever_title(raw_title)
        return role, company, "lever"
    return raw_title, "", "unknown"


def _clean_description(text: Optional[str]) -> str:
    """Strip boilerplate Greenhouse/Lever framing from fetched text."""
    if not text:
        return ""
    # Remove "Job Application for X at Y" header lines
    text = re.sub(r"^Job Application for .+?\n+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\[Back to jobs\]\s*\n+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^#+\s*Apply\s*\n+", "", text, flags=re.MULTILINE)
    return text.strip()


# ── Searcher ──────────────────────────────────────────────────────────────────

class ExaDiscoverySearcher(BaseSearcher):
    """Finds ATS jobs at companies not in the hardcoded list, via Exa neural search."""

    platform_name = "exa_discovery"

    def __init__(self, api_key: str, browser=None):
        super().__init__(browser)
        self.api_key = api_key

    async def search(
        self,
        job_titles: list[str],
        locations: list[dict],
        keywords: list[str],
        max_results: int = 50,
    ) -> list[JobListing]:
        if not self.api_key:
            logger.warning("EXA_API_KEY not set — skipping Exa discovery")
            return []

        try:
            from exa_py import Exa
        except ImportError:
            logger.warning("exa-py not installed — run: pip install exa-py")
            return []

        exa = Exa(self.api_key)
        cutoff = (datetime.utcnow() - timedelta(days=_FRESHNESS_DAYS)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

        queries = self._build_queries(job_titles, locations, keywords)
        results: list[JobListing] = []
        seen_urls: set[str] = set()
        per_query = max(5, max_results // len(queries))

        for query in queries:
            if len(results) >= max_results:
                break
            try:
                batch = await asyncio.to_thread(
                    self._exa_search, exa, query, per_query, cutoff
                )
                for job in batch:
                    if job.unique_key not in seen_urls and len(results) < max_results:
                        seen_urls.add(job.unique_key)
                        results.append(job)
            except Exception as e:
                logger.warning(f"Exa search failed for query '{query[:60]}': {e}")

            await asyncio.sleep(0.3)

        logger.info(f"Exa discovery: found {len(results)} jobs")
        return results

    def _exa_search(self, exa, query: str, num_results: int, cutoff: str) -> list[JobListing]:
        resp = exa.search(
            query,
            num_results=num_results,
            include_domains=_ALL_ATS_DOMAINS,
            start_crawl_date=cutoff,
            type="auto",
            contents={"text": {"max_characters": _DESC_MAX_CHARS}},
        )
        jobs = []
        for r in resp.results:
            url = r.url or ""
            raw_title = r.title or ""
            text = _clean_description(r.text)

            # Skip company board index pages (no specific job)
            if not re.search(r"/jobs?/[\w-]{5,}|/[\w-]{8,}-[\w-]{4,}-[\w-]{4,}", url):
                continue

            role, company, platform = _detect_ats_and_parse(url, raw_title)
            if not role:
                continue

            jobs.append(JobListing(
                title=role,
                company=company or self._company_from_url(url),
                url=url,
                platform=platform,
                description=text,
                apply_method="ats_native",
                has_easy_apply=False,
                source_query=query,
            ))
        return jobs

    def _build_queries(
        self, job_titles: list[str], locations: list[dict], keywords: list[str]
    ) -> list[str]:
        """Build a small set of diverse Exa queries covering titles × locations."""
        location_strs = []
        has_remote = False
        for loc in locations:
            if loc.get("remote"):
                has_remote = True
            elif loc.get("city"):
                location_strs.append(loc["city"])

        queries = []
        priority_titles = job_titles[:4]  # top 4 to keep cost down

        for title in priority_titles:
            if location_strs:
                queries.append(f"{title} {location_strs[0]} hiring")
            if has_remote:
                queries.append(f"{title} remote US hiring")

        # Semantic bonus query to catch startup-flavoured listings
        kw_str = " ".join(keywords[:3]) if keywords else "startup"
        queries.append(f"software engineer {kw_str} hiring apply now")

        # Deduplicate while preserving order
        seen: set[str] = set()
        unique: list[str] = []
        for q in queries:
            if q not in seen:
                seen.add(q)
                unique.append(q)
        return unique

    @staticmethod
    def _company_from_url(url: str) -> str:
        """Fallback: extract company slug from ATS URL path."""
        parts = [p for p in url.split("/") if p and "." not in p]
        return parts[0].replace("-", " ").title() if parts else "Unknown"


# ── Content enrichment ────────────────────────────────────────────────────────

async def enrich_with_descriptions(
    jobs: list[JobListing],
    api_key: str,
    batch_size: int = 20,
) -> None:
    """
    Fetch job descriptions in-place for jobs that have none.

    Only enriches Greenhouse and Lever URLs (Exa can read those).
    Ashby descriptions are fetched separately via GraphQL.
    Mutates job.description directly — no return value.
    """
    if not api_key:
        return

    try:
        from exa_py import Exa
    except ImportError:
        return

    # Only enrich jobs that lack meaningful descriptions and are on readable domains
    to_enrich = [
        j for j in jobs
        if len(j.description) < 150
        and j.platform in ("greenhouse", "lever")
        and j.url
    ]

    if not to_enrich:
        return

    exa = Exa(api_key)
    url_to_job = {j.url: j for j in to_enrich}
    urls = list(url_to_job.keys())

    logger.info(f"Exa enriching descriptions for {len(urls)} jobs...")

    for i in range(0, len(urls), batch_size):
        batch_urls = urls[i : i + batch_size]
        try:
            result = await asyncio.to_thread(
                exa.get_contents,
                batch_urls,
                text={"max_characters": _DESC_MAX_CHARS},
            )
            for r in result.results:
                job = url_to_job.get(r.url)
                if job and r.text:
                    job.description = _clean_description(r.text)
        except Exception as e:
            logger.warning(f"Exa get_contents batch failed: {e}")

        await asyncio.sleep(0.2)

    logger.info("Exa enrichment complete")


async def enrich_ashby_descriptions(jobs: list[JobListing]) -> None:
    """
    Fetch full descriptions for Ashby jobs via their GraphQL API.

    Ashby URLs are: jobs.ashbyhq.com/{org_slug}/{job_id}
    The org_slug + job_id are parsed from the URL.
    Only fetches for jobs with short/missing descriptions.
    """
    import requests

    to_enrich = [
        j for j in jobs
        if j.platform == "ashby" and len(j.description) < 150 and j.url
    ]

    if not to_enrich:
        return

    logger.info(f"Ashby GraphQL: enriching {len(to_enrich)} job descriptions...")
    session = requests.Session()
    session.headers["Content-Type"] = "application/json"

    for job in to_enrich:
        # Parse: https://jobs.ashbyhq.com/{org_slug}/{job_id}
        parts = [p for p in job.url.split("/") if p and "ashbyhq" not in p and "https:" not in p]
        if len(parts) < 2:
            continue
        org_slug, job_id = parts[0], parts[1]

        try:
            resp = session.post(
                "https://jobs.ashbyhq.com/api/non-user-graphql",
                json={
                    "query": """
                        query($org: String!, $id: String!) {
                            jobPosting(organizationHostedJobsPageName: $org, jobPostingId: $id) {
                                descriptionHtml
                            }
                        }
                    """,
                    "variables": {"org": org_slug, "id": job_id},
                },
                timeout=8,
            )
            html = (resp.json().get("data") or {}).get("jobPosting") or {}
            raw_html = html.get("descriptionHtml") or ""
            if raw_html:
                # Strip HTML tags
                text = re.sub(r"<[^>]+>", " ", raw_html)
                text = re.sub(r"\s+", " ", text).strip()
                job.description = text[:_DESC_MAX_CHARS]
        except Exception as e:
            logger.debug(f"Ashby description fetch failed for {org_slug}/{job_id}: {e}")

        await asyncio.sleep(0.1)

    logger.info("Ashby description enrichment complete")
