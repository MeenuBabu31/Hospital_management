"""In-app notification model tracking email and SMS delivery flags."""
import uuid

from django.conf import settings
from django.db import models


class NotificationCategory(models.TextChoices):
    APPOINTMENT = "APPOINTMENT", "Appointment"
    EMERGENCY_LEAVE = "EMERGENCY_LEAVE", "Emergency Leave"
    PHARMACY = "PHARMACY", "Pharmacy Alert"
    SYSTEM = "SYSTEM", "System"


class Notification(models.Model):
    """Stores user-facing notifications visible on dashboards."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    title = models.CharField(max_length=150)
    message = models.TextField()
    category = models.CharField(
        max_length=24,
        choices=NotificationCategory.choices,
        default=NotificationCategory.SYSTEM,
        db_index=True,
    )
    channel_email_sent = models.BooleanField(default=False)
    channel_sms_sent = models.BooleanField(default=False)
    metadata = models.JSONField(default=dict, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "notifications_notification"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["recipient", "is_read", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.category}: {self.title} -> {self.recipient.email}"
