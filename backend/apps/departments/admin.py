"""Django admin registration for departments."""
from django.contrib import admin

from apps.departments.models import Department


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ["name", "code", "floor_location", "is_active", "updated_at"]
    list_filter = ["is_active"]
    search_fields = ["name", "code"]
