"""Base classes for application submission."""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from playwright.async_api import BrowserContext

logger = logging.getLogger(__name__)


@dataclass
class ApplicationResult:
    """Result of an application attempt."""
    success: bool
    job_url: str
    company: str
    role: str
    platform: str
    status: str = "unknown"  # applied, dry_run, skipped, error
    error: str = ""
    screenshot_path: str = ""
    questions_answered: list[dict] = field(default_factory=list)
    notes: str = ""


class BaseApplier(ABC):
    """Abstract base for platform-specific application submission."""

    platform_name: str = "unknown"

    def __init__(
        self,
        context: BrowserContext,
        resume_path: Path,
        profile: dict,
        screening_answers: dict,
        dry_run: bool = True,
    ):
        self.context = context
        self.resume_path = resume_path
        self.profile = profile
        self.screening_answers = screening_answers
        self.dry_run = dry_run

    @property
    def _apply_email(self) -> str:
        """Email to type into application forms.

        Uses agentmail_inbox if configured so recruiter replies are agent-readable.
        Falls back to personal email so nothing is ever blank.
        """
        settings = self.profile.get("application_settings", {})
        agentmail = settings.get("agentmail_inbox", "") if isinstance(settings, dict) else getattr(settings, "agentmail_inbox", "")
        if agentmail:
            return agentmail
        personal = self.profile.get("personal", {})
        if isinstance(personal, dict):
            return personal.get("email", "")
        return getattr(personal, "email", "")

    @abstractmethod
    async def apply(
        self,
        job_url: str,
        company: str,
        role: str,
    ) -> ApplicationResult:
        """Submit an application. Returns ApplicationResult."""
        ...

    async def _screenshot(self, page, label: str) -> str:
        """Take a screenshot for dry-run verification."""
        dry_runs_dir = Path("dry_runs")
        dry_runs_dir.mkdir(exist_ok=True)

        safe_label = "".join(c if c.isalnum() or c in "-_" else "_" for c in label)
        path = dry_runs_dir / f"{self.platform_name}_{safe_label}.png"
        await page.screenshot(path=str(path), full_page=False)
        logger.info(f"Screenshot saved: {path}")
        return str(path)
