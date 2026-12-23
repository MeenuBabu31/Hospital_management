"""Serializers for user registration, OTP verification, login, and profile."""
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from django.db import transaction

from apps.doctors.models import DoctorProfile
from apps.patients.models import Gender, PatientProfile
from apps.rbac.models import CustomRole
from apps.staff.models import StaffProfile
from apps.users.models import PrimaryRole, StaffSubtype, User


class PatientRegistrationSerializer(serializers.Serializer):
    """Public patient registration input."""

    email = serializers.EmailField()
    full_name = serializers.CharField(max_length=150)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    password = serializers.CharField(write_only=True, style={"input_type": "password"})

    def validate_email(self, value: str) -> str:
        normalized = value.strip().lower()
        if User.objects.filter(email__iexact=normalized).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return normalized

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value


class VerifyEmailSerializer(serializers.Serializer):
    """Verify email ownership using a 6-digit OTP."""

    email = serializers.EmailField()
    otp = serializers.CharField(min_length=6, max_length=6)


class ResendOTPSerializer(serializers.Serializer):
    """Resend email verification OTP."""

    email = serializers.EmailField()


class LoginSerializer(serializers.Serializer):
    """Login via email or Patient Registration Number plus password."""

    identifier = serializers.CharField(max_length=254)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})


class LogoutSerializer(serializers.Serializer):
    """Blacklist refresh token on sign-out."""

    refresh = serializers.CharField()


class UserSummarySerializer(serializers.ModelSerializer):
    """Read-only user identity representation with live RBAC permissions."""

    permissions = serializers.SerializerMethodField()
    profile_picture = serializers.ImageField(read_only=True)
    custom_role_name = serializers.CharField(source="custom_role.name", read_only=True, default=None)

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "registration_number",
            "full_name",
            "phone",
            "profile_picture",
            "primary_role",
            "staff_subtype",
            "custom_role",
            "custom_role_name",
            "is_email_verified",
            "is_active",
            "date_joined",
            "permissions",
        ]
        read_only_fields = fields

    def get_permissions(self, obj: User) -> list[str]:
        from apps.rbac.services import RBACService

        return sorted(RBACService.get_effective_permissions(obj))


class UserProfileUpdateSerializer(serializers.ModelSerializer):
    """Validates and updates only self-editable fields for the authenticated role."""

    date_of_birth = serializers.DateField(required=False, allow_null=True)
    gender = serializers.ChoiceField(choices=Gender.choices, required=False)
    blood_group = serializers.CharField(max_length=8, required=False, allow_blank=True)
    address = serializers.CharField(required=False, allow_blank=True)
    emergency_contact_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    emergency_contact_phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    allergies = serializers.CharField(required=False, allow_blank=True)
    specialization = serializers.CharField(max_length=120, required=False)
    qualification = serializers.CharField(max_length=150, required=False, allow_blank=True)
    consultation_duration_minutes = serializers.IntegerField(required=False, min_value=5, max_value=180)
    bio = serializers.CharField(required=False, allow_blank=True)
    is_available = serializers.BooleanField(required=False)
    shift = serializers.CharField(max_length=50, required=False, allow_blank=True)

    class Meta:
        model = User
        fields = ["full_name", "phone", "profile_picture", "date_of_birth", "gender", "blood_group", "address", "emergency_contact_name", "emergency_contact_phone", "allergies", "specialization", "qualification", "consultation_duration_minutes", "bio", "is_available", "shift"]

    ROLE_FIELDS = {
        PrimaryRole.ADMIN: set(),
        PrimaryRole.PATIENT: {"date_of_birth", "gender", "blood_group", "address", "emergency_contact_name", "emergency_contact_phone", "allergies"},
        PrimaryRole.DOCTOR: {"specialization", "qualification", "consultation_duration_minutes", "bio", "is_available"},
        PrimaryRole.STAFF: {"shift"},
    }
    PROTECTED_FIELDS = {
        "id", "user_id", "email", "primary_role", "staff_subtype", "registration_number",
        "permissions", "is_active", "is_staff", "is_superuser", "is_email_verified",
        "date_joined", "token_version", "groups", "user_permissions", "doctor_id",
        "patient_id", "staff_id", "department", "department_id", "assigned_department",
        "license_number", "employee_code",
    }

    def to_internal_value(self, data):
        allowed = set(self.fields)
        submitted = set(data.keys())
        protected = submitted & self.PROTECTED_FIELDS
        if protected:
            raise serializers.ValidationError({key: "This field is protected and cannot be changed." for key in sorted(protected)})
        unexpected = submitted - allowed
        if unexpected:
            data = data.copy()
            for key in unexpected:
                data.pop(key, None)
        role_fields = self.ROLE_FIELDS[self.instance.primary_role]
        submitted_role_fields = set(data.keys()) & (set(self.fields) - {"full_name", "phone", "profile_picture"})
        forbidden = submitted_role_fields - role_fields
        if forbidden:
            raise serializers.ValidationError({key: "This field is not editable for your role." for key in sorted(forbidden)})
        return super().to_internal_value(data)

    def update(self, instance, validated_data):
        patient_fields = self.ROLE_FIELDS[PrimaryRole.PATIENT]
        doctor_fields = self.ROLE_FIELDS[PrimaryRole.DOCTOR]
        staff_fields = self.ROLE_FIELDS[PrimaryRole.STAFF]
        role_data = {key: validated_data.pop(key) for key in list(validated_data) if key in patient_fields | doctor_fields | staff_fields}
        previous_picture = instance.profile_picture.name if "profile_picture" in validated_data and instance.profile_picture else None
        with transaction.atomic():
            instance = super().update(instance, validated_data)
            profile_model = {
                PrimaryRole.PATIENT: PatientProfile,
                PrimaryRole.DOCTOR: DoctorProfile,
                PrimaryRole.STAFF: StaffProfile,
            }.get(instance.primary_role)
            if role_data and profile_model:
                profile = profile_model.objects.select_for_update().filter(user=instance).first()
                if profile is None and instance.primary_role == PrimaryRole.PATIENT:
                    profile = PatientProfile.objects.create(user=instance)
                if profile is None:
                    raise serializers.ValidationError("Your role profile is not configured. Contact an administrator.")
                for key, value in role_data.items():
                    setattr(profile, key, value)
                profile.save(update_fields=[*role_data.keys(), "updated_at"])
        if previous_picture and previous_picture != instance.profile_picture.name:
            instance.profile_picture.storage.delete(previous_picture)
        return instance

    def validate_profile_picture(self, upload):
        if upload.size > 2 * 1024 * 1024:
            raise serializers.ValidationError("Image must be 2 MB or smaller.")
        try:
            from PIL import Image
            image = Image.open(upload)
            if image.format not in {"JPEG", "PNG", "WEBP"}:
                raise serializers.ValidationError("Use a JPG, JPEG, PNG, or WebP image.")
            image.verify()
        except serializers.ValidationError:
            raise
        except Exception as exc:
            raise serializers.ValidationError("The uploaded file is not a valid supported image.") from exc
        finally:
            upload.seek(0)
        return upload


class CurrentUserProfileSerializer(UserSummarySerializer):
    """Current user's identity plus role-specific details, all role data read-only."""

    role_details = serializers.SerializerMethodField()

    class Meta(UserSummarySerializer.Meta):
        fields = UserSummarySerializer.Meta.fields + ["role_details"]
        read_only_fields = ["id", "email", "registration_number", "primary_role", "staff_subtype", "is_email_verified", "is_active", "date_joined", "permissions", "role_details"]

    def get_role_details(self, user):
        if user.primary_role == PrimaryRole.PATIENT:
            profile = getattr(user, "patient_profile", None)
            if not profile:
                return {}
            return {"date_of_birth": profile.date_of_birth, "gender": profile.gender, "blood_group": profile.blood_group, "address": profile.address, "emergency_contact_name": profile.emergency_contact_name, "emergency_contact_phone": profile.emergency_contact_phone, "allergies": profile.allergies}
        if user.primary_role == PrimaryRole.DOCTOR:
            profile = getattr(user, "doctor_profile", None)
            if not profile:
                return {}
            return {"specialization": profile.specialization, "qualification": profile.qualification, "department": profile.department.name, "license_number": profile.license_number, "consultation_duration_minutes": profile.consultation_duration_minutes, "bio": profile.bio, "is_available": profile.is_available}
        if user.primary_role == PrimaryRole.STAFF:
            profile = getattr(user, "staff_profile", None)
            return {"department": profile.department.name if profile and profile.department else None, "employee_code": profile.employee_code if profile else None, "shift": profile.shift if profile else None, "notes": profile.notes if profile else None, "profile_active": profile.is_active if profile else None}
        return {"account_status": "Active" if user.is_active else "Inactive", "email_verified": user.is_email_verified}


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetVerifySerializer(serializers.Serializer):
    email = serializers.EmailField()
    otp = serializers.CharField(min_length=6, max_length=6)


class PasswordResetConfirmSerializer(serializers.Serializer):
    reset_token = serializers.CharField(required=False, allow_blank=False)
    email = serializers.EmailField(required=False)
    otp = serializers.CharField(min_length=6, max_length=6, required=False)
    new_password = serializers.CharField(write_only=True, style={"input_type": "password"})
    confirm_password = serializers.CharField(write_only=True, required=False, style={"input_type": "password"})

    def validate(self, attrs):
        has_token = bool(attrs.get("reset_token"))
        has_otp = bool(attrs.get("email") and attrs.get("otp"))
        if not has_token and not has_otp:
            raise serializers.ValidationError("Provide a valid reset_token, or email and otp.")
        if "confirm_password" in attrs and attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        return attrs


class ChangePasswordSerializer(serializers.Serializer):
    reset_token = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, style={"input_type": "password"})
    confirm_password = serializers.CharField(write_only=True, style={"input_type": "password"})

    def validate(self, attrs):
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        validate_password(attrs["new_password"])
        return attrs


class ChangePasswordOTPSerializer(serializers.Serializer):
    otp = serializers.CharField(min_length=6, max_length=6)


class AdminUserSerializer(UserSummarySerializer):
    """Admin-facing user representation; never exposes passwords or hashes."""

    class Meta(UserSummarySerializer.Meta):
        fields = UserSummarySerializer.Meta.fields + ["updated_at"]
        read_only_fields = fields


class AdminUserCreateSerializer(serializers.Serializer):
    """Validated input for an administrator creating a user account."""

    email = serializers.EmailField()
    full_name = serializers.CharField(max_length=150)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    primary_role = serializers.ChoiceField(choices=PrimaryRole.choices, default=PrimaryRole.PATIENT)
    staff_subtype = serializers.ChoiceField(
        choices=StaffSubtype.choices,
        required=False,
        default=StaffSubtype.NONE,
    )
    custom_role = serializers.PrimaryKeyRelatedField(queryset=CustomRole.objects.filter(is_active=True), required=False, allow_null=True)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    is_active = serializers.BooleanField(required=False, default=True)
    is_email_verified = serializers.BooleanField(required=False, default=True)

    def validate_email(self, value: str) -> str:
        normalized = value.strip().lower()
        if User.objects.filter(email__iexact=normalized).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return normalized

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value

    def validate(self, attrs: dict) -> dict:
        primary_role = attrs.get("primary_role", PrimaryRole.PATIENT)
        staff_subtype = attrs.get("staff_subtype", StaffSubtype.NONE)
        if primary_role == PrimaryRole.STAFF and staff_subtype == StaffSubtype.NONE:
            raise serializers.ValidationError(
                {"staff_subtype": "Staff accounts must specify a valid staff subtype."}
            )
        if primary_role != PrimaryRole.STAFF and staff_subtype != StaffSubtype.NONE:
            raise serializers.ValidationError(
                {"staff_subtype": "Only STAFF accounts may have a staff subtype."}
            )
        if attrs.get("custom_role") and primary_role != PrimaryRole.STAFF:
            raise serializers.ValidationError({"custom_role": "Custom roles can only be assigned to staff accounts."})
        attrs["full_name"] = attrs["full_name"].strip()
        attrs["phone"] = (attrs.get("phone") or "").strip()
        return attrs


class AdminUserUpdateSerializer(serializers.Serializer):
    """Validated input for an administrator editing a user account."""

    email = serializers.EmailField(required=False)
    full_name = serializers.CharField(max_length=150, required=False)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    primary_role = serializers.ChoiceField(choices=PrimaryRole.choices, required=False)
    staff_subtype = serializers.ChoiceField(choices=StaffSubtype.choices, required=False)
    custom_role = serializers.PrimaryKeyRelatedField(queryset=CustomRole.objects.filter(is_active=True), required=False, allow_null=True)
    password = serializers.CharField(
        write_only=True,
        required=False,
        style={"input_type": "password"},
    )
    is_active = serializers.BooleanField(required=False)

    def validate_email(self, value: str) -> str:
        normalized = value.strip().lower()
        queryset = User.objects.filter(email__iexact=normalized)
        if self.instance is not None:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return normalized

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value

    def validate(self, attrs: dict) -> dict:
        instance = self.instance
        primary_role = attrs.get(
            "primary_role", instance.primary_role if instance else PrimaryRole.PATIENT
        )
        if "primary_role" in attrs and "staff_subtype" not in attrs:
            if primary_role == PrimaryRole.STAFF:
                staff_subtype = instance.staff_subtype if instance else StaffSubtype.NONE
            else:
                staff_subtype = StaffSubtype.NONE
                attrs["staff_subtype"] = StaffSubtype.NONE
        else:
            staff_subtype = attrs.get(
                "staff_subtype", instance.staff_subtype if instance else StaffSubtype.NONE
            )

        if primary_role == PrimaryRole.STAFF and staff_subtype == StaffSubtype.NONE:
            raise serializers.ValidationError(
                {"staff_subtype": "Staff accounts must specify a valid staff subtype."}
            )
        if primary_role != PrimaryRole.STAFF and staff_subtype != StaffSubtype.NONE:
            raise serializers.ValidationError(
                {"staff_subtype": "Only STAFF accounts may have a staff subtype."}
            )
        if attrs.get("custom_role") and primary_role != PrimaryRole.STAFF:
            raise serializers.ValidationError({"custom_role": "Custom roles can only be assigned to staff accounts."})
        if "full_name" in attrs:
            attrs["full_name"] = attrs["full_name"].strip()
        if "phone" in attrs:
            attrs["phone"] = (attrs["phone"] or "").strip()
        return attrs
