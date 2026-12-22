"""Models for guest appointment OTP verification in the public chatbot."""
import uuid

from django.db import models
from django.utils import timezone

from apps.appointments.models import Appointment


class GuestOTPChannel(models.TextChoices):
    EMAIL = "EMAIL", "Email"
    SMS = "SMS", "SMS"


class GuestOTPUse(models.TextChoices):
    BOOKING = "BOOKING", "Guest booking confirmation"
    APPOINTMENT_TRACKING = "APPOINTMENT_TRACKING", "Guest appointment tracking"


class GuestBookingOTP(models.Model):
    """Stores hashed short-lived OTP challenges for guest booking and tracking."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    challenge_id = models.UUIDField(db_index=True)
    use = models.CharField(max_length=24, choices=GuestOTPUse.choices, default=GuestOTPUse.BOOKING, db_index=True)
    appointment = models.ForeignKey(
        Appointment,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="guest_tracking_otps",
    )
    contact_channel = models.CharField(max_length=10, choices=GuestOTPChannel.choices)
    contact_target = models.CharField(max_length=254, db_index=True)
    otp_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "chatbot_guest_booking_otp"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["challenge_id", "created_at"]),
            models.Index(fields=["contact_target", "created_at"]),
        ]

    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at
