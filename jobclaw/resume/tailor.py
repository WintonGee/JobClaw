"""Resume tailoring — reorder sections and bullets per strategy."""

import logging
from dataclasses import dataclass, field
from typing import Optional

from ..config import JobClawConfig

logger = logging.getLogger(__name__)


@dataclass
class TailoredResume:
    """A resume with sections reordered and bullets prioritized for a specific job."""
    strategy: str
    section_order: list[str]
    work_history: list[dict]
    projects: list[dict]
    skills_lines: list[dict]  # [{"label": "Languages & Frameworks", "value": "..."}]
    education: list[dict]
    # Metadata
    target_company: str = ""
    target_role: str = ""
    keyword_highlights: list[str] = field(default_factory=list)


class ResumeTailor:
    """Reorder resume sections and bullets based on tailoring strategy."""

    def __init__(self, config: JobClawConfig):
        self.config = config
        self.profile = config.profile

    def tailor(
        self,
        strategy: str,
        target_company: str = "",
        target_role: str = "",
        job_description: str = "",
    ) -> TailoredResume:
        """Create a tailored resume for a given strategy and job."""
        from .templates import SECTION_ORDERS, WORK_ORDER

        section_order = SECTION_ORDERS.get(strategy, SECTION_ORDERS["general"])
        work_indices = WORK_ORDER.get(strategy, WORK_ORDER["general"])

        # Reorder work history
        all_work = self.profile.experience.work_history
        work_history = []
        for idx in work_indices:
            if idx < len(all_work):
                work_history.append(dict(all_work[idx]))

        # Reorder projects based on strategy
        projects = self._order_projects(strategy)

        # Build skills lines with strategy-appropriate ordering
        skills_lines = self._build_skills(strategy)

        # Education stays the same
        education = [dict(d) for d in self.profile.education.degrees]

        # Extract keywords from job description for potential bullet emphasis
        keywords = self._extract_keywords(job_description) if job_description else []

        return TailoredResume(
            strategy=strategy,
            section_order=section_order,
            work_history=work_history,
            projects=projects,
            skills_lines=skills_lines,
            education=education,
            target_company=target_company,
            target_role=target_role,
            keyword_highlights=keywords,
        )

    def _order_projects(self, strategy: str) -> list[dict]:
        """Order projects based on strategy relevance."""
        projects = [dict(p) for p in self.profile.experience.projects]
        if strategy == "fullstack_frontend":
            # Paper Invoice (React Native) first
            projects.sort(key=lambda p: 0 if "React" in p.get("tech", "") else 1)
        elif strategy == "backend_infra":
            # TypeScript/Cloudflare project first (more infra)
            projects.sort(key=lambda p: 0 if "Cloudflare" in p.get("tech", "") else 1)
        return projects

    def _build_skills(self, strategy: str) -> list[dict]:
        """Build skills section with strategy-appropriate ordering."""
        skills = self.profile.skills

        if strategy == "ai_ml":
            return [
                {"label": "AI & Infrastructure", "value": ", ".join(skills.ai_tools + skills.infrastructure)},
                {"label": "Languages & Frameworks", "value": ", ".join(skills.programming_languages + skills.frameworks)},
                {"label": "AI Workflow", "value": "Expert in Claude Code, Cursor, Antigravity, and LLM-assisted development patterns"},
                {"label": "Certifications", "value": ", ".join(skills.certifications)},
            ]
        elif strategy == "backend_infra":
            return [
                {"label": "Languages & Frameworks", "value": ", ".join(skills.programming_languages + skills.frameworks)},
                {"label": "AI & Infrastructure", "value": ", ".join(skills.ai_tools) + ", " + ", ".join(skills.infrastructure)},
                {"label": "AI Workflow", "value": "Expert in Claude Code, Cursor, Antigravity, and LLM-assisted development patterns"},
                {"label": "Certifications", "value": ", ".join(skills.certifications)},
            ]
        else:
            # Default / fullstack / startup
            return [
                {"label": "Languages & Frameworks", "value": ", ".join(skills.programming_languages + skills.frameworks)},
                {"label": "AI & Infrastructure", "value": ", ".join(skills.ai_tools) + ", " + ", ".join(skills.infrastructure)},
                {"label": "AI Workflow", "value": "Expert in Claude Code, Cursor, Antigravity, and LLM-assisted development patterns"},
                {"label": "Certifications", "value": ", ".join(skills.certifications)},
            ]

    def _extract_keywords(self, job_description: str) -> list[str]:
        """Extract relevant keywords from job description for emphasis."""
        if not job_description:
            return []

        # Common tech keywords to look for
        tech_keywords = [
            "python", "typescript", "javascript", "react", "node", "aws",
            "lambda", "dynamodb", "postgresql", "supabase", "docker",
            "kubernetes", "ci/cd", "api", "rest", "graphql", "microservices",
            "machine learning", "ai", "llm", "data pipeline", "sql",
            "java", "agile", "scrum", "startup", "full-stack", "fullstack",
            "backend", "frontend", "mobile", "ios", "react native",
        ]

        desc_lower = job_description.lower()
        return [kw for kw in tech_keywords if kw in desc_lower]
