"""SMTP sender — supports plain text body or text + .ics attachment."""
from __future__ import annotations

import smtplib
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional

from . import config


def send(to_email: str, to_name: str, subject: str, body_text: str,
         ics_content: Optional[str] = None, dry_run: bool = False) -> dict:
    """Send an email; if ics_content given, attach as both text/calendar inline + .ics file."""
    from_email = config.organizer_email()
    from_name = config.organizer_name()

    msg = MIMEMultipart("mixed")
    msg["From"] = f"{from_name} <{from_email}>"
    msg["To"] = f"{to_name} <{to_email}>" if to_name else to_email
    msg["Subject"] = subject

    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(body_text, "plain", "utf-8"))
    if ics_content:
        # Apple Mail / Outlook prefer text/calendar inline + .ics file attachment
        cal_part = MIMEText(ics_content, "calendar; method=REQUEST", "utf-8")
        alt.attach(cal_part)
    msg.attach(alt)

    if ics_content:
        attach = MIMEApplication(ics_content.encode("utf-8"), _subtype="ics", name="invite.ics")
        attach.add_header("Content-Disposition", "attachment", filename="invite.ics")
        msg.attach(attach)

    if dry_run:
        return {"sent": False, "dry_run": True, "to": to_email, "subject": subject}

    host = config.get("SMTP_HOST", "smtp.gmail.com")
    port = int(config.get("SMTP_PORT", "587"))
    user = config.require("SMTP_USER")
    pw = config.require("SMTP_PASS")
    with smtplib.SMTP(host, port, timeout=30) as s:
        s.ehlo()
        s.starttls()
        s.login(user, pw)
        s.send_message(msg)
    return {"sent": True, "to": to_email, "subject": subject}
