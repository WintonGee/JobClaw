"""Prompts for LLM-based job matching."""

SCORING_SYSTEM_PROMPT = """\
You are a job matching expert. You evaluate how well a candidate's background matches a job posting.

IMPORTANT scoring guidelines:
- Focus on TRANSFERABLE SKILLS, not exact title matches
- A "Full Stack Engineer" can be a great fit for "Backend Engineer" or "Frontend Engineer"
- Startup experience (0-to-1 building) is highly relevant for startup roles
- AI training data experience is relevant to AI/ML roles
- Weight recent experience more heavily than older experience
- Consider the candidate's GROWTH TRAJECTORY, not just current title

Score meaning:
- 0.90-1.00: Perfect match — exact skills, experience level, and domain
- 0.75-0.89: Strong match — most key skills present, minor gaps easily bridged
- 0.60-0.74: Good match — solid foundation, some skill gaps but transferable experience
- 0.40-0.59: Weak match — significant gaps, would need substantial ramp-up
- 0.00-0.39: Poor match — fundamentally different skillset or requirements

Red flags (auto-skip if present):
- Requires 10+ years of experience
- Requires security clearance
- Requires specific credentials the candidate lacks (MD, JD, CPA, etc.)
- Senior/Staff/Principal level requiring 8+ years
- Technologies with zero overlap (e.g., pure COBOL, mainframe-only)
"""

SCORING_USER_PROMPT = """\
## Candidate Profile
Name: {name}
Current Role: {current_title} at {current_company}
Years of Experience: {years_experience}
Specializations: {specializations}

### Skills
Languages: {languages}
Frameworks: {frameworks}
Infrastructure: {infrastructure}
AI Tools: {ai_tools}

### Work History
{work_history}

### Projects
{projects}

### Education
{education}

---

## Job Posting
Title: {job_title}
Company: {job_company}
Location: {job_location}
Platform: {job_platform}

Description:
{job_description}

---

## Instructions
Evaluate the match and respond in EXACTLY this JSON format (no markdown, no extra text):
{{
  "score": <float 0.0-1.0>,
  "key_matches": ["<skill/experience match 1>", "<match 2>", "<match 3>"],
  "gaps": ["<gap 1>", "<gap 2>"],
  "red_flags": ["<flag>" or empty list],
  "tailoring_strategy": "<one of: backend_infra, fullstack_frontend, ai_ml, startup, general>",
  "reasoning": "<1-2 sentence explanation>"
}}
"""


def format_work_history(work_history: list[dict]) -> str:
    """Format work history for the prompt."""
    lines = []
    for job in work_history:
        lines.append(f"**{job.get('title', '')}** at {job.get('company', '')} ({job.get('dates', '')})")
        for h in job.get("highlights", []):
            lines.append(f"  - {h}")
        lines.append("")
    return "\n".join(lines)


def format_projects(projects: list[dict]) -> str:
    """Format projects for the prompt."""
    lines = []
    for p in projects:
        tech = p.get("tech", "")
        lines.append(f"**{p.get('name', '')}** ({tech})")
        for h in p.get("highlights", []):
            lines.append(f"  - {h}")
        lines.append("")
    return "\n".join(lines)


def format_education(degrees: list[dict]) -> str:
    """Format education for the prompt."""
    lines = []
    for d in degrees:
        lines.append(f"{d.get('degree', '')} in {d.get('field', '')} — {d.get('university', '')} ({d.get('dates', '')})")
    return "\n".join(lines)
