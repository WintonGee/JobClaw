"""CSV-based application tracking for JobClaw."""

import csv
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

APPLICATIONS_HEADERS = [
    "date", "company", "role", "platform", "job_url",
    "match_score", "resume_version", "status", "notes",
]

SKIPPED_HEADERS = [
    "date", "company", "role", "platform", "job_url", "skip_reason",
]


def _ensure_file(path: Path, headers: list[str]) -> None:
    """Create CSV file with headers if it doesn't exist or is empty."""
    if not path.exists() or path.stat().st_size == 0:
        with open(path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(headers)


def _read_all_rows(path: Path) -> list[dict]:
    """Read all rows from a CSV file."""
    if not path.exists():
        return []
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        return list(reader)


def log_application(
    applications_file: Path,
    company: str,
    role: str,
    platform: str,
    job_url: str,
    match_score: float,
    resume_version: str,
    status: str = "applied",
    notes: str = "",
) -> None:
    """Log a successful application to the CSV."""
    _ensure_file(applications_file, APPLICATIONS_HEADERS)
    with open(applications_file, "a", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            company,
            role,
            platform,
            job_url,
            f"{match_score:.2f}",
            resume_version,
            status,
            notes,
        ])
    logger.info(f"Logged application: {role} @ {company}")


def log_skipped(
    skipped_file: Path,
    company: str,
    role: str,
    platform: str,
    job_url: str,
    skip_reason: str,
) -> None:
    """Log a skipped job to the CSV."""
    _ensure_file(skipped_file, SKIPPED_HEADERS)
    with open(skipped_file, "a", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
            company,
            role,
            platform,
            job_url,
            skip_reason,
        ])
    logger.info(f"Logged skipped: {role} @ {company} ({skip_reason})")


def is_already_applied(applications_file: Path, job_url: str) -> bool:
    """Check if a job URL has already been applied to."""
    if not applications_file.exists():
        return False

    normalized = _normalize_url(job_url)
    rows = _read_all_rows(applications_file)
    return any(_normalize_url(row.get("job_url", "")) == normalized for row in rows)


def get_applied_urls(applications_file: Path) -> set[str]:
    """Get all applied job URLs for dedup."""
    if not applications_file.exists():
        return set()
    rows = _read_all_rows(applications_file)
    return {_normalize_url(row.get("job_url", "")) for row in rows if row.get("job_url")}


def get_todays_count(applications_file: Path) -> int:
    """Get the number of applications submitted today."""
    if not applications_file.exists():
        return 0

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    rows = _read_all_rows(applications_file)
    return sum(1 for row in rows if row.get("date", "").startswith(today))


def _normalize_url(url: str) -> str:
    """Normalize a URL for comparison (strip trailing slash, query params, etc.)."""
    url = url.strip().rstrip("/")
    if "?" in url:
        url = url.split("?")[0]
    return url.lower()
