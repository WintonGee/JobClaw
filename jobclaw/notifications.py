"""Discord notification system for JobClaw."""

import json
import logging
from datetime import datetime, timezone
from typing import Optional
from urllib.request import Request, urlopen
from urllib.error import URLError

logger = logging.getLogger(__name__)


def send_discord(webhook_url: str, embed: dict, content: Optional[str] = None) -> bool:
    """Send a Discord webhook message with an embed."""
    if not webhook_url:
        logger.warning("No Discord webhook URL configured, skipping notification")
        return False

    payload = {"embeds": [embed]}
    if content:
        payload["content"] = content

    data = json.dumps(payload).encode("utf-8")
    req = Request(
        webhook_url,
        data=data,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "JobClaw/1.0",
        },
        method="POST",
    )

    try:
        with urlopen(req, timeout=10) as resp:
            if resp.status in (200, 204):
                return True
            logger.warning(f"Discord webhook returned status {resp.status}")
            return False
    except URLError as e:
        logger.error(f"Discord webhook failed: {e}")
        return False


def notify_applied(
    webhook_url: str,
    company: str,
    role: str,
    platform: str,
    job_url: str,
    match_score: float,
    strategy: str,
) -> bool:
    """Send notification for a successful application."""
    embed = {
        "title": f"Applied: {role} @ {company}",
        "url": job_url,
        "color": 0x2ECC71,  # green
        "fields": [
            {"name": "Platform", "value": platform, "inline": True},
            {"name": "Match Score", "value": f"{match_score:.0%}", "inline": True},
            {"name": "Resume Strategy", "value": strategy, "inline": True},
        ],
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": "JobClaw Auto-Apply"},
    }
    return send_discord(webhook_url, embed)


def notify_skipped(
    webhook_url: str,
    company: str,
    role: str,
    job_url: str,
    reason: str,
) -> bool:
    """Send notification for a skipped job."""
    embed = {
        "title": f"Skipped: {role} @ {company}",
        "url": job_url,
        "color": 0xF39C12,  # orange
        "fields": [
            {"name": "Reason", "value": reason, "inline": False},
        ],
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": "JobClaw Auto-Apply"},
    }
    return send_discord(webhook_url, embed)


def notify_error(
    webhook_url: str,
    company: str,
    role: str,
    job_url: str,
    error: str,
) -> bool:
    """Send notification for an application error."""
    embed = {
        "title": f"Error: {role} @ {company}",
        "url": job_url,
        "color": 0xE74C3C,  # red
        "fields": [
            {"name": "Error", "value": error[:1024], "inline": False},
        ],
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": "JobClaw Auto-Apply"},
    }
    return send_discord(webhook_url, embed)


def notify_daily_summary(
    webhook_url: str,
    applied: int,
    skipped: int,
    errors: int,
    top_matches: list[dict],
) -> bool:
    """Send daily summary notification."""
    description_lines = [
        f"**Applied:** {applied}",
        f"**Skipped:** {skipped}",
        f"**Errors:** {errors}",
    ]
    if top_matches:
        description_lines.append("\n**Top Matches:**")
        for m in top_matches[:5]:
            description_lines.append(
                f"- [{m.get('role', '?')} @ {m.get('company', '?')}]({m.get('url', '')})"
                f" — {m.get('score', 0):.0%}"
            )

    embed = {
        "title": "JobClaw Daily Summary",
        "description": "\n".join(description_lines),
        "color": 0x3498DB,  # blue
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "footer": {"text": "JobClaw Auto-Apply"},
    }
    return send_discord(webhook_url, embed)
