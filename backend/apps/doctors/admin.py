"""Django admin registration for doctors, schedules, overrides, and leaves."""
from django.contrib import admin

from apps.doctors.models import DoctorLeave, DoctorProfile, DoctorSchedule, DoctorSlotOverride


@admin.register(DoctorProfile)
class DoctorProfileAdmin(admin.ModelAdmin):
    list_display = ["user", "department", "specialization", "license_number", "is_available"]
    list_filter = ["department", "is_available"]
    search_fields = ["user__full_name", "user__email", "license_number"]


@admin.register(DoctorSchedule)
class DoctorScheduleAdmin(admin.ModelAdmin):
    list_display = ["doctor", "day_of_week", "start_time", "end_time", "break_start_time", "break_end_time", "slot_duration_minutes", "is_active"]
    list_filter = ["day_of_week", "is_active"]


@admin.register(DoctorSlotOverride)
class DoctorSlotOverrideAdmin(admin.ModelAdmin):
    list_display = ["doctor", "date", "start_time", "end_time", "is_available", "reason"]
    list_filter = ["is_available", "date"]


@admin.register(DoctorLeave)
class DoctorLeaveAdmin(admin.ModelAdmin):
    list_display = ["doctor", "leave_type", "start_date", "end_date", "status", "created_at"]
    list_filter = ["leave_type", "status"]
