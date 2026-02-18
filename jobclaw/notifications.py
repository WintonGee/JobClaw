"""Discord notification system for JobClaw."""

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Optional
from urllib.request import Request, urlopen
from urllib.error import URLError

logger = logging.getLogger(__name__)


def _send_discord_sync(webhook_url: str, embed: dict, content: Optional[str] = None) -> bool:
    """Send a Discord webhook message with an embed (sync, used internally)."""
    if not webhook_url:
        logger.debug("No Discord webhook URL configured, skipping notification")
        return False

    payload = {"embeds": [embed]}
    if content:
        payload["content"] = content

    data = json.dumps(payload).encode("utf-8")
    req = Request(
        webhook_url,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": "JobClaw/1.0"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=10) as resp:
            return resp.status in (200, 204)
    except URLError as e:
        logger.error(f"Discord webhook failed: {e}")
        return False


async def send_discord(webhook_url: str, embed: dict, content: Optional[str] = None) -> bool:
    """Async wrapper around the Discord webhook call."""
    return await asyncio.to_thread(_send_discord_sync, webhook_url, embed, content)


async def notify_applied(
    webhook_url: str,
    job,                   # JobListing
    match,                 # MatchResult
    dry_run: bool = False,
) -> bool:
    """Notify Discord when an application is submitted (or dry-run filed)."""
    prefix = "[DRY RUN] " if dry_run else ""
    embed = {
        "title": f"{prefix}Applied: {job.title} @ {job.company}",
        "url": job.url,
        "color": 0x95A5A6 if dry_run else 0x2ECC71,  # grey for dry, green for live
        "fields": [
            {"name": "Platform", "value": job.platform, "inline": True},
            {"name": "Match Score", "value": f"{match.score:.0%}", "inline": True},
            {"name": "Strategy", "value": match.tailoring_strategy, "inline": True},
        ],
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": "JobClaw"},
    }
    return await send_discord(webhook_url, embed)


async def notify_skipped(webhook_url: str, job, reason: str) -> bool:
    """Notify Discord when a job is skipped (only for 'needs input' skips)."""
    embed = {
        "title": f"Skipped: {job.title} @ {job.company}",
        "url": job.url,
        "color": 0xF39C12,  # orange
        "fields": [
            {"name": "Reason", "value": reason, "inline": False},
            {"name": "Platform", "value": job.platform, "inline": True},
        ],
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": "JobClaw"},
    }
    return await send_discord(webhook_url, embed)


async def notify_error(webhook_url: str, error: str, context: str = "") -> bool:
    """Notify Discord of a pipeline error."""
    embed = {
        "title": "JobClaw Error",
        "description": error[:2000],
        "color": 0xE74C3C,  # red
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": context or "JobClaw"},
    }
    return await send_discord(webhook_url, embed)


async def notify_daily_summary(
    webhook_url: str,
    applied: int,
    skipped: int,
    total_today: int,
    cap: int,
    top_jobs: list[dict],
) -> bool:
    """Send end-of-run summary to Discord."""
    lines = [
        f"**Applied this run:** {applied}",
        f"**Skipped this run:** {skipped}",
        f"**Total today:** {total_today} / {cap}",
    ]
    if top_jobs:
        lines.append("\n**Applications:**")
        for j in top_jobs[:5]:
            dry = " *(dry run)*" if j.get("dry_run") else ""
            lines.append(
                f"- [{j['role']} @ {j['company']}]({j['url']}) "
                f"— {j['score']:.0%}{dry}"
            )

    embed = {
        "title": "JobClaw Run Complete",
        "description": "\n".join(lines),
        "color": 0x3498DB,  # blue
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": "JobClaw"},
    }
    return await send_discord(webhook_url, embed)
