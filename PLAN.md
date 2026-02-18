# JobClaw Implementation Plan

Automated job application engine: discovers jobs across platforms, scores them with LLM matching, tailors resumes per strategy, fills and submits applications, and tracks everything via CSV + Discord notifications.

## Cost Estimate (Claude 3.5 Haiku)

| Metric | Cost |
|--------|------|
| Per application (scoring + tailoring + screening Qs) | ~$0.009 |
| 50 apps/day | ~$0.45/day |
| Monthly (50/day) | ~$14/month |
| Requirement | `ANTHROPIC_API_KEY` in `.env` |

---

## Project Structure

```
JobClaw/
├── .env                          # DISCORD_WEBHOOK_URL, ANTHROPIC_API_KEY
├── .gitignore                    # Excludes secrets, csvs, generated files, __pycache__, .sessions, dry_runs
├── requirements.txt              # playwright, beautifulsoup4, python-dotenv, tenacity, reportlab, anthropic, pydantic
├── profile.json                  # Full candidate profile, search criteria, tailoring strategies, screening answers
├── Winton_Gee_Resume.pdf         # Source resume (serif font, single column, red rule separators)
├── applications.csv              # Logged successful applications (date, company, role, platform, url, score, resume, status, notes)
├── skipped_jobs.csv              # Logged skipped jobs (date, company, role, platform, url, reason)
├── run_state.json                # Persistent run state (seen jobs, daily counts, last run timestamp)
├── run.py                        # CLI entry point (--dry-run, --live, --max N, --platform X, --search-only)
├── PLAN.md                       # This file
│
├── jobclaw/
│   ├── __init__.py
│   ├── config.py                 # Pydantic config loader (profile.json + .env)
│   ├── notifications.py          # Discord webhook notifications (embeds with color coding)
│   ├── tracking.py               # CSV read/write, dedup check, daily count
│   ├── state.py                  # Persistent run state across sessions
│   ├── safeguards.py             # Daily limits, error thresholds, API cost caps
│   ├── orchestrator.py           # Main pipeline: search → score → tailor → apply → log → notify
│   │
│   ├── search/                   # Job discovery across platforms
│   │   ├── __init__.py
│   │   ├── base.py               # JobListing dataclass, BaseSearcher ABC, user-agent rotation, rate limiting
│   │   ├── linkedin.py           # LinkedIn public search (Easy Apply filter via f_AL=true)
│   │   ├── indeed.py             # Indeed search (Easily Apply filter via sc param, last 14 days)
│   │   ├── glassdoor.py          # Glassdoor search (easy apply detection in card text)
│   │   ├── ziprecruiter.py       # ZipRecruiter search (1-click apply / quick apply detection)
│   │   ├── wellfound.py          # Wellfound startup jobs (native apply assumed)
│   │   ├── ats_boards.py         # Ashby/Greenhouse/Lever via Google dorks (site:jobs.ashbyhq.com, etc.)
│   │   ├── web_search.py         # General Google fallback (excludes main job boards)
│   │   └── orchestrator.py       # Runs all searchers concurrently, deduplicates by URL, filters applied
│   │
│   ├── matching/                 # LLM-based job scoring
│   │   ├── __init__.py
│   │   ├── prompts.py            # System + user prompts for Claude Haiku scoring
│   │   └── scorer.py             # JobScorer class, MatchResult dataclass, batch scoring
│   │
│   ├── resume/                   # Resume tailoring + PDF generation
│   │   ├── __init__.py
│   │   ├── templates.py          # Layout constants (fonts, sizes, margins, section/work ordering per strategy)
│   │   ├── tailor.py             # ResumeTailor: reorders sections/bullets per strategy
│   │   └── pdf_generator.py      # ResumeGenerator: ATS-friendly PDF with 3-pass fit-to-page
│   │
│   └── apply/                    # Application submission
│       ├── __init__.py
│       ├── base.py               # BaseApplier ABC, ApplicationResult dataclass
│       ├── linkedin.py           # LinkedIn Easy Apply (multi-step modal, resume upload, screening Qs)
│       ├── indeed.py             # Indeed Apply flow
│       ├── ats_apply.py          # Ashby/Greenhouse/Lever native form filling
│       ├── question_answerer.py  # Pattern matching + LLM fallback for screening questions
│       └── session_manager.py    # Persistent Playwright browser context with saved cookies
│
├── generated_resumes/            # Output: Winton_Gee_Resume_{company}_{strategy}.pdf
├── dry_runs/                     # Screenshots from dry-run mode
└── .sessions/                    # Persistent browser cookies (user logs in once)
```

---

## Phase 1: Foundation — COMPLETED

**Goal:** Install packages, build the config loader, Discord notifier, and CSV logger. Every later phase depends on this.

### Files Created

#### `requirements.txt`
Seven core dependencies:
- `playwright>=1.40.0` — browser automation for scraping and form filling
- `beautifulsoup4>=4.12.0` — HTML parsing for Google dork results (ATS boards, web search)
- `python-dotenv>=1.0.0` — loads `.env` secrets (Discord webhook, Anthropic API key)
- `tenacity>=8.2.0` — retry with exponential backoff for application submission
- `reportlab>=4.0.0` — PDF generation for tailored resumes
- `anthropic>=0.40.0` — Claude API client for job scoring and question answering
- `pydantic>=2.5.0` — schema validation for `profile.json`

#### `jobclaw/__init__.py`
Package marker.

#### `jobclaw/config.py` — Configuration Loader
**13 Pydantic models** that validate `profile.json` structure:

| Model | Key Fields |
|-------|-----------|
| `PersonalConfig` | full_name, email, phone, location (dict), linkedin_url, portfolio_url, github_url |
| `WorkAuthConfig` | authorized_to_work_us, requires_visa_sponsorship, has_security_clearance, willing_to_relocate, open_to_remote |
| `ExperienceConfig` | years_total, current_title, current_company, specializations, work_history (list of dicts with title/company/location/dates/highlights), projects (list of dicts with name/tech/url/highlights) |
| `EducationConfig` | degrees (list of dicts with degree/field/university/dates) |
| `SkillsConfig` | programming_languages, frameworks, infrastructure, ai_tools, certifications, soft_skills |
| `ApplicationSettings` | platforms (9 total), max_applications_per_day (50), min_match_score (0.60), auto_apply, skip_company_portals, notifications (nested NotificationsConfig) |
| `ScreeningAnswers` | 8 pre-filled answers: why_leave, start_date, salary, availability, interests, years_exp, work_auth, relocate |
| `SearchCriteria` | job_titles (10 titles), keywords_preferred (9 keywords), locations (SF + Menlo Park + remote), experience_levels, skip_if rules, company_blacklist |
| `ResumeTailoring` | strategy ("hybrid"), format ("clean_minimal_ats"), max_pages (1), approach (dict mapping 5 strategies to descriptions) |
| `TrackingConfig` | applications_file path, skipped_jobs_file path |
| `ProfileConfig` | Wraps personal + work_auth + experience + education + skills + preferences + documents + application_settings + screening_answers |
| `JobClawConfig` | Root: profile + search_criteria + resume_tailoring + tracking |
| `EnvConfig` | discord_webhook_url, anthropic_api_key |

**3 loader functions:**
- `load_env(project_root)` — loads `.env` via python-dotenv, returns `EnvConfig`
- `load_profile(profile_path)` — loads `profile.json`, validates via Pydantic, returns `JobClawConfig`
- `get_config(project_root)` — convenience: returns `(JobClawConfig, EnvConfig)` tuple

#### `jobclaw/notifications.py` — Discord Notifications
**5 functions**, all using Discord webhook embeds with `User-Agent: JobClaw/1.0`:

| Function | Embed Color | Purpose |
|----------|-------------|---------|
| `send_discord(webhook_url, embed, content)` | — | Low-level: POST JSON to webhook, returns True/False |
| `notify_applied(webhook_url, company, role, platform, job_url, match_score, strategy)` | Green `#2ECC71` | Fields: Platform, Match Score (%), Resume Strategy |
| `notify_skipped(webhook_url, company, role, job_url, reason)` | Orange `#F39C12` | Fields: Reason |
| `notify_error(webhook_url, company, role, job_url, error)` | Red `#E74C3C` | Fields: Error (truncated to 1024 chars) |
| `notify_daily_summary(webhook_url, applied, skipped, errors, top_matches)` | Blue `#3498DB` | Description: counts + top 5 matches with links and scores |

All embeds include UTC timestamp and "JobClaw Auto-Apply" footer.

#### `jobclaw/tracking.py` — CSV Application Tracking
**CSV schemas:**

`applications.csv` columns: `date, company, role, platform, job_url, match_score, resume_version, status, notes`

`skipped_jobs.csv` columns: `date, company, role, platform, job_url, skip_reason`

**6 functions:**

| Function | Purpose |
|----------|---------|
| `log_application(file, company, role, platform, url, score, resume_version, status, notes)` | Appends row to applications.csv with UTC timestamp |
| `log_skipped(file, company, role, platform, url, reason)` | Appends row to skipped_jobs.csv with UTC timestamp |
| `is_already_applied(file, url)` | Returns True if normalized URL exists in applications.csv |
| `get_applied_urls(file)` | Returns `set[str]` of all normalized applied URLs (used by search orchestrator) |
| `get_todays_count(file)` | Counts applications with today's date prefix |
| `_normalize_url(url)` | Strips whitespace, trailing `/`, query params (`?...`), lowercases — used for all URL comparison |

### Verification Results
1. `pip install -r requirements.txt` — all 7 packages installed successfully
2. `load_profile()` loads all fields from `profile.json` — name, email, min_match_score (0.60), 9 platforms, 10 job titles, 5 tailoring strategies
3. `load_env()` loads `DISCORD_WEBHOOK_URL` from `.env` (Anthropic key not yet set)
4. `send_discord()` sent a test embed — appeared in Discord channel
5. CSV round-trip: logged 2 applications, 1 skip; `is_already_applied()` returns True for logged URLs, False for new; URL normalization handles trailing slashes and query params; `get_todays_count()` returns 2

---

## Phase 2: Job Search Engine — COMPLETED

**Goal:** Find real jobs across all configured platforms. Returns structured `JobListing` objects with detected `apply_method`.

### Files Created

#### `jobclaw/search/base.py` — Base Classes

**`JobListing` dataclass** — standardized job representation across all platforms:

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `title` | str | required | Job title |
| `company` | str | required | Company name |
| `url` | str | required | Job posting URL |
| `platform` | str | required | Source platform (linkedin, indeed, glassdoor, etc.) |
| `description` | str | `""` | Job description text |
| `location` | str | `""` | Location string |
| `apply_method` | str | `"unknown"` | One of: `easy_apply`, `indeed_apply`, `ats_native`, `company_portal`, `unknown` |
| `has_easy_apply` | bool | `False` | Whether Easy Apply / 1-click apply is available |
| `salary` | str | `""` | Salary info if available |
| `date_posted` | str | `""` | Posting date |
| `source_query` | str | `""` | Which search query found this job |
| `unique_key` | property | — | URL with query params stripped, trailing slash removed, lowercased — used for dedup |

**`BaseSearcher` ABC** — interface all platform searchers implement:
- Constructor takes `browser: Optional[Browser]`
- Abstract `async search(job_titles, locations, keywords, max_results=25) -> list[JobListing]`
- `async _rate_limit(min=3.0, max=5.0)` — random delay between page loads
- `_random_user_agent()` — rotates across 5 user agents (Chrome/Safari/Firefox on macOS/Windows/Linux)
- `async _new_page()` — creates browser context with random UA, 1280x800 viewport
- `_detect_apply_method(url, page_text)` — determines apply method from URL domain + page content

**5 user agent strings** in `USER_AGENTS` list for rotation.

#### `jobclaw/search/linkedin.py` — LinkedIn Searcher
- **URL pattern:** `https://www.linkedin.com/jobs/search/?keywords={title}&location={location}&f_AL=true&position=1&pageNum=0`
- **`f_AL=true`** filter means only Easy Apply jobs are returned
- Loops through `job_titles[:3]` x `locations[:2]` (max 6 queries)
- Scrolls page 3 times (1s between) to lazy-load more cards
- Parses cards via CSS selectors: `div.base-card`, `li.result-card`, `div.job-search-card`, or `[data-entity-urn*='jobPosting']`
- Extracts: title (`h3`), company (`h4`), link (`a[href*='/jobs/view/']`), location (`span.job-search-card__location`)
- Cleans URLs: adds `https://www.linkedin.com` prefix if relative, strips query params
- All results have `apply_method="easy_apply"` due to `f_AL=true` filter
- Deduplicates within searcher by `unique_key`

#### `jobclaw/search/indeed.py` — Indeed Searcher
- **URL pattern:** `https://www.indeed.com/jobs?q={title}&l={location}&sc=0kf%3Aattr(DSQF7)%3B&fromage=14&sort=date`
- **`sc=0kf%3Aattr(DSQF7)%3B`** filters for "Easily apply" jobs
- **`fromage=14`** limits to last 14 days
- Loops through `job_titles[:3]` x `locations[:2]`
- Parses cards: `div.job_seen_beacon`, `td.resultContent`, or `div[data-jk]`
- Gets job key (`data-jk` attribute) to construct URL: `https://www.indeed.com/viewjob?jk={jk}`
- Checks card text for "easily apply" badge
- `apply_method="indeed_apply"` if badge found, else `"company_portal"`

#### `jobclaw/search/glassdoor.py` — Glassdoor Searcher
- **URL pattern:** `https://www.glassdoor.com/Job/jobs.htm?sc.keyword={title}&locT=C&locKeyword={location}`
- Loops through `job_titles[:2]` x `locations[:2]`
- Waits 3s (longer than others for JS rendering)
- Parses cards: `li.JobsList_jobListItem__*`, `li[data-test='jobListing']`, `article.job-listing`
- Checks card text for "easy apply"
- `apply_method="easy_apply"` or `"company_portal"`

#### `jobclaw/search/ziprecruiter.py` — ZipRecruiter Searcher
- **URL pattern:** `https://www.ziprecruiter.com/jobs-search?search={title}&location={location}&days=14`
- Loops through `job_titles[:2]` x `locations[:2]`
- Parses cards: `article.job_result`, `div.job_result_two_pane`
- Checks for "1-click apply" or "quick apply" in card text
- `apply_method="easy_apply"` or `"company_portal"`

#### `jobclaw/search/wellfound.py` — Wellfound (AngelList) Searcher
- **URL pattern:** `https://wellfound.com/role/r/{title-slug}`
- Loops through `job_titles[:2]` only (no location filtering — Wellfound is global)
- Scrolls 2 times (1.5s between) to load more
- All results assume `apply_method="easy_apply"` (Wellfound has native apply)

#### `jobclaw/search/ats_boards.py` — ATS Board Searcher (Ashby, Greenhouse, Lever)
Uses Google dorks to find jobs on ATS platforms:

| ATS | Google Dork |
|-----|-------------|
| Ashby | `site:jobs.ashbyhq.com "{title}"` |
| Greenhouse | `site:boards.greenhouse.io "{title}"` |
| Lever | `site:jobs.lever.co "{title}"` |

- Google search URL: `https://www.google.com/search?q={dork}&num=20`
- Longer rate limit: 4-7s between Google requests
- Parses with BeautifulSoup: `div.g`, `div[data-sokoban-container]`
- Validates URLs with `_is_ats_url()` (checks domain matches ATS)
- Extracts company from URL path segment (e.g., `jobs.ashbyhq.com/acme-corp` → "Acme Corp")
- All results have `apply_method="ats_native"`

#### `jobclaw/search/web_search.py` — Web Search Fallback
- Google query: `"{title}" "{location}" "apply" OR "careers" -site:linkedin.com -site:indeed.com -site:glassdoor.com -site:ziprecruiter.com`
- Excludes the 4 main job boards already searched
- Longer rate limit: 4-7s
- Parses with BeautifulSoup
- Extracts company name from domain (strips www/jobs/careers prefixes)
- Uses `_detect_apply_method()` to determine apply type from URL

#### `jobclaw/search/orchestrator.py` — Search Coordinator

**`PLATFORM_SEARCHERS` dict** maps 9 platform names to searcher classes:
- `linkedin` → `LinkedInSearcher`
- `indeed` → `IndeedSearcher`
- `glassdoor` → `GlassdoorSearcher`
- `ziprecruiter` → `ZipRecruiterSearcher`
- `wellfound` → `WellfoundSearcher`
- `ashby`, `greenhouse`, `lever` → `ATSBoardSearcher` (single instance handles all three)
- `general_web` → `WebSearcher`

**`run_search()` pipeline:**
1. Load already-applied URLs via `get_applied_urls(applications_file)`
2. Launch headless Chromium via Playwright
3. Build searcher instances — deduplicates `ATSBoardSearcher` (only one instance even if ashby+greenhouse+lever all configured)
4. Run all searchers **concurrently** via `asyncio.gather(*tasks, return_exceptions=True)`
5. Collect results, log any exceptions (don't break pipeline)
6. Close browser
7. **Deduplicate** via `_deduplicate()`: keyed by `unique_key`, keeps version with longer description
8. **Filter out** already-applied URLs
9. **Optionally filter out** `company_portal` jobs (if `skip_company_portals=True`)
10. Log: `"{N} total → {M} unique → {K} after filters"`
11. Return `list[JobListing]`

### Verification Results
1. `playwright install chromium` — installed Chromium headless shell (91.1 MiB)
2. LinkedIn searcher returned **10 real jobs** for "Software Engineer" in "San Francisco" — including Notion, Stripe, Giga, Fieldguide, Twitch — all with `apply_method="easy_apply"`
3. Indeed searcher returned **2 jobs** — GM (company_portal) and Connecticut Controls (indeed_apply) — apply method detection working
4. Full orchestrator with LinkedIn + Indeed: **12 total → 12 unique → 12 after filters** (no overlap between platforms). Company portal detection: 1 portal, 11 easy apply
5. Company portal jobs correctly identified (GM's external redirect detected)

---

## Phase 3: Job Matching — COMPLETED

**Goal:** Score each job against Winton's profile using Claude Haiku. Returns match score, reasoning, and recommended resume tailoring strategy.

### Files Created

#### `jobclaw/matching/prompts.py` — Scoring Prompts

**`SCORING_SYSTEM_PROMPT`** — instructs the LLM on scoring philosophy:
- Focus on **transferable skills**, not rigid title matching
- Full Stack Engineer is a strong match for Backend or Frontend roles
- Startup/0-to-1 experience is relevant for startup roles
- AI training data experience is relevant to AI/ML roles
- Weight recent experience more heavily
- Consider growth trajectory

**Score scale:**
| Range | Meaning |
|-------|---------|
| 0.90–1.00 | Perfect match — exact skills, level, domain |
| 0.75–0.89 | Strong match — most key skills, minor gaps |
| 0.60–0.74 | Good match — solid foundation, some gaps |
| 0.40–0.59 | Weak match — significant gaps |
| 0.00–0.39 | Poor match — fundamentally different |

**Red flags (auto-skip):**
- Requires 10+ years experience
- Requires security clearance
- Requires credentials candidate lacks (MD, JD, CPA)
- Senior/Staff/Principal requiring 8+ years
- Zero technology overlap (pure COBOL, mainframe-only)

**`SCORING_USER_PROMPT`** — template filled with:
- Candidate profile (name, title, company, years, specializations, all skills, work history, projects, education)
- Job posting (title, company, location, platform, description truncated to 3000 chars)
- Instructs **exact JSON response format**:
```json
{
  "score": 0.0-1.0,
  "key_matches": ["match1", "match2", "match3"],
  "gaps": ["gap1", "gap2"],
  "red_flags": ["flag" or empty],
  "tailoring_strategy": "backend_infra|fullstack_frontend|ai_ml|startup|general",
  "reasoning": "1-2 sentence explanation"
}
```

**3 format helpers:** `format_work_history()`, `format_projects()`, `format_education()` — convert profile dicts to readable markdown for the prompt.

#### `jobclaw/matching/scorer.py` — LLM Scorer

**`MatchResult` dataclass:**

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `score` | float | required | 0.0–1.0 match score |
| `key_matches` | list[str] | `[]` | Skills/experience matches |
| `gaps` | list[str] | `[]` | Missing skills/experience |
| `red_flags` | list[str] | `[]` | Auto-skip triggers |
| `tailoring_strategy` | str | `"general"` | One of 5 strategies |
| `reasoning` | str | `""` | 1-2 sentence explanation |
| `should_skip` | property | — | True if any red_flags |
| `is_above_threshold` | property | — | True if score >= 0.60 |

**`JobScorer` class:**
- Constructor: takes `api_key` (str) and `config` (JobClawConfig), creates `anthropic.Anthropic` client
- **Model:** `claude-3-5-haiku-latest` (cost-optimized: ~$0.09/day at 50 jobs)
- **Max tokens:** 500

**`score_job(title, company, description, location, platform) -> MatchResult`:**
1. If no description, uses fallback: `"Job posting for {title} at {company}"`
2. Formats SCORING_USER_PROMPT with all candidate + job data
3. Calls Claude Haiku API
4. Strips markdown wrapping (``` fences) if present
5. Parses JSON response
6. Returns `MatchResult` with all fields
7. **Error handling:** JSON parse errors or API errors → returns `MatchResult(score=0.5, reasoning="error message")`

**`score_batch(jobs: list[dict]) -> list[tuple[dict, MatchResult]]`:**
- Iterates through jobs, calls `score_job()` for each
- Logs each result: `"Scored {title} @ {company}: {score} [{strategy}]"`
- Returns list of `(job_dict, MatchResult)` tuples

### Verification
Skipped live API test (no `ANTHROPIC_API_KEY` in `.env` yet). Code is complete and ready to test once key is added. The scorer handles:
- Empty descriptions (fallback text)
- Markdown-wrapped JSON responses
- API errors (graceful degradation to score=0.5)

---

## Phase 4: Resume Tailoring + PDF Generation — COMPLETED

**Goal:** Generate tailored 1-page ATS-friendly PDF resumes per job, using the strategy selected by the scorer.

### Files Created

#### `jobclaw/resume/templates.py` — Layout Constants

**Page setup:** Letter (8.5" x 11"), 0.65" left/right margins, 0.5" top/bottom margins, ~7.2" content width.

**Fonts:** Times Roman family (ATS-friendly, no custom fonts):
- `Times-Roman` (body text), `Times-Bold` (headers, labels), `Times-Italic` (company names, degrees), `Times-BoldItalic`

**Font sizes:** Name 18pt, contact 9.5pt, section headers 13pt, body text 10pt across all content types.

**Spacing:** 13pt line spacing, 8pt before section headers, 3pt after header rules, 6pt between job entries, 18pt bullet indent, 10pt bullet hang.

**Colors:** Black text, blue links (`#1155CC`), red horizontal rules (`#CC0000`, 1pt thickness).

**Section ordering per strategy:**

| Strategy | Section Order |
|----------|--------------|
| `backend_infra` | Work Experience → Technical Skills → Projects → Education |
| `fullstack_frontend` | Work Experience → Projects → Technical Skills → Education |
| `ai_ml` | Work Experience → Technical Skills → Projects → Education |
| `startup` | Work Experience → Projects → Technical Skills → Education |
| `general` | Work Experience → Projects → Technical Skills → Education |

**Work history ordering per strategy** (indices: 0=Mercor, 1=CoChat, 2=Ricoh, 3=Tribot):

| Strategy | Lead With | Order |
|----------|-----------|-------|
| `backend_infra` | Ricoh (AWS Lambda, Python, 150M+ data points) | Ricoh → Mercor → Tribot → CoChat |
| `fullstack_frontend` | CoChat (TypeScript/React MVP) | CoChat → Mercor → Ricoh → Tribot |
| `ai_ml` | Mercor (AI training data, frontier labs) | Mercor → CoChat → Ricoh → Tribot |
| `startup` | CoChat (Founder, 0-to-1, team of 3) | CoChat → Mercor → Ricoh → Tribot |
| `general` | Mercor (most recent) | Mercor → CoChat → Ricoh → Tribot |

#### `jobclaw/resume/tailor.py` — Resume Tailoring Logic

**`TailoredResume` dataclass:**

| Field | Type | Description |
|-------|------|-------------|
| `strategy` | str | Which of the 5 strategies |
| `section_order` | list[str] | Sections in render order |
| `work_history` | list[dict] | Reordered work entries |
| `projects` | list[dict] | Reordered project entries |
| `skills_lines` | list[dict] | `[{label, value}]` for skills section |
| `education` | list[dict] | Education entries (unchanged) |
| `target_company` | str | Target company name |
| `target_role` | str | Target role title |
| `keyword_highlights` | list[str] | Keywords extracted from job description |

**`ResumeTailor.tailor(strategy, target_company, target_role, job_description) -> TailoredResume`:**
1. Looks up section order from `SECTION_ORDERS[strategy]`
2. Looks up work history indices from `WORK_ORDER[strategy]` and reorders
3. Reorders projects via `_order_projects(strategy)`:
   - `fullstack_frontend`: Paper Invoice (React Native) first
   - `backend_infra`: Games Ad Free (Cloudflare/infra) first
   - Others: original order
4. Builds skills section via `_build_skills(strategy)`:
   - `ai_ml`: AI & Infrastructure leads, then Languages & Frameworks
   - Others: Languages & Frameworks leads, then AI & Infrastructure
   - All include: AI Workflow line + Certifications line
5. Extracts keywords from job description (30+ tech terms checked)
6. Returns `TailoredResume`

#### `jobclaw/resume/pdf_generator.py` — PDF Generation

**`ResumeGenerator.generate(tailored, output_path) -> Path`:**

**Three-pass fit-to-page approach:**
1. **Pass 1:** Normal font scale (1.0x) — try to fit everything
2. **Pass 2:** If overflow, shrink all fonts to 90% (0.9x)
3. **Pass 3:** If still overflow, trim bullets (keep first 2 per job, first 1 per project) and render at 90%

**Drawing methods (match existing resume's visual style):**

| Method | What It Draws |
|--------|--------------|
| `_draw_header()` | Centered name (18pt bold) + contact line with bullet separators (9.5pt) |
| `_draw_section_header(title)` | ALL CAPS title (13pt bold) + red horizontal rule extending to right margin |
| `_draw_work_experience(work_history)` | For each job: title+dates (bold, left/right aligned), company+location (italic, left/right), bullet highlights |
| `_draw_projects(projects)` | For each project: "Name \| Tech" (bold) + URL (blue, right-aligned), bullet highlights |
| `_draw_skills(skills_lines)` | For each skill: "Label:" (bold) + value (regular), with wrapped continuation lines indented past the label |
| `_draw_education(education)` | For each degree: university+dates (bold, left/right), "Degree, Field" (italic) |
| `_draw_bullet(text)` | Bullet character (•) at indent + wrapped body text |
| `_draw_wrapped_text(...)` | Word-wrapping with configurable width and first-line offset |
| `_draw_skills_wrapped(...)` | Word-wrapping for skills where continuation lines align with value start |

**Output filename pattern:** `Winton_Gee_Resume_{company}_{strategy}.pdf`

### Verification Results
1. Generated 5 resumes (one per strategy) — all render without errors
2. All fit on exactly 1 page (no font shrinking or bullet trimming needed for current content)
3. Section reordering verified:
   - `backend_infra`: Ricoh leads work, Technical Skills before Projects
   - `fullstack_frontend`: CoChat leads work, Projects before Technical Skills, Paper Invoice leads projects
   - `startup`: CoChat (Founder) leads work, Projects before Technical Skills
   - `ai_ml`: Mercor leads work, Technical Skills before Projects
   - `general`: Default order (Mercor first)
4. Text wraps correctly, red rules render, blue links render
5. PDF text extracts cleanly (copy-paste test) — ATS-compatible

---

## Phase 5: Application Submission — COMPLETED

**Goal:** Fill forms and submit applications via LinkedIn Easy Apply, Indeed Apply, and ATS native forms. Supports dry-run mode (fill forms + screenshot, don't submit).

### Files Created So Far

#### `jobclaw/apply/base.py` — Base Classes

**`ApplicationResult` dataclass:**

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `success` | bool | required | Whether application was submitted |
| `job_url` | str | required | Job posting URL |
| `company` | str | required | Company name |
| `role` | str | required | Job title |
| `platform` | str | required | Platform name |
| `status` | str | `"unknown"` | `applied`, `dry_run`, `skipped`, `error` |
| `error` | str | `""` | Error message if failed |
| `screenshot_path` | str | `""` | Path to dry-run screenshot |
| `questions_answered` | list[dict] | `[]` | `[{question, answer}]` for screening Qs |
| `notes` | str | `""` | Additional notes |

**`BaseApplier` ABC:**
- Constructor: `context` (BrowserContext), `resume_path` (Path), `profile` (dict), `screening_answers` (dict), `dry_run` (bool, default True)
- Abstract: `async apply(job_url, company, role) -> ApplicationResult`
- Helper: `async _screenshot(page, label) -> str` — saves to `dry_runs/{platform}_{label}.png`

### Files Still Needed

#### `jobclaw/apply/session_manager.py` — Persistent Browser Sessions
- Creates/loads persistent Playwright browser context with saved cookies
- Stores session data in `.sessions/` directory
- User logs into LinkedIn/Indeed once manually, cookies persist across runs
- Provides `get_context(platform)` to get authenticated browser context

#### `jobclaw/apply/question_answerer.py` — Screening Question Answerer
Pattern-matching for common questions using `screening_answers` from profile.json:

| Pattern | Answer Source |
|---------|--------------|
| "work authorization", "authorized to work" | `screening_answers.work_authorization` |
| "years of experience", "how many years" | `screening_answers.years_of_experience` |
| "salary", "compensation", "pay" | `screening_answers.salary_expectations` |
| "willing to relocate" | `screening_answers.willing_to_relocate` |
| "start date", "when can you start" | `screening_answers.expected_start_date` |
| "why are you", "reason for leaving" | `screening_answers.why_leave_current_job` |
| "what interests you", "why this company" | `screening_answers.what_interests_you` |

- LLM fallback (Claude Haiku) for unrecognized questions
- Discord alert for low-confidence answers (notify user for manual review)

#### `jobclaw/apply/linkedin.py` — LinkedIn Easy Apply
- Opens job URL in authenticated browser context
- Clicks "Easy Apply" button
- Handles multi-step modal:
  - Step 1: Contact info (pre-filled from profile)
  - Step 2: Resume upload (selects tailored PDF via file input)
  - Step 3+: Screening questions (handled by question_answerer)
  - Final: Review + Submit (or screenshot if dry-run)
- Detects redirect to company portal → skips + logs
- Returns `ApplicationResult`

#### `jobclaw/apply/indeed.py` — Indeed Apply
- Opens job URL in authenticated browser context
- Clicks "Apply now" button
- Handles Indeed's apply flow:
  - Resume upload
  - Contact info verification
  - Screening questions
  - Review + Submit (or screenshot if dry-run)
- Returns `ApplicationResult`

#### `jobclaw/apply/ats_apply.py` — ATS Native Forms (Ashby, Greenhouse, Lever)
- Detects ATS platform from URL domain
- Fills standard ATS form fields:
  - Name, email, phone, LinkedIn URL, portfolio URL
  - Resume file upload
  - Cover letter (optional, skipped)
  - Custom questions via question_answerer
- Each ATS has slightly different form structure:
  - **Ashby:** `jobs.ashbyhq.com` — modern React forms
  - **Greenhouse:** `boards.greenhouse.io` — iframe-based forms
  - **Lever:** `jobs.lever.co` — standard HTML forms
- Returns `ApplicationResult`

### Key Design Decisions
- **Dry-run mode** (default): fills all form fields, takes screenshots to `dry_runs/`, but does NOT click Submit
- **Skip enforcement:** if apply flow redirects to company portal, abort immediately + log to skipped_jobs.csv
- **Retry with tenacity:** 3 attempts with exponential backoff for transient failures
- **Per-platform daily limits:** LinkedIn ~25, Indeed ~25, ATS boards uncapped
- **Screenshots:** saved to `dry_runs/` directory for manual verification before going live

### Verification Plan
1. Manual login to LinkedIn/Indeed once — cookies persist in `.sessions/`
2. Dry-run 3 LinkedIn Easy Apply jobs — forms filled, screenshots taken, NOT submitted
3. Dry-run 3 Indeed jobs — same
4. Dry-run 1 each Ashby/Greenhouse/Lever — same
5. Company portal redirect → skipped + logged to `skipped_jobs.csv`
6. Screening questions answered correctly (pattern match + LLM fallback)
7. Discord notifications fire for each application/skip/error

---

## Phase 6: Full Pipeline + Go Live — PENDING

**Goal:** Wire everything into a single orchestrator. Run end-to-end with CLI. Go live with safeguards.

### Files to Create

#### `jobclaw/state.py` — Persistent Run State
Tracks across sessions (saved to `run_state.json`):

| Field | Purpose |
|-------|---------|
| `seen_job_urls` | Set of all job URLs ever seen (prevents re-processing) |
| `daily_counts` | `{date: {applied: N, skipped: N, errors: N}}` |
| `last_run_timestamp` | ISO timestamp of last run |
| `consecutive_failures` | Counter for error threshold safeguard |

Functions: `load_state()`, `save_state()`, `record_application()`, `record_skip()`, `record_error()`, `reset_daily()`.

#### `jobclaw/safeguards.py` — Safety Limits
Prevents runaway behavior:

| Safeguard | Limit | Action |
|-----------|-------|--------|
| Daily application cap | 50/day (from profile.json) | Stop applying, log warning |
| Per-platform daily cap | LinkedIn 25, Indeed 25 | Skip platform for rest of day |
| Consecutive failure threshold | 5 failures in a row | Halt pipeline, Discord alert |
| API cost cap | $1/day | Stop LLM calls, Discord alert |
| Rate limiting | 3-5s between page loads | Already in BaseSearcher |

Functions: `check_daily_limit()`, `check_platform_limit()`, `check_failure_threshold()`, `check_cost_cap()`, `should_halt()`.

#### `jobclaw/orchestrator.py` — Main Pipeline
End-to-end flow:

```
1. Load config (profile.json + .env)
2. Load run state (run_state.json)
3. Check safeguards (daily limits, error thresholds)
4. SEARCH: run_search() across configured platforms
5. FILTER: remove already-seen, already-applied, company portals
6. SCORE: JobScorer.score_batch() via Claude Haiku
7. FILTER: remove below min_match_score (0.60), skip red-flagged
8. SORT: by match score descending
9. For each qualifying job:
   a. TAILOR: ResumeTailor.tailor() with recommended strategy
   b. GENERATE: ResumeGenerator.generate() → PDF
   c. APPLY: platform-specific applier (or dry-run screenshot)
   d. LOG: log_application() or log_skipped() to CSV
   e. NOTIFY: Discord embed (applied/skipped/error)
   f. UPDATE STATE: increment counts, record URL
   g. CHECK SAFEGUARDS: abort if limits hit
10. Save run state
11. Send daily summary notification
```

#### `run.py` — CLI Entry Point
Command-line interface with argparse:

| Flag | Description |
|------|-------------|
| `--dry-run` | Fill forms + screenshot, don't submit (default) |
| `--live` | Actually submit applications |
| `--max N` | Maximum number of applications this run |
| `--platform X` | Only use specified platform (linkedin, indeed, etc.) |
| `--search-only` | Run search + scoring only, no applications |
| `--resume-only` | Generate resumes for top matches, no applications |

### Verification Plan
1. `python3 run.py --dry-run --max 5` — full pipeline: 5 jobs found, scored, tailored, form-filled, CSVs updated, Discord notified
2. Re-run same command — same 5 jobs NOT re-processed (dedup via run_state.json + applications.csv)
3. `skipped_jobs.csv` has entries for company portal redirects + low-score jobs with URLs
4. `python3 run.py --live --max 3 --platform indeed` — 3 real applications submitted, confirmed in Indeed dashboard
5. Scale test: `--live --max 50` with safeguard monitoring
6. Daily summary notification in Discord with stats (applied, skipped, errors, top matches)

---

## Implementation Status

| Phase | Status | Key Deliverables |
|-------|--------|-----------------|
| 1. Foundation | **COMPLETED** | requirements.txt, config.py, notifications.py, tracking.py |
| 2. Job Search | **COMPLETED** | 7 platform searchers + orchestrator, tested with real jobs |
| 3. Job Matching | **COMPLETED** | Claude Haiku scorer + prompts (awaiting API key for live test) |
| 4. Resume Tailoring | **COMPLETED** | 5-strategy tailor + PDF generator, verified all 5 render correctly |
| 5. Application Submit | **COMPLETED** | session_manager.py, question_answerer.py, linkedin.py, indeed.py, ats_apply.py — dry-run + live modes |
| 5b. AgentMail Integration | **COMPLETED** | email_monitor.py — polls inbox, classifies replies, updates CSV status, Discord notifications |
| 6. Full Pipeline | **PENDING** | orchestrator.py, state.py, safeguards.py, run.py |

## Environment Setup Required

1. Add `ANTHROPIC_API_KEY=sk-ant-...` to `.env` (for Phase 3 scoring)
2. Add `AGENTMAIL_API_KEY=...` to `.env` (for email monitoring)
3. Add `agentmail_inbox` to `profile.json` under `application_settings` (e.g. `"openclaw@agentmail.to"`)
4. Run `pip install -r requirements.txt`
3. Run `playwright install chromium`
4. First run: manually log into LinkedIn + Indeed in the Playwright browser to save session cookies
