from __future__ import annotations

import smtplib
from email.message import EmailMessage

from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import encryptor
from app.models.notification import Notification
from app.models.user import User, UserIntegrationSettings


def create_notification(
    db: Session,
    user: User,
    kind: str,
    title: str,
    message: str,
    action_url: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    send_email: bool = True,
) -> Notification:
    email_status = "DISABLED" if not send_email else "NOT_CONFIGURED"
    email_error: str | None = None

    if send_email:
        integration = db.query(UserIntegrationSettings).filter(UserIntegrationSettings.user_id == user.id).first()
        smtp_host = (integration.smtp_host if integration and integration.smtp_enabled else None) or settings.SMTP_HOST
        smtp_port = (integration.smtp_port if integration and integration.smtp_enabled else None) or settings.SMTP_PORT
        smtp_user = (integration.smtp_user if integration and integration.smtp_enabled else None) or settings.SMTP_USER
        smtp_pass = (
            (encryptor.decrypt_str(integration.smtp_password_enc) if integration and integration.smtp_enabled else None)
            or settings.SMTP_PASSWORD
        )
        smtp_from = (integration.smtp_from if integration and integration.smtp_enabled else None) or settings.SMTP_FROM or smtp_user

        if smtp_host and smtp_from:
            try:
                msg = EmailMessage()
                msg["Subject"] = f"[ApplyFlow AI] {title}"
                msg["From"] = smtp_from
                msg["To"] = user.email
                msg.set_content(f"{message}\n\nOpen dashboard: {action_url or '/'}")
                with smtplib.SMTP(smtp_host, int(smtp_port), timeout=10) as server:
                    server.starttls()
                    if smtp_user and smtp_pass:
                        server.login(smtp_user, smtp_pass)
                    server.send_message(msg)
                email_status = "SENT"
            except Exception as exc:
                email_status = "FAILED"
                email_error = str(exc)

    notif = Notification(
        user_id=user.id,
        kind=kind,
        title=title,
        message=message,
        action_url=action_url,
        entity_type=entity_type,
        entity_id=entity_id,
        email_status=email_status,
        email_error=email_error,
    )
    db.add(notif)
    return notif

