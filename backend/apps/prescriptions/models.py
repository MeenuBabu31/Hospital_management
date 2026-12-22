"""Prescription and PrescriptionItem models."""
import uuid

from django.conf import settings
from django.db import models

from apps.appointments.models import Appointment
from apps.doctors.models import DoctorProfile
from apps.patients.models import PatientProfile


class Prescription(models.Model):
    """Medical prescription linked to a doctor-assigned appointment."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    appointment = models.OneToOneField(
        Appointment,
        on_delete=models.CASCADE,
        related_name="prescription",
    )
    patient = models.ForeignKey(PatientProfile, on_delete=models.CASCADE, related_name="prescriptions")
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.PROTECT, related_name="prescriptions")
    diagnosis_summary = models.CharField(max_length=255)
    reason_for_visit = models.TextField(blank=True)
    clinical_observations = models.TextField(blank=True)
    clinical_notes = models.TextField(blank=True)
    doctor_advice = models.TextField(blank=True)
    follow_up_date = models.DateField(null=True, blank=True)
    follow_up_instructions = models.TextField(blank=True)
    consultation_at = models.DateTimeField(null=True, blank=True)
    is_dispensed = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "prescriptions_prescription"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Rx for {self.appointment.reference_number}"


class PrescriptionItem(models.Model):
    """Individual prescribed medicine entry inside a prescription."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    prescription = models.ForeignKey(Prescription, on_delete=models.CASCADE, related_name="items")
    medicine = models.ForeignKey(
        "pharmacy.Medicine",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="prescription_items",
    )
    medicine_name = models.CharField(max_length=150)
    dosage = models.CharField(max_length=80)
    frequency = models.CharField(max_length=80)
    duration_days = models.PositiveSmallIntegerField(default=1)
    quantity = models.PositiveIntegerField(default=1)
    instructions = models.CharField(max_length=255, blank=True)
    route = models.CharField(max_length=40, blank=True)
    food_instruction = models.CharField(max_length=40, blank=True)

    class Meta:
        db_table = "prescriptions_item"

    def __str__(self) -> str:
        return f"{self.medicine_name} ({self.dosage})"


class PrescriptionLabTest(models.Model):
    class Status(models.TextChoices):
        ORDERED = "ORDERED", "Ordered"
        COMPLETED = "COMPLETED", "Completed"
        CANCELLED = "CANCELLED", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    prescription = models.ForeignKey(Prescription, on_delete=models.CASCADE, related_name="lab_tests")
    name = models.CharField(max_length=150)
    reason = models.CharField(max_length=255, blank=True)
    instructions = models.TextField(blank=True)
    recommended_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ORDERED)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "prescriptions_lab_test"
        ordering = ["recommended_date", "name"]


class PrescriptionRevision(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    prescription = models.ForeignKey(Prescription, on_delete=models.CASCADE, related_name="revisions")
    revision_number = models.PositiveIntegerField()
    snapshot = models.JSONField()
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "prescriptions_revision"
        ordering = ["-revision_number"]
        constraints = [
            models.UniqueConstraint(fields=["prescription", "revision_number"], name="prescriptions_unique_revision_number"),
        ]


class FollowUpReminder(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    prescription = models.ForeignKey(Prescription, on_delete=models.CASCADE, related_name="reminders")
    reminder_date = models.DateField()
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "prescriptions_follow_up_reminder"
        constraints = [
            models.UniqueConstraint(fields=["prescription", "reminder_date"], name="prescriptions_unique_followup_reminder"),
        ]
