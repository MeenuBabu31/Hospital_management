"""Serializers for doctor profiles, schedules, slot overrides, and leaves."""
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from apps.departments.models import Department
from apps.doctors.models import DoctorLeave, DoctorProfile, DoctorRoundsSchedule, DoctorSchedule, DoctorSlotOverride, LeaveType
from apps.users.models import User


class DoctorProfileSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(source="user.email", read_only=True)
    full_name = serializers.CharField(source="user.full_name", read_only=True)
    phone = serializers.CharField(source="user.phone", read_only=True)
    is_active = serializers.BooleanField(source="user.is_active", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    profile_picture = serializers.ImageField(source="user.profile_picture", read_only=True)

    class Meta:
        model = DoctorProfile
        fields = [
            "id",
            "user_id",
            "email",
            "full_name",
            "phone",
            "profile_picture",
            "is_active",
            "department",
            "department_name",
            "specialization",
            "qualification",
            "license_number",
            "consultation_duration_minutes",
            "bio",
            "is_available",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "user_id", "created_at", "updated_at"]


class PublicDoctorSerializer(serializers.ModelSerializer):
    """Non-sensitive public doctor listing for portals and AI info views."""

    full_name = serializers.CharField(source="user.full_name", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    profile_picture = serializers.ImageField(source="user.profile_picture", read_only=True)

    class Meta:
        model = DoctorProfile
        fields = [
            "id",
            "full_name",
            "profile_picture",
            "department",
            "department_name",
            "specialization",
            "qualification",
            "consultation_duration_minutes",
            "bio",
            "is_available",
        ]


class DoctorCreateSerializer(serializers.Serializer):
    """Admin payload for creating a doctor account and profile."""

    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    full_name = serializers.CharField(max_length=150)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    department = serializers.PrimaryKeyRelatedField(queryset=Department.objects.filter(is_active=True))
    specialization = serializers.CharField(max_length=120)
    qualification = serializers.CharField(max_length=150, required=False, allow_blank=True, default="")
    license_number = serializers.CharField(max_length=64)
    consultation_duration_minutes = serializers.IntegerField(min_value=5, max_value=180, default=15)
    bio = serializers.CharField(required=False, allow_blank=True, default="")
    profile_picture = serializers.ImageField(required=False, allow_null=True)

    def validate_email(self, value: str) -> str:
        normalized = value.strip().lower()
        if User.objects.filter(email__iexact=normalized).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return normalized

    def validate_license_number(self, value: str) -> str:
        if DoctorProfile.objects.filter(license_number__iexact=value.strip()).exists():
            raise serializers.ValidationError("A doctor with this license number already exists.")
        return value.strip()

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value

    def validate_profile_picture(self, upload):
        if upload.size > 2 * 1024 * 1024:
            raise serializers.ValidationError("Image must be 2 MB or smaller.")
        try:
            from PIL import Image
            image = Image.open(upload)
            if image.format not in {"JPEG", "PNG", "WEBP"}:
                raise serializers.ValidationError("Use a JPG, PNG, or WebP image.")
            image.verify()
        except serializers.ValidationError:
            raise
        except Exception as exc:
            raise serializers.ValidationError("The uploaded file is not a valid supported image.") from exc
        finally:
            upload.seek(0)
        return upload


class DoctorScheduleSerializer(serializers.ModelSerializer):
    day_name = serializers.CharField(source="get_day_of_week_display", read_only=True)
    slot_duration_minutes = serializers.IntegerField(min_value=5, max_value=180, allow_null=True, required=False)

    class Meta:
        model = DoctorSchedule
        fields = [
            "id",
            "doctor",
            "day_of_week",
            "day_name",
            "start_time",
            "end_time",
            "break_start_time",
            "break_end_time",
            "slot_duration_minutes",
            "is_active",
        ]
        read_only_fields = ["id", "doctor"]

    def validate(self, attrs):
        start_time = attrs.get("start_time", getattr(self.instance, "start_time", None))
        end_time = attrs.get("end_time", getattr(self.instance, "end_time", None))
        day_of_week = attrs.get("day_of_week", getattr(self.instance, "day_of_week", None))
        is_active = attrs.get("is_active", getattr(self.instance, "is_active", True))
        if start_time and end_time and start_time >= end_time:
            raise serializers.ValidationError({"end_time": "End time must be after start time."})
        break_start = attrs.get("break_start_time", getattr(self.instance, "break_start_time", None))
        break_end = attrs.get("break_end_time", getattr(self.instance, "break_end_time", None))
        if (break_start is None) != (break_end is None):
            raise serializers.ValidationError("Provide both break start and end times, or leave both blank.")
        if break_start is not None:
            if break_start >= break_end:
                raise serializers.ValidationError({"break_end_time": "Break end must be after break start."})
            if break_start < start_time or break_end > end_time:
                raise serializers.ValidationError("The break must be within the consulting hours.")

        doctor = attrs.get("doctor") or getattr(self.instance, "doctor", None)
        if not doctor:
            request = self.context.get("request")
            if request and hasattr(request.user, "doctor_profile"):
                doctor = request.user.doctor_profile

        if is_active and doctor is not None and day_of_week is not None and start_time and end_time:
            qs = DoctorSchedule.objects.filter(
                doctor=doctor,
                day_of_week=day_of_week,
                is_active=True,
                start_time__lt=end_time,
                end_time__gt=start_time,
            )
            if self.instance is not None:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError("Schedule window overlaps an existing active consulting schedule.")
        return attrs


class AdminDoctorScheduleSerializer(DoctorScheduleSerializer):
    """Allows authorized administrators to manage schedules for any doctor."""

    class Meta(DoctorScheduleSerializer.Meta):
        read_only_fields = ["id"]


class DoctorRoundsScheduleSerializer(serializers.ModelSerializer):
    day_name = serializers.CharField(source="get_day_of_week_display", read_only=True)
    doctor_name = serializers.SerializerMethodField()

    class Meta:
        model = DoctorRoundsSchedule
        fields = ["id", "doctor", "doctor_name", "day_of_week", "day_name", "start_time", "end_time", "notes", "is_active"]
        read_only_fields = ["id", "doctor", "doctor_name"]

    def get_doctor_name(self, obj):
        return "Deleted Doctor" if obj.doctor.user.is_deleted else obj.doctor.user.full_name

    def validate(self, attrs):
        doctor = attrs.get("doctor") or getattr(self.instance, "doctor", None)
        if doctor is None:
            request = self.context.get("request")
            doctor = getattr(request.user, "doctor_profile", None) if request else None
        day = attrs.get("day_of_week", getattr(self.instance, "day_of_week", None))
        start = attrs.get("start_time", getattr(self.instance, "start_time", None))
        end = attrs.get("end_time", getattr(self.instance, "end_time", None))
        active = attrs.get("is_active", getattr(self.instance, "is_active", True))
        if start and end and start >= end:
            raise serializers.ValidationError({"end_time": "Rounds end time must be after start time."})
        if active and doctor and day is not None and start and end:
            overlap = DoctorRoundsSchedule.objects.filter(doctor=doctor, day_of_week=day, is_active=True, start_time__lt=end, end_time__gt=start)
            if self.instance:
                overlap = overlap.exclude(pk=self.instance.pk)
            if overlap.exists():
                raise serializers.ValidationError("Rounds hours overlap another active rounds schedule on this day.")
        return attrs


class AdminDoctorRoundsScheduleSerializer(DoctorRoundsScheduleSerializer):
    """Administrator serializer requiring a doctor on create."""

    class Meta(DoctorRoundsScheduleSerializer.Meta):
        read_only_fields = ["id", "doctor_name"]


class DoctorSlotOverrideSerializer(serializers.ModelSerializer):
    class Meta:
        model = DoctorSlotOverride
        fields = ["id", "doctor", "date", "start_time", "end_time", "is_available", "reason", "created_at"]
        read_only_fields = ["id", "doctor", "created_at"]

    def validate(self, attrs):
        start_time = attrs.get("start_time", getattr(self.instance, "start_time", None))
        end_time = attrs.get("end_time", getattr(self.instance, "end_time", None))
        is_available = attrs.get("is_available", getattr(self.instance, "is_available", False))
        if (start_time is None) != (end_time is None):
            raise serializers.ValidationError("Provide both start_time and end_time, or omit both for a full-day holiday.")
        if start_time and end_time and start_time >= end_time:
            raise serializers.ValidationError({"end_time": "End time must be after start time."})
        if start_time is None and is_available:
            raise serializers.ValidationError("Full-day overrides can only mark a day unavailable.")
        return attrs


class AdminDoctorSlotOverrideSerializer(DoctorSlotOverrideSerializer):
    """Allows authorized administrators to manage date/slot overrides for any doctor."""

    class Meta(DoctorSlotOverrideSerializer.Meta):
        read_only_fields = ["id", "created_at"]


class DoctorLeaveSerializer(serializers.ModelSerializer):
    doctor_name = serializers.SerializerMethodField()
    department_name = serializers.CharField(source="doctor.department.name", read_only=True)

    class Meta:
        model = DoctorLeave
        fields = [
            "id",
            "doctor",
            "doctor_name",
            "department_name",
            "leave_type",
            "start_date",
            "end_date",
            "reason",
            "status",
            "reviewed_by",
            "reviewed_at",
            "created_at",
        ]
        read_only_fields = ["id", "doctor", "status", "reviewed_by", "reviewed_at", "created_at"]

    def get_doctor_name(self, obj):
        return "Deleted Doctor" if obj.doctor.user.is_deleted else obj.doctor.user.full_name


class DoctorLeaveApplySerializer(serializers.Serializer):
    leave_type = serializers.ChoiceField(choices=LeaveType.choices, default=LeaveType.NORMAL)
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    reason = serializers.CharField()

    def validate(self, attrs):
        if attrs["start_date"] > attrs["end_date"]:
            raise serializers.ValidationError({"end_date": "End date cannot precede start date."})
        return attrs


class DoctorLeaveReviewSerializer(serializers.Serializer):
    approve = serializers.BooleanField()
