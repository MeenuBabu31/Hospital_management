"""Serializers for pharmacy categories, medicines, batches, purchases, and dispensing."""
from rest_framework import serializers
from django.utils import timezone

from apps.pharmacy.models import Medicine, MedicineBatch, MedicineCategory, MedicineDispense, MedicinePurchase
from apps.prescriptions.models import Prescription, PrescriptionItem


class MedicineCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = MedicineCategory
        fields = ["id", "name", "description", "is_active"]


class MedicineSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    is_low_stock = serializers.SerializerMethodField()

    class Meta:
        model = Medicine
        fields = [
            "id",
            "name",
            "generic_name",
            "category",
            "category_name",
            "sku",
            "unit",
            "reorder_level",
            "total_quantity",
            "is_low_stock",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "total_quantity", "created_at", "updated_at"]

    def get_is_low_stock(self, obj: Medicine) -> bool:
        return obj.total_quantity <= obj.reorder_level


class MedicineBatchSerializer(serializers.ModelSerializer):
    medicine_name = serializers.CharField(source="medicine.name", read_only=True)

    class Meta:
        model = MedicineBatch
        fields = [
            "id",
            "medicine",
            "medicine_name",
            "batch_number",
            "expiry_date",
            "quantity_received",
            "quantity_remaining",
            "unit_cost",
            "received_at",
        ]
        read_only_fields = fields


class MedicinePurchaseCreateSerializer(serializers.Serializer):
    medicine = serializers.PrimaryKeyRelatedField(queryset=Medicine.objects.filter(is_active=True))
    batch_number = serializers.CharField(max_length=64)
    expiry_date = serializers.DateField()
    quantity = serializers.IntegerField(min_value=1)
    unit_cost = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=0)
    supplier_name = serializers.CharField(max_length=150)
    invoice_number = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")


class MedicinePurchaseSerializer(serializers.ModelSerializer):
    medicine_name = serializers.CharField(source="medicine.name", read_only=True)
    batch_number = serializers.CharField(source="batch.batch_number", read_only=True)

    class Meta:
        model = MedicinePurchase
        fields = [
            "id",
            "medicine",
            "medicine_name",
            "batch",
            "batch_number",
            "supplier_name",
            "invoice_number",
            "quantity",
            "unit_cost",
            "purchased_at",
            "recorded_by",
        ]
        read_only_fields = fields


class MedicineDispenseCreateSerializer(serializers.Serializer):
    prescription = serializers.PrimaryKeyRelatedField(queryset=Prescription.objects.filter(is_dispensed=False))
    prescription_item = serializers.PrimaryKeyRelatedField(
        queryset=PrescriptionItem.objects.select_related("medicine", "prescription").filter(
            medicine__is_active=True, medicine__category__is_active=True
        ),
        required=True,
        allow_null=False,
    )
    batch = serializers.PrimaryKeyRelatedField(
        queryset=MedicineBatch.objects.select_related("medicine").filter(
            medicine__is_active=True, medicine__category__is_active=True
        )
    )
    quantity = serializers.IntegerField(min_value=1)
    mark_prescription_dispensed = serializers.BooleanField(default=True)
    notes = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")

    def validate(self, attrs):
        item = attrs["prescription_item"]
        batch = attrs["batch"]
        quantity = attrs["quantity"]
        if item.prescription_id != attrs["prescription"].id:
            raise serializers.ValidationError({"prescription_item": "Item does not belong to this prescription."})
        if item.medicine_id is None or item.medicine_id != batch.medicine_id:
            raise serializers.ValidationError({"batch": "Batch medicine does not match the prescribed item."})
        already_dispensed = sum(item.dispenses.values_list("quantity_dispensed", flat=True))
        if quantity + already_dispensed > item.quantity:
            raise serializers.ValidationError({"quantity": "Quantity exceeds the remaining prescribed amount."})
        if batch.expiry_date < timezone.localdate():
            raise serializers.ValidationError({"batch": "Expired batches cannot be dispensed."})
        if batch.quantity_remaining < quantity:
            raise serializers.ValidationError({"batch": "Insufficient stock in the selected batch."})
        return attrs


class MedicineDispenseSerializer(serializers.ModelSerializer):
    medicine_name = serializers.CharField(source="medicine.name", read_only=True)
    batch_number = serializers.CharField(source="batch.batch_number", read_only=True)
    patient_name = serializers.SerializerMethodField()

    class Meta:
        model = MedicineDispense
        fields = [
            "id",
            "prescription",
            "prescription_item",
            "medicine",
            "medicine_name",
            "batch",
            "batch_number",
            "patient",
            "patient_name",
            "quantity_dispensed",
            "dispensed_by",
            "dispensed_at",
            "notes",
        ]
        read_only_fields = fields

    def get_patient_name(self, obj):
        return "Deleted Patient" if obj.patient.user.is_deleted else obj.patient.user.full_name
