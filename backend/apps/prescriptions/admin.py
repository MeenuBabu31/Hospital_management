"""Django admin registration for prescriptions."""
from django.contrib import admin

from apps.prescriptions.models import Prescription, PrescriptionItem


class PrescriptionItemInline(admin.TabularInline):
    model = PrescriptionItem
    extra = 0


@admin.register(Prescription)
class PrescriptionAdmin(admin.ModelAdmin):
    list_display = ["appointment", "patient", "doctor", "is_dispensed", "created_at"]
    list_filter = ["is_dispensed"]
    inlines = [PrescriptionItemInline]
