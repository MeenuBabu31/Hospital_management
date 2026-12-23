"""Serializers for prescriptions and prescribed medicine items."""
from django.db import transaction
from django.utils import timezone
from datetime import timedelta
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from apps.appointments.models import Appointment, AppointmentStatus
from apps.prescriptions.models import FollowUpReminder, Prescription, PrescriptionItem, PrescriptionLabTest, PrescriptionRevision


class PrescriptionItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = PrescriptionItem
        fields = [
            "id",
            "medicine",
            "medicine_name",
            "dosage",
            "frequency",
            "duration_days",
            "quantity",
            "instructions",
            "route",
            "food_instruction",
        ]
        read_only_fields = ["id"]


class PrescriptionLabTestSerializer(serializers.ModelSerializer):
    class Meta:
        model = PrescriptionLabTest
        fields = ["id", "name", "reason", "instructions", "recommended_date", "status", "created_at"]
        read_only_fields = ["id", "status", "created_at"]


class PrescriptionSerializer(serializers.ModelSerializer):
    items = PrescriptionItemSerializer(many=True, required=False)
    lab_tests = PrescriptionLabTestSerializer(many=True, required=False)
    appointment_reference = serializers.CharField(source="appointment.reference_number", read_only=True)
    appointment_booking_number = serializers.IntegerField(source="appointment.booking_number", read_only=True)
    patient_name = serializers.SerializerMethodField()
    patient_registration_number = serializers.SerializerMethodField()
    patient_is_deleted = serializers.SerializerMethodField()
    doctor_name = serializers.SerializerMethodField()
    is_published = serializers.SerializerMethodField()
    published_at = serializers.SerializerMethodField()
    appointment_department_name = serializers.CharField(source="appointment.department.name", read_only=True)
    appointment_date = serializers.DateField(source="appointment.appointment_date", read_only=True)
    patient_allergies = serializers.CharField(source="patient.allergies", read_only=True)

    class Meta:
        model = Prescription
        fields = [
            "id",
            "appointment",
            "appointment_reference",
            "appointment_booking_number",
            "patient",
            "patient_name",
            "patient_registration_number",
            "patient_is_deleted",
            "doctor",
            "doctor_name",
            "appointment_department_name",
            "appointment_date",
            "patient_allergies",
            "diagnosis_summary",
            "reason_for_visit",
            "clinical_observations",
            "clinical_notes",
            "doctor_advice",
            "follow_up_date",
            "follow_up_instructions",
            "consultation_at",
            "is_published",
            "published_at",
            "is_dispensed",
            "items",
            "lab_tests",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "patient", "doctor", "is_dispensed", "consultation_at", "created_at", "updated_at"]

    def get_patient_name(self, obj: Prescription) -> str:
        if obj.patient_id and obj.patient.user.is_deleted:
            return "Deleted Patient"
        return obj.patient.user.full_name

    def get_patient_is_deleted(self, obj: Prescription) -> bool:
        return bool(obj.patient_id and obj.patient.user.is_deleted)

    def get_patient_registration_number(self, obj: Prescription) -> str | None:
        return obj.patient.user.registration_number if obj.patient_id and not obj.patient.user.is_deleted else None

    def get_doctor_name(self, obj: Prescription) -> str:
        return "Deleted Doctor" if obj.doctor.user.is_deleted else obj.doctor.user.full_name

    def get_is_published(self, obj: Prescription) -> bool:
        return obj.appointment.status == AppointmentStatus.COMPLETED and obj.appointment.visited_at is not None

    def get_published_at(self, obj: Prescription):
        return obj.appointment.visited_at if self.get_is_published(obj) else None

    def validate_appointment(self, appointment: Appointment) -> Appointment:
        request = self.context.get("request")
        if request and appointment.doctor.user_id != request.user.id:
            raise PermissionDenied("Doctors may only create prescriptions for their own assigned appointments.")
        if appointment.patient_id is None:
            raise serializers.ValidationError(
                "Guest appointments must be linked to a registered patient profile before issuing a prescription."
            )
        is_create = self.instance is None
        allowed_statuses = (AppointmentStatus.IN_CONSULTATION,) if is_create else (
            AppointmentStatus.IN_CONSULTATION, AppointmentStatus.COMPLETED,
        )
        if appointment.status not in allowed_statuses or not appointment.consultation_started_at:
            message = (
                "A prescription draft can be created only during an active consultation."
                if is_create else "A prescription cannot be edited for a cancelled or inactive consultation."
            )
            raise serializers.ValidationError(message)
        return appointment

    def create(self, validated_data: dict) -> Prescription:
        items_data = validated_data.pop("items", [])
        lab_tests_data = validated_data.pop("lab_tests", [])
        appointment = validated_data.pop("appointment")
        with transaction.atomic():
            prescription = Prescription.objects.create(
                appointment=appointment,
                patient=appointment.patient,
                doctor=appointment.doctor,
                consultation_at=appointment.visited_at or appointment.consultation_started_at or timezone.now(),
                **validated_data,
            )
            for item in items_data:
                PrescriptionItem.objects.create(prescription=prescription, **item)
            for lab_test in lab_tests_data:
                PrescriptionLabTest.objects.create(prescription=prescription, **lab_test)
            if prescription.follow_up_date:
                reminder_date = max(prescription.follow_up_date - timedelta(days=1), timezone.localdate())
                FollowUpReminder.objects.get_or_create(prescription=prescription, reminder_date=reminder_date)
        return prescription

    def update(self, instance: Prescription, validated_data: dict) -> Prescription:
        items_data = validated_data.pop("items", None)
        lab_tests_data = validated_data.pop("lab_tests", None)
        validated_data.pop("appointment", None)
        with transaction.atomic():
            snapshot = {
                "diagnosis_summary": instance.diagnosis_summary,
                "reason_for_visit": instance.reason_for_visit,
                "clinical_observations": instance.clinical_observations,
                "clinical_notes": instance.clinical_notes,
                "doctor_advice": instance.doctor_advice,
                "follow_up_date": instance.follow_up_date.isoformat() if instance.follow_up_date else None,
                "follow_up_instructions": instance.follow_up_instructions,
                "items": list(instance.items.values("medicine_id", "medicine_name", "dosage", "frequency", "duration_days", "quantity", "instructions", "route", "food_instruction")),
                "lab_tests": [
                    {**test, "recommended_date": test["recommended_date"].isoformat() if test["recommended_date"] else None}
                    for test in instance.lab_tests.values("name", "reason", "instructions", "recommended_date", "status")
                ],
            }
            request = self.context.get("request")
            if request and request.user.is_authenticated:
                latest_revision = instance.revisions.order_by("-revision_number").values_list("revision_number", flat=True).first() or 0
                PrescriptionRevision.objects.create(
                    prescription=instance,
                    revision_number=latest_revision + 1,
                    snapshot=snapshot,
                    changed_by=request.user,
                )
            for attr, val in validated_data.items():
                setattr(instance, attr, val)
            instance.save()
            if items_data is not None:
                instance.items.all().delete()
                for item in items_data:
                    PrescriptionItem.objects.create(prescription=instance, **item)
            if lab_tests_data is not None:
                instance.lab_tests.all().delete()
                for lab_test in lab_tests_data:
                    PrescriptionLabTest.objects.create(prescription=instance, **lab_test)
            if instance.follow_up_date:
                reminder_date = max(instance.follow_up_date - timedelta(days=1), timezone.localdate())
                FollowUpReminder.objects.get_or_create(prescription=instance, reminder_date=reminder_date)
        return instance
