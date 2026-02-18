#!/usr/bin/env python3
"""JobClaw CLI entry point.

Usage:
  python run.py                     # dry-run, all platforms
  python run.py --live              # real applications
  python run.py --search-only       # find + score jobs, don't apply
  python run.py --platform linkedin # single platform
  python run.py --platform ats      # ATS boards only (Ashby/Greenhouse/Lever)
  python run.py --platform exa      # Exa neural discovery only
  python run.py --max 10            # cap results per platform
  python run.py --dashboard         # start the web dashboard
"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path


def _setup_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt="%H:%M:%S",
    )
    # Quiet noisy third-party loggers
    for name in ("playwright", "urllib3", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


async def _run(args: argparse.Namespace) -> int:
    from jobclaw.config import get_config
    from jobclaw.tracking import init_db
    from jobclaw.orchestrator import run_pipeline

    cfg, env = get_config()
    db_path = Path("jobclaw.db")
    init_db(db_path)

    # Resolve platforms
    if args.platform == "all" or args.platform is None:
        platforms = None  # orchestrator uses profile default
    elif args.platform == "ats":
        platforms = ["ashby", "greenhouse", "lever"]
    elif args.platform == "exa":
        platforms = ["exa_ats"]
    else:
        platforms = [args.platform]

    print(f"\n{'='*55}")
    print(f"  JobClaw  {'[DRY RUN]' if not args.live else '[LIVE]'}")
    print(f"  Platforms : {platforms or 'profile default'}")
    print(f"  Max/plat  : {args.max}")
    print(f"  Search-only: {args.search_only}")
    print(f"{'='*55}\n")

    summary = await run_pipeline(
        cfg=cfg,
        env=env,
        dry_run=not args.live,
        platforms=platforms,
        max_per_platform=args.max,
        search_only=args.search_only,
        db_path=db_path,
    )

    print(f"\n{'='*55}")
    if summary.get("stopped"):
        print(f"  STOPPED: {summary['stopped']}")
    else:
        print(f"  Searched : {summary.get('searched', 0)} jobs found")
        print(f"  Applied  : {summary.get('applied', 0)}")
        print(f"  Skipped  : {summary.get('skipped', 0)}")
        if summary.get("total_today") is not None:
            print(f"  Total today: {summary['total_today']} / {cfg.profile.application_settings.max_applications_per_day}")
    print(f"{'='*55}\n")

    return 0


def _run_dashboard(host: str, port: int) -> None:
    try:
        import uvicorn
    except ImportError:
        print("uvicorn not installed. Run: pip install uvicorn")
        sys.exit(1)

    print(f"\n  Dashboard: http://{host}:{port}")
    print("  Press Ctrl+C to stop\n")
    uvicorn.run("dashboard:app", host=host, port=port, reload=False, log_level="warning")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="JobClaw — automated job application engine",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Submit real applications (default: dry-run only)",
    )
    parser.add_argument(
        "--search-only",
        action="store_true",
        help="Find and score jobs without applying",
    )
    parser.add_argument(
        "--platform",
        choices=["all", "linkedin", "indeed", "ats", "exa"],
        default="all",
        help="Platform(s) to search (default: all)",
    )
    parser.add_argument(
        "--max",
        type=int,
        default=25,
        help="Max results per platform (default: 25)",
    )
    parser.add_argument(
        "--dashboard",
        action="store_true",
        help="Start the web dashboard instead of running the pipeline",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Dashboard host (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Dashboard port (default: 8000)",
    )
    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable debug logging",
    )

    args = parser.parse_args()
    _setup_logging(args.verbose)

    if args.dashboard:
        _run_dashboard(args.host, args.port)
    else:
        sys.exit(asyncio.run(_run(args)))


if __name__ == "__main__":
    main()
