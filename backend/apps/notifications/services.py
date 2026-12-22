"""Notification dispatch services for in-app, Email (Gmail SMTP), and SMS."""
import json
import logging
import urllib.request

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from apps.notifications.models import Notification, NotificationCategory

logger = logging.getLogger(__name__)


class EmailDeliveryService:
    """Email transport kept separate from notification and authentication rules."""

    @staticmethod
    def send_email(*, subject: str, message: str, recipient: str) -> bool:
        return send_mail(
            subject=subject,
            message=message,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[recipient],
            fail_silently=False,
        ) == 1


class SMSService:
    """Dispatches through an explicitly configured webhook SMS provider."""

    @staticmethod
    def send_sms(phone: str, message: str) -> bool:
        if not phone:
            return False
        if getattr(settings, "SMS_PROVIDER", "") != "webhook":
            return False
        webhook_url = getattr(settings, "SMS_WEBHOOK_URL", "").strip()
        if not webhook_url:
            return False
        payload = json.dumps({"to": phone, "message": message}).encode("utf-8")
        req = urllib.request.Request(
            webhook_url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        api_key = getattr(settings, "SMS_API_KEY", "").strip()
        if api_key:
            req.add_header("Authorization", f"Bearer {api_key}")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return 200 <= resp.status < 300
        except Exception as exc:
            logger.warning("SMS delivery failed (error_type=%s).", type(exc).__name__)
            return False


class NotificationService:
    """Unified notification dispatcher for in-app, email, and SMS channels."""

    @staticmethod
    def notify_user(
        *,
        recipient,
        title: str,
        message: str,
        category: str = NotificationCategory.SYSTEM,
        send_email: bool = True,
        send_sms: bool = False,
        metadata: dict | None = None,
        email_subject: str | None = None,
    ) -> Notification:
        email_sent = False
        sms_sent = False

        if send_email and recipient.email:
            try:
                email_sent = EmailDeliveryService.send_email(
                    subject=email_subject or f"[MediCare] {title}",
                    message=message,
                    recipient=recipient.email,
                )
            except Exception as exc:
                logger.warning("Email notification failed (error_type=%s).", type(exc).__name__)

        if send_sms and recipient.phone:
            sms_sent = SMSService.send_sms(recipient.phone, f"{title}: {message}")

        return Notification.objects.create(
            recipient=recipient,
            title=title[:150],
            message=message,
            category=category,
            channel_email_sent=email_sent,
            channel_sms_sent=sms_sent,
            metadata=metadata or {},
        )

    @staticmethod
    def notify_guest(
        *,
        email: str = "",
        phone: str = "",
        title: str,
        message: str,
    ) -> tuple[bool, bool]:
        """Deliver email and/or SMS notifications for guest bookings without a User record."""
        email_sent = False
        sms_sent = False

        if email:
            try:
                email_sent = EmailDeliveryService.send_email(
                    subject=f"[MediCare] {title}",
                    message=message,
                    recipient=email,
                )
            except Exception as exc:
                logger.warning("Guest email notification failed (%s).", type(exc).__name__)

        if phone:
            sms_sent = SMSService.send_sms(phone, f"{title}: {message}")

        return email_sent, sms_sent

    @staticmethod
    def mark_read(notification: Notification) -> Notification:
        if not notification.is_read:
            notification.is_read = True
            notification.read_at = timezone.now()
            notification.save(update_fields=["is_read", "read_at"])
        return notification
