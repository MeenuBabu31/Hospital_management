"""Django admin registration for pharmacy models."""
from django.contrib import admin

from apps.pharmacy.models import Medicine, MedicineBatch, MedicineCategory, MedicineDispense, MedicinePurchase


@admin.register(MedicineCategory)
class MedicineCategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "is_active"]


@admin.register(Medicine)
class MedicineAdmin(admin.ModelAdmin):
    list_display = ["name", "sku", "category", "total_quantity", "reorder_level", "is_active"]
    list_filter = ["category", "is_active"]
    search_fields = ["name", "sku", "generic_name"]


@admin.register(MedicineBatch)
class MedicineBatchAdmin(admin.ModelAdmin):
    list_display = ["medicine", "batch_number", "expiry_date", "quantity_remaining"]
    list_filter = ["expiry_date"]


@admin.register(MedicinePurchase)
class MedicinePurchaseAdmin(admin.ModelAdmin):
    list_display = ["medicine", "batch", "quantity", "supplier_name", "purchased_at"]


@admin.register(MedicineDispense)
class MedicineDispenseAdmin(admin.ModelAdmin):
    list_display = ["medicine", "batch", "patient", "quantity_dispensed", "dispensed_at"]
