"""Django admin registration for staff profiles and tasks."""
from django.contrib import admin

from apps.staff.models import StaffProfile, StaffTask


@admin.register(StaffProfile)
class StaffProfileAdmin(admin.ModelAdmin):
    list_display = ["employee_code", "user", "department", "shift", "is_active"]
    list_filter = ["is_active", "department", "user__staff_subtype"]


@admin.register(StaffTask)
class StaffTaskAdmin(admin.ModelAdmin):
    list_display = ["title", "assigned_to", "priority", "status", "due_at"]
    list_filter = ["status", "priority"]
