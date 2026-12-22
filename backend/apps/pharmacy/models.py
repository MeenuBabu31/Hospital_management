"""Pharmacy models for medicine catalogue, stock batches, purchases, and dispensing."""
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.patients.models import PatientProfile
from apps.prescriptions.models import Prescription, PrescriptionItem


class MedicineCategory(models.Model):
    """Therapeutic or inventory category for medicines."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "pharmacy_category"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Medicine(models.Model):
    """Master medicine catalogue item with aggregated available quantity."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=150)
    generic_name = models.CharField(max_length=150, blank=True)
    category = models.ForeignKey(MedicineCategory, on_delete=models.PROTECT, related_name="medicines")
    sku = models.CharField(max_length=64, unique=True)
    unit = models.CharField(max_length=32, default="tablet")
    reorder_level = models.PositiveIntegerField(default=20)
    total_quantity = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "pharmacy_medicine"
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if self.sku:
            self.sku = self.sku.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.name} ({self.sku})"


class MedicineBatch(models.Model):
    """Batch-level stock tracking with expiry dates."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    medicine = models.ForeignKey(Medicine, on_delete=models.CASCADE, related_name="batches")
    batch_number = models.CharField(max_length=64)
    expiry_date = models.DateField(db_index=True)
    quantity_received = models.PositiveIntegerField()
    quantity_remaining = models.PositiveIntegerField()
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    received_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = "pharmacy_batch"
        ordering = ["expiry_date", "batch_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["medicine", "batch_number"],
                name="pharmacy_unique_medicine_batch",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.medicine.name} - {self.batch_number} (exp {self.expiry_date})"


class MedicinePurchase(models.Model):
    """Records incoming medicine purchases and stock updates."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name="purchases")
    batch = models.ForeignKey(MedicineBatch, on_delete=models.PROTECT, related_name="purchases")
    supplier_name = models.CharField(max_length=150)
    invoice_number = models.CharField(max_length=64, blank=True)
    quantity = models.PositiveIntegerField()
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    purchased_at = models.DateTimeField(default=timezone.now)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="recorded_purchases",
    )

    class Meta:
        db_table = "pharmacy_purchase"
        ordering = ["-purchased_at"]


class MedicineDispense(models.Model):
    """Records medicines dispensed to patients against prescriptions."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    prescription = models.ForeignKey(
        Prescription,
        on_delete=models.PROTECT,
        related_name="dispenses",
    )
    prescription_item = models.ForeignKey(
        PrescriptionItem,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dispenses",
    )
    medicine = models.ForeignKey(Medicine, on_delete=models.PROTECT, related_name="dispenses")
    batch = models.ForeignKey(MedicineBatch, on_delete=models.PROTECT, related_name="dispenses")
    patient = models.ForeignKey(PatientProfile, on_delete=models.PROTECT, related_name="dispenses")
    quantity_dispensed = models.PositiveIntegerField()
    dispensed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="dispensed_medicines",
    )
    dispensed_at = models.DateTimeField(default=timezone.now)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "pharmacy_dispense"
        ordering = ["-dispensed_at"]
