"""
Account emails (verification, password reset, invitations).

EMAIL_BACKEND=log records emails in memory and the log instead of sending them; links are
logged only in development and testing, so tokens never reach production logs.
EMAIL_BACKEND=smtp sends through SMTP_HOST (any provider: SES, SendGrid, Postmark, Mailgun...).
"""
import logging
import smtplib
from dataclasses import dataclass
from email.message import EmailMessage

from app.core.config import get_settings

logger = logging.getLogger(__name__)


@dataclass
class SentEmail:
    to: str
    subject: str
    body: str


outbox: list[SentEmail] = []   # log backend only; read by tests and local development


def send_email(to: str, subject: str, body: str) -> None:
    settings = get_settings()
    if settings.EMAIL_BACKEND == "smtp":
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = settings.EMAIL_FROM, to, subject
        msg.set_content(body)
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as smtp:
            if settings.SMTP_STARTTLS:
                smtp.starttls()
            if settings.SMTP_USERNAME:
                smtp.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD)
            smtp.send_message(msg)
        return
    outbox.append(SentEmail(to, subject, body))
    if settings.APP_ENV.lower() in ("development", "testing"):
        logger.warning("email (not sent, EMAIL_BACKEND=log) to %s: %s\n%s", to, subject, body)
    else:
        logger.warning("email (not sent, EMAIL_BACKEND=log) to %s: %s [body withheld]", to, subject)
