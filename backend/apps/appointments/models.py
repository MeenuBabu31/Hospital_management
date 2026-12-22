"""Appointment model with conflict-prevention constraints and history preservation."""
import secrets
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from apps.departments.models import Department
from apps.doctors.models import DoctorLeave, DoctorProfile
from apps.patients.models import PatientProfile


class AppointmentStatus(models.TextChoices):
    BOOKED = "BOOKED", "Booked"
    CONFIRMED = "CONFIRMED", "Confirmed"
    CHECKED_IN = "CHECKED_IN", "Checked In"
    IN_CONSULTATION = "IN_CONSULTATION", "In Consultation"
    COMPLETED = "COMPLETED", "Completed"
    NO_SHOW = "NO_SHOW", "No Show"
    CANCELLED = "CANCELLED", "Cancelled"
    RESCHEDULED = "RESCHEDULED", "Rescheduled"
    AFFECTED_BY_LEAVE = "AFFECTED_BY_LEAVE", "Affected by Doctor Leave"


ACTIVE_BOOKED_STATUSES = (
    AppointmentStatus.BOOKED,
    AppointmentStatus.CONFIRMED,
    AppointmentStatus.CHECKED_IN,
    AppointmentStatus.IN_CONSULTATION,
)

def generate_appointment_reference() -> str:
    stamp = timezone.localdate().strftime("%Y%m%d")
    token = "".join(secrets.choice("23456789ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(6))
    return f"APT-{stamp}-{token}"


class Appointment(models.Model):
    """Represents a patient-doctor consultation slot with full reschedule history."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reference_number = models.CharField(max_length=32, unique=True, db_index=True)
    patient = models.ForeignKey(
        PatientProfile,
        on_delete=models.CASCADE,
        related_name="appointments",
        null=True,
        blank=True,
    )
    is_guest = models.BooleanField(default=False, db_index=True)
    guest_name = models.CharField(max_length=150, blank=True)
    guest_email = models.EmailField(blank=True)
    guest_phone = models.CharField(max_length=20, blank=True)
    guest_manage_token_hash = models.CharField(max_length=128, blank=True)
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.PROTECT, related_name="appointments")
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="appointments")
    appointment_date = models.DateField(db_index=True)
    start_time = models.TimeField()
    end_time = models.TimeField()
    booking_number = models.PositiveIntegerField()
    status = models.CharField(
        max_length=24,
        choices=AppointmentStatus.choices,
        default=AppointmentStatus.BOOKED,
        db_index=True,
    )
    checked_in_at = models.DateTimeField(null=True, blank=True)
    consultation_started_at = models.DateTimeField(null=True, blank=True)
    visited_at = models.DateTimeField(null=True, blank=True)
    queue_number = models.PositiveIntegerField(null=True, blank=True)
    reason = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    previous_appointment = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="rescheduled_to",
    )
    reschedule_reason = models.CharField(max_length=255, blank=True)
    affected_by_leave = models.ForeignKey(
        DoctorLeave,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="affected_appointments",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_appointments",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "appointments_appointment"
        ordering = ["appointment_date", "start_time", "booking_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["doctor", "appointment_date", "start_time", "booking_number"],
                name="appointments_unique_session_booking_number",
            ),
            models.CheckConstraint(
                condition=(
                    (Q(is_guest=False) & Q(patient__isnull=False))
                    | (
                        Q(is_guest=True)
                        & Q(patient__isnull=True)
                        & ~Q(guest_name="")
                        & (~Q(guest_email="") | ~Q(guest_phone=""))
                    )
                ),
                name="appointments_valid_patient_or_guest",
            ),
        ]
        indexes = [
            models.Index(fields=["patient", "appointment_date"]),
            models.Index(fields=["doctor", "appointment_date", "status"]),
        ]

    @property
    def display_patient_name(self) -> str:
        if not self.patient_id:
            return self.guest_name
        if self.patient.user.is_deleted:
            return "Deleted Patient"
        return self.patient.user.full_name

    def __str__(self) -> str:
        return f"{self.reference_number} ({self.appointment_date} {self.start_time})"
