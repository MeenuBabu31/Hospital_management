"""Django admin registration for appointments."""
from django.contrib import admin

from apps.appointments.models import Appointment


@admin.register(Appointment)
class AppointmentAdmin(admin.ModelAdmin):
    list_display = ["reference_number", "booking_number", "patient", "guest_name", "is_guest", "doctor", "department", "appointment_date", "start_time", "status"]
    list_filter = ["status", "is_guest", "department", "appointment_date"]
    search_fields = ["reference_number", "patient__user__email", "patient__user__registration_number", "guest_name", "guest_email", "guest_phone", "doctor__user__full_name"]
