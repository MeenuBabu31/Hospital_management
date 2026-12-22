"""API views for pharmacy management, stock, dispensing, alerts, and dashboard."""
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import generics, status, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import serializers
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer

from apps.audit.services import ActivityAuditService
from apps.pharmacy.models import Medicine, MedicineBatch, MedicineCategory, MedicineDispense, MedicinePurchase
from apps.pharmacy.serializers import (
    MedicineBatchSerializer,
    MedicineCategorySerializer,
    MedicineDispenseCreateSerializer,
    MedicineDispenseSerializer,
    MedicinePurchaseCreateSerializer,
    MedicinePurchaseSerializer,
    MedicineSerializer,
)
from apps.pharmacy.services import PharmacyService
from apps.prescriptions.models import Prescription
from apps.rbac.permissions import require_permission
from apps.schema_serializers import DetailResponseSerializer


class MedicineCategoryViewSet(viewsets.ModelViewSet):
    permission_classes = [require_permission("pharmacy.medicine.manage")]
    serializer_class = MedicineCategorySerializer
    queryset = MedicineCategory.objects.all()

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=["is_active"])
        ActivityAuditService.log(
            actor=self.request.user,
            action="PHARMACY_CATEGORY_DEACTIVATED",
            resource_type="MedicineCategory",
            resource_id=str(instance.id),
            summary=f"Deactivated medicine category {instance.name}",
        )


class MedicineViewSet(viewsets.ModelViewSet):
    permission_classes = [require_permission("pharmacy.medicine.manage")]
    serializer_class = MedicineSerializer
    queryset = Medicine.objects.select_related("category").all()
    filterset_fields = ["category", "is_active"]
    search_fields = ["name", "generic_name", "sku"]

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])
        ActivityAuditService.log(
            actor=self.request.user,
            action="PHARMACY_MEDICINE_DEACTIVATED",
            resource_type="Medicine",
            resource_id=str(instance.id),
            summary=f"Deactivated medicine {instance.name} ({instance.sku})",
        )


class MedicineBatchListView(generics.ListAPIView):
    permission_classes = [require_permission("pharmacy.stock.manage")]
    serializer_class = MedicineBatchSerializer
    queryset = MedicineBatch.objects.select_related("medicine").all()
    filterset_fields = ["medicine"]
    search_fields = ["batch_number", "medicine__name", "medicine__sku"]


class MedicinePurchaseListCreateView(generics.ListCreateAPIView):
    permission_classes = [require_permission("pharmacy.stock.manage")]
    serializer_class = MedicinePurchaseSerializer
    queryset = MedicinePurchase.objects.select_related("medicine", "batch").all()

    @extend_schema(request=MedicinePurchaseCreateSerializer, responses={201: MedicinePurchaseSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer}, description="Requires pharmacy.stock.manage.")
    def create(self, request, *args, **kwargs):
        serializer = MedicinePurchaseCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            purchase = PharmacyService.record_purchase(actor=request.user, **serializer.validated_data)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(MedicinePurchaseSerializer(purchase).data, status=status.HTTP_201_CREATED)


class MedicineDispenseListCreateView(generics.ListCreateAPIView):
    permission_classes = [require_permission("pharmacy.dispense")]
    serializer_class = MedicineDispenseSerializer
    queryset = MedicineDispense.objects.select_related("medicine", "batch", "patient__user", "prescription").all()

    @extend_schema(request=MedicineDispenseCreateSerializer, responses={201: MedicineDispenseSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer}, description="Requires pharmacy.dispense.")
    def create(self, request, *args, **kwargs):
        serializer = MedicineDispenseCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            dispense = PharmacyService.dispense_medicine(actor=request.user, **serializer.validated_data)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(MedicineDispenseSerializer(dispense).data, status=status.HTTP_201_CREATED)


class PharmacyAlertsView(APIView):
    permission_classes = [require_permission("pharmacy.alerts.view")]

    @extend_schema(
        parameters=[OpenApiParameter("expiry_days", int, required=False, description="Expiring batch window in days; defaults to 30.")],
        responses={200: inline_serializer(name="PharmacyAlertsResponse", fields={"low_stock": serializers.ListField(child=serializers.DictField()), "expired_batches": serializers.ListField(child=serializers.DictField()), "expiring_soon": serializers.ListField(child=serializers.DictField())}), 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer},
        description="Requires pharmacy.alerts.view.",
    )

    def get(self, request):
        try:
            days = int(request.query_params.get("expiry_days", 30))
        except ValueError:
            return Response({"detail": "expiry_days must be an integer."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(PharmacyService.get_alerts(expiry_days=max(1, days)), status=status.HTTP_200_OK)


class PharmacyDashboardView(APIView):
    permission_classes = [require_permission("pharmacy.dashboard.view")]

    @extend_schema(
        responses={200: inline_serializer(name="PharmacyDashboardResponse", fields={"total_medicines": serializers.IntegerField(), "low_stock_count": serializers.IntegerField(), "expired_batches_count": serializers.IntegerField(), "expiring_soon_count": serializers.IntegerField(), "pending_prescriptions_count": serializers.IntegerField(), "dispensed_today_count": serializers.IntegerField()}), 401: DetailResponseSerializer, 403: DetailResponseSerializer},
        description="Requires pharmacy.dashboard.view.",
    )

    def get(self, request):
        alerts = PharmacyService.get_alerts(expiry_days=30)
        today = timezone.localdate()
        return Response(
            {
                "total_medicines": Medicine.objects.filter(is_active=True).count(),
                "low_stock_count": len(alerts["low_stock"]),
                "expired_batches_count": len(alerts["expired_batches"]),
                "expiring_soon_count": len(alerts["expiring_soon"]),
                "pending_prescriptions_count": Prescription.objects.filter(is_dispensed=False).count(),
                "dispensed_today_count": MedicineDispense.objects.filter(dispensed_at__date=today).count(),
            },
            status=status.HTTP_200_OK,
        )
