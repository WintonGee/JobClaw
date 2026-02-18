"""Main pipeline orchestrator for JobClaw.

Coordinates the full flow:
  search → score → filter → tailor resume → apply → log → notify
"""

import asyncio
import logging
from pathlib import Path
from typing import Optional

from playwright.async_api import async_playwright

from .config import JobClawConfig, EnvConfig
from .notifications import notify_applied, notify_skipped, notify_error, notify_daily_summary
from .tracking import (
    init_db, log_application, log_skipped, get_applied_urls, get_todays_count
)
from .state import RunState
from .safeguards import check_daily_cap, check_failure_threshold, check_score_floor, check_red_flags, remaining_slots
from .search.orchestrator import run_search
from .matching.scorer import JobScorer
from .resume.tailor import ResumeTailor
from .resume.pdf_generator import ResumeGenerator
from .apply.session_manager import SessionManager
from .apply.question_answerer import QuestionAnswerer
from .apply.linkedin import LinkedInApplier
from .apply.indeed import IndeedApplier
from .apply.ats_apply import ATSApplier

logger = logging.getLogger(__name__)

_RESUME_DIR = Path("tailored_resumes")
_DRY_RUN_DIR = Path("dry_runs")


async def run_pipeline(
    cfg: JobClawConfig,
    env: EnvConfig,
    dry_run: bool = True,
    platforms: Optional[list[str]] = None,
    max_per_platform: int = 25,
    search_only: bool = False,
    db_path: Optional[Path] = None,
) -> dict:
    """
    Execute the full job application pipeline.

    Returns a summary dict with counts for the run report.
    """
    db = db_path or Path("jobclaw.db")
    init_db(db)
    state = RunState()

    # ── pre-flight safeguards ─────────────────────────────────────────────────
    apps_file = Path(cfg.tracking.applications_file)
    skip_file = Path(cfg.tracking.skipped_jobs_file)

    ok, reason = check_daily_cap(cfg, apps_file)
    if not ok:
        logger.warning(reason)
        return {"stopped": reason, "applied": 0, "skipped": 0, "searched": 0}

    ok, reason = check_failure_threshold(state)
    if not ok:
        logger.error(reason)
        await notify_error(env.discord_webhook_url, reason)
        return {"stopped": reason, "applied": 0, "skipped": 0, "searched": 0}

    active_platforms = platforms or cfg.profile.application_settings.platforms or [
        "linkedin", "ats", "exa_ats"
    ]

    # ── search ────────────────────────────────────────────────────────────────
    sc = cfg.search_criteria
    logger.info(f"Starting search on platforms: {active_platforms}")

    jobs = await run_search(
        job_titles=sc.job_titles,
        locations=sc.locations,
        keywords=sc.keywords_preferred,
        platforms=active_platforms,
        applications_file=apps_file,
        max_results_per_platform=max_per_platform,
        skip_company_portals=cfg.profile.application_settings.skip_company_portals,
        exa_api_key=env.exa_api_key,
    )

    logger.info(f"Search found {len(jobs)} candidate jobs")

    if search_only or not jobs:
        return {"stopped": None, "applied": 0, "skipped": 0, "searched": len(jobs)}

    # ── score ─────────────────────────────────────────────────────────────────
    if not env.anthropic_api_key:
        logger.error("ANTHROPIC_API_KEY not set — cannot score jobs")
        return {"stopped": "No Anthropic API key", "applied": 0, "skipped": 0, "searched": len(jobs)}

    scorer = JobScorer(api_key=env.anthropic_api_key, config=cfg)
    min_score = cfg.profile.application_settings.min_match_score

    _RESUME_DIR.mkdir(exist_ok=True)
    _DRY_RUN_DIR.mkdir(exist_ok=True)

    tailor = ResumeTailor(cfg)
    generator = ResumeGenerator()
    session_mgr = SessionManager()

    applied_count = 0
    skipped_count = 0
    applied_summaries: list[dict] = []

    already_applied = get_applied_urls(apps_file, db_path=db)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        try:
            for job in jobs:
                # Check remaining capacity before each job
                slots = remaining_slots(cfg, apps_file)
                if slots <= 0:
                    logger.info("Daily cap reached mid-run — stopping")
                    break

                if job.unique_key in already_applied:
                    continue

                # ── score ─────────────────────────────────────────────────────
                match = scorer.score_job(
                    job_title=job.title,
                    job_company=job.company,
                    job_description=job.description,
                    job_location=job.location or "",
                    job_platform=job.platform,
                )

                # ── filter ────────────────────────────────────────────────────
                ok, reason = check_score_floor(match.score, min_score)
                if not ok:
                    log_skipped(skip_file, job.company, job.title, job.platform, job.url, reason, db_path=db)
                    skipped_count += 1
                    if cfg.profile.application_settings.notifications.notify_on_skip_needs_input:
                        await notify_skipped(env.discord_webhook_url, job, reason)
                    continue

                ok, reason = check_red_flags(match.red_flags)
                if not ok:
                    log_skipped(skip_file, job.company, job.title, job.platform, job.url, reason, db_path=db)
                    skipped_count += 1
                    continue

                # ── blacklist check ───────────────────────────────────────────
                if job.company.lower() in [c.lower() for c in sc.company_blacklist]:
                    reason = f"Company on blacklist: {job.company}"
                    log_skipped(skip_file, job.company, job.title, job.platform, job.url, reason, db_path=db)
                    skipped_count += 1
                    continue

                # ── tailor resume ─────────────────────────────────────────────
                tailored = tailor.tailor(job, match)
                resume_stem = f"{job.company.replace(' ', '_')}_{job.title.replace(' ', '_')}"
                resume_path = _RESUME_DIR / f"{resume_stem}.pdf"
                generator.generate(tailored, str(resume_path))

                # ── apply ─────────────────────────────────────────────────────
                if cfg.profile.application_settings.auto_apply:
                    result = await _apply_to_job(
                        job=job,
                        resume_path=resume_path,
                        cfg=cfg,
                        browser=browser,
                        session_mgr=session_mgr,
                        dry_run=dry_run,
                        env=env,
                    )

                    status = "dry_run" if dry_run else ("applied" if result.success else "error")
                    notes = result.error or result.notes or ""

                    log_application(
                        apps_file,
                        company=job.company,
                        role=job.title,
                        platform=job.platform,
                        job_url=job.url,
                        match_score=match.score,
                        resume_version=resume_stem,
                        status=status,
                        notes=notes,
                        db_path=db,
                    )
                    already_applied.add(job.unique_key)

                    if result.success or dry_run:
                        applied_count += 1
                        applied_summaries.append({
                            "company": job.company,
                            "role": job.title,
                            "platform": job.platform,
                            "score": match.score,
                            "url": job.url,
                            "dry_run": dry_run,
                        })
                        if cfg.profile.application_settings.notifications.notify_on_apply:
                            await notify_applied(env.discord_webhook_url, job, match, dry_run=dry_run)

                        if result.success:
                            state.reset_failures()
                    else:
                        state.record_failure()
                        logger.warning(f"Application failed: {job.title} @ {job.company} — {result.error}")

                await asyncio.sleep(2)  # polite delay between applications

        finally:
            await browser.close()

    state.record_run()
    state.mark_seen([j.url for j in jobs])
    state.save()

    # ── daily summary ─────────────────────────────────────────────────────────
    total_today = get_todays_count(apps_file, db_path=db)
    cap = cfg.profile.application_settings.max_applications_per_day

    summary = {
        "stopped": None,
        "applied": applied_count,
        "skipped": skipped_count,
        "searched": len(jobs),
        "total_today": total_today,
        "dry_run": dry_run,
    }

    await notify_daily_summary(
        webhook_url=env.discord_webhook_url,
        applied=applied_count,
        skipped=skipped_count,
        total_today=total_today,
        cap=cap,
        top_jobs=applied_summaries[:5],
    )

    return summary


# ── application dispatch ──────────────────────────────────────────────────────

async def _apply_to_job(job, resume_path, cfg, browser, session_mgr, dry_run, env):
    """Route to the correct applier based on platform."""
    from .apply.base import ApplicationResult

    profile_dict = cfg.profile.model_dump()
    screening = cfg.profile.screening_answers.model_dump()

    qa = QuestionAnswerer(
        screening_answers=screening,
        api_key=env.anthropic_api_key,
    )

    apply_method = job.apply_method
    platform = job.platform

    try:
        context = await session_mgr.get_context(browser, platform)

        if platform == "linkedin" or apply_method == "easy_apply":
            applier = LinkedInApplier(
                context=context,
                resume_path=resume_path,
                profile=profile_dict,
                screening_answers=screening,
                dry_run=dry_run,
            )
        elif platform == "indeed" or apply_method == "indeed_apply":
            applier = IndeedApplier(
                context=context,
                resume_path=resume_path,
                profile=profile_dict,
                screening_answers=screening,
                dry_run=dry_run,
            )
        elif platform in ("ashby", "greenhouse", "lever", "exa_discovery") or apply_method == "ats_native":
            applier = ATSApplier(
                context=context,
                resume_path=resume_path,
                profile=profile_dict,
                screening_answers=screening,
                dry_run=dry_run,
            )
        else:
            return ApplicationResult(
                success=False,
                job_url=job.url,
                company=job.company,
                role=job.title,
                platform=platform,
                status="skipped",
                error=f"No applier for platform '{platform}' / method '{apply_method}'",
            )

        return await applier.apply(job.url, job.company, job.title)

    except Exception as e:
        logger.error(f"Applier error for {job.title} @ {job.company}: {e}", exc_info=True)
        return ApplicationResult(
            success=False,
            job_url=job.url,
            company=job.company,
            role=job.title,
            platform=platform,
            status="error",
            error=str(e),
        )
