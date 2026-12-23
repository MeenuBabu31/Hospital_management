"""Serializers for appointments, booking, rescheduling, and status updates."""
from django.core.exceptions import ObjectDoesNotExist
from rest_framework import serializers

from apps.appointments.models import Appointment, AppointmentStatus
from apps.doctors.models import DoctorProfile
from apps.patients.models import PatientProfile
from apps.patients.models import OPPayment
from apps.patients.op_services import OPService


class AppointmentSerializer(serializers.ModelSerializer):
    patient_name = serializers.SerializerMethodField()
    patient_registration_number = serializers.SerializerMethodField()
    patient_is_deleted = serializers.SerializerMethodField()
    op_registration = serializers.SerializerMethodField()
    prescription_status = serializers.SerializerMethodField()
    doctor_name = serializers.SerializerMethodField()
    department_name = serializers.CharField(source="department.name", read_only=True)
    previous_reference_number = serializers.CharField(
        source="previous_appointment.reference_number", read_only=True, default=None
    )

    class Meta:
        model = Appointment
        fields = [
            "id",
            "reference_number",
            "patient",
            "patient_name",
            "patient_registration_number",
            "patient_is_deleted",
            "op_registration",
            "prescription_status",
            "is_guest",
            "guest_name",
            "guest_email",
            "guest_phone",
            "doctor",
            "doctor_name",
            "department",
            "department_name",
            "appointment_date",
            "start_time",
            "end_time",
            "booking_number",
            "status",
            "checked_in_at",
            "consultation_started_at",
            "visited_at",
            "queue_number",
            "reason",
            "notes",
            "previous_appointment",
            "previous_reference_number",
            "reschedule_reason",
            "affected_by_leave",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_patient_name(self, obj: Appointment) -> str:
        return obj.display_patient_name

    def get_doctor_name(self, obj: Appointment) -> str:
        return "Deleted Doctor" if obj.doctor.user.is_deleted else obj.doctor.user.full_name

    def get_op_registration(self, obj: Appointment) -> dict | None:
        if not obj.patient_id or obj.patient.user.is_deleted:
            return None
        data = OPService.status(obj.patient)
        payment = data.pop("current_payment")
        data.pop("payments")
        data["current_payment"] = {
            "id": str(payment.id), "transaction_reference": payment.transaction_reference,
            "payment_type": payment.payment_type, "amount": payment.amount,
            "status": payment.status, "method": payment.method,
            "paid_at": payment.paid_at, "valid_from": payment.valid_from,
            "valid_through": payment.valid_through,
        } if payment else None
        return data

    def get_patient_registration_number(self, obj: Appointment) -> str | None:
        return obj.patient.user.registration_number if obj.patient_id and not obj.patient.user.is_deleted else None

    def get_patient_is_deleted(self, obj: Appointment) -> bool:
        return bool(obj.patient_id and obj.patient.user.is_deleted)

    def get_prescription_status(self, obj: Appointment) -> str:
        try:
            prescription = obj.prescription
        except ObjectDoesNotExist:
            return "NONE"
        published = obj.status == AppointmentStatus.COMPLETED and obj.visited_at is not None
        return "PUBLISHED" if published else "DRAFT"


class AppointmentBookSerializer(serializers.Serializer):
    patient = serializers.PrimaryKeyRelatedField(
        queryset=PatientProfile.objects.filter(user__is_active=True, user__is_deleted=False),
        required=False,
    )
    doctor = serializers.PrimaryKeyRelatedField(
        queryset=DoctorProfile.objects.filter(user__is_active=True, user__is_deleted=False, is_available=True, department__is_active=True)
    )
    appointment_date = serializers.DateField()
    start_time = serializers.TimeField()
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class AppointmentCancelSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class AppointmentRescheduleSerializer(serializers.Serializer):
    new_doctor = serializers.PrimaryKeyRelatedField(
        queryset=DoctorProfile.objects.filter(user__is_active=True, user__is_deleted=False, is_available=True, department__is_active=True),
        required=False,
    )
    new_date = serializers.DateField()
    new_start_time = serializers.TimeField()
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class AppointmentStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(
        choices=[
            AppointmentStatus.CONFIRMED,
            AppointmentStatus.IN_CONSULTATION,
            AppointmentStatus.COMPLETED,
            AppointmentStatus.NO_SHOW,
        ]
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class AppointmentCheckInSerializer(serializers.Serializer):
    registration_number = serializers.CharField(required=False, allow_blank=True, max_length=32)
    contact_value = serializers.CharField(required=True, max_length=254)
