"""AgentMail inbox monitor — detects recruiter replies and updates application status.

How it works:
  - Lists all messages in the AgentMail inbox.
  - For each message not yet seen (tracked via seen_ids in run_state.json):
    * Tries to match sender domain or subject keywords to a company in applications.csv.
    * Classifies the message (recruiter_reply, interview_request, rejection, auto_confirm).
    * Updates the application row status in applications.csv.
    * Sends a Discord notification.
  - Designed to be called at the start/end of each pipeline run.

AgentMail Python SDK: `pip install agentmail`
Docs: https://docs.agentmail.to
"""

import logging
import re
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Inbox ID is the full email address: e.g. winton@jobclaw.agentmail.to
# Classifications based on subject/body keywords
_REJECTION_KEYWORDS = [
    "unfortunately", "not moving forward", "decided not to", "not a fit",
    "other candidates", "not selected", "won't be moving", "filled the position",
    "decided to move on", "not the right fit",
]
_INTERVIEW_KEYWORDS = [
    "interview", "schedule a call", "phone screen", "meet with", "calendly",
    "book a time", "zoom link", "video call", "chat with", "speak with",
    "availability", "introductory call",
]
_AUTO_CONFIRM_KEYWORDS = [
    "thank you for applying", "we received your application", "application received",
    "we'll review", "will be in touch", "application has been submitted",
    "successfully applied",
]


def _classify_email(subject: str, body: str) -> str:
    """Return one of: interview_request, rejection, auto_confirm, recruiter_reply."""
    text = (subject + " " + body).lower()

    if any(kw in text for kw in _INTERVIEW_KEYWORDS):
        return "interview_request"
    if any(kw in text for kw in _REJECTION_KEYWORDS):
        return "rejection"
    if any(kw in text for kw in _AUTO_CONFIRM_KEYWORDS):
        return "auto_confirm"
    return "recruiter_reply"


def _extract_company_from_email(sender_email: str) -> str:
    """Guess company name from sender email domain."""
    if not sender_email or "@" not in sender_email:
        return ""
    domain = sender_email.split("@")[-1].lower()
    # Strip common ATS/mail domains that aren't the company
    ats_domains = {
        "greenhouse.io", "lever.co", "ashbyhq.com", "workable.com",
        "jobvite.com", "icims.com", "taleo.net", "myworkdayjobs.com",
        "smartrecruiters.com", "bamboohr.com", "linkedin.com", "indeed.com",
        "noreply.com", "notifications.com", "mail.com", "no-reply.com",
    }
    if domain in ats_domains:
        return ""
    # Strip TLD and www
    company = re.sub(r"\.(com|io|co|ai|org|net|us|co\.uk)$", "", domain)
    company = re.sub(r"^(mail|jobs|careers|hr|recruiting|talent|apply)\.", "", company)
    return company.replace("-", " ").replace("_", " ").title()


def _match_company(email_company: str, subject: str, applications: list[dict]) -> Optional[dict]:
    """Find the best matching application row for an incoming email."""
    if not applications:
        return None

    candidates = []

    for row in applications:
        company = row.get("company", "").lower()

        # Match by extracted company name from sender domain
        if email_company and email_company.lower() in company:
            candidates.append((row, 0.9))
            continue
        if company and company in email_company.lower():
            candidates.append((row, 0.8))
            continue

        # Match by company name appearing in subject line
        subject_lower = subject.lower()
        if company and company in subject_lower:
            candidates.append((row, 0.7))
            continue

    if not candidates:
        return None

    # Return best match
    candidates.sort(key=lambda x: x[1], reverse=True)
    return candidates[0][0]


def _status_for_classification(classification: str) -> str:
    return {
        "interview_request": "interview_scheduled",
        "rejection": "rejected",
        "auto_confirm": "applied",  # no change needed
        "recruiter_reply": "replied",
    }.get(classification, "replied")


def check_for_replies(
    api_key: str,
    inbox_id: str,
    applications_file: Path,
    webhook_url: str,
    seen_message_ids: set[str],
) -> tuple[list[str], set[str]]:
    """
    Poll the AgentMail inbox and process any new messages.

    Args:
        api_key: AgentMail API key.
        inbox_id: The full inbox email address (e.g. winton@jobclaw.agentmail.to).
        applications_file: Path to applications.csv for status updates.
        webhook_url: Discord webhook for notifications.
        seen_message_ids: Set of message IDs already processed (mutated in place).

    Returns:
        (new_events, updated_seen_ids) where new_events is a list of human-readable
        strings describing what happened.
    """
    if not api_key or not inbox_id:
        logger.debug("AgentMail not configured, skipping email monitor")
        return [], seen_message_ids

    try:
        from agentmail import AgentMail
    except ImportError:
        logger.warning("agentmail package not installed — run: pip install agentmail")
        return [], seen_message_ids

    from .tracking import _read_all_rows, update_status
    from .notifications import send_discord

    client = AgentMail(api_key=api_key)
    events: list[str] = []

    try:
        messages_response = client.inboxes.messages.list(inbox_id=inbox_id)
        messages = getattr(messages_response, "messages", []) or []
    except Exception as e:
        logger.error(f"AgentMail list messages failed: {e}")
        return [], seen_message_ids

    applications = _read_all_rows(applications_file) if applications_file.exists() else []

    for msg in messages:
        msg_id = getattr(msg, "id", None) or getattr(msg, "message_id", None)
        if not msg_id or msg_id in seen_message_ids:
            continue

        seen_message_ids.add(msg_id)

        subject = getattr(msg, "subject", "") or ""
        sender = getattr(msg, "from_", "") or getattr(msg, "sender", "") or ""
        body = getattr(msg, "text", "") or getattr(msg, "body", "") or ""

        classification = _classify_email(subject, body)

        # Skip pure auto-confirms — they're noise; we already logged the application
        if classification == "auto_confirm":
            logger.debug(f"Auto-confirm skipped: {subject[:60]}")
            continue

        email_company = _extract_company_from_email(sender)
        matched_row = _match_company(email_company, subject, applications)

        status = _status_for_classification(classification)
        company_name = email_company or "Unknown Company"
        role_name = ""

        if matched_row:
            company_name = matched_row.get("company", company_name)
            role_name = matched_row.get("role", "")
            job_url = matched_row.get("job_url", "")
            update_status(applications_file, job_url, status, notes=f"Email: {subject[:80]}")
            logger.info(f"Updated {company_name} → {status}")

        event_msg = f"{classification.replace('_', ' ').title()}: {role_name} @ {company_name}"
        events.append(event_msg)

        # Discord notification
        _notify_email_event(webhook_url, send_discord, classification, company_name, role_name, subject, matched_row)

    return events, seen_message_ids


def _notify_email_event(
    webhook_url: str,
    send_discord_fn,
    classification: str,
    company: str,
    role: str,
    subject: str,
    matched_row: Optional[dict],
) -> None:
    if not webhook_url:
        return

    color_map = {
        "interview_request": 0x9B59B6,  # purple
        "rejection": 0x95A5A6,           # grey
        "recruiter_reply": 0x1ABC9C,     # teal
    }
    color = color_map.get(classification, 0x3498DB)
    job_url = matched_row.get("job_url", "") if matched_row else ""

    label = classification.replace("_", " ").title()
    embed = {
        "title": f"📬 {label}: {role} @ {company}" if role else f"📬 {label}: {company}",
        "url": job_url or None,
        "description": f"**Subject:** {subject[:200]}",
        "color": color,
        "footer": {"text": "JobClaw Email Monitor"},
    }
    send_discord_fn(webhook_url, embed)
