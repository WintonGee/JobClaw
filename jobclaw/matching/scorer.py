"""LLM-based job scoring using Claude Haiku."""

import json
import logging
from dataclasses import dataclass, field
from typing import Optional

import anthropic

from ..config import JobClawConfig
from .prompts import (
    SCORING_SYSTEM_PROMPT,
    SCORING_USER_PROMPT,
    format_work_history,
    format_projects,
    format_education,
)

logger = logging.getLogger(__name__)


@dataclass
class MatchResult:
    """Result of scoring a job against the candidate profile."""
    score: float
    key_matches: list[str] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    red_flags: list[str] = field(default_factory=list)
    tailoring_strategy: str = "general"
    reasoning: str = ""

    @property
    def should_skip(self) -> bool:
        return len(self.red_flags) > 0

    @property
    def is_above_threshold(self) -> bool:
        return self.score >= 0.60


class JobScorer:
    """Score jobs against candidate profile using Claude Haiku."""

    def __init__(self, api_key: str, config: JobClawConfig):
        self.client = anthropic.Anthropic(api_key=api_key)
        self.config = config
        self.profile = config.profile

    def score_job(
        self,
        job_title: str,
        job_company: str,
        job_description: str,
        job_location: str = "",
        job_platform: str = "",
    ) -> MatchResult:
        """Score a single job posting against the candidate profile."""
        if not job_description:
            # Minimal description — use just title/company
            job_description = f"Job posting for {job_title} at {job_company}"

        prompt = SCORING_USER_PROMPT.format(
            name=self.profile.personal.full_name,
            current_title=self.profile.experience.current_title,
            current_company=self.profile.experience.current_company,
            years_experience=self.profile.experience.years_total,
            specializations=", ".join(self.profile.experience.specializations),
            languages=", ".join(self.profile.skills.programming_languages),
            frameworks=", ".join(self.profile.skills.frameworks),
            infrastructure=", ".join(self.profile.skills.infrastructure),
            ai_tools=", ".join(self.profile.skills.ai_tools),
            work_history=format_work_history(self.profile.experience.work_history),
            projects=format_projects(self.profile.experience.projects),
            education=format_education(self.profile.education.degrees),
            job_title=job_title,
            job_company=job_company,
            job_location=job_location,
            job_platform=job_platform,
            job_description=job_description[:3000],  # Truncate long descriptions
        )

        try:
            response = self.client.messages.create(
                model="claude-3-5-haiku-latest",
                max_tokens=500,
                system=SCORING_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": prompt}],
            )

            text = response.content[0].text.strip()

            # Parse JSON response
            # Handle potential markdown wrapping
            if text.startswith("```"):
                text = text.split("```")[1]
                if text.startswith("json"):
                    text = text[4:]
                text = text.strip()

            data = json.loads(text)

            return MatchResult(
                score=float(data.get("score", 0.0)),
                key_matches=data.get("key_matches", []),
                gaps=data.get("gaps", []),
                red_flags=data.get("red_flags", []),
                tailoring_strategy=data.get("tailoring_strategy", "general"),
                reasoning=data.get("reasoning", ""),
            )

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse LLM response for {job_title} @ {job_company}: {e}")
            logger.debug(f"Raw response: {text}")
            return MatchResult(score=0.5, reasoning="Failed to parse LLM response")
        except anthropic.APIError as e:
            logger.error(f"Anthropic API error: {e}")
            return MatchResult(score=0.5, reasoning=f"API error: {e}")

    def score_batch(
        self,
        jobs: list[dict],
    ) -> list[tuple[dict, MatchResult]]:
        """
        Score a batch of jobs. Each job dict should have:
        title, company, description, location (optional), platform (optional).

        Returns list of (job_dict, MatchResult) tuples.
        """
        results = []
        for job in jobs:
            result = self.score_job(
                job_title=job.get("title", ""),
                job_company=job.get("company", ""),
                job_description=job.get("description", ""),
                job_location=job.get("location", ""),
                job_platform=job.get("platform", ""),
            )
            results.append((job, result))
            logger.info(
                f"Scored {job.get('title', '?')} @ {job.get('company', '?')}: "
                f"{result.score:.2f} [{result.tailoring_strategy}]"
            )
        return results
