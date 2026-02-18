# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Setup

```bash
pip install -r requirements.txt
playwright install chromium
```

Required `.env` variables:
```
ANTHROPIC_API_KEY=sk-ant-...
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
AGENTMAIL_API_KEY=am_us_...
```

AgentMail inbox: `winton@agentmail.to` (display name: `openclaw`). This is set in `profile.json` under `profile.application_settings.agentmail_inbox`. It is used in application form fields so recruiter replies are agent-readable, while `wintongee@gmail.com` stays on the resume PDF.

First-time browser login: manually authenticate LinkedIn/Indeed in the Playwright browser to persist session cookies in `.sessions/`.

## Running

The CLI entry point is `run.py` (not yet created — Phase 6 pending). Planned flags:
- `--dry-run` — fill forms + screenshot to `dry_runs/`, don't submit (default)
- `--live` — actually submit applications
- `--max N` — cap applications per run
- `--platform X` — limit to one platform
- `--search-only` / `--resume-only`

## Architecture

JobClaw is an automated job application pipeline: **search → score → tailor → apply → log → notify**.

### Data Flow

```
profile.json + .env
        ↓ get_config()
jobclaw/config.py (JobClawConfig, EnvConfig)
        ↓
jobclaw/search/orchestrator.py::run_search()   ← concurrent across all platforms
        ↓ list[JobListing]
jobclaw/matching/scorer.py::score_batch()      ← Claude Haiku (claude-3-5-haiku-latest)
        ↓ list[(JobListing, MatchResult)]
jobclaw/resume/tailor.py::tailor()             ← strategy-based section/bullet reordering
        ↓ TailoredResume
jobclaw/resume/pdf_generator.py::generate()   ← 3-pass fit-to-page ReportLab PDF
        ↓ Path
jobclaw/apply/{platform}.py::apply()          ← Playwright form filling
        ↓ ApplicationResult
jobclaw/tracking.py                            ← CSV logging (applications.csv, skipped_jobs.csv)
jobclaw/notifications.py                       ← Discord webhook embeds
```

### Key Configuration: `profile.json`

The root config file. All candidate data, search criteria, and behavior settings live here. Validated by 13 Pydantic models in `jobclaw/config.py`. Key sections:
- `profile.application_settings` — platform list, daily limits, `min_match_score` (0.60), `skip_company_portals`
- `search_criteria` — job titles, locations, blacklists
- `resume_tailoring.approach` — 5 strategies: `backend_infra`, `fullstack_frontend`, `ai_ml`, `startup`, `general`

### Search Layer (`jobclaw/search/`)

`BaseSearcher` ABC — all platform searchers implement `async search(...) -> list[JobListing]`. `JobListing` has a `unique_key` property (normalized URL for dedup). The orchestrator runs all searchers concurrently via `asyncio.gather`, then deduplicates by `unique_key`, filters already-applied URLs, and optionally removes `company_portal` jobs.

Platform → `apply_method` mapping:
- LinkedIn (`f_AL=true` filter) → `easy_apply`
- Indeed (`DSQF7` filter) → `indeed_apply` or `company_portal`
- Glassdoor, ZipRecruiter → `easy_apply` or `company_portal` (detected from card text)
- Ashby/Greenhouse/Lever (Google dorks) → `ats_native`
- Wellfound → `easy_apply`

### Matching Layer (`jobclaw/matching/`)

`JobScorer` calls Claude Haiku with a structured prompt. Returns `MatchResult` with `score` (0.0–1.0), `tailoring_strategy`, `key_matches`, `gaps`, and `red_flags`. Jobs with `red_flags` are auto-skipped. The `min_match_score` threshold (0.60) gates which jobs proceed to application.

### Resume Layer (`jobclaw/resume/`)

Strategy controls two things: **section order** (e.g., `backend_infra` puts Technical Skills before Projects) and **work history order** (e.g., `backend_infra` leads with Ricoh, `ai_ml` leads with Mercor). PDF is generated with ReportLab using a 3-pass approach: normal → 90% scale → 90% + trim bullets.

Output: `generated_resumes/Winton_Gee_Resume_{company}_{strategy}.pdf`

### Application Layer (`jobclaw/apply/`)

`BaseApplier` ABC — `dry_run=True` by default. Dry-run fills forms and screenshots to `dry_runs/` without submitting. `_apply_email` property returns `agentmail_inbox` if configured, else `personal.email`. Platform appliers: `linkedin.py` (Easy Apply multi-step modal), `indeed.py` (Indeed Apply flow), `ats_apply.py` (Ashby/Greenhouse/Lever, detected from URL domain). Session cookies persist in `.sessions/` via `session_manager.py` — user logs in once in non-headless mode, then all subsequent runs load saved state.

`question_answerer.py` — `QuestionAnswerer` matches screening questions via regex to `profile.json` screening_answers (confidence 0.95), with boolean heuristics (0.90) and Claude Haiku LLM fallback (0.70). `answer_radio()` maps text answers to dropdown/radio options. `QuestionAnswer.needs_review` is True when confidence < 0.60.

### AgentMail Email Monitor (`jobclaw/email_monitor.py`)

`check_for_replies(api_key, inbox_id, applications_file, webhook_url, seen_message_ids)` — lists messages in `winton@agentmail.to`, classifies each (interview_request / rejection / recruiter_reply / auto_confirm), matches to `applications.csv` rows by sender domain + subject keywords, calls `tracking.update_status()`, and sends a Discord embed. Called at the start/end of pipeline runs. `seen_message_ids` (from `run_state.json`) prevents double-processing.

### Tracking & Notifications

`jobclaw/tracking.py` — CSV append-only logs. URL normalization (strip query params, trailing slash, lowercase) used for all dedup checks.

`jobclaw/notifications.py` — Discord embeds: green=applied, orange=skipped, red=error, blue=daily summary.

## Implementation Status

| Phase | Status |
|-------|--------|
| 1. Foundation (config, tracking, notifications) | Complete |
| 2. Job Search (7 platform searchers + orchestrator) | Complete |
| 3. Job Matching (Claude Haiku scorer) | Complete |
| 4. Resume Tailoring + PDF Generation | Complete |
| 5. Application Submission | Complete — `session_manager.py`, `question_answerer.py`, `linkedin.py`, `indeed.py`, `ats_apply.py` |
| 5b. AgentMail Integration | Complete — `email_monitor.py`, `winton@agentmail.to` inbox, `_apply_email` property on `BaseApplier` |
| 6. Full Pipeline + CLI (`run.py`, `orchestrator.py`, `state.py`, `safeguards.py`) | **Next up** |
