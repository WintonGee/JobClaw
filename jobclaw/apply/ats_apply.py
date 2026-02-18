"""ATS native form applier — Ashby, Greenhouse, Lever.

Each ATS has a known URL domain and standard form field structure.
Fields filled: first name, last name, email, phone, LinkedIn URL, resume upload,
optional cover letter (skipped), and any custom screening questions.

URL domain → ATS:
  jobs.ashbyhq.com  → ashby
  boards.greenhouse.io  → greenhouse
  jobs.lever.co  → lever
"""

import asyncio
import logging
from pathlib import Path

from playwright.async_api import BrowserContext, Page, TimeoutError as PWTimeout

from .base import ApplicationResult, BaseApplier
from .question_answerer import QuestionAnswerer

logger = logging.getLogger(__name__)

_TIMEOUT = 8_000


def _detect_ats(url: str) -> str:
    url_lower = url.lower()
    if "ashbyhq.com" in url_lower:
        return "ashby"
    if "greenhouse.io" in url_lower:
        return "greenhouse"
    if "lever.co" in url_lower:
        return "lever"
    return "unknown"


class ATSApplier(BaseApplier):
    """Fills and submits ATS native application forms."""

    platform_name = "ats_native"

    async def apply(self, job_url: str, company: str, role: str) -> ApplicationResult:
        ats = _detect_ats(job_url)
        page = await self.context.new_page()
        try:
            if ats == "ashby":
                return await self._apply_ashby(page, job_url, company, role)
            elif ats == "greenhouse":
                return await self._apply_greenhouse(page, job_url, company, role)
            elif ats == "lever":
                return await self._apply_lever(page, job_url, company, role)
            else:
                return ApplicationResult(
                    success=False, job_url=job_url, company=company, role=role,
                    platform=self.platform_name, status="skipped",
                    notes=f"Unknown ATS for URL: {job_url}",
                )
        except Exception as e:
            logger.error(f"ATS apply failed for {company} ({ats}): {e}")
            screenshot = await self._screenshot(page, f"{company}_error")
            return ApplicationResult(
                success=False, job_url=job_url, company=company, role=role,
                platform=f"{self.platform_name}_{ats}", status="error",
                error=str(e), screenshot_path=screenshot,
            )
        finally:
            await page.close()

    # ── Ashby ────────────────────────────────────────────────────────────────

    async def _apply_ashby(self, page: Page, job_url: str, company: str, role: str) -> ApplicationResult:
        logger.info(f"{'[DRY RUN] ' if self.dry_run else ''}Ashby apply: {role} @ {company}")

        await page.goto(job_url, wait_until="domcontentloaded", timeout=20_000)
        await asyncio.sleep(2)

        personal = self._personal()
        qa = QuestionAnswerer(self.screening_answers)

        # Ashby standard fields
        await self._fill_field(page, ["input[name='name']", "input[placeholder*='name' i]"], personal["full_name"])
        await self._fill_field(page, ["input[name='email']", "input[type='email']"], self._apply_email)
        await self._fill_field(page, ["input[name='phone']", "input[type='tel']"], personal["phone"])
        await self._fill_field(page, ["input[name='linkedIn']", "input[placeholder*='linkedin' i]"], personal.get("linkedin_url", ""))

        # Resume upload
        await self._upload_file(page, self.resume_path)

        # Custom questions
        answered = await self._answer_custom_questions(page, qa)

        await self._screenshot(page, f"{company}_ashby_before_submit")

        if self.dry_run:
            logger.info(f"[DRY RUN] Would have submitted Ashby: {role} @ {company}")
            return ApplicationResult(
                success=True, job_url=job_url, company=company, role=role,
                platform="ats_ashby", status="dry_run",
                screenshot_path=str(Path("dry_runs") / f"ats_{company}_ashby_before_submit.png"),
                questions_answered=answered,
            )

        submitted = await self._click_submit_ashby(page)
        if submitted:
            await asyncio.sleep(2)
            await self._screenshot(page, f"{company}_ashby_submitted")

        return ApplicationResult(
            success=submitted, job_url=job_url, company=company, role=role,
            platform="ats_ashby",
            status="applied" if submitted else "error",
            error="" if submitted else "Submit button not found",
            questions_answered=answered,
        )

    async def _click_submit_ashby(self, page: Page) -> bool:
        for selector in [
            "button[type='submit']",
            "button:has-text('Submit application')",
            "button:has-text('Apply')",
            "button:has-text('Submit')",
        ]:
            try:
                btn = page.locator(selector).first
                if await btn.is_visible(timeout=3000):
                    await btn.click()
                    return True
            except Exception:
                continue
        return False

    # ── Greenhouse ───────────────────────────────────────────────────────────

    async def _apply_greenhouse(self, page: Page, job_url: str, company: str, role: str) -> ApplicationResult:
        logger.info(f"{'[DRY RUN] ' if self.dry_run else ''}Greenhouse apply: {role} @ {company}")

        await page.goto(job_url, wait_until="domcontentloaded", timeout=20_000)
        await asyncio.sleep(2)

        personal = self._personal()
        qa = QuestionAnswerer(self.screening_answers)

        # Greenhouse uses id-based fields
        await self._fill_by_id_or_name(page, ["first_name", "job_application[first_name]"], personal.get("first_name", personal["full_name"].split()[0]))
        await self._fill_by_id_or_name(page, ["last_name", "job_application[last_name]"], personal.get("last_name", personal["full_name"].split()[-1]))
        await self._fill_by_id_or_name(page, ["email", "job_application[email]"], self._apply_email)
        await self._fill_by_id_or_name(page, ["phone", "job_application[phone]"], personal["phone"])

        # LinkedIn URL (Greenhouse usually has a custom question for this)
        await self._fill_by_id_or_name(page, ["job_application[answers_attributes][0][text_value]"], personal.get("linkedin_url", ""))

        # Resume upload
        await self._upload_file(page, self.resume_path, selectors=["input#resume", "input[name*='resume']", "input[type='file']"])

        # Custom questions
        answered = await self._answer_custom_questions(page, qa)

        await self._screenshot(page, f"{company}_greenhouse_before_submit")

        if self.dry_run:
            logger.info(f"[DRY RUN] Would have submitted Greenhouse: {role} @ {company}")
            return ApplicationResult(
                success=True, job_url=job_url, company=company, role=role,
                platform="ats_greenhouse", status="dry_run",
                screenshot_path=str(Path("dry_runs") / f"ats_{company}_greenhouse_before_submit.png"),
                questions_answered=answered,
            )

        submitted = await self._click_submit_greenhouse(page)
        if submitted:
            await asyncio.sleep(2)
            await self._screenshot(page, f"{company}_greenhouse_submitted")

        return ApplicationResult(
            success=submitted, job_url=job_url, company=company, role=role,
            platform="ats_greenhouse",
            status="applied" if submitted else "error",
            error="" if submitted else "Submit button not found",
            questions_answered=answered,
        )

    async def _click_submit_greenhouse(self, page: Page) -> bool:
        for selector in [
            "input#submit_app",
            "input[type='submit'][value*='Submit']",
            "button[type='submit']",
            "button:has-text('Submit Application')",
        ]:
            try:
                btn = page.locator(selector).first
                if await btn.is_visible(timeout=3000):
                    await btn.click()
                    return True
            except Exception:
                continue
        return False

    # ── Lever ────────────────────────────────────────────────────────────────

    async def _apply_lever(self, page: Page, job_url: str, company: str, role: str) -> ApplicationResult:
        logger.info(f"{'[DRY RUN] ' if self.dry_run else ''}Lever apply: {role} @ {company}")

        # Lever job URLs are the job detail pages; the apply form is usually
        # linked from the same page or is the same page with a form at bottom.
        apply_url = job_url.rstrip("/") + "/apply" if "/apply" not in job_url else job_url
        await page.goto(apply_url, wait_until="domcontentloaded", timeout=20_000)
        await asyncio.sleep(2)

        personal = self._personal()
        qa = QuestionAnswerer(self.screening_answers)

        # Lever uses name= attributes
        await self._fill_field(page, ["input[name='name']"], personal["full_name"])
        await self._fill_field(page, ["input[name='email']", "input[type='email']"], self._apply_email)
        await self._fill_field(page, ["input[name='phone']", "input[type='tel']"], personal["phone"])
        await self._fill_field(page, ["input[name='urls[LinkedIn]']", "input[placeholder*='linkedin' i]"], personal.get("linkedin_url", ""))
        await self._fill_field(page, ["input[name='urls[Portfolio]']", "input[placeholder*='portfolio' i]"], personal.get("portfolio_url", ""))

        # Resume upload
        await self._upload_file(page, self.resume_path, selectors=["input[name='resume']", "input[type='file']"])

        # Custom questions
        answered = await self._answer_custom_questions(page, qa)

        await self._screenshot(page, f"{company}_lever_before_submit")

        if self.dry_run:
            logger.info(f"[DRY RUN] Would have submitted Lever: {role} @ {company}")
            return ApplicationResult(
                success=True, job_url=job_url, company=company, role=role,
                platform="ats_lever", status="dry_run",
                screenshot_path=str(Path("dry_runs") / f"ats_{company}_lever_before_submit.png"),
                questions_answered=answered,
            )

        submitted = await self._click_submit_lever(page)
        if submitted:
            await asyncio.sleep(2)
            await self._screenshot(page, f"{company}_lever_submitted")

        return ApplicationResult(
            success=submitted, job_url=job_url, company=company, role=role,
            platform="ats_lever",
            status="applied" if submitted else "error",
            error="" if submitted else "Submit button not found",
            questions_answered=answered,
        )

    async def _click_submit_lever(self, page: Page) -> bool:
        for selector in [
            "button[type='submit']",
            "input[type='submit']",
            "button:has-text('Submit application')",
            "button:has-text('Apply')",
        ]:
            try:
                btn = page.locator(selector).first
                if await btn.is_visible(timeout=3000):
                    await btn.click()
                    return True
            except Exception:
                continue
        return False

    # ── Shared helpers ───────────────────────────────────────────────────────

    def _personal(self) -> dict:
        p = self.profile.get("personal", {})
        return p if isinstance(p, dict) else p.model_dump()

    async def _fill_field(self, page: Page, selectors: list[str], value: str) -> bool:
        if not value:
            return False
        for sel in selectors:
            try:
                el = page.locator(sel).first
                if await el.is_visible(timeout=2000):
                    await el.fill(value)
                    return True
            except Exception:
                continue
        return False

    async def _fill_by_id_or_name(self, page: Page, ids: list[str], value: str) -> bool:
        if not value:
            return False
        selectors = []
        for i in ids:
            selectors.append(f"input#{i}")
            selectors.append(f"input[name='{i}']")
            selectors.append(f"textarea#{i}")
            selectors.append(f"textarea[name='{i}']")
        return await self._fill_field(page, selectors, value)

    async def _upload_file(
        self,
        page: Page,
        file_path: Path,
        selectors: list[str] | None = None,
    ) -> bool:
        if selectors is None:
            selectors = ["input[type='file']"]
        for sel in selectors:
            try:
                el = page.locator(sel).first
                await el.set_input_files(str(file_path))
                logger.info(f"Uploaded {file_path.name}")
                await asyncio.sleep(1)
                return True
            except Exception:
                continue
        logger.warning("File upload: no matching input found")
        return False

    async def _answer_custom_questions(self, page: Page, qa: QuestionAnswerer) -> list[dict]:
        """Answer any additional text/radio/select fields on the page."""
        answered = []

        inputs = page.locator("input[type='text']:visible, textarea:visible")
        count = await inputs.count()
        for i in range(count):
            el = inputs.nth(i)
            try:
                label = await self._get_label(page, el)
                if not label:
                    continue
                # Skip fields we already filled (name/email/phone/linkedin)
                skip_keywords = ("name", "email", "phone", "linkedin", "portfolio", "github", "website")
                if any(kw in label.lower() for kw in skip_keywords):
                    continue
                current = await el.input_value()
                if current:
                    continue
                result = qa.answer(label)
                if result.answer:
                    await el.fill(result.answer)
                    answered.append({"question": label, "answer": result.answer})
            except Exception as e:
                logger.debug(f"Custom question error: {e}")

        return answered

    async def _get_label(self, page: Page, el) -> str:
        try:
            aria = await el.get_attribute("aria-label")
            if aria:
                return aria.strip()
            el_id = await el.get_attribute("id")
            if el_id:
                label_el = page.locator(f"label[for='{el_id}']")
                if await label_el.count() > 0:
                    text = await label_el.first.inner_text()
                    if text.strip():
                        return text.strip()
            placeholder = await el.get_attribute("placeholder")
            if placeholder:
                return placeholder.strip()
        except Exception:
            pass
        return ""
