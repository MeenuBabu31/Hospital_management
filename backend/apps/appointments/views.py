"""Appointment views with strict role-based queryset and object-level isolation."""
from datetime import date
from uuid import UUID
from django.db.models import Q

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import HttpResponse
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework import serializers
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer

from apps.appointments.models import Appointment, AppointmentStatus
from apps.appointments.serializers import (
    AppointmentBookSerializer,
    AppointmentCancelSerializer,
    AppointmentCheckInSerializer,
    AppointmentRescheduleSerializer,
    AppointmentSerializer,
    AppointmentStatusUpdateSerializer,
)
from apps.appointments.services import AppointmentService
from apps.audit.services import ActivityAuditService
from apps.doctors.serializers import PublicDoctorSerializer
from apps.doctors.models import DoctorProfile
from apps.patients.models import PatientProfile
from apps.rbac.permissions import HasPermissionCode
from apps.rbac.services import RBACService
from apps.users.models import PrimaryRole, StaffSubtype
from apps.schema_serializers import DetailResponseSerializer


class AppointmentViewSet(viewsets.ReadOnlyModelViewSet):
    """View, book, cancel, reschedule, and manage appointments."""

    serializer_class = AppointmentSerializer
    permission_classes = [HasPermissionCode]
    filterset_fields = ["status", "doctor", "department", "appointment_date"]
    search_fields = ["reference_number", "patient__user__full_name", "patient__user__registration_number", "doctor__user__full_name"]

    @extend_schema(parameters=[OpenApiParameter("date_from", OpenApiTypes.DATE, required=False), OpenApiParameter("date_to", OpenApiTypes.DATE, required=False), OpenApiParameter("affected_only", OpenApiTypes.BOOL, required=False), OpenApiParameter("status", OpenApiTypes.STR, required=False), OpenApiParameter("doctor", OpenApiTypes.UUID, required=False), OpenApiParameter("department", OpenApiTypes.UUID, required=False), OpenApiParameter("appointment_date", OpenApiTypes.DATE, required=False), OpenApiParameter("search", OpenApiTypes.STR, required=False), OpenApiParameter("page", OpenApiTypes.INT, required=False)], description="Requires appointment.view_all, appointment.view_assigned, or appointment.view_own; queryset is scoped to the caller's role and assignments.")
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(description="Requires appointment.view_all, appointment.view_assigned, or appointment.view_own; records outside the caller's scope return 404.")
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    def initial(self, request, *args, **kwargs):
        action_name = getattr(self, "action", None)
        if action_name in ("list", "retrieve"):
            if RBACService.has_permission(request.user, "appointment.view_all"):
                self.required_permission = "appointment.view_all"
            elif RBACService.has_permission(request.user, "appointment.view_assigned"):
                self.required_permission = "appointment.view_assigned"
            else:
                self.required_permission = "appointment.view_own"
        elif action_name == "book":
            self.required_permission = (
                "appointment.manage_all"
                if RBACService.has_permission(request.user, "appointment.manage_all")
                else "appointment.book_own"
            )
        elif action_name == "cancel":
            if RBACService.has_permission(request.user, "appointment.manage_all"):
                self.required_permission = "appointment.manage_all"
            elif RBACService.has_permission(request.user, "appointment.update_status_assigned"):
                self.required_permission = "appointment.update_status_assigned"
            else:
                self.required_permission = "appointment.cancel_own"
        elif action_name in ("reschedule", "leave_alternatives"):
            self.required_permission = (
                "appointment.manage_all"
                if RBACService.has_permission(request.user, "appointment.manage_all")
                else "appointment.reschedule_own"
            )
        elif action_name == "update_status":
            self.required_permission = (
                "appointment.manage_all"
                if RBACService.has_permission(request.user, "appointment.manage_all")
                else "appointment.update_status_assigned"
            )
        elif action_name == "check_in":
            self.required_permission = "appointment.manage_all"
        elif action_name == "patient_history":
            self.required_permission = (
                "appointment.view_all"
                if RBACService.has_permission(request.user, "appointment.view_all")
                else "appointment.view_assigned"
            )
        elif action_name == "visit_summary":
            self.required_permission = (
                "appointment.view_all"
                if RBACService.has_permission(request.user, "appointment.view_all")
                else (
                    "appointment.view_assigned"
                    if RBACService.has_permission(request.user, "appointment.view_assigned")
                    else "appointment.view_own"
                )
            )
        super().initial(request, *args, **kwargs)

    def get_queryset(self):
        user = self.request.user
        qs = Appointment.objects.select_related(
            "patient__user",
            "doctor__user",
            "department",
            "previous_appointment",
            "affected_by_leave",
        )
        if RBACService.has_permission(user, "appointment.view_all"):
            pass
        elif RBACService.has_permission(user, "appointment.view_assigned"):
            if user.primary_role == PrimaryRole.DOCTOR:
                qs = qs.filter(doctor__user=user)
            elif user.primary_role == PrimaryRole.STAFF:
                qs = qs.filter(related_staff_tasks__assigned_to__user=user).distinct()
            else:
                qs = qs.none()
        elif RBACService.has_permission(user, "appointment.view_own"):
            qs = qs.filter(patient__user=user)
        else:
            return qs.none()

        # Open/operational appointment queues must not keep deleted identities
        # selectable or visible. Completed history remains available with scrubbed labels.
        operational_statuses = [
            AppointmentStatus.BOOKED, AppointmentStatus.CONFIRMED,
            AppointmentStatus.CHECKED_IN, AppointmentStatus.IN_CONSULTATION,
        ]
        qs = qs.exclude(
            Q(status__in=operational_statuses)
            & (Q(patient__user__is_deleted=True) | Q(doctor__user__is_deleted=True))
        )

        # Receptionist dashboards use the appointment list for both active queues
        # and patient-name search. Hide every appointment row for deleted patients
        # from that operational list, including old completed/cancelled rows. Their
        # historical detail remains available through authorized detail/history APIs.
        if (getattr(self, "action", None) == "list"
                and user.primary_role == PrimaryRole.STAFF
                and user.staff_subtype == StaffSubtype.RECEPTIONIST):
            qs = qs.exclude(patient__user__is_deleted=True)

        date_from = self.request.query_params.get("date_from")
        date_to = self.request.query_params.get("date_to")
        affected_only = self.request.query_params.get("affected_only")
        if date_from:
            qs = qs.filter(appointment_date__gte=date_from)
        if date_to:
            qs = qs.filter(appointment_date__lte=date_to)
        if affected_only in ("1", "true", "True"):
            qs = qs.filter(affected_by_leave__isnull=False)
        appointment_id = self.request.query_params.get("appointment_id", "").strip()
        if appointment_id:
            try:
                qs = qs.filter(pk=UUID(appointment_id))
            except ValueError:
                qs = qs.none()
        return qs

    @extend_schema(request=AppointmentBookSerializer, responses={201: AppointmentSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer}, description="Requires appointment.book_own or appointment.manage_all.")
    @action(detail=False, methods=["post"], url_path="book")
    def book(self, request):
        serializer = AppointmentBookSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        patient = data.get("patient")
        if not patient:
            if request.user.primary_role != PrimaryRole.PATIENT:
                raise PermissionDenied("Specify a patient profile when booking on behalf of a patient.")
            patient, _ = PatientProfile.objects.get_or_create(user=request.user)

        try:
            appointment = AppointmentService.book_appointment(
                actor=request.user,
                patient=patient,
                doctor=data["doctor"],
                appointment_date=data["appointment_date"],
                start_time=data["start_time"],
                reason=data["reason"],
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)

        return Response(AppointmentSerializer(appointment).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=AppointmentCancelSerializer, responses={200: AppointmentSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer}, description="Requires appointment.cancel_own, appointment.update_status_assigned, or appointment.manage_all.")
    @action(detail=True, methods=["post"], url_path="cancel")
    def cancel(self, request, pk=None):
        appointment = self.get_object()
        serializer = AppointmentCancelSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            updated = AppointmentService.cancel_appointment(
                actor=request.user,
                appointment=appointment,
                reason=serializer.validated_data["reason"],
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(AppointmentSerializer(updated).data, status=status.HTTP_200_OK)

    @extend_schema(request=AppointmentRescheduleSerializer, responses={201: AppointmentSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer}, description="Requires appointment.reschedule_own or appointment.manage_all.")
    @action(detail=True, methods=["post"], url_path="reschedule")
    def reschedule(self, request, pk=None):
        appointment = self.get_object()
        serializer = AppointmentRescheduleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        new_doctor = data.get("new_doctor") or appointment.doctor
        try:
            new_appt = AppointmentService.reschedule_appointment(
                actor=request.user,
                appointment=appointment,
                new_doctor=new_doctor,
                new_date=data["new_date"],
                new_start_time=data["new_start_time"],
                reason=data["reason"],
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(AppointmentSerializer(new_appt).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=AppointmentStatusUpdateSerializer, responses={200: AppointmentSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer}, description="Requires appointment.update_status_assigned or appointment.manage_all.")
    @action(detail=True, methods=["post"], url_path="status")
    def update_status(self, request, pk=None):
        appointment = self.get_object()
        serializer = AppointmentStatusUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            updated = AppointmentService.update_status(
                actor=request.user,
                appointment=appointment,
                new_status=serializer.validated_data["status"],
                notes=serializer.validated_data["notes"],
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(AppointmentSerializer(updated).data, status=status.HTTP_200_OK)

    @extend_schema(
        request=AppointmentCheckInSerializer,
        responses={200: AppointmentSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer},
        description="An authorized receptionist verifies a registered patient using their registration number and already verified account email; guest bookings verify the booked email address.",
    )
    @action(detail=True, methods=["post"], url_path="check-in")
    def check_in(self, request, pk=None):
        appointment = self.get_object()
        if appointment.patient_id and appointment.patient.user.is_deleted:
            return Response({"detail": "This appointment cannot be checked in because the patient account was deleted."}, status=status.HTTP_404_NOT_FOUND)
        serializer = AppointmentCheckInSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            updated = AppointmentService.check_in_appointment(
                actor=request.user,
                appointment=appointment,
                **serializer.validated_data,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(AppointmentSerializer(updated).data, status=status.HTTP_200_OK)

    @extend_schema(
        responses={200: serializers.DictField(), 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer},
        description="Doctors see history only for an appointment assigned to them; administrators require appointment.view_all. Includes completed visits only.",
    )
    @action(detail=True, methods=["get"], url_path="patient-history")
    def patient_history(self, request, pk=None):
        appointment = self.get_object()
        if not appointment.patient_id:
            return Response({"detail": "Guest appointments do not have a registered patient history."}, status=status.HTTP_400_BAD_REQUEST)

        patient = appointment.patient
        profile = patient
        birth_date = profile.date_of_birth
        today = date.today()
        age = None
        if birth_date:
            age = today.year - birth_date.year - ((today.month, today.day) < (birth_date.month, birth_date.day))

        visits = (
            Appointment.objects.filter(patient=profile, status=AppointmentStatus.COMPLETED)
            .select_related("doctor__user", "department", "prescription")
            .prefetch_related("prescription__items", "prescription__lab_tests")
            .order_by("appointment_date", "start_time", "booking_number")
        )
        total_appointment_count = Appointment.objects.filter(patient=profile).count()
        visit_rows = []
        for visit in visits:
            prescription = getattr(visit, "prescription", None)
            visit_rows.append({
                "appointment_reference": visit.reference_number,
                "booking_number": visit.booking_number,
                "date": visit.appointment_date,
                "time": visit.start_time,
                "end_time": visit.end_time,
                "status": visit.status,
                "doctor_name": "Deleted Doctor" if visit.doctor.user.is_deleted else visit.doctor.user.full_name,
                "department_name": visit.department.name,
                "has_prescription": prescription is not None,
                "diagnosis": prescription.diagnosis_summary if prescription else "",
                "reason_for_visit": (
                    (prescription.reason_for_visit if prescription and prescription.reason_for_visit else "")
                    or visit.reason
                    or ""
                ),
                "clinical_observations": prescription.clinical_observations if prescription else "",
                "clinical_notes": prescription.clinical_notes if prescription else "",
                "doctor_advice": prescription.doctor_advice if prescription else "",
                "follow_up_instructions": prescription.follow_up_instructions if prescription else "",
                "medicines": [
                    {"name": item.medicine_name, "dosage": item.dosage, "frequency": item.frequency,
                     "duration_days": item.duration_days, "instructions": item.instructions}
                    for item in prescription.items.all()
                ] if prescription else [],
                "laboratory_tests": [
                    {"name": test.name, "status": test.status, "recommended_date": test.recommended_date}
                    for test in prescription.lab_tests.all()
                ] if prescription and hasattr(prescription, "lab_tests") else [],
                "follow_up_date": prescription.follow_up_date if prescription else None,
            })

        is_deleted = bool(patient.user.is_deleted)
        return Response({
            "patient": {
                "full_name": "Deleted Patient" if is_deleted else patient.user.full_name,
                "registration_number": patient.user.registration_number,
                "age": age,
                "gender": patient.gender,
                "phone": "" if is_deleted else patient.user.phone,
                "email": "" if is_deleted else patient.user.email,
                "allergies": patient.allergies or "None recorded",
                "is_deleted": is_deleted,
            },
            "visit_type": "RETURNING PATIENT" if visit_rows else "FIRST-TIME PATIENT",
            "completed_visit_count": len(visit_rows),
            "total_appointment_count": total_appointment_count,
            "first_completed_visit_date": visit_rows[0]["date"] if visit_rows else None,
            "most_recent_visit_date": visit_rows[-1]["date"] if visit_rows else None,
            "visits": visit_rows,
        }, status=status.HTTP_200_OK)

    @extend_schema(responses={200: OpenApiTypes.BINARY, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer})
    @action(detail=True, methods=["get"], url_path="visit-summary")
    def visit_summary(self, request, pk=None):
        appointment = self.get_object()
        if appointment.status != AppointmentStatus.COMPLETED or not appointment.visited_at:
            return Response({"detail": "A visit summary is available after a consultation is completed."}, status=status.HTTP_400_BAD_REQUEST)
        prescription = getattr(appointment, "prescription", None)
        from apps.prescriptions.documents import build_visit_summary_pdf
        response = HttpResponse(build_visit_summary_pdf(appointment, prescription=prescription), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="visit_summary_{appointment.reference_number}.pdf"'
        ActivityAuditService.log(
            actor=request.user,
            action="VISIT_SUMMARY_PDF_DOWNLOADED",
            resource_type="Appointment",
            resource_id=str(appointment.id),
            summary="Downloaded an appointment visit summary",
        )
        return response

    @extend_schema(responses={200: inline_serializer(name="LeaveAlternativesResponse", fields={"appointment_reference": serializers.CharField(), "same_doctor": PublicDoctorSerializer(), "department_doctors": PublicDoctorSerializer(many=True)}), 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer}, description="Requires appointment.reschedule_own or appointment.manage_all.")
    @action(detail=True, methods=["get"], url_path="leave-alternatives")
    def leave_alternatives(self, request, pk=None):
        """Return same-department alternative doctors for a leave-affected appointment."""
        appointment = self.get_object()
        alt_doctors = DoctorProfile.objects.select_related("user", "department").filter(
            department=appointment.department,
            is_available=True,
            user__is_active=True,
            user__is_deleted=False,
        )
        return Response(
            {
                "appointment_reference": appointment.reference_number,
                "same_doctor": PublicDoctorSerializer(appointment.doctor).data,
                "department_doctors": PublicDoctorSerializer(alt_doctors, many=True).data,
            },
            status=status.HTTP_200_OK,
        )
