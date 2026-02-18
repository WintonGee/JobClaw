"""ATS-friendly PDF resume generator matching existing resume style."""

import logging
from pathlib import Path
from typing import Optional

from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.lib.colors import HexColor

from .templates import (
    PAGE_WIDTH, PAGE_HEIGHT, MARGIN_LEFT, MARGIN_RIGHT, MARGIN_TOP, MARGIN_BOTTOM,
    CONTENT_WIDTH, FONT_NAME, FONT_BOLD, FONT_ITALIC, FONT_BOLD_ITALIC,
    NAME_SIZE, CONTACT_SIZE, SECTION_HEADER_SIZE, JOB_TITLE_SIZE, COMPANY_SIZE,
    BULLET_SIZE, SKILLS_SIZE, EDUCATION_SIZE,
    LINE_SPACING, SECTION_SPACING, AFTER_SECTION_HEADER, JOB_SPACING,
    BULLET_INDENT, BULLET_HANG,
    BLACK, BLUE_LINK, RULE_COLOR, RULE_THICKNESS,
)
from .tailor import TailoredResume
from ..config import JobClawConfig

logger = logging.getLogger(__name__)


class ResumeGenerator:
    """Generate ATS-friendly PDF resumes matching the existing visual style."""

    def __init__(self, config: JobClawConfig):
        self.config = config
        self.profile = config.profile
        self.y = 0.0  # Current y position (top of page)
        self.c: Optional[Canvas] = None
        self.font_scale = 1.0  # 1.0 = normal, shrink if needed

    def generate(
        self,
        tailored: TailoredResume,
        output_path: Path,
    ) -> Path:
        """Generate a PDF resume from a TailoredResume."""
        output_path.parent.mkdir(parents=True, exist_ok=True)

        # First pass: try at normal size
        self.font_scale = 1.0
        fits = self._try_generate(tailored, output_path)

        if not fits:
            # Second pass: shrink fonts to 90%
            logger.info("Resume overflows page, shrinking fonts to 90%")
            self.font_scale = 0.9
            fits = self._try_generate(tailored, output_path)

        if not fits:
            # Third pass: trim least-relevant bullets
            logger.info("Resume still overflows, trimming bullets")
            self.font_scale = 0.9
            self._trim_bullets(tailored)
            self._try_generate(tailored, output_path)

        logger.info(f"Generated resume: {output_path}")
        return output_path

    def _try_generate(self, tailored: TailoredResume, output_path: Path) -> bool:
        """Attempt to generate. Returns True if fits on one page."""
        self.c = Canvas(str(output_path), pagesize=letter)
        self.y = PAGE_HEIGHT - MARGIN_TOP

        self._draw_header()

        for section in tailored.section_order:
            if section == "work_experience":
                self._draw_work_experience(tailored.work_history)
            elif section == "projects":
                self._draw_projects(tailored.projects)
            elif section == "technical_skills":
                self._draw_skills(tailored.skills_lines)
            elif section == "education":
                self._draw_education(tailored.education)

        fits = self.y > MARGIN_BOTTOM
        self.c.save()
        return fits

    def _s(self, size: float) -> float:
        """Scale a font size."""
        return size * self.font_scale

    def _draw_header(self) -> None:
        """Draw name and contact info."""
        c = self.c
        center_x = PAGE_WIDTH / 2

        # Name
        c.setFont(FONT_BOLD, self._s(NAME_SIZE))
        c.setFillColor(BLACK)
        c.drawCentredString(center_x, self.y, self.profile.personal.full_name)
        self.y -= self._s(NAME_SIZE) + 4

        # Contact line
        personal = self.profile.personal
        parts = [
            personal.location.get("city", "San Francisco") + ", " + personal.location.get("state", "CA"),
            personal.phone,
        ]
        contact_str = " \u2022 ".join(parts)

        # Links
        link_parts = [personal.email]
        if personal.portfolio_url:
            link_parts.append(personal.portfolio_url.replace("https://", ""))
        if personal.linkedin_url:
            link_parts.append(personal.linkedin_url.replace("https://", ""))

        full_contact = contact_str + " \u2022 " + " \u2022 ".join(link_parts)

        c.setFont(FONT_NAME, self._s(CONTACT_SIZE))
        c.setFillColor(BLACK)
        c.drawCentredString(center_x, self.y, full_contact)
        self.y -= self._s(CONTACT_SIZE) + SECTION_SPACING

    def _draw_section_header(self, title: str) -> None:
        """Draw a section header with a red horizontal rule."""
        c = self.c
        self.y -= SECTION_SPACING

        c.setFont(FONT_BOLD, self._s(SECTION_HEADER_SIZE))
        c.setFillColor(BLACK)
        c.drawString(MARGIN_LEFT, self.y, title.upper())

        # Red horizontal rule — vertically centered on the header text
        header_width = c.stringWidth(title.upper(), FONT_BOLD, self._s(SECTION_HEADER_SIZE))
        rule_start = MARGIN_LEFT + header_width + 6
        rule_end = MARGIN_LEFT + CONTENT_WIDTH

        rule_y = self.y + self._s(SECTION_HEADER_SIZE) * 0.3
        c.setStrokeColor(RULE_COLOR)
        c.setLineWidth(RULE_THICKNESS)
        c.line(rule_start, rule_y, rule_end, rule_y)

        # Drop below the header text fully before drawing content
        self.y -= self._s(SECTION_HEADER_SIZE) + AFTER_SECTION_HEADER

    def _draw_work_experience(self, work_history: list[dict]) -> None:
        """Draw work experience section."""
        self._draw_section_header("Work Experience")

        for i, job in enumerate(work_history):
            if i > 0:
                self.y -= JOB_SPACING * 0.5

            # Job title (bold left) + dates (right)
            title = job.get("title", "")
            dates = job.get("dates", "")
            self.c.setFont(FONT_BOLD, self._s(JOB_TITLE_SIZE))
            self.c.setFillColor(BLACK)
            self.c.drawString(MARGIN_LEFT, self.y, title)
            self.c.drawRightString(MARGIN_LEFT + CONTENT_WIDTH, self.y, dates)
            self.y -= self._s(JOB_TITLE_SIZE) + 1

            # Company (italic left) + location (italic right)
            company = job.get("company", "")
            location = job.get("location", "")
            self.c.setFont(FONT_ITALIC, self._s(COMPANY_SIZE))
            self.c.drawString(MARGIN_LEFT, self.y, company)
            self.c.drawRightString(MARGIN_LEFT + CONTENT_WIDTH, self.y, location)
            self.y -= self._s(COMPANY_SIZE) + 2

            # Bullets
            for highlight in job.get("highlights", []):
                self._draw_bullet(highlight)

    def _draw_projects(self, projects: list[dict]) -> None:
        """Draw projects section."""
        self._draw_section_header("Projects")

        for i, proj in enumerate(projects):
            if i > 0:
                self.y -= JOB_SPACING * 0.5

            # Project name | tech (bold left) + URL (right, blue)
            name = proj.get("name", "")
            tech = proj.get("tech", "")
            url = proj.get("url", "")

            header_text = f"{name} | {tech}" if tech else name
            self.c.setFont(FONT_BOLD, self._s(JOB_TITLE_SIZE))
            self.c.setFillColor(BLACK)
            self.c.drawString(MARGIN_LEFT, self.y, header_text)

            if url:
                self.c.setFont(FONT_NAME, self._s(JOB_TITLE_SIZE))
                self.c.setFillColor(BLUE_LINK)
                self.c.drawRightString(MARGIN_LEFT + CONTENT_WIDTH, self.y, url)
                self.c.setFillColor(BLACK)

            self.y -= self._s(JOB_TITLE_SIZE) + 2

            # Bullets
            for highlight in proj.get("highlights", []):
                self._draw_bullet(highlight)

    def _draw_skills(self, skills_lines: list[dict]) -> None:
        """Draw technical skills section."""
        self._draw_section_header("Technical Skills")

        for skill in skills_lines:
            label = skill.get("label", "")
            value = skill.get("value", "")

            self.c.setFont(FONT_BOLD, self._s(SKILLS_SIZE))
            self.c.setFillColor(BLACK)
            label_text = f"{label}: "
            label_width = self.c.stringWidth(label_text, FONT_BOLD, self._s(SKILLS_SIZE))
            self.c.drawString(MARGIN_LEFT, self.y, label_text)

            # First line starts after the bold label; continuation lines
            # are indented to align with the value text (past the label)
            self.c.setFont(FONT_NAME, self._s(SKILLS_SIZE))
            indent = MARGIN_LEFT + label_width
            self._draw_skills_wrapped(value, indent, CONTENT_WIDTH - label_width, self._s(SKILLS_SIZE))

    def _draw_education(self, education: list[dict]) -> None:
        """Draw education section."""
        self._draw_section_header("Education")

        for i, edu in enumerate(education):
            if i > 0:
                self.y -= JOB_SPACING * 0.3

            # University (bold left) + dates (right)
            university = edu.get("university", "")
            dates = edu.get("dates", "")
            self.c.setFont(FONT_BOLD, self._s(EDUCATION_SIZE))
            self.c.setFillColor(BLACK)
            self.c.drawString(MARGIN_LEFT, self.y, university)
            self.c.drawRightString(MARGIN_LEFT + CONTENT_WIDTH, self.y, dates)
            self.y -= self._s(EDUCATION_SIZE) + 1

            # Degree (italic)
            degree = edu.get("degree", "")
            field = edu.get("field", "")
            degree_text = f"{degree}, {field}" if field else degree
            self.c.setFont(FONT_ITALIC, self._s(EDUCATION_SIZE))
            self.c.drawString(MARGIN_LEFT, self.y, degree_text)
            self.y -= self._s(EDUCATION_SIZE) + 2

    def _draw_bullet(self, text: str) -> None:
        """Draw a bullet point with text wrapping."""
        c = self.c
        bullet_x = MARGIN_LEFT + BULLET_INDENT
        text_x = bullet_x + BULLET_HANG
        text_width = CONTENT_WIDTH - BULLET_INDENT - BULLET_HANG

        # Draw bullet character
        c.setFont(FONT_NAME, self._s(BULLET_SIZE))
        c.setFillColor(BLACK)
        c.drawString(bullet_x, self.y, "\u2022")

        # Draw wrapped text
        self._draw_wrapped_text(text, text_x, text_width, self._s(BULLET_SIZE))

    def _draw_skills_wrapped(
        self,
        text: str,
        x: float,
        max_width: float,
        font_size: float,
    ) -> None:
        """Draw wrapped text for skills — continuation lines indented to same x."""
        c = self.c
        words = text.split()
        line = ""

        for word in words:
            test_line = f"{line} {word}".strip()
            w = c.stringWidth(test_line, FONT_NAME, font_size)
            if w > max_width and line:
                c.setFont(FONT_NAME, font_size)
                c.drawString(x, self.y, line)
                self.y -= font_size + (LINE_SPACING - font_size)
                line = word
            else:
                line = test_line

        if line:
            c.setFont(FONT_NAME, font_size)
            c.drawString(x, self.y, line)
            self.y -= font_size + (LINE_SPACING - font_size)

    def _draw_wrapped_text(
        self,
        text: str,
        x: float,
        max_width: float,
        font_size: float,
        first_line_offset: float = 0,
    ) -> None:
        """Draw text with word wrapping. Updates self.y."""
        c = self.c
        words = text.split()
        line = ""
        line_num = 0

        for word in words:
            test_line = f"{line} {word}".strip()
            w = c.stringWidth(test_line, FONT_NAME, font_size)
            effective_width = max_width - (first_line_offset if line_num == 0 else 0)

            if w > effective_width and line:
                c.setFont(FONT_NAME, font_size)
                c.drawString(x, self.y, line)
                self.y -= font_size + (LINE_SPACING - font_size)
                line = word
                line_num += 1
            else:
                line = test_line

        if line:
            c.setFont(FONT_NAME, font_size)
            c.drawString(x, self.y, line)
            self.y -= font_size + (LINE_SPACING - font_size)

    def _trim_bullets(self, tailored: TailoredResume) -> None:
        """Trim least-relevant bullets to fit on one page."""
        # Remove one bullet from each work entry that has 3+ bullets
        for job in tailored.work_history:
            highlights = job.get("highlights", [])
            if len(highlights) > 2:
                job["highlights"] = highlights[:2]

        # Remove one bullet from projects with 2+ bullets
        for proj in tailored.projects:
            highlights = proj.get("highlights", [])
            if len(highlights) > 1:
                proj["highlights"] = highlights[:1]
