"""Custom User and Email OTP models for MediCare."""
import secrets
import uuid

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.models import PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone
    

class PrimaryRole(models.TextChoices):
    """Primary hospital system roles."""

    ADMIN = "ADMIN", "Administrator"
    DOCTOR = "DOCTOR", "Doctor"
    PATIENT = "PATIENT", "Patient"
    STAFF = "STAFF", "Staff"


class StaffSubtype(models.TextChoices):
    """Supported staff subtypes when primary_role is STAFF."""

    NONE = "NONE", "Not Applicable"
    NURSE = "NURSE", "Nurse"
    LAB_TECH = "LAB_TECH", "Laboratory Technician"
    PHARMACIST = "PHARMACIST", "Pharmacist"
    RECEPTIONIST = "RECEPTIONIST", "Receptionist"
    CLEANING = "CLEANING", "Cleaning Staff"
    MAINTENANCE = "MAINTENANCE", "Maintenance Staff"
    SECURITY = "SECURITY", "Security Staff"
    OTHER = "OTHER", "Other Hospital Worker"


def generate_patient_registration_number() -> str:
    """Generate a unique-format Patient Registration Number (e.g., PAT-2026-849201)."""
    year = timezone.now().year
    digits = "".join(secrets.choice("0123456789") for _ in range(6))
    return f"PAT-{year}-{digits}"


class UserManager(BaseUserManager):
    """Manager for MediCare's custom User model."""

    use_in_migrations = True

    def _next_unique_registration_number(self) -> str:
        for _ in range(20):
            candidate = generate_patient_registration_number()
            if not self.filter(registration_number=candidate).exists():
                return candidate
        raise RuntimeError("Unable to generate a unique patient registration number.")

    def next_unique_registration_number(self) -> str:
        """Public helper returning a fresh unique patient registration number."""
        return self._next_unique_registration_number()

    def create_user(self, email: str, password: str | None = None, **extra_fields):
        """Create and save a regular MediCare user."""
        if not email:
            raise ValueError("An email address is required.")

        email = self.normalize_email(email).lower()
        primary_role = extra_fields.setdefault("primary_role", PrimaryRole.PATIENT)
        staff_subtype = extra_fields.setdefault("staff_subtype", StaffSubtype.NONE)

        if primary_role != PrimaryRole.STAFF:
            extra_fields["staff_subtype"] = StaffSubtype.NONE
        elif staff_subtype == StaffSubtype.NONE:
            raise ValueError("A valid staff_subtype is required when primary_role is STAFF.")

        if primary_role == PrimaryRole.PATIENT and not extra_fields.get("registration_number"):
            extra_fields["registration_number"] = self._next_unique_registration_number()

        user = self.model(email=email, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.full_clean()
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **extra_fields):
        """Create and save a superuser administrator."""
        if not password:
            raise ValueError("Superusers must have a password.")

        extra_fields.setdefault("full_name", "System Administrator")
        extra_fields["primary_role"] = PrimaryRole.ADMIN
        extra_fields["staff_subtype"] = StaffSubtype.NONE
        extra_fields["is_staff"] = True
        extra_fields["is_superuser"] = True
        extra_fields["is_active"] = True
        extra_fields["is_email_verified"] = True
        return self.create_user(email=email, password=password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    """Single source of user identity and role metadata across MediCare."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True, max_length=254)
    registration_number = models.CharField(
        max_length=32,
        unique=True,
        null=True,
        blank=True,
        db_index=True,
    )
    full_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=20, blank=True)
    profile_picture = models.ImageField(upload_to="profile_pictures/", blank=True, null=True)

    primary_role = models.CharField(
        max_length=20,
        choices=PrimaryRole.choices,
        default=PrimaryRole.PATIENT,
        db_index=True,
    )
    staff_subtype = models.CharField(
        max_length=20,
        choices=StaffSubtype.choices,
        default=StaffSubtype.NONE,
        db_index=True,
    )
    custom_role = models.ForeignKey(
        "rbac.CustomRole", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="users",
    )

    is_email_verified = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    is_deleted = models.BooleanField(default=False, db_index=True)
    deleted_at = models.DateTimeField(null=True, blank=True, editable=False)
    is_staff = models.BooleanField(default=False)
    token_version = models.PositiveIntegerField(default=1)
    date_joined = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        db_table = "users_user"
        ordering = ["-date_joined"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(primary_role=PrimaryRole.STAFF, staff_subtype__in=[
                        StaffSubtype.NURSE,
                        StaffSubtype.LAB_TECH,
                        StaffSubtype.PHARMACIST,
                        StaffSubtype.RECEPTIONIST,
                        StaffSubtype.CLEANING,
                        StaffSubtype.MAINTENANCE,
                        StaffSubtype.SECURITY,
                        StaffSubtype.OTHER,
                    ])
                    | (~Q(primary_role=PrimaryRole.STAFF) & Q(staff_subtype=StaffSubtype.NONE))
                ),
                name="users_valid_role_staff_subtype",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.email:
            self.email = self.email.strip().lower()
        if self.primary_role == PrimaryRole.STAFF and self.staff_subtype == StaffSubtype.NONE:
            raise ValidationError({"staff_subtype": "Staff accounts must specify a staff subtype."})
        if self.primary_role != PrimaryRole.STAFF and self.staff_subtype != StaffSubtype.NONE:
            raise ValidationError({"staff_subtype": "Only STAFF accounts may have a staff subtype."})
        if self.primary_role != PrimaryRole.PATIENT and self.registration_number:
            raise ValidationError({"registration_number": "Only PATIENT accounts may have a registration number."})

    def bump_token_version(self) -> None:
        """Invalidate existing access tokens without embedding permissions in JWT."""
        self.token_version += 1
        self.save(update_fields=["token_version", "updated_at"])

    def __str__(self) -> str:
        role_label = (
            f"{self.primary_role}:{self.staff_subtype}"
            if self.primary_role == PrimaryRole.STAFF
            else self.primary_role
        )
        return f"{self.email} ({role_label})"


class OTPPurpose(models.TextChoices):
    """Supported email OTP purposes."""

    VERIFY_EMAIL = "VERIFY_EMAIL", "Verify Email"
    PASSWORD_RESET = "PASSWORD_RESET", "Password Reset"
    CHANGE_PASSWORD = "CHANGE_PASSWORD", "Change Password"


class EmailOTP(models.Model):
    """Stores hashed short-lived email OTP codes."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="otps")
    purpose = models.CharField(max_length=24, choices=OTPPurpose.choices, default=OTPPurpose.VERIFY_EMAIL)
    otp_hash = models.CharField(max_length=128)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "users_email_otp"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["user", "purpose", "created_at"]),
        ]

    def is_expired(self) -> bool:
        return timezone.now() >= self.expires_at
