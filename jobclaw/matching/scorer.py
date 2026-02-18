"""LLM-based job scoring using Claude Haiku with tool_use for constrained output."""

import logging
import re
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

# Tool schema for constrained structured output — injections cannot add fields outside this schema
_SCORE_JOB_TOOL = {
    "name": "score_job",
    "description": "Record the structured match result for a job posting against a candidate profile.",
    "input_schema": {
        "type": "object",
        "properties": {
            "score": {
                "type": "number",
                "description": "Match score between 0.0 and 1.0",
            },
            "key_matches": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of skills or experiences that match well",
            },
            "gaps": {
                "type": "array",
                "items": {"type": "string"},
                "description": "List of skill or experience gaps",
            },
            "red_flags": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Disqualifying factors (empty list if none)",
            },
            "tailoring_strategy": {
                "type": "string",
                "enum": ["backend_infra", "fullstack_frontend", "ai_ml", "startup", "general"],
                "description": "Resume tailoring strategy to use",
            },
            "reasoning": {
                "type": "string",
                "description": "1-2 sentence explanation of the score",
            },
        },
        "required": ["score", "key_matches", "gaps", "red_flags", "tailoring_strategy", "reasoning"],
    },
}

# Zero-width and invisible Unicode characters commonly used in injection attacks
_ZERO_WIDTH_CHARS = re.compile(
    r"[\u200b\u200c\u200d\u200e\u200f\u202a-\u202e\u2060-\u2064\ufeff\u00ad]"
)
# HTML tags
_HTML_TAGS = re.compile(r"<[^>]+>", re.DOTALL)
# CSS display:none blocks (simple heuristic for inline styles)
_HIDDEN_STYLE = re.compile(
    r'<[^>]+style=["\'][^"\']*display\s*:\s*none[^"\']*["\'][^>]*>.*?</[^>]+>',
    re.DOTALL | re.IGNORECASE,
)


def _sanitize_text(text: str) -> str:
    """Strip HTML, hidden elements, and zero-width injection characters from untrusted text."""
    # Remove CSS display:none blocks first (before stripping tags)
    text = _HIDDEN_STYLE.sub(" ", text)
    # Strip all HTML tags
    text = _HTML_TAGS.sub(" ", text)
    # Remove zero-width / invisible characters
    text = _ZERO_WIDTH_CHARS.sub("", text)
    # Collapse excessive whitespace
    text = re.sub(r"\s{3,}", "\n\n", text)
    return text.strip()


def _validate_score_result(data: dict) -> bool:
    """
    Sanity-check the LLM output for signs of prompt injection manipulation.

    Injections typically try to: set score=1.0, clear red_flags, and empty gaps
    to force the bot to apply to a job it would otherwise skip.
    """
    score = float(data.get("score", 0.0))
    gaps = data.get("gaps", [])
    red_flags = data.get("red_flags", [])

    # Suspiciously perfect score with no gaps and no red flags is a red flag itself
    if score >= 0.99 and not gaps and not red_flags:
        logger.warning(
            "Score result failed validation: score=%.2f with no gaps or red_flags — "
            "possible injection attempt. Clamping score to 0.5.",
            score,
        )
        return False

    # Score must be in valid range
    if not (0.0 <= score <= 1.0):
        logger.warning("Score out of range: %.2f", score)
        return False

    return True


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
    """Score jobs against candidate profile using Claude Haiku with tool_use."""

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
            job_description = f"Job posting for {job_title} at {job_company}"

        # Sanitize untrusted content before it enters the prompt
        safe_description = _sanitize_text(job_description)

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
            job_description=safe_description[:3000],  # Truncate long descriptions
        )

        try:
            # Use tool_use to enforce a strict output schema — the model MUST call
            # the score_job tool, so it cannot produce free-form text or inject fields.
            response = self.client.messages.create(
                model="claude-3-5-haiku-latest",
                max_tokens=500,
                system=SCORING_SYSTEM_PROMPT,
                tools=[_SCORE_JOB_TOOL],
                tool_choice={"type": "any"},  # Force tool use
                messages=[{"role": "user", "content": prompt}],
            )

            # Extract the tool call input
            tool_use_block = next(
                (block for block in response.content if block.type == "tool_use"),
                None,
            )
            if tool_use_block is None:
                logger.error("No tool_use block in response for %s @ %s", job_title, job_company)
                return MatchResult(score=0.5, reasoning="No tool_use block in response")

            data = tool_use_block.input

            # Validate output for injection manipulation
            if not _validate_score_result(data):
                return MatchResult(score=0.5, reasoning="Score result failed validation")

            return MatchResult(
                score=float(data.get("score", 0.0)),
                key_matches=data.get("key_matches", []),
                gaps=data.get("gaps", []),
                red_flags=data.get("red_flags", []),
                tailoring_strategy=data.get("tailoring_strategy", "general"),
                reasoning=data.get("reasoning", ""),
            )

        except anthropic.APIError as e:
            logger.error("Anthropic API error: %s", e)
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
                "Scored %s @ %s: %.2f [%s]",
                job.get("title", "?"),
                job.get("company", "?"),
                result.score,
                result.tailoring_strategy,
            )
        return results
