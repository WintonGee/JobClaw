"""Configuration loader for JobClaw."""

import json
import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from pydantic import BaseModel, Field


class LocationConfig(BaseModel):
    city: Optional[str] = None
    state: Optional[str] = None
    radius_miles: Optional[int] = None
    preferred: Optional[bool] = None
    remote: Optional[bool] = None


class SalaryConfig(BaseModel):
    minimum: int
    currency: str = "USD"
    period: str = "annual"


class PersonalConfig(BaseModel):
    full_name: str
    email: str
    phone: str
    location: dict
    linkedin_url: Optional[str] = None
    portfolio_url: Optional[str] = None
    github_url: Optional[str] = None


class WorkAuthConfig(BaseModel):
    authorized_to_work_us: bool = True
    requires_visa_sponsorship: bool = False
    has_security_clearance: bool = False
    willing_to_relocate: bool = False
    open_to_remote: bool = True


class NotificationsConfig(BaseModel):
    discord_webhook: str = ""
    notify_on_apply: bool = True
    notify_on_skip_needs_input: bool = True
    include_skipped_job_links: bool = True


class ApplicationSettings(BaseModel):
    platforms: list[str] = []
    max_applications_per_day: int = 50
    min_match_score: float = 0.60
    auto_apply: bool = True
    require_manual_confirmation: bool = False
    save_application_logs: bool = True
    skip_company_portals: bool = True
    agentmail_inbox: str = ""  # AgentMail address used in application forms (e.g. winton@jobclaw.agentmail.to)
    notifications: NotificationsConfig = NotificationsConfig()


class SearchCriteria(BaseModel):
    job_titles: list[str] = []
    keywords_preferred: list[str] = []
    keywords_excluded: list[str] = []
    locations: list[dict] = []
    experience_levels: list[str] = []
    skip_if: dict = {}
    company_blacklist: list[str] = []


class ResumeTailoring(BaseModel):
    strategy: str = "hybrid"
    format: str = "clean_minimal_ats"
    max_pages: int = 1
    approach: dict[str, str] = {}


class ScreeningAnswers(BaseModel):
    why_leave_current_job: str = ""
    expected_start_date: str = ""
    salary_expectations: str = ""
    availability_for_interview: str = ""
    what_interests_you: str = ""
    years_of_experience: str = ""
    work_authorization: str = ""
    willing_to_relocate: str = ""


class TrackingConfig(BaseModel):
    applications_file: str = "applications.csv"
    skipped_jobs_file: str = "skipped_jobs.csv"


class ExperienceConfig(BaseModel):
    years_total: int = 0
    current_title: str = ""
    current_company: str = ""
    industry: str = ""
    specializations: list[str] = []
    work_history: list[dict] = []
    projects: list[dict] = []


class EducationConfig(BaseModel):
    degrees: list[dict] = []


class SkillsConfig(BaseModel):
    programming_languages: list[str] = []
    frameworks: list[str] = []
    infrastructure: list[str] = []
    ai_tools: list[str] = []
    certifications: list[str] = []
    soft_skills: list[str] = []


class ProfileConfig(BaseModel):
    personal: PersonalConfig
    work_authorization: WorkAuthConfig = WorkAuthConfig()
    experience: ExperienceConfig = ExperienceConfig()
    education: EducationConfig = EducationConfig()
    skills: SkillsConfig = SkillsConfig()
    preferences: dict = {}
    documents: dict = {}
    application_settings: ApplicationSettings = ApplicationSettings()
    screening_answers: ScreeningAnswers = ScreeningAnswers()


class JobClawConfig(BaseModel):
    profile: ProfileConfig
    search_criteria: SearchCriteria = SearchCriteria()
    resume_tailoring: ResumeTailoring = ResumeTailoring()
    tracking: TrackingConfig = TrackingConfig()


class EnvConfig(BaseModel):
    discord_webhook_url: str = ""
    anthropic_api_key: str = ""
    agentmail_api_key: str = ""
    exa_api_key: str = ""


def load_env(project_root: Optional[Path] = None) -> EnvConfig:
    """Load environment variables from .env file."""
    if project_root is None:
        project_root = Path(__file__).parent.parent

    env_path = project_root / ".env"
    load_dotenv(env_path)

    return EnvConfig(
        discord_webhook_url=os.getenv("DISCORD_WEBHOOK_URL", ""),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        agentmail_api_key=os.getenv("AGENTMAIL_API_KEY", ""),
        exa_api_key=os.getenv("EXA_API_KEY", ""),
    )


def load_profile(profile_path: Optional[Path] = None) -> JobClawConfig:
    """Load and validate the profile.json configuration."""
    if profile_path is None:
        profile_path = Path(__file__).parent.parent / "profile.json"

    with open(profile_path) as f:
        data = json.load(f)

    return JobClawConfig(**data)


def get_config(project_root: Optional[Path] = None) -> tuple[JobClawConfig, EnvConfig]:
    """Load both profile config and env config."""
    if project_root is None:
        project_root = Path(__file__).parent.parent

    profile = load_profile(project_root / "profile.json")
    env = load_env(project_root)
    return profile, env
