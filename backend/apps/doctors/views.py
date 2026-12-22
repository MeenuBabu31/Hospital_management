"""API views for doctors, schedules, availability slots, and leave workflows."""
from datetime import date
from django.db.models import Q

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework import generics, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import serializers
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer

from apps.appointments.models import Appointment, AppointmentStatus
from apps.audit.services import ActivityAuditService
from apps.doctors.models import (
    DepartmentCorrectionStatus, DoctorDepartmentCorrectionRequest, DoctorLeave,
    DoctorProfile, DoctorRoundsSchedule, DoctorSchedule, DoctorSlotOverride, LeaveStatus,
)
from apps.prescriptions.models import Prescription
from apps.notifications.services import NotificationService
from apps.doctors.serializers import (
    AdminDoctorScheduleSerializer,
    AdminDoctorRoundsScheduleSerializer,
    AdminDoctorSlotOverrideSerializer,
    DoctorCreateSerializer,
    DoctorLeaveApplySerializer,
    DoctorLeaveReviewSerializer,
    DoctorLeaveSerializer,
    DoctorProfileSerializer,
    DoctorRoundsScheduleSerializer,
    DoctorScheduleSerializer,
    DoctorSlotOverrideSerializer,
    PublicDoctorSerializer,
)
from apps.doctors.services import DoctorAccountService, DoctorAvailabilityService, DoctorLeaveService
from apps.rbac.permissions import HasPermissionCode, require_permission
from apps.rbac.services import RBACService
from apps.users.models import PrimaryRole
from apps.schema_serializers import DetailResponseSerializer


def _get_doctor_profile(user) -> DoctorProfile:
    if user.primary_role != PrimaryRole.DOCTOR or not hasattr(user, "doctor_profile"):
        raise PermissionDenied("Authenticated doctor profile is required.")
    return user.doctor_profile


class PublicDoctorListView(viewsets.ReadOnlyModelViewSet):
    """Public read-only catalog of active doctors."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = PublicDoctorSerializer
    queryset = DoctorProfile.objects.select_related("user", "department").filter(
        user__is_active=True,
        user__is_deleted=False,
        department__is_active=True,
    )
    filterset_fields = ["department", "is_available"]
    search_fields = ["user__full_name", "specialization", "department__name"]


class DoctorViewSet(viewsets.ModelViewSet):
    """Manage doctor profiles (Admin) and browse doctors/availability."""

    serializer_class = DoctorProfileSerializer
    permission_classes = [HasPermissionCode]
    permission_map = {
        "list": "doctor.view",
        "retrieve": "doctor.view",
        "create": "doctor.manage",
        "update": "doctor.manage",
        "partial_update": "doctor.manage",
        "destroy": "doctor.manage",
        "slots": "doctor.availability.view",
    }
    filterset_fields = ["department", "is_available", "user__is_active"]
    search_fields = ["user__full_name", "specialization", "license_number", "department__name"]

    def get_queryset(self):
        # Keep inactive non-deleted doctors visible to admins for management, but
        # never expose retained historical profiles as live doctor accounts.
        qs = DoctorProfile.objects.select_related("user", "department").filter(user__is_deleted=False)
        if not RBACService.has_permission(self.request.user, "doctor.manage"):
            qs = qs.filter(user__is_active=True, department__is_active=True)
        return qs

    @extend_schema(request=DoctorCreateSerializer, responses={201: DoctorProfileSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer}, description="Requires doctor.manage.")
    def create(self, request, *args, **kwargs):
        serializer = DoctorCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = DoctorAccountService.create_doctor_account(actor=request.user, **serializer.validated_data)
        return Response(DoctorProfileSerializer(profile).data, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        DoctorAccountService.deactivate_doctor(actor=self.request.user, doctor=instance)

    @extend_schema(
        parameters=[OpenApiParameter("date", OpenApiTypes.DATE, required=True, description="Requested date in YYYY-MM-DD format.")],
        responses={200: inline_serializer(name="DoctorSlotsResponse", fields={"doctor_id": serializers.UUIDField(), "date": serializers.DateField(), "slots": inline_serializer(name="DoctorSlot", fields={"start_time": serializers.TimeField(), "end_time": serializers.TimeField()}, many=True)}), 400: DetailResponseSerializer, 404: DetailResponseSerializer},
        description="Requires doctor.availability.view.",
    )
    @action(detail=True, methods=["get"], url_path="slots")
    def slots(self, request, pk=None):
        doctor = self.get_object()
        date_str = request.query_params.get("date")
        if not date_str:
            return Response({"detail": "Query parameter 'date' (YYYY-MM-DD) is required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            target_date = date.fromisoformat(date_str)
        except ValueError:
            return Response({"detail": "Invalid date format. Use YYYY-MM-DD."}, status=status.HTTP_400_BAD_REQUEST)

        available = DoctorAvailabilityService.get_available_slots(doctor, target_date)
        return Response(
            {
                "doctor_id": str(doctor.id),
                "date": target_date.isoformat(),
                "availability_explanation": (
                    "Available appointment times are listed." if available else
                    DoctorAvailabilityService.explain_unavailability(doctor, target_date)
                ),
                "next_available_slot": (
                    None if available else DoctorAvailabilityService.next_available_slot(doctor, target_date)
                ),
                "slots": [
                    {
                        "start_time": item["start_time"].strftime("%H:%M"),
                        "end_time": item["end_time"].strftime("%H:%M"),
                    }
                    for item in available
                ],
            },
            status=status.HTTP_200_OK,
        )


class DoctorDashboardView(APIView):
    permission_classes = [require_permission("appointment.view_assigned")]

    @extend_schema(responses={200: serializers.DictField(), 401: DetailResponseSerializer, 403: DetailResponseSerializer})
    def get(self, request):
        doctor = _get_doctor_profile(request.user)
        today = timezone.localdate()
        todays = Appointment.objects.filter(doctor=doctor, appointment_date=today).filter(
            Q(patient__isnull=True) | Q(patient__user__is_deleted=False)
        )
        prescriptions = Prescription.objects.filter(
            doctor=doctor, follow_up_date__gte=today, patient__user__is_deleted=False,
        ).select_related("patient__user", "appointment").order_by("follow_up_date")
        follow_ups = [
            {
                "date": item.follow_up_date,
                "patient_name": "Deleted Patient" if item.patient.user.is_deleted else item.patient.user.full_name,
                "patient_is_deleted": item.patient.user.is_deleted,
                "appointment_reference": item.appointment.reference_number,
            }
            for item in prescriptions[:10]
        ]
        return Response({
            "date": today,
            "total_appointments": todays.count(),
            "checked_in": todays.filter(status=AppointmentStatus.CHECKED_IN).count(),
            "waiting": todays.filter(status=AppointmentStatus.CHECKED_IN).count(),
            "in_consultation": todays.filter(status=AppointmentStatus.IN_CONSULTATION).count(),
            "completed": todays.filter(status=AppointmentStatus.COMPLETED).count(),
            "no_show": todays.filter(status=AppointmentStatus.NO_SHOW).count(),
            "pending_leave_requests": DoctorLeave.objects.filter(doctor=doctor, status=LeaveStatus.PENDING).count(),
            "upcoming_follow_ups": follow_ups,
            "assigned_department": doctor.department.name,
            "specialization": doctor.specialization,
            "schedule_verified": doctor.schedule_verified,
            "weekly_schedule": [
                {"day": schedule.get_day_of_week_display(), "start_time": schedule.start_time,
                 "end_time": schedule.end_time}
                for schedule in doctor.schedules.filter(is_active=True).order_by("day_of_week", "start_time")
            ],
            "rounds_schedule": [
                {"day": item.get_day_of_week_display(), "day_of_week": item.day_of_week,
                 "start_time": item.start_time, "end_time": item.end_time, "notes": item.notes}
                for item in doctor.rounds_schedules.filter(is_active=True).order_by("day_of_week", "start_time")
            ],
            "upcoming_appointments": list(
                Appointment.objects.filter(doctor=doctor, appointment_date__gt=today,
                    status__in=[AppointmentStatus.BOOKED, AppointmentStatus.CONFIRMED],
                    doctor__user__is_active=True, doctor__user__is_deleted=False,
                ).filter(Q(patient__isnull=True) | Q(patient__user__is_deleted=False))
                .order_by("appointment_date", "start_time", "booking_number")
                .values("appointment_date", "start_time", "reference_number", "booking_number")[:10]
            ),
        }, status=status.HTTP_200_OK)


class DoctorOnboardingView(APIView):
    permission_classes = [require_permission("doctor.schedule.manage_own")]

    def get(self, request):
        doctor = _get_doctor_profile(request.user)
        DoctorAccountService.refresh_schedule_verification(doctor)
        schedules = doctor.schedules.filter(is_active=True).order_by("day_of_week", "start_time")
        return Response({
            "full_name": doctor.user.full_name,
            "email": doctor.user.email,
            "department_id": doctor.department_id,
            "department": doctor.department.name,
            "specialization": doctor.specialization,
            "qualification": doctor.qualification,
            "license_number": doctor.license_number,
            "phone": doctor.user.phone,
            "onboarding_confirmed": doctor.onboarding_confirmed,
            "schedule_verified": doctor.schedule_verified,
            "weekly_schedule": [
                {"id": item.id, "day_of_week": item.day_of_week,
                 "day": item.get_day_of_week_display(), "start_time": item.start_time,
                 "end_time": item.end_time}
                for item in schedules
            ],
            "rounds_schedule": [
                {"id": item.id, "day_of_week": item.day_of_week, "day": item.get_day_of_week_display(),
                 "start_time": item.start_time, "end_time": item.end_time, "notes": item.notes}
                for item in doctor.rounds_schedules.filter(is_active=True).order_by("day_of_week", "start_time")
            ],
        })

    def post(self, request):
        doctor = _get_doctor_profile(request.user)
        doctor.onboarding_confirmed = True
        doctor.save(update_fields=["onboarding_confirmed", "updated_at"])
        return self.get(request)


class DoctorDepartmentCorrectionView(APIView):
    permission_classes = [require_permission("doctor.schedule.manage_own")]

    def get(self, request):
        doctor = _get_doctor_profile(request.user)
        requests = doctor.department_correction_requests.select_related(
            "current_department", "requested_department"
        ).order_by("-created_at")[:10]
        return Response([{
            "id": str(item.pk),
            "current_department": item.current_department.name,
            "requested_department": item.requested_department.name,
            "reason": item.reason,
            "status": item.status,
            "created_at": item.created_at,
            "reviewed_at": item.reviewed_at,
        } for item in requests])

    def post(self, request):
        doctor = _get_doctor_profile(request.user)
        department_id = request.data.get("requested_department")
        reason = str(request.data.get("reason", "")).strip()
        if not reason or len(reason) > 500:
            return Response({"detail": "Provide a correction reason of up to 500 characters."}, status=400)
        try:
            from apps.departments.models import Department
            department = Department.objects.get(pk=department_id, is_active=True)
        except (Department.DoesNotExist, ValueError, TypeError):
            return Response({"detail": "Select an active department."}, status=400)
        try:
            correction = DoctorAccountService.request_department_correction(
                doctor=doctor, requested_department=department, reason=reason, actor=request.user
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=400)
        return Response({"id": str(correction.pk), "status": correction.status}, status=201)


class AdminDepartmentCorrectionView(APIView):
    permission_classes = [require_permission("doctor.manage")]

    def get(self, request):
        requests = DoctorDepartmentCorrectionRequest.objects.filter(status=DepartmentCorrectionStatus.PENDING).select_related(
            "doctor__user", "current_department", "requested_department"
        )
        return Response([{
            "id": str(item.pk), "doctor": item.doctor.user.full_name,
            "current_department": item.current_department.name,
            "requested_department": item.requested_department.name, "reason": item.reason,
            "created_at": item.created_at,
        } for item in requests])

    def post(self, request, pk):
        correction = generics.get_object_or_404(DoctorDepartmentCorrectionRequest.objects.select_related("doctor"), pk=pk)
        if correction.status != DepartmentCorrectionStatus.PENDING:
            return Response({"detail": "This request has already been reviewed."}, status=400)
        approve = request.data.get("approve")
        if not isinstance(approve, bool):
            return Response({"detail": "approve must be true or false."}, status=400)
        with transaction.atomic():
            correction = DoctorDepartmentCorrectionRequest.objects.select_for_update().get(pk=pk)
            if correction.status != DepartmentCorrectionStatus.PENDING:
                return Response({"detail": "This request has already been reviewed."}, status=400)
            if approve:
                correction.doctor.department = correction.requested_department
                correction.doctor.save(update_fields=["department", "updated_at"])
            correction.status = DepartmentCorrectionStatus.APPROVED if approve else DepartmentCorrectionStatus.REJECTED
            correction.reviewed_by = request.user
            correction.reviewed_at = timezone.now()
            correction.save(update_fields=["status", "reviewed_by", "reviewed_at"])
        ActivityAuditService.log(
            actor=request.user,
            action="DOCTOR_DEPARTMENT_CORRECTION_REVIEWED",
            resource_type="DoctorDepartmentCorrectionRequest",
            resource_id=str(correction.pk),
            summary=f"Department correction request {correction.status.lower()}",
        )
        NotificationService.notify_user(
            recipient=correction.doctor.user,
            title="Department correction request reviewed",
            message=(
                f"Your department correction request was {correction.status.lower()}."
                + (f" Your assigned department is now {correction.requested_department.name}." if approve else "")
            ),
            send_email=True,
        )
        return Response({"id": str(correction.pk), "status": correction.status})


class DoctorOwnScheduleViewSet(viewsets.ModelViewSet):
    """Doctors manage their own consulting days and hours."""

    serializer_class = DoctorScheduleSerializer
    permission_classes = [require_permission("doctor.schedule.manage_own")]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return DoctorSchedule.objects.none()
        doctor = _get_doctor_profile(self.request.user)
        return DoctorSchedule.objects.filter(doctor=doctor)

    def perform_create(self, serializer):
        doctor = _get_doctor_profile(self.request.user)
        serializer.save(doctor=doctor)
        DoctorAccountService.refresh_schedule_verification(doctor)

    def perform_update(self, serializer):
        instance = serializer.save()
        DoctorAccountService.refresh_schedule_verification(instance.doctor)

    def perform_destroy(self, instance):
        doctor = instance.doctor
        instance.delete()
        DoctorAccountService.refresh_schedule_verification(doctor)


class DoctorOwnRoundsScheduleViewSet(viewsets.ModelViewSet):
    """Doctors manage their own rounds schedule independently of bookings."""

    serializer_class = DoctorRoundsScheduleSerializer
    permission_classes = [require_permission("doctor.rounds.manage_own")]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return DoctorRoundsSchedule.objects.none()
        doctor = _get_doctor_profile(self.request.user)
        return DoctorRoundsSchedule.objects.filter(doctor=doctor)

    def perform_create(self, serializer):
        serializer.save(doctor=_get_doctor_profile(self.request.user))

    def perform_update(self, serializer):
        serializer.save(doctor=_get_doctor_profile(self.request.user))


class AdminDoctorRoundsScheduleViewSet(viewsets.ModelViewSet):
    """Administrators view and manage rounds schedules across doctors."""

    serializer_class = AdminDoctorRoundsScheduleSerializer
    permission_classes = [require_permission("doctor.rounds.manage_all")]
    queryset = DoctorRoundsSchedule.objects.select_related("doctor__user", "doctor__department").all()
    filterset_fields = ["doctor", "day_of_week", "is_active"]


class DoctorOwnOverrideViewSet(viewsets.ModelViewSet):
    """Doctors manage custom date slots or unavailable holidays."""

    serializer_class = DoctorSlotOverrideSerializer
    permission_classes = [require_permission("doctor.schedule.manage_own")]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return DoctorSlotOverride.objects.none()
        doctor = _get_doctor_profile(self.request.user)
        return DoctorSlotOverride.objects.filter(doctor=doctor)

    def perform_create(self, serializer):
        doctor = _get_doctor_profile(self.request.user)
        serializer.save(doctor=doctor)


class AdminDoctorScheduleViewSet(viewsets.ModelViewSet):
    """Administrators view and manage weekly consulting schedules for all doctors."""

    serializer_class = AdminDoctorScheduleSerializer
    permission_classes = [require_permission("doctor.availability.manage_all")]
    queryset = DoctorSchedule.objects.select_related("doctor__user", "doctor__department").all()
    filterset_fields = ["doctor", "day_of_week", "is_active"]

    def perform_create(self, serializer):
        schedule = serializer.save()
        DoctorAccountService.refresh_schedule_verification(schedule.doctor)

    def perform_update(self, serializer):
        schedule = serializer.save()
        DoctorAccountService.refresh_schedule_verification(schedule.doctor)

    def perform_destroy(self, instance):
        doctor = instance.doctor
        instance.delete()
        DoctorAccountService.refresh_schedule_verification(doctor)


class AdminDoctorOverrideViewSet(viewsets.ModelViewSet):
    """Administrators view and manage date/slot overrides for all doctors."""

    serializer_class = AdminDoctorSlotOverrideSerializer
    permission_classes = [require_permission("doctor.availability.manage_all")]
    queryset = DoctorSlotOverride.objects.select_related("doctor__user", "doctor__department").all()
    filterset_fields = ["doctor", "date", "is_available"]


class DoctorOwnLeaveListCreateView(generics.ListCreateAPIView):
    """Doctors view their leave history and apply for normal or emergency leave."""

    serializer_class = DoctorLeaveSerializer

    def get_permissions(self):
        if self.request.method == "POST":
            return [require_permission("doctor.leave.apply")()]
        return [require_permission("doctor.availability.view")()]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return DoctorLeave.objects.none()
        doctor = _get_doctor_profile(self.request.user)
        return DoctorLeave.objects.filter(doctor=doctor).select_related("doctor__user", "doctor__department")

    @extend_schema(
        request=DoctorLeaveApplySerializer,
        responses={201: inline_serializer(name="DoctorLeaveApplyResponse", fields={"leave": DoctorLeaveSerializer(), "affected_appointments_count": serializers.IntegerField()}), 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer},
        description="Authenticated doctor; requires doctor.leave.apply.",
    )
    def create(self, request, *args, **kwargs):
        doctor = _get_doctor_profile(request.user)
        serializer = DoctorLeaveApplySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            leave, affected_count = DoctorLeaveService.apply_leave(
                doctor=doctor,
                **serializer.validated_data,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "leave": DoctorLeaveSerializer(leave).data,
                "affected_appointments_count": affected_count,
            },
            status=status.HTTP_201_CREATED,
        )


class AdminDoctorLeaveListView(generics.ListAPIView):
    """Administrators review all doctor leave requests including emergency leaves."""

    permission_classes = [require_permission("doctor.leave.review")]
    serializer_class = DoctorLeaveSerializer
    queryset = DoctorLeave.objects.select_related("doctor__user", "doctor__department").all()
    filterset_fields = ["leave_type", "status", "doctor"]


class AdminDoctorLeaveReviewView(APIView):
    """Approve or reject a pending normal doctor leave request."""

    permission_classes = [require_permission("doctor.leave.review")]

    @extend_schema(
        request=DoctorLeaveReviewSerializer,
        responses={200: inline_serializer(name="DoctorLeaveReviewResponse", fields={"leave": DoctorLeaveSerializer(), "affected_appointments_count": serializers.IntegerField()}), 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer},
        description="Requires doctor.leave.review.",
    )

    def post(self, request, pk):
        leave = generics.get_object_or_404(DoctorLeave, pk=pk)
        serializer = DoctorLeaveReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            updated_leave, affected_count = DoctorLeaveService.review_leave(
                leave=leave,
                reviewer=request.user,
                approve=serializer.validated_data["approve"],
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "leave": DoctorLeaveSerializer(updated_leave).data,
                "affected_appointments_count": affected_count,
            },
            status=status.HTTP_200_OK,
        )
