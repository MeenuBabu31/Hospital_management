"""Atomic pharmacy stock purchase, dispensing, and alert services."""
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from apps.audit.services import ActivityAuditService
from apps.notifications.models import NotificationCategory
from apps.notifications.services import NotificationService
from apps.pharmacy.models import Medicine, MedicineBatch, MedicineDispense, MedicinePurchase
from apps.prescriptions.models import Prescription, PrescriptionItem
from apps.users.models import PrimaryRole, StaffSubtype, User


class PharmacyService:
    """Encapsulates inventory mutations, expiry enforcement, and stock alerts."""

    @staticmethod
    def record_purchase(
        *,
        actor: User,
        medicine: Medicine,
        batch_number: str,
        expiry_date: date,
        quantity: int,
        unit_cost: Decimal,
        supplier_name: str,
        invoice_number: str = "",
    ) -> MedicinePurchase:
        if quantity <= 0:
            raise ValidationError("Purchase quantity must be positive.")
        if expiry_date <= timezone.localdate():
            raise ValidationError("Cannot receive stock for an already expired batch.")

        normalized_batch = batch_number.strip().upper()
        with transaction.atomic():
            locked_med = Medicine.objects.select_for_update().get(pk=medicine.pk)
            batch, created = MedicineBatch.objects.select_for_update().get_or_create(
                medicine=locked_med,
                batch_number=normalized_batch,
                defaults={
                    "expiry_date": expiry_date,
                    "quantity_received": quantity,
                    "quantity_remaining": quantity,
                    "unit_cost": unit_cost,
                },
            )
            if not created:
                batch.quantity_received += quantity
                batch.quantity_remaining += quantity
                batch.unit_cost = unit_cost
                batch.expiry_date = expiry_date
                batch.save(update_fields=["quantity_received", "quantity_remaining", "unit_cost", "expiry_date"])

            locked_med.total_quantity += quantity
            locked_med.save(update_fields=["total_quantity", "updated_at"])

            purchase = MedicinePurchase.objects.create(
                medicine=locked_med,
                batch=batch,
                supplier_name=supplier_name.strip(),
                invoice_number=invoice_number.strip(),
                quantity=quantity,
                unit_cost=unit_cost,
                recorded_by=actor,
            )

        ActivityAuditService.log(
            actor=actor,
            action="PHARMACY_STOCK_ADDED",
            resource_type="MedicinePurchase",
            resource_id=str(purchase.id),
            summary=f"Purchased {quantity} {locked_med.unit}(s) of {locked_med.name} (batch {normalized_batch})",
        )
        return purchase

    @classmethod
    def dispense_medicine(
        cls,
        *,
        actor: User,
        prescription: Prescription,
        batch: MedicineBatch,
        quantity: int,
        prescription_item: PrescriptionItem | None = None,
        mark_prescription_dispensed: bool = True,
        notes: str = "",
    ) -> MedicineDispense:
        if quantity <= 0:
            raise ValidationError("Dispense quantity must be positive.")

        today = timezone.localdate()
        with transaction.atomic():
            locked_batch = MedicineBatch.objects.select_for_update().select_related("medicine").get(pk=batch.pk)
            locked_med = Medicine.objects.select_for_update().get(pk=locked_batch.medicine_id)
            if prescription_item is not None:
                prescription_item = PrescriptionItem.objects.select_for_update().get(pk=prescription_item.pk)

            if prescription_item is not None:
                if prescription_item.prescription_id != prescription.id:
                    raise ValidationError("Selected prescription item does not belong to the specified prescription.")
                if not prescription_item.medicine_id or prescription_item.medicine_id != locked_med.id:
                    raise ValidationError("Dispensed medicine batch does not match the prescribed medicine.")
                dispensed_quantity = sum(
                    prescription_item.dispenses.values_list("quantity_dispensed", flat=True)
                )
                if dispensed_quantity + quantity > prescription_item.quantity:
                    raise ValidationError("Dispense quantity exceeds the remaining prescribed amount.")

            if not locked_med.is_active or not locked_med.category.is_active:
                raise ValidationError("Inactive medicines or categories cannot be dispensed.")
            if prescription.is_dispensed:
                raise ValidationError("This prescription has already been marked as dispensed.")

            if locked_batch.expiry_date < today:
                raise ValidationError(f"Batch {locked_batch.batch_number} is expired ({locked_batch.expiry_date}).")
            if locked_batch.quantity_remaining < quantity:
                raise ValidationError(
                    f"Insufficient stock in batch {locked_batch.batch_number}. Available: {locked_batch.quantity_remaining}."
                )

            locked_batch.quantity_remaining -= quantity
            locked_batch.save(update_fields=["quantity_remaining"])

            locked_med.total_quantity = max(0, locked_med.total_quantity - quantity)
            locked_med.save(update_fields=["total_quantity", "updated_at"])

            dispense = MedicineDispense.objects.create(
                prescription=prescription,
                prescription_item=prescription_item,
                medicine=locked_med,
                batch=locked_batch,
                patient=prescription.patient,
                quantity_dispensed=quantity,
                dispensed_by=actor,
                notes=notes.strip(),
            )
            if mark_prescription_dispensed and not prescription.is_dispensed:
                prescription.is_dispensed = True
                prescription.save(update_fields=["is_dispensed", "updated_at"])

        if locked_med.total_quantity <= locked_med.reorder_level:
            cls._notify_low_stock(locked_med)

        ActivityAuditService.log(
            actor=actor,
            action="PHARMACY_DISPENSED",
            resource_type="MedicineDispense",
            resource_id=str(dispense.id),
            summary=f"Dispensed {quantity} of {locked_med.name} for prescription {prescription.id}",
        )
        return dispense

    @staticmethod
    def _notify_low_stock(medicine: Medicine) -> None:
        recipients = User.objects.filter(
            is_active=True,
            primary_role=PrimaryRole.STAFF,
            staff_subtype=StaffSubtype.PHARMACIST,
        )
        for pharmacist in recipients:
            NotificationService.notify_user(
                recipient=pharmacist,
                title=f"Low Stock Alert: {medicine.name}",
                message=(
                    f"{medicine.name} ({medicine.sku}) stock dropped to {medicine.total_quantity} "
                    f"(reorder level: {medicine.reorder_level})."
                ),
                category=NotificationCategory.PHARMACY,
                send_email=False,
                metadata={"medicine_id": str(medicine.id), "total_quantity": medicine.total_quantity},
            )

    @staticmethod
    def get_alerts(*, expiry_days: int = 30) -> dict:
        today = timezone.localdate()
        cutoff = today + timedelta(days=expiry_days)

        low_stock = list(
            Medicine.objects.filter(is_active=True, total_quantity__lte=F("reorder_level"))
            .select_related("category")
            .values("id", "name", "sku", "total_quantity", "reorder_level", "category__name")
        )
        expired_batches = list(
            MedicineBatch.objects.filter(quantity_remaining__gt=0, expiry_date__lt=today)
            .select_related("medicine")
            .values("id", "medicine__name", "medicine__sku", "batch_number", "expiry_date", "quantity_remaining")
        )
        expiring_soon = list(
            MedicineBatch.objects.filter(
                quantity_remaining__gt=0,
                expiry_date__gte=today,
                expiry_date__lte=cutoff,
            )
            .select_related("medicine")
            .values("id", "medicine__name", "medicine__sku", "batch_number", "expiry_date", "quantity_remaining")
        )
        return {
            "low_stock": low_stock,
            "expired_batches": expired_batches,
            "expiring_soon": expiring_soon,
        }
