"""
Notification Service — Email alerts for visitor arrivals.

Supports two notification backends:
    1. SMTP (standard email server)
    2. Microsoft Graph API (Office 365 send mail)

The contact person configured in AEOS receives an email when their
visitor completes the kiosk check-in.
"""

import logging
import os
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional

logger = logging.getLogger("notification")


class NotificationService:
    """Send email notifications for visitor arrivals."""

    def __init__(self):
        self.enabled = os.getenv("NOTIFY_ENABLED", "true").lower() in ("true", "1")
        self.smtp_host = os.getenv("SMTP_HOST", "")
        self.smtp_port = int(os.getenv("SMTP_PORT", "587"))
        self.smtp_user = os.getenv("SMTP_USER", "")
        self.smtp_password = os.getenv("SMTP_PASSWORD", "")
        self.smtp_use_tls = os.getenv("SMTP_USE_TLS", "true").lower() in ("true", "1")
        self.from_email = os.getenv("NOTIFY_FROM_EMAIL", "kiosk@example.com")
        self.from_name = os.getenv("NOTIFY_FROM_NAME", "Borne Visiteurs AEOS")
        self.site_name = os.getenv("KIOSK_SITE_NAME", "Accueil Principal")

    def send_visitor_arrival(
        self,
        contact_email: str,
        contact_name: str,
        visitor_name: str,
        visitor_company: str,
        visit_reason: str,
        arrival_time: datetime,
    ) -> bool:
        """
        Send a visitor arrival notification to the contact person.

        Args:
            contact_email: Contact person's email address.
            contact_name: Contact person's first name.
            visitor_name: Full name of the visitor.
            visitor_company: Visitor's company.
            visit_reason: Purpose of the visit.
            arrival_time: Check-in timestamp.
        """
        if not self.enabled:
            logger.info("Notifications disabled — skipping email to %s", contact_email)
            return False

        if not contact_email:
            logger.warning("No email for contact person — skipping notification")
            return False

        subject = f"Visite — {visitor_name} est arrivé(e) à {self.site_name}"

        html_body = f"""
        <div style="font-family: 'Segoe UI', sans-serif; max-width: 500px; margin: 0 auto;
                    padding: 24px; background: #f8f9fa; border-radius: 12px;">
            <h2 style="color: #1a1d27; margin-bottom: 16px;">
                Votre visiteur est arrivé
            </h2>
            <p>Bonjour {contact_name},</p>
            <p>Un visiteur vous attend à <strong>{self.site_name}</strong> :</p>

            <table style="width: 100%; border-collapse: collapse; margin: 16px 0;">
                <tr>
                    <td style="padding: 8px; color: #666;">Nom</td>
                    <td style="padding: 8px; font-weight: 600;">{visitor_name}</td>
                </tr>
                <tr style="background: #fff;">
                    <td style="padding: 8px; color: #666;">Entreprise</td>
                    <td style="padding: 8px;">{visitor_company or '—'}</td>
                </tr>
                <tr>
                    <td style="padding: 8px; color: #666;">Motif</td>
                    <td style="padding: 8px;">{visit_reason or '—'}</td>
                </tr>
                <tr style="background: #fff;">
                    <td style="padding: 8px; color: #666;">Arrivée</td>
                    <td style="padding: 8px;">{arrival_time.strftime('%H:%M — %d/%m/%Y')}</td>
                </tr>
            </table>

            <p style="color: #666; font-size: 0.85em;">
                Le visiteur a reçu un QR code pour le lecteur Nedap Invite.
                Merci de venir l'accueillir.
            </p>
        </div>
        """

        return self._send_smtp(contact_email, subject, html_body)

    def _send_smtp(self, to_email: str, subject: str, html_body: str) -> bool:
        """Send email via SMTP."""
        if not self.smtp_host:
            logger.warning("SMTP not configured — email not sent to %s", to_email)
            return False

        try:
            msg = MIMEMultipart("alternative")
            msg["From"] = f"{self.from_name} <{self.from_email}>"
            msg["To"] = to_email
            msg["Subject"] = subject
            msg.attach(MIMEText(html_body, "html", "utf-8"))

            with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=10) as server:
                if self.smtp_use_tls:
                    server.starttls()
                if self.smtp_user:
                    server.login(self.smtp_user, self.smtp_password)
                server.send_message(msg)

            logger.info("Email sent to %s: %s", to_email, subject)
            return True

        except Exception as exc:
            logger.error("SMTP send failed to %s: %s", to_email, exc)
            return False
