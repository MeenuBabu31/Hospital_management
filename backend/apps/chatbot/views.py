"""Public information, guest OTP booking, and authenticated patient appointment assistant APIs."""
from datetime import timedelta

from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema

from apps.appointments.serializers import AppointmentSerializer
from apps.chatbot.agent import run_chatbot
from apps.chatbot.booking import (
    MAX_GUEST_SLOT_DAYS_AHEAD,
    BookingProposalError,
    confirm_booking_proposal,
    confirm_guest_booking_proposal,
    create_booking_proposal,
    create_guest_booking_proposal,
    get_guest_appointment_tracking_details,
    request_guest_appointment_tracking_otp,
    send_guest_booking_otp,
    serialize_guest_appointment_summary,
    verify_guest_appointment_tracking_otp,
)
from apps.chatbot.serializers import (
    BookingCancelledResponseSerializer,
    BookingConfirmationSerializer,
    BookingProposalResponseSerializer,
    BookingProposalSerializer,
    ChatBookingAppointmentSerializer,
    ChatMessageResponseSerializer,
    ChatMessageSerializer,
    GuestBookingConfirmSerializer,
    GuestBookingProposalResponseSerializer,
    GuestBookingProposalSerializer,
    GuestAppointmentTrackingChallengeResponseSerializer,
    GuestAppointmentTrackingDetailsRequestSerializer,
    GuestAppointmentTrackingDetailsSerializer,
    GuestAppointmentTrackingRequestSerializer,
    GuestAppointmentTrackingTokenResponseSerializer,
    GuestAppointmentTrackingVerifySerializer,
    GuestOTPSendResponseSerializer,
    GuestOTPSendSerializer,
    GuestSlotQuerySerializer,
    GuestSlotsResponseSerializer,
)
from apps.chatbot.services import ProviderUnavailable
from apps.doctors.models import DoctorProfile
from apps.doctors.services import DoctorAvailabilityService
from apps.rbac.permissions import require_permission
from apps.users.models import PrimaryRole
from apps.schema_serializers import DetailResponseSerializer


class PublicChatView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "chatbot_public"

    @extend_schema(
        request=ChatMessageSerializer,
        responses={200: ChatMessageResponseSerializer, 400: DetailResponseSerializer, 503: DetailResponseSerializer},
        summary="Send a public hospital information or guest booking message",
        description="Uses public directory, live availability, and OTP-verified guest booking tools without accessing patient records.",
    )
    def post(self, request):
        serializer = ChatMessageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pending_token = serializer.validated_data.get("pending_proposal_token", "")
        run_kwargs = {
            "message": serializer.validated_data["message"],
            "history": serializer.validated_data.get("history", []),
            "patient_mode": False,
        }
        if pending_token:
            run_kwargs["pending_proposal_token"] = pending_token
        try:
            result = run_chatbot(**run_kwargs)
        except ProviderUnavailable as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        payload = {"reply": result.reply, "provider": result.provider}
        if result.proposal:
            payload["proposal"] = result.proposal
        if result.appointment:
            payload["appointment"] = result.appointment
        if getattr(result, "otp_sent", False):
            payload["otp_sent"] = True
        return Response(payload, status=status.HTTP_200_OK)


class GuestAvailableSlotsView(APIView):
    """Public live slot lookup backed by DoctorAvailabilityService."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "chatbot_public"

    @extend_schema(
        parameters=[
            OpenApiParameter("doctor_id", OpenApiTypes.UUID, required=True),
            OpenApiParameter("appointment_date", OpenApiTypes.DATE, required=True),
        ],
        responses={
            200: GuestSlotsResponseSerializer,
            400: DetailResponseSerializer,
            404: DetailResponseSerializer,
            429: DetailResponseSerializer,
        },
        summary="Get live available appointment slots for guest booking",
    )
    def get(self, request):
        serializer = GuestSlotQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        doctor_id = serializer.validated_data["doctor_id"]
        target_date = serializer.validated_data["appointment_date"]

        today = timezone.localdate()
        if target_date < today:
            return Response(
                {"detail": "Please choose today or a future date."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if target_date > today + timedelta(days=MAX_GUEST_SLOT_DAYS_AHEAD):
            return Response(
                {"detail": "Please choose a date within the next 180 days."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        doctor = (
            DoctorProfile.objects.select_related("user", "department")
            .filter(
                pk=doctor_id,
                user__is_active=True,
                user__is_deleted=False,
                department__is_active=True,
                is_available=True,
            )
            .first()
        )
        if doctor is None:
            return Response(
                {"detail": "The selected doctor was not found or is currently unavailable."},
                status=status.HTTP_404_NOT_FOUND,
            )

        slots = DoctorAvailabilityService.get_available_slots(doctor, target_date)
        return Response(
            {
                "doctor_id": str(doctor.id),
                "doctor_name": doctor.user.full_name,
                "department_name": doctor.department.name,
                "appointment_date": target_date.isoformat(),
                "availability_explanation": (
                    "Available appointment times are listed." if slots else
                    DoctorAvailabilityService.explain_unavailability(doctor, target_date)
                ),
                "next_available_slot": (
                    None if slots else DoctorAvailabilityService.next_available_slot(doctor, target_date)
                ),
                "slots": [
                    {
                        "start_time": slot["start_time"].strftime("%H:%M"),
                        "end_time": slot["end_time"].strftime("%H:%M"),
                    }
                    for slot in slots
                ],
            },
            status=status.HTTP_200_OK,
        )


class GuestBookingProposalView(APIView):
    """Validate a guest slot and contact info and issue a short-lived signed confirmation proposal."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "chatbot_guest_booking"

    @extend_schema(
        request=GuestBookingProposalSerializer,
        responses={
            200: GuestBookingProposalResponseSerializer,
            400: DetailResponseSerializer,
            404: DetailResponseSerializer,
            409: DetailResponseSerializer,
            429: DetailResponseSerializer,
        },
        summary="Create a guest booking summary proposal",
    )
    def post(self, request):
        serializer = GuestBookingProposalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            proposal = create_guest_booking_proposal(
                doctor_id=data["doctor_id"],
                appointment_date=data["appointment_date"],
                start_time=data["start_time"],
                guest_name=data["guest_name"],
                guest_email=data.get("guest_email", ""),
                guest_phone=data.get("guest_phone", ""),
                reason=data.get("reason", ""),
            )
        except BookingProposalError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)
        return Response(proposal, status=status.HTTP_200_OK)


class GuestBookingOTPSendView(APIView):
    """Send a rate-limited 6-digit OTP to the guest contact bound to a booking proposal."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "chatbot_guest_otp"

    @extend_schema(
        request=GuestOTPSendSerializer,
        responses={
            200: GuestOTPSendResponseSerializer,
            400: DetailResponseSerializer,
            404: DetailResponseSerializer,
            409: DetailResponseSerializer,
            429: DetailResponseSerializer,
            503: DetailResponseSerializer,
        },
        summary="Send OTP for a proposed guest booking",
    )
    def post(self, request):
        serializer = GuestOTPSendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            result = send_guest_booking_otp(
                proposal_token=data["proposal_token"],
                channel=data.get("channel", ""),
            )
        except BookingProposalError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)
        return Response(result, status=status.HTTP_200_OK)


class GuestBookingConfirmView(APIView):
    """Verify the guest OTP and create the appointment via AppointmentService."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "chatbot_guest_booking"

    @extend_schema(
        request=GuestBookingConfirmSerializer,
        responses={
            200: BookingCancelledResponseSerializer,
            201: ChatBookingAppointmentSerializer,
            400: DetailResponseSerializer,
            404: DetailResponseSerializer,
            409: DetailResponseSerializer,
            429: DetailResponseSerializer,
        },
        summary="Verify OTP and confirm or cancel a guest booking proposal",
    )
    def post(self, request):
        serializer = GuestBookingConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if not data["confirmed"]:
            try:
                confirm_guest_booking_proposal(
                    proposal_token=data["proposal_token"],
                    confirmed=False,
                )
            except BookingProposalError:
                pass
            return Response(
                {"message": "Booking cancelled. No appointment was created."},
                status=status.HTTP_200_OK,
            )
        try:
            appointment = confirm_guest_booking_proposal(
                proposal_token=data["proposal_token"],
                otp=data.get("otp", ""),
                confirmed=True,
            )
        except BookingProposalError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)
        return Response(
            serialize_guest_appointment_summary(appointment),
            status=status.HTTP_201_CREATED,
        )


class GuestAppointmentTrackingOTPView(APIView):
    """Send a code without confirming whether a guest appointment matched."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "guest_tracking_send"

    @extend_schema(
        request=GuestAppointmentTrackingRequestSerializer,
        responses={200: GuestAppointmentTrackingChallengeResponseSerializer, 400: DetailResponseSerializer, 429: DetailResponseSerializer},
        summary="Request guest appointment tracking verification",
        description="Returns the same response whether or not the reference and contact match a guest appointment.",
    )
    def post(self, request):
        serializer = GuestAppointmentTrackingRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        result = request_guest_appointment_tracking_otp(**serializer.validated_data)
        return Response(result, status=status.HTTP_200_OK)


class GuestAppointmentTrackingVerifyView(APIView):
    """Verify the OTP and issue a short-lived token scoped to one appointment."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "guest_tracking_verify"

    @extend_schema(
        request=GuestAppointmentTrackingVerifySerializer,
        responses={200: GuestAppointmentTrackingTokenResponseSerializer, 400: DetailResponseSerializer, 429: DetailResponseSerializer},
        summary="Verify guest appointment tracking code",
    )
    def post(self, request):
        serializer = GuestAppointmentTrackingVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = verify_guest_appointment_tracking_otp(**serializer.validated_data)
        except BookingProposalError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)
        return Response(result, status=status.HTTP_200_OK)


class GuestAppointmentTrackingDetailsView(APIView):
    """Return one minimal guest appointment summary after OTP verification."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "guest_tracking_verify"

    @extend_schema(
        request=GuestAppointmentTrackingDetailsRequestSerializer,
        responses={200: GuestAppointmentTrackingDetailsSerializer, 400: DetailResponseSerializer, 429: DetailResponseSerializer},
        summary="View OTP-verified guest appointment details",
    )
    def post(self, request):
        serializer = GuestAppointmentTrackingDetailsRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = get_guest_appointment_tracking_details(**serializer.validated_data)
        except BookingProposalError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)
        return Response(result, status=status.HTTP_200_OK)


class PatientChatAccessMixin:
    permission_classes = [require_permission("chatbot.patient_assistant.use")]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if request.user.primary_role != PrimaryRole.PATIENT:
            raise PermissionDenied("Only authenticated patient accounts can use the patient assistant.")


class PatientChatView(PatientChatAccessMixin, APIView):
    """Patient chat uses JWT identity; no patient identity is sent to the model."""

    @extend_schema(
        request=ChatMessageSerializer,
        responses={200: ChatMessageResponseSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 503: DetailResponseSerializer},
        summary="Send an authenticated patient assistant message",
        description="Runs the LangChain patient agent with tools bound to the authenticated patient's JWT identity.",
    )
    def post(self, request):
        serializer = ChatMessageSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = run_chatbot(
                message=serializer.validated_data["message"],
                history=serializer.validated_data.get("history", []),
                actor=request.user,
                patient_mode=True,
                pending_proposal_token=serializer.validated_data.get("pending_proposal_token", ""),
            )
        except ProviderUnavailable as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        payload = {"reply": result.reply, "provider": result.provider}
        if result.proposal:
            payload["proposal"] = result.proposal
        if result.appointment:
            payload["appointment"] = result.appointment
        return Response(payload, status=status.HTTP_200_OK)


class PatientBookingProposalView(PatientChatAccessMixin, APIView):
    """Validate a selected slot and issue a short-lived, user-bound confirmation token."""

    @extend_schema(
        request=BookingProposalSerializer,
        responses={200: BookingProposalResponseSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer, 409: DetailResponseSerializer},
        summary="Propose an appointment for patient confirmation",
        description="Issues a short-lived proposal token bound to the authenticated patient and selected doctor slot.",
    )
    def post(self, request):
        serializer = BookingProposalSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            proposal = create_booking_proposal(
                actor=request.user,
                doctor_id=data["doctor_id"],
                appointment_date=data["appointment_date"],
                start_time=data["start_time"],
                reason=data.get("reason", ""),
            )
        except BookingProposalError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)
        return Response(proposal, status=status.HTTP_200_OK)


class PatientBookingConfirmView(PatientChatAccessMixin, APIView):
    """Create an appointment only after a patient confirms a signed proposal."""

    @extend_schema(
        request=BookingConfirmationSerializer,
        responses={200: BookingCancelledResponseSerializer, 201: AppointmentSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer},
        summary="Confirm or cancel a proposed appointment",
    )
    def post(self, request):
        serializer = BookingConfirmationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if not data["confirmed"]:
            return Response({"message": "Booking cancelled. No appointment was created."}, status=status.HTTP_200_OK)
        try:
            appointment = confirm_booking_proposal(
                actor=request.user,
                proposal_token=data["proposal_token"],
                confirmed=True,
            )
        except BookingProposalError as exc:
            return Response({"detail": str(exc)}, status=exc.status_code)
        return Response(
            AppointmentSerializer(appointment, context={"request": request}).data,
            status=status.HTTP_201_CREATED,
        )
