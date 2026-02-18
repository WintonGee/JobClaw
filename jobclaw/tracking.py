"""SQLite-based application tracking for JobClaw."""

import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_DEFAULT_DB = Path(__file__).parent.parent / "jobclaw.db"


@contextmanager
def _db(db_path: Path):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: Optional[Path] = None) -> None:
    """Create tables if they don't exist. Safe to call on every startup."""
    path = db_path or _DEFAULT_DB
    with _db(path) as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS applications (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                date            TEXT NOT NULL,
                company         TEXT NOT NULL,
                role            TEXT NOT NULL,
                platform        TEXT NOT NULL,
                job_url         TEXT NOT NULL,
                match_score     REAL DEFAULT 0.0,
                resume_version  TEXT DEFAULT '',
                status          TEXT DEFAULT 'applied',
                notes           TEXT DEFAULT ''
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_applications_url
                ON applications(job_url);

            CREATE TABLE IF NOT EXISTS skipped_jobs (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                date        TEXT NOT NULL,
                company     TEXT NOT NULL,
                role        TEXT NOT NULL,
                platform    TEXT NOT NULL,
                job_url     TEXT NOT NULL,
                skip_reason TEXT DEFAULT ''
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_skipped_url
                ON skipped_jobs(job_url);
        """)


def log_application(
    applications_file: Path,  # kept for interface compatibility (used as db path hint)
    company: str,
    role: str,
    platform: str,
    job_url: str,
    match_score: float,
    resume_version: str,
    status: str = "applied",
    notes: str = "",
    db_path: Optional[Path] = None,
) -> None:
    """Log a successful application to the database."""
    path = db_path or _resolve_db(applications_file)
    init_db(path)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    url = _normalize_url(job_url)
    with _db(path) as conn:
        conn.execute(
            """
            INSERT INTO applications (date, company, role, platform, job_url,
                                      match_score, resume_version, status, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_url) DO UPDATE SET
                status = excluded.status,
                notes  = excluded.notes
            """,
            (now, company, role, platform, url,
             round(match_score, 4), resume_version, status, notes),
        )
    logger.info(f"Logged application: {role} @ {company}")


def log_skipped(
    skipped_file: Path,
    company: str,
    role: str,
    platform: str,
    job_url: str,
    skip_reason: str,
    db_path: Optional[Path] = None,
) -> None:
    """Log a skipped job to the database."""
    path = db_path or _resolve_db(skipped_file)
    init_db(path)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    url = _normalize_url(job_url)
    with _db(path) as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO skipped_jobs
                (date, company, role, platform, job_url, skip_reason)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (now, company, role, platform, url, skip_reason),
        )
    logger.info(f"Logged skipped: {role} @ {company} ({skip_reason})")


def is_already_applied(applications_file: Path, job_url: str, db_path: Optional[Path] = None) -> bool:
    """Check if a job URL has already been applied to."""
    path = db_path or _resolve_db(applications_file)
    if not path.exists():
        return False
    url = _normalize_url(job_url)
    with _db(path) as conn:
        row = conn.execute(
            "SELECT 1 FROM applications WHERE job_url = ?", (url,)
        ).fetchone()
    return row is not None


def get_applied_urls(applications_file: Path, db_path: Optional[Path] = None) -> set[str]:
    """Get all applied job URLs for dedup."""
    path = db_path or _resolve_db(applications_file)
    if not path.exists():
        return set()
    with _db(path) as conn:
        rows = conn.execute("SELECT job_url FROM applications").fetchall()
    return {row["job_url"] for row in rows}


def get_todays_count(applications_file: Path, db_path: Optional[Path] = None) -> int:
    """Get the number of applications submitted today."""
    path = db_path or _resolve_db(applications_file)
    if not path.exists():
        return 0
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with _db(path) as conn:
        row = conn.execute(
            "SELECT COUNT(*) as n FROM applications WHERE date LIKE ?",
            (f"{today}%",),
        ).fetchone()
    return row["n"] if row else 0


def update_status(
    applications_file: Path,
    job_url: str,
    new_status: str,
    notes: str = "",
    db_path: Optional[Path] = None,
) -> bool:
    """Update the status of an existing application. Returns True if found."""
    path = db_path or _resolve_db(applications_file)
    if not path.exists():
        return False
    url = _normalize_url(job_url)
    with _db(path) as conn:
        if notes:
            conn.execute(
                """
                UPDATE applications
                SET status = ?,
                    notes  = CASE WHEN notes = '' THEN ? ELSE notes || '; ' || ? END
                WHERE job_url = ?
                """,
                (new_status, notes, notes, url),
            )
        else:
            conn.execute(
                "UPDATE applications SET status = ? WHERE job_url = ?",
                (new_status, url),
            )
        updated = conn.execute("SELECT changes()").fetchone()[0] > 0
    if updated:
        logger.info(f"Updated status for {job_url}: {new_status}")
    return updated


def get_all_applications(db_path: Optional[Path] = None) -> list[dict]:
    """Return all applications as dicts, newest first. Used by dashboard."""
    path = db_path or _DEFAULT_DB
    if not path.exists():
        return []
    with _db(path) as conn:
        rows = conn.execute(
            "SELECT * FROM applications ORDER BY date DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def get_all_skipped(db_path: Optional[Path] = None) -> list[dict]:
    """Return all skipped jobs as dicts, newest first. Used by dashboard."""
    path = db_path or _DEFAULT_DB
    if not path.exists():
        return []
    with _db(path) as conn:
        rows = conn.execute(
            "SELECT * FROM skipped_jobs ORDER BY date DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def get_stats(db_path: Optional[Path] = None) -> dict:
    """Aggregate stats for the dashboard."""
    path = db_path or _DEFAULT_DB
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    empty = {
        "total_applied": 0, "today_applied": 0, "total_skipped": 0,
        "interviews": 0, "rejections": 0, "avg_score": 0.0,
        "top_platforms": [], "status_breakdown": {},
    }
    if not path.exists():
        return empty

    with _db(path) as conn:
        total = conn.execute("SELECT COUNT(*) as n FROM applications").fetchone()["n"]
        today_n = conn.execute(
            "SELECT COUNT(*) as n FROM applications WHERE date LIKE ?", (f"{today}%",)
        ).fetchone()["n"]
        skipped = conn.execute("SELECT COUNT(*) as n FROM skipped_jobs").fetchone()["n"]
        interviews = conn.execute(
            "SELECT COUNT(*) as n FROM applications WHERE status LIKE '%interview%'"
        ).fetchone()["n"]
        rejections = conn.execute(
            "SELECT COUNT(*) as n FROM applications WHERE status LIKE '%reject%'"
        ).fetchone()["n"]
        avg = conn.execute(
            "SELECT AVG(match_score) as a FROM applications"
        ).fetchone()["a"] or 0.0
        platforms = conn.execute(
            """SELECT platform, COUNT(*) as n FROM applications
               GROUP BY platform ORDER BY n DESC LIMIT 5"""
        ).fetchall()
        statuses = conn.execute(
            "SELECT status, COUNT(*) as n FROM applications GROUP BY status"
        ).fetchall()

    return {
        "total_applied": total,
        "today_applied": today_n,
        "total_skipped": skipped,
        "interviews": interviews,
        "rejections": rejections,
        "avg_score": round(avg, 2),
        "top_platforms": [{"platform": r["platform"], "count": r["n"]} for r in platforms],
        "status_breakdown": {r["status"]: r["n"] for r in statuses},
    }


# ── helpers ───────────────────────────────────────────────────────────────────

def _normalize_url(url: str) -> str:
    url = url.strip().rstrip("/")
    if "?" in url:
        url = url.split("?")[0]
    return url.lower()


def _resolve_db(csv_path: Path) -> Path:
    """Derive SQLite db path from the legacy CSV path argument (sibling file)."""
    return csv_path.parent / "jobclaw.db"
