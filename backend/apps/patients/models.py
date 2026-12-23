"""Patient profile model extending custom User identity."""
import uuid
import secrets
from decimal import Decimal

from django.conf import settings
from django.db import models


class Gender(models.TextChoices):
    MALE = "MALE", "Male"
    FEMALE = "FEMALE", "Female"
    OTHER = "OTHER", "Other"
    UNSPECIFIED = "UNSPECIFIED", "Prefer not to say"


class PatientProfile(models.Model):
    """Stores medical demographic details linked 1-to-1 with a PATIENT User."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="patient_profile",
    )
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=16, choices=Gender.choices, default=Gender.UNSPECIFIED)
    blood_group = models.CharField(max_length=8, blank=True)
    address = models.TextField(blank=True)
    emergency_contact_name = models.CharField(max_length=120, blank=True)
    emergency_contact_phone = models.CharField(max_length=20, blank=True)
    allergies = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "patients_patient_profile"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.user.full_name} ({self.user.registration_number or self.user.email})"


def generate_op_payment_reference() -> str:
    return "OP-" + "".join(secrets.choice("23456789ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(14))


class OPPayment(models.Model):
    """One payment attempt for an initial or recurring 14 calendar day OP cycle."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        PAID = "PAID", "Paid"
        FAILED = "FAILED", "Failed"

    class Method(models.TextChoices):
        CASH = "CASH", "Cash"
        ONLINE = "ONLINE", "Online"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(PatientProfile, on_delete=models.PROTECT, related_name="op_payments")
    cycle_number = models.PositiveIntegerField()
    amount = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("150.00"))
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    method = models.CharField(max_length=12, choices=Method.choices, null=True, blank=True)
    transaction_reference = models.CharField(max_length=24, unique=True, default=generate_op_payment_reference)
    payment_reference = models.CharField(max_length=80, blank=True)
    provider_order_id = models.CharField(max_length=80, unique=True, null=True, blank=True)
    provider_payment_id = models.CharField(max_length=80, unique=True, null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    valid_from = models.DateField(null=True, blank=True)
    valid_through = models.DateField(null=True, blank=True)
    recorded_by = models.ForeignKey(
        "users.User", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="recorded_op_payments",
    )
    failure_reason = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "patients_op_payment"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["patient", "cycle_number"],
                condition=models.Q(status__in=["PENDING", "PAID"]),
                name="patients_unique_open_op_cycle",
            ),
            models.CheckConstraint(condition=models.Q(amount__gte=0), name="patients_op_payment_nonnegative"),
        ]
        indexes = [models.Index(fields=["status", "method", "created_at"])]

    @property
    def payment_type(self) -> str:
        return "INITIAL" if self.cycle_number == 1 else "RENEWAL"
