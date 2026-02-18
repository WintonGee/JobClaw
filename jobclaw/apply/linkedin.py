"""LinkedIn Easy Apply form automation.

Flow:
  1. Navigate to job URL (authenticated context expected).
  2. Detect and click the Easy Apply button.
  3. Walk through each modal step:
     - Fill contact fields (email, phone).
     - Upload tailored resume PDF.
     - Answer any screening questions.
     - Click Next / Continue.
  4. On the final review step:
     - dry_run=True  → screenshot, click "Not now" / close modal
     - dry_run=False → click Submit Application
  5. Return ApplicationResult.
"""

import asyncio
import logging
from pathlib import Path

from playwright.async_api import BrowserContext, Page, TimeoutError as PWTimeout

from .base import ApplicationResult, BaseApplier
from .question_answerer import QuestionAnswerer

logger = logging.getLogger(__name__)

# How long to wait for elements (ms)
_TIMEOUT = 8_000

# Selectors tried in order (LinkedIn changes their DOM frequently)
_EASY_APPLY_SELECTORS = [
    "button.jobs-apply-button",
    "button[aria-label*='Easy Apply']",
    "button[aria-label*='easy apply']",
    ".jobs-s-apply button",
    "button:has-text('Easy Apply')",
]

_NEXT_SELECTORS = [
    "button[aria-label='Continue to next step']",
    "button[aria-label='Review your application']",
    "button:has-text('Next')",
    "button:has-text('Continue')",
    "button:has-text('Review')",
]

_SUBMIT_SELECTORS = [
    "button[aria-label='Submit application']",
    "button:has-text('Submit application')",
    "button:has-text('Submit')",
]

_DISMISS_SELECTORS = [
    "button[aria-label='Dismiss']",
    "button[aria-label='Close']",
    "button:has-text('Not now')",
    "button:has-text('Discard')",
]


class LinkedInApplier(BaseApplier):
    """Submits LinkedIn Easy Apply applications."""

    platform_name = "linkedin"

    async def apply(self, job_url: str, company: str, role: str) -> ApplicationResult:
        page = await self.context.new_page()
        try:
            return await self._apply(page, job_url, company, role)
        except Exception as e:
            logger.error(f"LinkedIn apply failed for {company}: {e}")
            screenshot = await self._screenshot(page, f"{company}_error")
            return ApplicationResult(
                success=False,
                job_url=job_url,
                company=company,
                role=role,
                platform=self.platform_name,
                status="error",
                error=str(e),
                screenshot_path=screenshot,
            )
        finally:
            await page.close()

    async def _apply(self, page: Page, job_url: str, company: str, role: str) -> ApplicationResult:
        logger.info(f"{'[DRY RUN] ' if self.dry_run else ''}LinkedIn Easy Apply: {role} @ {company}")

        # Navigate to job posting
        await page.goto(job_url, wait_until="domcontentloaded", timeout=20_000)
        await asyncio.sleep(2)

        # Click Easy Apply button
        if not await self._click_easy_apply(page):
            return ApplicationResult(
                success=False, job_url=job_url, company=company, role=role,
                platform=self.platform_name, status="skipped",
                notes="Easy Apply button not found — may be company portal redirect",
            )

        await asyncio.sleep(1.5)

        # Walk modal steps
        questions_answered = []
        max_steps = 8
        for step in range(max_steps):
            step_type = await self._detect_step(page)
            logger.debug(f"Step {step + 1}: {step_type}")

            if step_type == "contact":
                await self._fill_contact(page)
            elif step_type == "resume":
                await self._upload_resume(page)
            elif step_type == "questions":
                answered = await self._answer_questions(page)
                questions_answered.extend(answered)
            elif step_type == "review":
                break
            elif step_type == "submitted":
                # Already submitted (unlikely in normal flow)
                break

            # Take step screenshot in dry-run
            if self.dry_run:
                await self._screenshot(page, f"{company}_step{step + 1}")

            # Advance to next step
            advanced = await self._click_next(page)
            if not advanced:
                logger.warning(f"Could not advance past step {step + 1}")
                break
            await asyncio.sleep(1)

        # Final review step
        await self._screenshot(page, f"{company}_review")

        if self.dry_run:
            # Discard / close without submitting
            await self._dismiss_modal(page)
            logger.info(f"[DRY RUN] Would have submitted: {role} @ {company}")
            return ApplicationResult(
                success=True, job_url=job_url, company=company, role=role,
                platform=self.platform_name, status="dry_run",
                screenshot_path=str(Path("dry_runs") / f"linkedin_{company}_review.png"),
                questions_answered=questions_answered,
            )
        else:
            submitted = await self._click_submit(page)
            if submitted:
                await asyncio.sleep(2)
                await self._screenshot(page, f"{company}_submitted")
            return ApplicationResult(
                success=submitted, job_url=job_url, company=company, role=role,
                platform=self.platform_name,
                status="applied" if submitted else "error",
                error="" if submitted else "Submit button not found",
                questions_answered=questions_answered,
            )

    # ── Helpers ──────────────────────────────────────────────────────────────

    async def _click_easy_apply(self, page: Page) -> bool:
        for selector in _EASY_APPLY_SELECTORS:
            try:
                btn = page.locator(selector).first
                await btn.wait_for(state="visible", timeout=_TIMEOUT)
                await btn.click()
                return True
            except PWTimeout:
                continue
        return False

    async def _detect_step(self, page: Page) -> str:
        """Identify what the current modal step requires."""
        try:
            content = await page.content()
            cl = content.lower()

            if "submit application" in cl:
                return "review"
            if "review your application" in cl and "submit" in cl:
                return "review"
            if 'type="file"' in cl or "upload resume" in cl or "upload your resume" in cl:
                return "resume"
            if "phone number" in cl or "email address" in cl or "contact information" in cl:
                return "contact"
            # Any visible form inputs → treat as questions
            inputs = await page.locator("input:visible, textarea:visible, select:visible").count()
            if inputs > 0:
                return "questions"
        except Exception:
            pass
        return "unknown"

    async def _fill_contact(self, page: Page) -> None:
        personal = self.profile.get("personal", {})
        if isinstance(personal, dict):
            email = self._apply_email
            phone = personal.get("phone", "")
        else:
            email = self._apply_email
            phone = getattr(personal, "phone", "")

        # Email field — LinkedIn often pre-fills this; only touch if empty
        for sel in ["input[name='email']", "input[type='email']", "input[id*='email']"]:
            try:
                el = page.locator(sel).first
                if await el.is_visible(timeout=2000):
                    current = await el.input_value()
                    if not current:
                        await el.fill(email)
                    break
            except Exception:
                pass

        # Phone field
        for sel in ["input[name='phone']", "input[id*='phone']", "input[type='tel']"]:
            try:
                el = page.locator(sel).first
                if await el.is_visible(timeout=2000):
                    current = await el.input_value()
                    if not current:
                        await el.fill(phone)
                    break
            except Exception:
                pass

    async def _upload_resume(self, page: Page) -> None:
        try:
            file_input = page.locator("input[type='file']").first
            await file_input.set_input_files(str(self.resume_path))
            logger.info(f"Uploaded resume: {self.resume_path.name}")
            await asyncio.sleep(1)
        except Exception as e:
            logger.warning(f"Resume upload failed: {e}")

    async def _answer_questions(self, page: Page) -> list[dict]:
        """Find and answer visible screening questions. Returns list of {question, answer}."""
        qa = QuestionAnswerer(
            screening_answers=self.screening_answers,
            api_key="",  # API key not threaded here; caller can pass it
        )
        answered = []

        # Text inputs and textareas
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
                    continue  # already filled
                result = qa.answer(label)
                if result.answer:
                    await el.fill(result.answer)
                    answered.append({"question": label, "answer": result.answer})
            except Exception as e:
                logger.debug(f"Error handling input: {e}")

        # Radio buttons — group by name attribute
        radios = page.locator("input[type='radio']:visible")
        radio_count = await radios.count()
        seen_names: set[str] = set()
        for i in range(radio_count):
            radio = radios.nth(i)
            try:
                name = await radio.get_attribute("name") or ""
                if name in seen_names:
                    continue
                seen_names.add(name)

                label = await self._get_label(page, radio)
                if not label:
                    continue

                # Collect all options for this radio group
                group = page.locator(f"input[type='radio'][name='{name}']")
                options = []
                g_count = await group.count()
                for j in range(g_count):
                    opt_label = await self._get_label(page, group.nth(j))
                    if opt_label:
                        options.append(opt_label)

                result = qa.answer_radio(label, options)
                if result.answer:
                    # Click the matching radio
                    target = page.locator(f"input[type='radio'][name='{name}']").filter(
                        has=page.locator(f"text={result.answer}")
                    )
                    if await target.count() == 0:
                        # Fallback: click radio at index matching answer
                        for j in range(g_count):
                            opt_label = await self._get_label(page, group.nth(j))
                            if opt_label and result.answer.lower() in opt_label.lower():
                                await group.nth(j).click()
                                break
                    else:
                        await target.first.click()
                    answered.append({"question": label, "answer": result.answer})
            except Exception as e:
                logger.debug(f"Error handling radio: {e}")

        # Dropdowns
        selects = page.locator("select:visible")
        sel_count = await selects.count()
        for i in range(sel_count):
            sel_el = selects.nth(i)
            try:
                label = await self._get_label(page, sel_el)
                if not label:
                    continue
                options_els = await sel_el.locator("option").all_text_contents()
                options = [o for o in options_els if o.strip() and o.lower() not in ("select...", "-- select --", "")]
                result = qa.answer_radio(label, options)
                if result.answer:
                    await sel_el.select_option(label=result.answer)
                    answered.append({"question": label, "answer": result.answer})
            except Exception as e:
                logger.debug(f"Error handling select: {e}")

        return answered

    async def _get_label(self, page: Page, el) -> str:
        """Try to find the label text for a form element."""
        try:
            # aria-label attribute
            aria = await el.get_attribute("aria-label")
            if aria:
                return aria.strip()

            # associated <label> via for= / id
            el_id = await el.get_attribute("id")
            if el_id:
                label_el = page.locator(f"label[for='{el_id}']")
                if await label_el.count() > 0:
                    text = await label_el.first.inner_text()
                    if text.strip():
                        return text.strip()

            # placeholder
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
                    await asyncio.sleep(0.5)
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

    async def _dismiss_modal(self, page: Page) -> None:
        for selector in _DISMISS_SELECTORS:
            try:
                btn = page.locator(selector).first
                if await btn.is_visible(timeout=2000):
                    await btn.click()
                    return
            except Exception:
                continue
