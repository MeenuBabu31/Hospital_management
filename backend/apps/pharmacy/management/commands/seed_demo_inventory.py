"""Seed clearly fictional, repeatable sample inventory for pharmacy UI testing."""
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.pharmacy.models import Medicine, MedicineBatch, MedicineCategory, MedicinePurchase


DEMO_ITEMS = (
    ("Demo Medicine A", "DEMO-MED-A", "pack", 48, 12, Decimal("3.25")),
    ("Demo Medicine B", "DEMO-MED-B", "bottle", 32, 8, Decimal("5.80")),
    ("Demo Medicine C", "DEMO-MED-C", "box", 65, 15, Decimal("2.40")),
    ("Demo Medicine D", "DEMO-MED-D", "vial", 24, 6, Decimal("8.10")),
    ("Demo Medicine E", "DEMO-MED-E", "tube", 40, 10, Decimal("4.75")),
    ("Demo Medicine F", "DEMO-MED-F", "pack", 18, 5, Decimal("6.20")),
    ("Demo Medicine G", "DEMO-MED-G", "bottle", 54, 12, Decimal("3.90")),
    ("Demo Medicine H", "DEMO-MED-H", "box", 27, 7, Decimal("7.35")),
    ("Demo Medicine I", "DEMO-MED-I", "vial", 36, 9, Decimal("9.50")),
    ("Demo Medicine J", "DEMO-MED-J", "tube", 21, 6, Decimal("4.10")),
)


class Command(BaseCommand):
    help = "Add repeatable, clearly labeled DEMO pharmacy inventory records."

    def handle(self, *args, **options):
        today = timezone.localdate()
        with transaction.atomic():
            category, _ = MedicineCategory.objects.get_or_create(
                name="DEMO TEST INVENTORY",
                defaults={
                    "description": "Fictional inventory for software testing only; not for patient treatment.",
                    "is_active": True,
                },
            )
            created = 0
            skipped = 0
            for index, (name, sku, unit, quantity, reorder_level, unit_cost) in enumerate(DEMO_ITEMS):
                medicine, was_created = Medicine.objects.get_or_create(
                    sku=sku,
                    defaults={
                        "name": name,
                        "generic_name": "DEMO ONLY - NOT FOR TREATMENT",
                        "category": category,
                        "unit": unit,
                        "reorder_level": reorder_level,
                        "total_quantity": quantity,
                        "is_active": True,
                    },
                )
                if not was_created:
                    skipped += 1
                    continue

                batch_number = f"DEMO-BATCH-{chr(ord('A') + index)}"
                batch = MedicineBatch.objects.create(
                    medicine=medicine,
                    batch_number=batch_number,
                    expiry_date=today + timedelta(days=300 + index * 15),
                    quantity_received=quantity,
                    quantity_remaining=quantity,
                    unit_cost=unit_cost,
                )
                MedicinePurchase.objects.create(
                    medicine=medicine,
                    batch=batch,
                    supplier_name="DEMO Supplier Placeholder",
                    invoice_number=f"DEMO-INVOICE-{index + 1:03d}",
                    quantity=quantity,
                    unit_cost=unit_cost,
                    recorded_by=None,
                )
                created += 1

        self.stdout.write(self.style.SUCCESS(
            f"Demo inventory complete: {created} created, {skipped} existing SKU(s) skipped."
        ))
        self.stdout.write("All entries use DEMO labels and are fictional software test data.")
