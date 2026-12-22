"""Serializers for staff profiles and assigned tasks."""
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from apps.departments.models import Department
from apps.staff.models import StaffProfile, StaffTask, TaskStatus
from apps.users.models import StaffSubtype, User


class StaffProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    full_name = serializers.CharField(source="user.full_name", required=False, max_length=150)
    phone = serializers.CharField(source="user.phone", required=False, allow_blank=True, max_length=20)
    staff_subtype = serializers.CharField(source="user.staff_subtype", read_only=True)
    is_user_active = serializers.BooleanField(source="user.is_active", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True, default=None)

    class Meta:
        model = StaffProfile
        fields = [
            "id",
            "user_id",
            "email",
            "full_name",
            "phone",
            "staff_subtype",
            "employee_code",
            "department",
            "department_name",
            "shift",
            "notes",
            "duties_description",
            "is_active",
            "is_user_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "user_id", "email", "staff_subtype", "is_user_active", "created_at", "updated_at"]

    def update(self, instance: StaffProfile, validated_data: dict) -> StaffProfile:
        user_data = validated_data.pop("user", {})
        if user_data:
            for attr in ("full_name", "phone"):
                if attr in user_data:
                    setattr(instance.user, attr, user_data[attr])
            instance.user.save(update_fields=["full_name", "phone", "updated_at"])
        return super().update(instance, validated_data)


class StaffCreateSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    full_name = serializers.CharField(max_length=150)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    staff_subtype = serializers.ChoiceField(
        choices=[c for c in StaffSubtype.choices if c[0] != StaffSubtype.NONE]
    )
    employee_code = serializers.CharField(max_length=32)
    department = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.filter(is_active=True),
        required=False,
        allow_null=True,
    )
    shift = serializers.CharField(max_length=50, required=False, default="DAY")
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    duties_description = serializers.CharField(required=False, allow_blank=True, default="", max_length=2000)

    def validate_email(self, value: str) -> str:
        normalized = value.strip().lower()
        if User.objects.filter(email__iexact=normalized).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return normalized

    def validate_employee_code(self, value: str) -> str:
        code = value.strip().upper()
        if StaffProfile.objects.filter(employee_code__iexact=code).exists():
            raise serializers.ValidationError("Employee code already exists.")
        return code

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value


class StaffTaskSerializer(serializers.ModelSerializer):
    assigned_to = serializers.PrimaryKeyRelatedField(
        queryset=StaffProfile.objects.filter(is_active=True, user__is_active=True, user__is_deleted=False)
    )
    assigned_to_name = serializers.CharField(source="assigned_to.user.full_name", read_only=True)
    assigned_to_subtype = serializers.CharField(source="assigned_to.user.staff_subtype", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True, default=None)

    class Meta:
        model = StaffTask
        fields = [
            "id",
            "title",
            "description",
            "assigned_to",
            "assigned_to_name",
            "assigned_to_subtype",
            "assigned_by",
            "department",
            "department_name",
            "related_appointment",
            "priority",
            "status",
            "due_at",
            "completed_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "assigned_by", "completed_at", "created_at", "updated_at"]


class StaffTaskStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=TaskStatus.choices)


class StaffTaskSelfUpdateSerializer(serializers.ModelSerializer):
    """Restricts regular staff task updates strictly to status."""

    class Meta:
        model = StaffTask
        fields = ["status"]

    def to_internal_value(self, data):
        extra = set(data.keys()) - {"status"}
        if extra:
            raise serializers.ValidationError({key: "This field may not be changed by assigned staff." for key in extra})
        return super().to_internal_value(data)
