"""ATS board search via direct APIs — no browser required.

Instead of fragile Google/Bing dorks (which CAPTCHA-block immediately), we call
each ATS's own public API directly:

  Ashby     → POST https://jobs.ashbyhq.com/api/non-user-graphql
  Greenhouse → GET  https://boards-api.greenhouse.io/v1/boards/{slug}/jobs
  Lever      → GET  https://api.lever.co/v0/postings/{slug}?mode=json

Because these APIs require knowing the company slug up front, the searcher
reads a `target_companies` list from the config.  This list lives in
profile.json under search_criteria.target_companies and has the shape:

  [
    {"name": "Stripe",  "greenhouse": "stripe"},
    {"name": "Notion",  "ashby": "notion"},
    {"name": "Figma",   "greenhouse": "figma"},
    ...
  ]

Jobs are keyword-filtered against job_titles locally after fetching.
"""

import asyncio
import logging
import re
import time
from typing import Optional

import requests

from .base import BaseSearcher, JobListing

logger = logging.getLogger(__name__)

_ASHBY_GQL = "https://jobs.ashbyhq.com/api/non-user-graphql"
_GH_API = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
_LEVER_API = "https://api.lever.co/v0/postings/{slug}?mode=json"

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; JobClaw/1.0)",
    "Content-Type": "application/json",
}

# Curated SF/startup tech companies — add more any time via profile.json
# Keys: "ashby" | "greenhouse" | "lever" → company slug on that ATS
DEFAULT_TARGET_COMPANIES: list[dict] = [
    # Ashby
    {"name": "Notion",        "ashby": "notion"},
    {"name": "Linear",        "ashby": "linear"},
    {"name": "Retool",        "ashby": "retool"},
    {"name": "Scale AI",      "ashby": "scale-ai"},
    {"name": "Brex",          "ashby": "brex"},
    {"name": "Rippling",      "ashby": "rippling"},
    {"name": "Loom",          "ashby": "loom"},
    {"name": "Vercel",        "ashby": "vercel"},
    {"name": "Descript",      "ashby": "descript"},
    {"name": "Replit",        "ashby": "replit"},
    {"name": "Cursor",        "ashby": "anysphere"},
    {"name": "Perplexity",    "ashby": "perplexity-ai"},
    {"name": "Windsurf",      "ashby": "codeium"},
    {"name": "Harvey",        "ashby": "harvey"},
    {"name": "Sierra",        "ashby": "sierra-ai"},
    {"name": "Together AI",   "ashby": "together-ai"},
    {"name": "Cognition",     "ashby": "cognition-labs"},
    {"name": "Cohere",        "ashby": "cohere"},
    {"name": "Weights & Biases", "ashby": "wandb"},
    # Greenhouse
    {"name": "Stripe",        "greenhouse": "stripe"},
    {"name": "Airbnb",        "greenhouse": "airbnb"},
    {"name": "DoorDash",      "greenhouse": "doordash"},
    {"name": "Lyft",          "greenhouse": "lyft"},
    {"name": "Coinbase",      "greenhouse": "coinbase"},
    {"name": "Figma",         "greenhouse": "figma"},
    {"name": "Databricks",    "greenhouse": "databricks"},
    {"name": "Anthropic",     "greenhouse": "anthropic"},
    {"name": "OpenAI",        "greenhouse": "openai"},
    {"name": "Airtable",      "greenhouse": "airtable"},
    {"name": "Dropbox",       "greenhouse": "dropbox"},
    {"name": "Twitch",        "greenhouse": "twitch"},
    {"name": "Reddit",        "greenhouse": "reddit"},
    {"name": "Asana",         "greenhouse": "asana"},
    {"name": "Segment",       "greenhouse": "segment"},
    {"name": "Plaid",         "greenhouse": "plaid"},
    {"name": "Checkr",        "greenhouse": "checkr"},
    {"name": "Gusto",         "greenhouse": "gusto"},
    {"name": "Intercom",      "greenhouse": "intercom"},
    {"name": "Zendesk",       "greenhouse": "zendesk"},
    # Lever
    {"name": "Netflix",       "lever": "netflix"},
    {"name": "Confluent",     "lever": "confluent"},
]


# Phrases that strongly indicate a relevant tech IC role
_STRONG_MATCH_PHRASES = [
    "software engineer", "software developer",
    "full stack", "fullstack", "full-stack",
    "backend engineer", "backend developer",
    "frontend engineer", "frontend developer",
    "web developer", "web engineer",
    "mobile engineer", "ios engineer", "android engineer",
    "infrastructure engineer", "platform engineer",
    "devops engineer", "site reliability engineer", "sre",
    "ml engineer", "ai engineer", "machine learning engineer",
    "data engineer", "systems engineer",
]

# Roles that should never match even if they contain "engineer"
_EXCLUDE_PHRASES = [
    "account executive", "sales engineer", "solutions engineer",
    "customer success", "product manager", "product designer",
    "recruiter", "recruiting", "marketing", "finance", "legal",
    "security operations", "corporate infrastructure",
    "business systems", "it engineer", "desktop support",
]


def _title_matches(job_title: str, search_titles: list[str]) -> bool:
    """Return True if the job title is a relevant engineering role."""
    jt = job_title.lower()

    # Hard excludes first
    if any(ex in jt for ex in _EXCLUDE_PHRASES):
        return False

    # Strong phrase match
    if any(phrase in jt for phrase in _STRONG_MATCH_PHRASES):
        return True

    # Full search-title phrase match (e.g. "AI Engineer" as a whole)
    for t in search_titles:
        if t.lower() in jt:
            return True

    return False


def _location_ok(job_location: str, locations: list[dict]) -> bool:
    """Return True if the job location is acceptable (remote always passes)."""
    loc_lower = job_location.lower()
    if not loc_lower or "remote" in loc_lower:
        return True
    for loc in locations:
        if loc.get("remote"):
            return True
        city = (loc.get("city") or "").lower()
        state = (loc.get("state") or "").lower()
        if city and city in loc_lower:
            return True
        if state and state in loc_lower:
            return True
    return False


class ATSBoardSearcher(BaseSearcher):
    """Search ATS boards via direct API calls — no browser needed."""

    platform_name = "ats_boards"

    def __init__(self, browser=None, target_companies: Optional[list[dict]] = None):
        super().__init__(browser)
        self.target_companies = target_companies if target_companies is not None else DEFAULT_TARGET_COMPANIES
        self._session = requests.Session()
        self._session.headers.update(_HEADERS)

    async def search(
        self,
        job_titles: list[str],
        locations: list[dict],
        keywords: list[str],
        max_results: int = 50,
        per_company_limit: int = 5,
    ) -> list[JobListing]:
        import random
        results: list[JobListing] = []
        seen_urls: set[str] = set()

        # Shuffle so every run samples different companies when quota fills up
        companies = list(self.target_companies)
        random.shuffle(companies)

        for company in companies:
            if len(results) >= max_results:
                break

            name = company.get("name", "Unknown")
            added_from_company = 0
            try:
                jobs: list[JobListing] = []
                if "ashby" in company:
                    jobs = self._fetch_ashby(company["ashby"], name)
                elif "greenhouse" in company:
                    jobs = self._fetch_greenhouse(company["greenhouse"], name)
                elif "lever" in company:
                    jobs = self._fetch_lever(company["lever"], name)

                # Filter by title and location; cap per company
                for job in jobs:
                    if len(results) >= max_results or added_from_company >= per_company_limit:
                        break
                    if (
                        job.unique_key not in seen_urls
                        and _title_matches(job.title, job_titles)
                        and _location_ok(job.location, locations)
                    ):
                        seen_urls.add(job.unique_key)
                        results.append(job)
                        added_from_company += 1

            except Exception as e:
                logger.debug(f"ATS fetch failed for {name}: {e}")

            # Polite delay between companies
            await asyncio.sleep(0.3)

        logger.info(f"ATS Boards: found {len(results)} matching jobs across {len(self.target_companies)} companies")
        return results

    # ── Ashby ────────────────────────────────────────────────────────────────

    def _fetch_ashby(self, slug: str, company_name: str) -> list[JobListing]:
        resp = self._session.post(
            _ASHBY_GQL,
            json={
                "operationName": "jobBoardWithTeams",
                "query": """
                    query jobBoardWithTeams($organizationHostedJobsPageName: String!) {
                        jobBoardWithTeams(
                            organizationHostedJobsPageName: $organizationHostedJobsPageName
                        ) {
                            jobPostings {
                                id title locationName workplaceType compensationTierSummary
                            }
                        }
                    }
                """,
                "variables": {"organizationHostedJobsPageName": slug},
            },
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        board = (data.get("data") or {}).get("jobBoardWithTeams") or {}
        postings = board.get("jobPostings") or []

        jobs = []
        for p in postings:
            job_id = p.get("id", "")
            title = p.get("title", "")
            location = p.get("locationName", "")
            workplace = p.get("workplaceType", "") or ""
            if "REMOTE" in workplace.upper():
                location = location or "Remote"

            url = f"https://jobs.ashbyhq.com/{slug}/{job_id}"
            jobs.append(JobListing(
                title=title,
                company=company_name,
                url=url,
                platform="ashby",
                location=location,
                apply_method="ats_native",
                has_easy_apply=False,
                salary=p.get("compensationTierSummary", ""),
                source_query=slug,
            ))
        return jobs

    # ── Greenhouse ───────────────────────────────────────────────────────────

    def _fetch_greenhouse(self, slug: str, company_name: str) -> list[JobListing]:
        url = _GH_API.format(slug=slug)
        resp = self._session.get(url, timeout=10)
        resp.raise_for_status()
        data = resp.json()

        jobs = []
        for j in data.get("jobs", []):
            location = j.get("location", {}).get("name", "")
            job_url = j.get("absolute_url", "") or f"https://boards.greenhouse.io/{slug}/jobs/{j['id']}"
            jobs.append(JobListing(
                title=j.get("title", ""),
                company=company_name,
                url=job_url,
                platform="greenhouse",
                location=location,
                apply_method="ats_native",
                has_easy_apply=False,
                source_query=slug,
            ))
        return jobs

    # ── Lever ────────────────────────────────────────────────────────────────

    def _fetch_lever(self, slug: str, company_name: str) -> list[JobListing]:
        url = _LEVER_API.format(slug=slug)
        resp = self._session.get(url, timeout=15)
        resp.raise_for_status()
        postings = resp.json()

        jobs = []
        for p in postings:
            categories = p.get("categories", {})
            location = categories.get("location", "") or categories.get("allLocations", [""])[0]
            jobs.append(JobListing(
                title=p.get("text", ""),
                company=company_name,
                url=p.get("hostedUrl", ""),
                platform="lever",
                location=location,
                description=p.get("descriptionPlain", "")[:500],
                apply_method="ats_native",
                has_easy_apply=False,
                source_query=slug,
            ))
        return jobs
