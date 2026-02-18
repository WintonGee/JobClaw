"""Layout constants for resume PDF generation matching existing resume style."""

from reportlab.lib.units import inch
from reportlab.lib.pagesizes import letter
from reportlab.lib.colors import HexColor

# Page setup
PAGE_SIZE = letter
PAGE_WIDTH, PAGE_HEIGHT = PAGE_SIZE
MARGIN_LEFT = 0.65 * inch
MARGIN_RIGHT = 0.65 * inch
MARGIN_TOP = 0.5 * inch
MARGIN_BOTTOM = 0.5 * inch

CONTENT_WIDTH = PAGE_WIDTH - MARGIN_LEFT - MARGIN_RIGHT

# Fonts — the existing resume uses a serif font (likely Times or similar)
FONT_NAME = "Times-Roman"
FONT_BOLD = "Times-Bold"
FONT_ITALIC = "Times-Italic"
FONT_BOLD_ITALIC = "Times-BoldItalic"

# Font sizes (default 10pt, can shrink to 9pt if needed)
NAME_SIZE = 18
CONTACT_SIZE = 9.5
SECTION_HEADER_SIZE = 13
JOB_TITLE_SIZE = 10
COMPANY_SIZE = 10
BULLET_SIZE = 10
SKILLS_SIZE = 10
EDUCATION_SIZE = 10

# Spacing
LINE_SPACING = 13  # pts between lines
SECTION_SPACING = 8  # pts before section header
AFTER_SECTION_HEADER = 3  # pts after section header + rule
JOB_SPACING = 6  # pts between job entries
BULLET_INDENT = 18  # pts indent for bullets
BULLET_HANG = 10  # pts for bullet character width

# Colors
BLACK = HexColor("#000000")
BLUE_LINK = HexColor("#1155CC")
RULE_COLOR = HexColor("#CC0000")  # Red horizontal rules matching the resume
RULE_THICKNESS = 1.0

# Section order per strategy
SECTION_ORDERS = {
    "backend_infra": ["work_experience", "technical_skills", "projects", "education"],
    "fullstack_frontend": ["work_experience", "projects", "technical_skills", "education"],
    "ai_ml": ["work_experience", "technical_skills", "projects", "education"],
    "startup": ["work_experience", "projects", "technical_skills", "education"],
    "general": ["work_experience", "projects", "technical_skills", "education"],
}

# Work history order per strategy (indices into work_history array)
# 0=Mercor, 1=CoChat, 2=Ricoh, 3=Tribot
WORK_ORDER = {
    "backend_infra": [2, 0, 3, 1],    # Lead with Ricoh/AWS, then Mercor, Tribot, CoChat
    "fullstack_frontend": [1, 0, 2, 3],  # Lead with CoChat/React, then Mercor, Ricoh, Tribot
    "ai_ml": [0, 1, 2, 3],            # Lead with Mercor AI training
    "startup": [1, 0, 2, 3],          # Lead with Founder/CoChat
    "general": [0, 1, 2, 3],          # Default order
}
