"""Indeed Apply form automation.

Flow:
  1. Navigate to job URL (authenticated context expected).
  2. Find and click the Indeed Apply button.
  3. Walk the multi-step apply flow:
     - Resume / profile step
     - Work experience / questions steps
     - Review step
  4. Dry-run → screenshot, close. Live → submit.
"""

import asyncio
import logging
from pathlib import Path

from playwright.async_api import BrowserContext, Page, TimeoutError as PWTimeout

from .base import ApplicationResult, BaseApplier
from .question_answerer import QuestionAnswerer

logger = logging.getLogger(__name__)

_TIMEOUT = 8_000

_APPLY_BUTTON_SELECTORS = [
    "button#indeedApplyButton",
    "button[data-indeed-apply-jobid]",
    "a[data-indeed-apply-jobid]",
    "button:has-text('Apply now')",
    "a:has-text('Apply now')",
    "span.indeed-apply-button",
    "div.ia-IndeedApplyButton button",
]

_NEXT_SELECTORS = [
    "button[data-testid='next-button']",
    "button:has-text('Continue')",
    "button:has-text('Next')",
    "button[aria-label='Next']",
]

_SUBMIT_SELECTORS = [
    "button[data-testid='submit-application-button']",
    "button:has-text('Submit your application')",
    "button:has-text('Submit application')",
    "button:has-text('Submit')",
]


class IndeedApplier(BaseApplier):
    """Submits Indeed Apply applications."""

    platform_name = "indeed"

    async def apply(self, job_url: str, company: str, role: str) -> ApplicationResult:
        page = await self.context.new_page()
        try:
            return await self._apply(page, job_url, company, role)
        except Exception as e:
            logger.error(f"Indeed apply failed for {company}: {e}")
            screenshot = await self._screenshot(page, f"{company}_error")
            return ApplicationResult(
                success=False, job_url=job_url, company=company, role=role,
                platform=self.platform_name, status="error",
                error=str(e), screenshot_path=screenshot,
            )
        finally:
            await page.close()

    async def _apply(self, page: Page, job_url: str, company: str, role: str) -> ApplicationResult:
        logger.info(f"{'[DRY RUN] ' if self.dry_run else ''}Indeed Apply: {role} @ {company}")

        await page.goto(job_url, wait_until="domcontentloaded", timeout=20_000)
        await asyncio.sleep(2)

        # Click apply button
        if not await self._click_apply(page):
            return ApplicationResult(
                success=False, job_url=job_url, company=company, role=role,
                platform=self.platform_name, status="skipped",
                notes="Apply button not found — may be company portal",
            )

        await asyncio.sleep(2)

        # Indeed may open apply in a new page/iframe — handle both
        apply_page = await self._get_apply_page(page)
        await asyncio.sleep(1)

        questions_answered = []
        max_steps = 10
        for step in range(max_steps):
            step_type = await self._detect_step(apply_page)
            logger.debug(f"Indeed step {step + 1}: {step_type}")

            if step_type == "resume":
                await self._handle_resume_step(apply_page)
            elif step_type == "contact":
                await self._fill_contact(apply_page)
            elif step_type == "questions":
                answered = await self._answer_questions(apply_page)
                questions_answered.extend(answered)
            elif step_type == "review":
                break

            if self.dry_run:
                await self._screenshot(apply_page, f"{company}_step{step + 1}")

            advanced = await self._click_next(apply_page)
            if not advanced:
                break
            await asyncio.sleep(1.5)

        await self._screenshot(apply_page, f"{company}_review")

        if self.dry_run:
            await apply_page.close()
            logger.info(f"[DRY RUN] Would have submitted: {role} @ {company}")
            return ApplicationResult(
                success=True, job_url=job_url, company=company, role=role,
                platform=self.platform_name, status="dry_run",
                screenshot_path=str(Path("dry_runs") / f"indeed_{company}_review.png"),
                questions_answered=questions_answered,
            )
        else:
            submitted = await self._click_submit(apply_page)
            if submitted:
                await asyncio.sleep(2)
                await self._screenshot(apply_page, f"{company}_submitted")
            if apply_page != page:
                await apply_page.close()
            return ApplicationResult(
                success=submitted, job_url=job_url, company=company, role=role,
                platform=self.platform_name,
                status="applied" if submitted else "error",
                error="" if submitted else "Submit button not found",
                questions_answered=questions_answered,
            )

    async def _click_apply(self, page: Page) -> bool:
        for selector in _APPLY_BUTTON_SELECTORS:
            try:
                btn = page.locator(selector).first
                await btn.wait_for(state="visible", timeout=_TIMEOUT)
                await btn.click()
                return True
            except PWTimeout:
                continue
        return False

    async def _get_apply_page(self, original_page: Page) -> Page:
        """Indeed sometimes opens apply in a new tab."""
        try:
            # Wait briefly for a new page
            context = original_page.context
            pages_before = len(context.pages)
            await asyncio.sleep(1.5)
            if len(context.pages) > pages_before:
                return context.pages[-1]
        except Exception:
            pass
        return original_page

    async def _detect_step(self, page: Page) -> str:
        try:
            content = (await page.content()).lower()
            if "submit" in content and ("review" in content or "application" in content):
                return "review"
            if "resume" in content or "upload" in content or 'type="file"' in content:
                return "resume"
            if "phone" in content or "contact" in content:
                return "contact"
            inputs = await page.locator("input:visible, textarea:visible, select:visible").count()
            if inputs > 0:
                return "questions"
        except Exception:
            pass
        return "unknown"

    async def _handle_resume_step(self, page: Page) -> None:
        """Upload resume or confirm existing Indeed resume."""
        try:
            # Try file upload first
            file_input = page.locator("input[type='file']").first
            if await file_input.is_visible(timeout=2000):
                await file_input.set_input_files(str(self.resume_path))
                logger.info(f"Uploaded resume: {self.resume_path.name}")
                await asyncio.sleep(1)
                return
        except Exception:
            pass

        # If Indeed shows their stored resume, we may want to replace it
        # For now, accept the existing resume (common in returning users)
        try:
            use_btn = page.locator("button:has-text('Use this resume')").first
            if await use_btn.is_visible(timeout=2000):
                await use_btn.click()
        except Exception:
            pass

    async def _fill_contact(self, page: Page) -> None:
        personal = self.profile.get("personal", {})
        phone = personal.get("phone", "") if isinstance(personal, dict) else getattr(personal, "phone", "")

        for sel in ["input[name='phone']", "input[type='tel']", "input[aria-label*='phone' i]"]:
            try:
                el = page.locator(sel).first
                if await el.is_visible(timeout=2000):
                    current = await el.input_value()
                    if not current:
                        await el.fill(phone)
                    break
            except Exception:
                pass

        for sel in ["input[type='email']", "input[name='email']"]:
            try:
                el = page.locator(sel).first
                if await el.is_visible(timeout=2000):
                    current = await el.input_value()
                    if not current:
                        await el.fill(self._apply_email)
                    break
            except Exception:
                pass

    async def _answer_questions(self, page: Page) -> list[dict]:
        qa = QuestionAnswerer(screening_answers=self.screening_answers)
        answered = []

        inputs = page.locator("input[type='text']:visible, textarea:visible")
        count = await inputs.count()
        for i in range(count):
            el = inputs.nth(i)
            try:
                label = await self._get_label(page, el)
                if not label:
                    continue
                current = await el.input_value()
                if current:
                    continue
                result = qa.answer(label)
                if result.answer:
                    await el.fill(result.answer)
                    answered.append({"question": label, "answer": result.answer})
            except Exception as e:
                logger.debug(f"Error on input: {e}")

        radios = page.locator("input[type='radio']:visible")
        r_count = await radios.count()
        seen_names: set[str] = set()
        for i in range(r_count):
            radio = radios.nth(i)
            try:
                name = await radio.get_attribute("name") or ""
                if name in seen_names:
                    continue
                seen_names.add(name)
                label = await self._get_label(page, radio)
                if not label:
                    continue
                group = page.locator(f"input[type='radio'][name='{name}']")
                g_count = await group.count()
                options = []
                for j in range(g_count):
                    opt_label = await self._get_label(page, group.nth(j))
                    if opt_label:
                        options.append(opt_label)
                result = qa.answer_radio(label, options)
                if result.answer:
                    for j in range(g_count):
                        opt_label = await self._get_label(page, group.nth(j))
                        if opt_label and result.answer.lower() in opt_label.lower():
                            await group.nth(j).click()
                            break
                    answered.append({"question": label, "answer": result.answer})
            except Exception as e:
                logger.debug(f"Error on radio: {e}")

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

    async def _click_next(self, page: Page) -> bool:
        for selector in _NEXT_SELECTORS:
            try:
                btn = page.locator(selector).first
                if await btn.is_visible(timeout=2000):
                    await btn.click()
                    return True
            except Exception:
                continue
        return False

    async def _click_submit(self, page: Page) -> bool:
        for selector in _SUBMIT_SELECTORS:
            try:
                btn = page.locator(selector).first
                if await btn.is_visible(timeout=3000):
                    await btn.click()
                    return True
            except Exception:
                continue
        return False
