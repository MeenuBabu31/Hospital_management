"""Prescription views enforcing doctor-assignment, patient-ownership, and pharmacy RBAC."""
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from django.http import HttpResponse
from rest_framework import status
from rest_framework.response import Response

from apps.audit.services import ActivityAuditService
from apps.prescriptions.models import Prescription
from apps.prescriptions.serializers import PrescriptionSerializer
from apps.prescriptions.documents import build_prescription_pdf
from apps.notifications.models import NotificationCategory
from apps.notifications.services import NotificationService
from apps.pharmacy.models import Medicine
from apps.rbac.permissions import HasPermissionCode
from apps.rbac.services import RBACService
from apps.users.models import PrimaryRole


class PrescriptionViewSet(viewsets.ModelViewSet):
    """Create, update, and view prescriptions with strict role/object isolation."""

    serializer_class = PrescriptionSerializer
    permission_classes = [HasPermissionCode]
    http_method_names = ["get", "post", "patch", "put", "head", "options"]
    filterset_fields = ["is_dispensed", "patient", "doctor", "appointment"]
    search_fields = ["appointment__reference_number", "patient__user__full_name", "diagnosis_summary"]

    def initial(self, request, *args, **kwargs):
        action_name = getattr(self, "action", None)
        if action_name == "medicine_catalog":
            self.required_permission = "prescription.create_assigned"
        elif action_name in ("list", "retrieve", "pdf"):
            if RBACService.has_permission(request.user, "prescription.view_all"):
                self.required_permission = "prescription.view_all"
            elif RBACService.has_permission(request.user, "prescription.create_assigned"):
                self.required_permission = "prescription.create_assigned"
            else:
                self.required_permission = "prescription.view_own"
        elif action_name == "create":
            self.required_permission = "prescription.create_assigned"
        elif action_name in ("update", "partial_update"):
            self.required_permission = "prescription.update_assigned"
        super().initial(request, *args, **kwargs)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Prescription.objects.none()
        user = self.request.user
        base = Prescription.objects.select_related(
            "appointment", "patient__user", "doctor__user"
        ).prefetch_related("items", "lab_tests")

        if RBACService.has_permission(user, "prescription.view_all"):
            return base
        if user.primary_role == PrimaryRole.DOCTOR and RBACService.has_permission(user, "prescription.create_assigned"):
            return base.filter(doctor__user=user)
        if RBACService.has_permission(user, "prescription.view_own"):
            return base.filter(patient__user=user)
        return base.none()

    def perform_create(self, serializer):
        prescription = serializer.save()
        ActivityAuditService.log(
            actor=self.request.user,
            action="PRESCRIPTION_CREATED",
            resource_type="Prescription",
            resource_id=str(prescription.id),
            summary=f"Created prescription for appointment {prescription.appointment.reference_number}",
        )
        NotificationService.notify_user(
            recipient=prescription.patient.user,
            title="Prescription Available",
            message=f"A prescription is available for appointment {prescription.appointment.reference_number}.",
            category=NotificationCategory.APPOINTMENT,
            send_email=True,
        )

    def perform_update(self, serializer):
        if serializer.instance.doctor.user_id != self.request.user.id:
            raise PermissionDenied("You may only update prescriptions you issued.")
        prescription = serializer.save()
        ActivityAuditService.log(
            actor=self.request.user,
            action="PRESCRIPTION_UPDATED",
            resource_type="Prescription",
            resource_id=str(prescription.id),
            summary=f"Updated prescription for appointment {prescription.appointment.reference_number}",
        )

    @action(detail=False, methods=["get"], url_path="medicine-catalog")
    def medicine_catalog(self, request):
        medicines = Medicine.objects.filter(is_active=True).order_by("name").values(
            "id", "name", "generic_name", "unit"
        )
        return Response(list(medicines), status=status.HTTP_200_OK)

    @action(detail=True, methods=["get"], url_path="pdf")
    def pdf(self, request, pk=None):
        prescription = self.get_object()
        response = HttpResponse(build_prescription_pdf(prescription), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="prescription_{prescription.id}.pdf"'
        ActivityAuditService.log(
            actor=request.user,
            action="PRESCRIPTION_PDF_DOWNLOADED",
            resource_type="Prescription",
            resource_id=str(prescription.id),
            summary="Downloaded a prescription document",
        )
        return response
