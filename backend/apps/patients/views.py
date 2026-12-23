"""Patient profile views with strict queryset and object-level RBAC scoping."""
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import SAFE_METHODS, AllowAny, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema

from apps.audit.services import ActivityAuditService
from apps.appointments.models import Appointment
from apps.patients.models import OPPayment, PatientProfile
from apps.patients.op_services import OPService
from apps.patients.serializers import OPPaymentSerializer, PatientProfileSerializer
from apps.schema_serializers import DetailResponseSerializer
from apps.rbac.permissions import HasPermissionCode, require_permission
from apps.rbac.services import RBACService
from apps.users.models import PrimaryRole, StaffSubtype


class IsAssignedPatientViewerOrOwner(BasePermission):
    """Object-level permission supporting admin view/manage, assigned doctors/staff, and patient owners."""

    def has_object_permission(self, request, view, obj: PatientProfile) -> bool:
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False

        if request.method in SAFE_METHODS:
            if RBACService.has_permission(user, "patient.view_all"):
                return True
            if RBACService.has_permission(user, "patient.view_assigned"):
                if user.primary_role == PrimaryRole.DOCTOR:
                    return obj.appointments.filter(doctor__user=user).exists()
                if user.primary_role == PrimaryRole.STAFF:
                    return obj.appointments.filter(related_staff_tasks__assigned_to__user=user).exists()
            if obj.user_id == user.id and RBACService.has_permission(user, "patient.view_own"):
                return True
            return False

        if RBACService.has_permission(user, "patient.manage"):
            return True
        return obj.user_id == user.id and RBACService.has_permission(user, "patient.update_own")


class PatientProfileViewSet(viewsets.ModelViewSet):
    """Manage and view patient profiles according to RBAC and object ownership/assignment."""

    serializer_class = PatientProfileSerializer
    permission_classes = [HasPermissionCode, IsAssignedPatientViewerOrOwner]
    http_method_names = ["get", "patch", "put", "head", "options"]
    search_fields = ["user__full_name", "user__email", "user__registration_number", "user__phone"]

    def _has_any_view_perm(self, user) -> bool:
        return any(
            RBACService.has_permission(user, code)
            for code in ("patient.view_all", "patient.view_assigned", "patient.view_own")
        )

    def get_permissions(self):
        if self.action == "me":
            if self.request.method in ("PUT", "PATCH"):
                return [require_permission("patient.update_own")()]
            return [require_permission("patient.view_own")()]
        if self.action in ("update", "partial_update"):
            return [require_permission("patient.manage")()]
        return super().get_permissions()

    def initial(self, request, *args, **kwargs):
        # Allow any of the three view scopes on list/retrieve; get_queryset enforces exact scope.
        if getattr(self, "action", None) in ("list", "retrieve"):
            self.required_permission = (
                "patient.view_all"
                if RBACService.has_permission(request.user, "patient.view_all")
                else (
                    "patient.view_assigned"
                    if RBACService.has_permission(request.user, "patient.view_assigned")
                    else "patient.view_own"
                )
            )
        super().initial(request, *args, **kwargs)

    def get_queryset(self):
        user = self.request.user
        base = PatientProfile.objects.select_related("user").filter(user__is_active=True, user__is_deleted=False)

        if RBACService.has_permission(user, "patient.view_all"):
            return base
        if RBACService.has_permission(user, "patient.view_assigned"):
            if user.primary_role == PrimaryRole.DOCTOR:
                return base.filter(appointments__doctor__user=user).distinct()
            if user.primary_role == PrimaryRole.STAFF:
                # Staff with patient.view_assigned can view patients linked to their tasks or department
                return base.filter(
                    appointments__related_staff_tasks__assigned_to__user=user
                ).distinct()
        if RBACService.has_permission(user, "patient.view_own"):
            return base.filter(user=user)
        return base.none()

    def perform_update(self, serializer):
        profile = serializer.save()
        ActivityAuditService.log(
            actor=self.request.user,
            action="PATIENT_PROFILE_UPDATED",
            resource_type="PatientProfile",
            resource_id=str(profile.id),
            summary=f"Updated patient profile {profile.user.registration_number or profile.user.email}",
        )

    @extend_schema(
        methods=["GET"],
        responses={200: PatientProfileSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer},
        description="Requires patient.view_own and returns only the authenticated patient's profile.",
    )
    @extend_schema(
        methods=["PATCH"],
        request=PatientProfileSerializer,
        responses={200: PatientProfileSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer},
        description="Requires patient.update_own; only fields accepted by PatientProfileSerializer are updated.",
    )
    @action(detail=False, methods=["get", "patch"], url_path="me")
    def me(self, request):
        if request.user.primary_role != PrimaryRole.PATIENT:
            raise PermissionDenied("Only patient accounts have a personal patient profile.")
        profile, _ = PatientProfile.objects.select_related("user").get_or_create(user=request.user)
        if request.method == "GET":
            return Response(self.get_serializer(profile).data, status=status.HTTP_200_OK)
        serializer = self.get_serializer(profile, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)


class PatientOPStatusView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: serializers.DictField(), 401: DetailResponseSerializer, 403: DetailResponseSerializer})
    def get(self, request):
        if request.user.primary_role != PrimaryRole.PATIENT or request.user.is_deleted or not request.user.is_active:
            raise PermissionDenied("Only an active patient can view OP payment details.")
        profile = PatientProfile.objects.get(user=request.user)
        data = OPService.status(profile, create_due=True)
        current = data.pop("current_payment")
        payments = data.pop("payments")
        data["current_payment"] = OPPaymentSerializer(current).data if current else None
        data["payments"] = OPPaymentSerializer(payments, many=True).data
        return Response(data)


class PatientOPOnlineOrderView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if request.user.primary_role != PrimaryRole.PATIENT or not request.user.is_active or request.user.is_deleted:
            raise PermissionDenied("Only an active patient can request an OP payment.")
        profile = PatientProfile.objects.get(user=request.user)
        try:
            payment, gateway = OPService.create_online_order(profile)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"payment": OPPaymentSerializer(payment).data, **gateway}, status=status.HTTP_200_OK)


class PatientOPOnlineVerifyView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if request.user.primary_role != PrimaryRole.PATIENT or not request.user.is_active or request.user.is_deleted:
            raise PermissionDenied("Only an active patient can verify an OP payment.")
        required = {"order_id", "payment_id", "signature"}
        if set(request.data.keys()) != required or not all(request.data.get(key) for key in required):
            return Response({"detail": "Provide the provider order, payment, and signature values."}, status=status.HTTP_400_BAD_REQUEST)
        profile = PatientProfile.objects.get(user=request.user)
        try:
            payment = OPService.verify_online_payment(
                patient=profile, order_id=request.data["order_id"],
                payment_id=request.data["payment_id"], signature=request.data["signature"],
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(OPPaymentSerializer(payment).data, status=status.HTTP_200_OK)


class ReceptionOPCashPaymentView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, appointment_id):
        try:
            OPService._require_receptionist(request.user)
        except DjangoValidationError as exc:
            raise PermissionDenied(exc.messages[0])
        appointment = Appointment.objects.select_related("patient__user").filter(pk=appointment_id).first()
        if (not appointment or appointment.status not in ("BOOKED", "CONFIRMED")
                or not appointment.patient_id or appointment.patient.user.is_deleted
                or not appointment.patient.user.is_active):
            return Response({"detail": "Registered patient appointment was not found."}, status=status.HTTP_404_NOT_FOUND)
        profile = appointment.patient
        try:
            payment = OPService.due_payment(profile)
            payment = OPService.update_reception_payment(
                actor=request.user, payment=payment, status=OPPayment.Status.PAID,
                method=OPPayment.Method.CASH,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(OPPaymentSerializer(payment).data, status=status.HTTP_200_OK)


class ReceptionOPPaymentStatusView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, appointment_id):
        try:
            OPService._require_receptionist(request.user)
        except DjangoValidationError as exc:
            raise PermissionDenied(exc.messages[0])
        appointment = Appointment.objects.select_related("patient__user").filter(pk=appointment_id).first()
        if (not appointment or appointment.status not in ("BOOKED", "CONFIRMED")
                or not appointment.patient_id or appointment.patient.user.is_deleted
                or not appointment.patient.user.is_active):
            return Response({"detail": "Registered patient appointment was not found."}, status=status.HTTP_404_NOT_FOUND)
        state = request.data.get("status")
        method = request.data.get("method")
        reference = request.data.get("payment_reference", "")
        if state not in (OPPayment.Status.PAID, OPPayment.Status.PENDING):
            return Response({"detail": "Choose PAID or PENDING."}, status=status.HTTP_400_BAD_REQUEST)
        if state == OPPayment.Status.PAID and method != OPPayment.Method.CASH:
            return Response({"detail": "Reception can only confirm cash payments. Online payments must be verified by the gateway."}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(reference, str) or len(reference) > 80:
            return Response({"detail": "Payment reference must be 80 characters or fewer."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            state_data = OPService.status(appointment.patient)
            payment = state_data["current_payment"]
            if not payment or payment.status != OPPayment.Status.PENDING:
                if (state_data["is_valid"] and state == OPPayment.Status.PENDING) or (
                    state == OPPayment.Status.PAID and payment
                    and payment.status == OPPayment.Status.PAID
                    and payment.method == OPPayment.Method.CASH
                ):
                    pass
                else:
                    payment = OPService.due_payment(appointment.patient)
            payment = OPService.update_reception_payment(
                actor=request.user, payment=payment, status=state,
                method=method, payment_reference=reference,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(OPPaymentSerializer(payment).data, status=status.HTTP_200_OK)


class OPPaymentReceiptView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, payment_id):
        payment = OPPayment.objects.select_related("patient__user", "recorded_by").filter(pk=payment_id, status=OPPayment.Status.PAID).first()
        if not payment:
            return Response({"detail": "Paid receipt not found."}, status=status.HTTP_404_NOT_FOUND)
        owner = request.user.id == payment.patient.user_id
        receptionist = (request.user.primary_role == PrimaryRole.STAFF
                        and request.user.staff_subtype == StaffSubtype.RECEPTIONIST
                        and RBACService.has_permission(request.user, "appointment.manage_all"))
        admin = request.user.primary_role == PrimaryRole.ADMIN and RBACService.has_permission(request.user, "report.view_daily")
        if not (owner or receptionist or admin):
            raise PermissionDenied("You are not authorized to access this payment receipt.")
        from io import BytesIO
        from reportlab.lib.pagesizes import letter
        from reportlab.pdfgen import canvas
        output = BytesIO()
        document = canvas.Canvas(output, pagesize=letter)
        document.setTitle(f"OP Receipt {payment.transaction_reference}")
        document.setFont("Helvetica-Bold", 16)
        document.drawString(54, 740, "MediCare Hospital — OP Payment Receipt")
        document.setFont("Helvetica", 11)
        values = [
            ("Receipt reference", payment.transaction_reference),
            ("Patient", "Deleted Patient" if payment.patient.user.is_deleted else payment.patient.user.full_name),
            ("Payment", payment.get_payment_type_display() if hasattr(payment, "get_payment_type_display") else payment.payment_type),
            ("Amount", f"₹{payment.amount:.2f}"),
            ("Method", payment.get_method_display()),
            ("Paid at", timezone.localtime(payment.paid_at).strftime("%Y-%m-%d %H:%M %Z")),
            ("OP valid", f"{payment.valid_from} through {payment.valid_through}"),
            ("Recorded by", payment.recorded_by.full_name if payment.recorded_by_id else "Online provider"),
        ]
        y = 700
        for label, value in values:
            document.drawString(58, y, f"{label}: {value}")
            y -= 27
        document.save()
        response = HttpResponse(output.getvalue(), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{payment.transaction_reference}.pdf"'
        return response


class OPPaymentWebhookView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def post(self, request):
        try:
            payment = OPService.verify_webhook(
                raw_body=request.body, signature=request.headers.get("X-Razorpay-Signature", ""),
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"status": payment.status}, status=status.HTTP_200_OK)
