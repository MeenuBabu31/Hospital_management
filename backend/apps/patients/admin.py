"""Django admin registration for patient profiles."""
from django.contrib import admin

from apps.patients.models import PatientProfile


@admin.register(PatientProfile)
class PatientProfileAdmin(admin.ModelAdmin):
    list_display = ["user", "gender", "blood_group", "updated_at"]
    search_fields = ["user__email", "user__full_name", "user__registration_number"]
