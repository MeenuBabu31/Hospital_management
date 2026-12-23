"""Serializers for patient profiles."""
from rest_framework import serializers

from apps.patients.models import PatientProfile
from apps.patients.models import OPPayment


class OPPaymentSerializer(serializers.ModelSerializer):
    payment_type = serializers.CharField(read_only=True)
    recorded_by_name = serializers.SerializerMethodField()

    class Meta:
        model = OPPayment
        fields = [
            "id", "cycle_number", "payment_type", "amount", "status", "method",
            "transaction_reference", "payment_reference", "paid_at", "valid_from", "valid_through",
            "recorded_by", "recorded_by_name", "created_at",
        ]
        read_only_fields = fields

    def get_recorded_by_name(self, obj):
        return obj.recorded_by.full_name if obj.recorded_by_id else None


class PatientProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    registration_number = serializers.CharField(source="user.registration_number", read_only=True)
    full_name = serializers.CharField(source="user.full_name", required=False, max_length=150)
    phone = serializers.CharField(source="user.phone", required=False, allow_blank=True, max_length=20)
    is_active = serializers.BooleanField(source="user.is_active", read_only=True)

    class Meta:
        model = PatientProfile
        fields = [
            "id",
            "user_id",
            "email",
            "registration_number",
            "full_name",
            "phone",
            "is_active",
            "date_of_birth",
            "gender",
            "blood_group",
            "address",
            "emergency_contact_name",
            "emergency_contact_phone",
            "allergies",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "user_id", "email", "registration_number", "is_active", "created_at", "updated_at"]

    def update(self, instance: PatientProfile, validated_data: dict) -> PatientProfile:
        user_data = validated_data.pop("user", {})
        if user_data:
            for attr in ("full_name", "phone"):
                if attr in user_data:
                    setattr(instance.user, attr, user_data[attr])
            instance.user.save(update_fields=["full_name", "phone", "updated_at"])
        return super().update(instance, validated_data)
