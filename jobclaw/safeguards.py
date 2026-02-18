"""Safety limits and go/no-go checks for JobClaw.

All checks are pure functions — they receive state and config, return a
(allowed: bool, reason: str) tuple so the orchestrator can log clearly.
"""

from .state import RunState
from .tracking import get_todays_count
from .config import JobClawConfig
from pathlib import Path


def check_daily_cap(cfg: JobClawConfig, applications_file: Path) -> tuple[bool, str]:
    """Return (True, '') if under daily cap, else (False, reason)."""
    cap = cfg.profile.application_settings.max_applications_per_day
    today = get_todays_count(applications_file)
    if today >= cap:
        return False, f"Daily cap reached: {today}/{cap} applications today"
    return True, ""


def check_failure_threshold(state: RunState, max_consecutive: int = 5) -> tuple[bool, str]:
    """Halt if too many consecutive failures (likely something is broken)."""
    n = state.consecutive_failures
    if n >= max_consecutive:
        return False, f"Too many consecutive failures ({n}) — manual review needed"
    return True, ""


def check_score_floor(score: float, min_score: float) -> tuple[bool, str]:
    """Return True if job meets the minimum match score."""
    if score < min_score:
        return False, f"Score {score:.2f} below minimum {min_score:.2f}"
    return True, ""


def check_red_flags(red_flags: list[str]) -> tuple[bool, str]:
    """Skip job if scorer flagged hard blockers."""
    if red_flags:
        return False, f"Red flags: {'; '.join(red_flags)}"
    return True, ""


def remaining_slots(cfg: JobClawConfig, applications_file: Path) -> int:
    """How many more applications can be submitted today."""
    cap = cfg.profile.application_settings.max_applications_per_day
    today = get_todays_count(applications_file)
    return max(0, cap - today)
