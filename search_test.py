"""
Quick search test — run this to see what jobs openclaw finds.

Usage:
  python3 search_test.py                     # LinkedIn + ATS boards
  python3 search_test.py --platform linkedin  # LinkedIn only
  python3 search_test.py --platform ats       # ATS boards only
  python3 search_test.py --platform indeed    # Indeed only
  python3 search_test.py --max 20             # Limit total results
"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)-8s %(message)s",
)
logger = logging.getLogger("search_test")


async def run(platform: str, max_results: int) -> None:
    from jobclaw.config import load_profile
    from playwright.async_api import async_playwright

    cfg = load_profile()
    sc = cfg.search_criteria
    job_titles = sc.job_titles
    locations = sc.locations
    keywords = sc.keywords_preferred

    print(f"\nSearch config:")
    print(f"  Titles   : {job_titles[:5]} ...")
    print(f"  Locations: {[l.get('city', 'remote') for l in locations]}")
    print(f"  Max      : {max_results}")
    print()

    all_jobs = []

    # ── LinkedIn ──────────────────────────────────────────────────────────────
    if platform in ("all", "linkedin"):
        from jobclaw.search.linkedin import LinkedInSearcher
        print("Searching LinkedIn...")
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                searcher = LinkedInSearcher(browser=browser)
                jobs = await searcher.search(job_titles, locations, keywords, max_results)
                all_jobs.extend(jobs)
                _print_section("LinkedIn Easy Apply", jobs)
            finally:
                await browser.close()

    # ── Indeed ────────────────────────────────────────────────────────────────
    if platform in ("all", "indeed"):
        from jobclaw.search.indeed import IndeedSearcher
        print("Searching Indeed...")
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                searcher = IndeedSearcher(browser=browser)
                jobs = await searcher.search(job_titles, locations, keywords, max_results)
                all_jobs.extend(jobs)
                _print_section("Indeed Apply", jobs)
            finally:
                await browser.close()

    # ── ATS Boards ────────────────────────────────────────────────────────────
    if platform in ("all", "ats"):
        from jobclaw.search.ats_boards import ATSBoardSearcher
        print("Searching ATS boards (Ashby / Greenhouse / Lever)...")
        searcher = ATSBoardSearcher()
        jobs = await searcher.search(job_titles, locations, keywords, max_results, per_company_limit=3)
        all_jobs.extend(jobs)
        _print_section("ATS Boards (Ashby/Greenhouse/Lever)", jobs, group_by_company=True)

    # ── Exa Discovery ─────────────────────────────────────────────────────────
    if platform in ("all", "exa"):
        from jobclaw.config import load_env
        from jobclaw.search.exa_search import ExaDiscoverySearcher, enrich_with_descriptions, enrich_ashby_descriptions
        env = load_env()
        if not env.exa_api_key:
            print("  [skip] EXA_API_KEY not set in .env")
        else:
            print("Searching via Exa neural discovery...")
            searcher = ExaDiscoverySearcher(api_key=env.exa_api_key)
            jobs = await searcher.search(job_titles, locations, keywords, max_results)
            await enrich_with_descriptions(jobs, api_key=env.exa_api_key)
            await enrich_ashby_descriptions(jobs)
            all_jobs.extend(jobs)
            _print_section("Exa Discovery", jobs, group_by_company=True)

    # ── Summary ──────────────────────────────────────────────────────────────
    print(f"\n{'='*60}")
    print(f"  TOTAL: {len(all_jobs)} jobs found")
    by_platform: dict[str, int] = {}
    for j in all_jobs:
        by_platform[j.platform] = by_platform.get(j.platform, 0) + 1
    for plat, count in sorted(by_platform.items(), key=lambda x: -x[1]):
        print(f"  {plat:<20} {count}")
    print(f"{'='*60}\n")


def _print_section(title: str, jobs: list, group_by_company: bool = False) -> None:
    print(f"\n{'─'*60}")
    print(f"  {title} — {len(jobs)} jobs")
    print(f"{'─'*60}")

    if not jobs:
        print("  (none found)")
        return

    if group_by_company:
        by_company: dict[str, list] = {}
        for j in jobs:
            by_company.setdefault(j.company, []).append(j)
        for company, cjobs in sorted(by_company.items()):
            print(f"\n  {company} ({cjobs[0].platform}):")
            for j in cjobs:
                loc = f"  [{j.location}]" if j.location else ""
                print(f"    • {j.title}{loc}")
                print(f"      {j.url}")
    else:
        for j in jobs:
            loc = f"  [{j.location}]" if j.location else ""
            print(f"  • {j.title} @ {j.company}{loc}")
            print(f"    {j.url}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Test openclaw job search")
    parser.add_argument(
        "--platform",
        choices=["all", "linkedin", "indeed", "ats", "exa"],
        default="all",
        help="Which platform to search (default: all)",
    )
    parser.add_argument(
        "--max",
        type=int,
        default=20,
        help="Max results per platform (default: 20)",
    )
    args = parser.parse_args()

    asyncio.run(run(args.platform, args.max))
