"""Doctor profile, consulting schedules, slot overrides, and leave models."""
from datetime import time
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.departments.models import Department


class DayOfWeek(models.IntegerChoices):
    MONDAY = 0, "Monday"
    TUESDAY = 1, "Tuesday"
    WEDNESDAY = 2, "Wednesday"
    THURSDAY = 3, "Thursday"
    FRIDAY = 4, "Friday"
    SATURDAY = 5, "Saturday"
    SUNDAY = 6, "Sunday"


class DoctorProfile(models.Model):
    """Doctor metadata linked 1-to-1 with a DOCTOR User."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="doctor_profile",
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="doctors",
    )
    specialization = models.CharField(max_length=120)
    qualification = models.CharField(max_length=150, blank=True)
    license_number = models.CharField(max_length=64, unique=True)
    consultation_duration_minutes = models.PositiveSmallIntegerField(default=15)
    bio = models.TextField(blank=True)
    is_available = models.BooleanField(default=True, db_index=True)
    onboarding_confirmed = models.BooleanField(default=False)
    schedule_verified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "doctors_doctor_profile"
        ordering = ["user__full_name"]

    def clean(self) -> None:
        super().clean()
        if self.consultation_duration_minutes < 5 or self.consultation_duration_minutes > 180:
            raise ValidationError({"consultation_duration_minutes": "Duration must be between 5 and 180 minutes."})

    def __str__(self) -> str:
        return f"Dr. {self.user.full_name} ({self.department.name})"


class DepartmentCorrectionStatus(models.TextChoices):
    PENDING = "PENDING", "Pending Review"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"


class DoctorDepartmentCorrectionRequest(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name="department_correction_requests")
    current_department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="doctor_correction_from")
    requested_department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="doctor_correction_to")
    reason = models.CharField(max_length=500)
    status = models.CharField(max_length=16, choices=DepartmentCorrectionStatus.choices, default=DepartmentCorrectionStatus.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "doctors_department_correction_request"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["doctor"], condition=models.Q(status=DepartmentCorrectionStatus.PENDING),
                name="doctors_one_pending_department_correction",
            ),
        ]


class DoctorSchedule(models.Model):
    """Recurring weekly consulting day and time window for a doctor."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name="schedules")
    day_of_week = models.PositiveSmallIntegerField(choices=DayOfWeek.choices, db_index=True)
    start_time = models.TimeField()
    end_time = models.TimeField()
    break_start_time = models.TimeField(null=True, blank=True)
    break_end_time = models.TimeField(null=True, blank=True)
    slot_duration_minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "doctors_doctor_schedule"
        ordering = ["day_of_week", "start_time"]
        constraints = [
            models.UniqueConstraint(
                fields=["doctor", "day_of_week", "start_time"],
                name="doctors_unique_schedule_window",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.start_time >= self.end_time:
            raise ValidationError({"end_time": "End time must be after start time."})
        if (self.break_start_time is None) != (self.break_end_time is None):
            raise ValidationError("Provide both break start and end times, or leave both blank.")
        if self.break_start_time is not None:
            if self.break_start_time >= self.break_end_time:
                raise ValidationError({"break_end_time": "Break end must be after break start."})
            if self.break_start_time < self.start_time or self.break_end_time > self.end_time:
                raise ValidationError("The break must be within the consulting hours.")
        if self.slot_duration_minutes is not None and (self.slot_duration_minutes < 5 or self.slot_duration_minutes > 180):
            raise ValidationError({"slot_duration_minutes": "Slot duration must be between 5 and 180 minutes."})
        if self.is_active and self.doctor_id is not None:
            overlap = (
                DoctorSchedule.objects.filter(
                    doctor_id=self.doctor_id,
                    day_of_week=self.day_of_week,
                    is_active=True,
                    start_time__lt=self.end_time,
                    end_time__gt=self.start_time,
                )
                .exclude(pk=self.pk)
                .exists()
            )
            if overlap:
                raise ValidationError("Schedule window overlaps an existing active consulting schedule on this day.")

    def __str__(self) -> str:
        return f"{self.doctor} - {self.get_day_of_week_display()} {self.start_time}-{self.end_time}"


class DoctorRoundsSchedule(models.Model):
    """Recurring doctor rounds hours, independent of appointment availability."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name="rounds_schedules")
    day_of_week = models.PositiveSmallIntegerField(choices=DayOfWeek.choices, db_index=True)
    start_time = models.TimeField()
    end_time = models.TimeField()
    notes = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "doctors_rounds_schedule"
        ordering = ["day_of_week", "start_time"]
        constraints = [
            models.UniqueConstraint(fields=["doctor", "day_of_week", "start_time"], name="doctors_unique_rounds_start"),
        ]

    def clean(self) -> None:
        super().clean()
        if self.start_time >= self.end_time:
            raise ValidationError({"end_time": "Rounds end time must be after start time."})
        if self.is_active and self.doctor_id is not None:
            overlap = DoctorRoundsSchedule.objects.filter(
                doctor_id=self.doctor_id,
                day_of_week=self.day_of_week,
                is_active=True,
                start_time__lt=self.end_time,
                end_time__gt=self.start_time,
            ).exclude(pk=self.pk).exists()
            if overlap:
                raise ValidationError("Rounds hours overlap another active rounds schedule on this day.")

    def __str__(self) -> str:
        return f"{self.doctor} rounds - {self.get_day_of_week_display()} {self.start_time}-{self.end_time}"


class DoctorSlotOverride(models.Model):
    """Date-specific extra slots, blocked time windows, or full-day holidays."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name="slot_overrides")
    date = models.DateField(db_index=True)
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    is_available = models.BooleanField(default=False)
    reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "doctors_slot_override"
        ordering = ["date", "start_time"]

    def clean(self) -> None:
        super().clean()
        has_start = self.start_time is not None
        has_end = self.end_time is not None
        if has_start != has_end:
            raise ValidationError("Both start_time and end_time must be provided together, or both omitted for a full day.")
        if has_start and has_end and self.start_time >= self.end_time:
            raise ValidationError({"end_time": "End time must be after start time."})
        if not has_start and self.is_available:
            raise ValidationError("Full-day overrides are only valid for marking unavailable holidays.")


class LeaveType(models.TextChoices):
    NORMAL = "NORMAL", "Normal Leave"
    EMERGENCY = "EMERGENCY", "Emergency Leave"


class LeaveStatus(models.TextChoices):
    PENDING = "PENDING", "Pending Review"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"
    AUTO_APPROVED = "AUTO_APPROVED", "Auto-Approved (Emergency)"


class DoctorLeave(models.Model):
    """Normal and emergency leave applications submitted by doctors."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    doctor = models.ForeignKey(DoctorProfile, on_delete=models.CASCADE, related_name="leaves")
    leave_type = models.CharField(max_length=16, choices=LeaveType.choices, default=LeaveType.NORMAL)
    start_date = models.DateField(db_index=True)
    end_date = models.DateField(db_index=True)
    reason = models.TextField()
    status = models.CharField(max_length=20, choices=LeaveStatus.choices, default=LeaveStatus.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_doctor_leaves",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "doctors_doctor_leave"
        ordering = ["-created_at"]

    def clean(self) -> None:
        super().clean()
        if self.start_date > self.end_date:
            raise ValidationError({"end_date": "End date cannot precede start date."})

    def __str__(self) -> str:
        return f"{self.doctor} [{self.leave_type}/{self.status}] {self.start_date}..{self.end_date}"


def generate_time_slots(start_t: time, end_t: time, duration_minutes: int) -> list[tuple[time, time]]:
    """Split a time window into non-overlapping consultation slots."""
    from datetime import datetime, timedelta

    base_date = datetime(2000, 1, 1)
    cursor = datetime.combine(base_date.date(), start_t)
    limit = datetime.combine(base_date.date(), end_t)
    step = timedelta(minutes=duration_minutes)
    slots: list[tuple[time, time]] = []
    while cursor + step <= limit:
        nxt = cursor + step
        slots.append((cursor.time(), nxt.time()))
        cursor = nxt
    return slots
