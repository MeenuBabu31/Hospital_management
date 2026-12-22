"""Shared patient-bound and OTP-verified guest appointment proposal and confirmation workflows."""
from datetime import date, time, timedelta
import logging
import hmac
import re
from uuid import UUID, uuid4

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.appointments.services import AppointmentService
from apps.appointments.models import Appointment
from apps.chatbot.models import GuestBookingOTP, GuestOTPChannel, GuestOTPUse
from apps.chatbot.serializers import BookingProposalSerializer
from apps.doctors.models import DoctorProfile
from apps.doctors.services import DoctorAvailabilityService
from apps.notifications.services import SMSService
from apps.patients.models import PatientProfile
from apps.rbac.services import RBACService
from apps.users.models import PrimaryRole
from apps.users.services import OTPService


logger = logging.getLogger(__name__)

PROPOSAL_SALT = "medicare.chatbot.booking-proposal.v1"
PROPOSAL_MAX_AGE_SECONDS = 600

GUEST_PROPOSAL_SALT = "medicare.chatbot.guest-booking-proposal.v1"
GUEST_PROPOSAL_MAX_AGE_SECONDS = 900
GUEST_OTP_EXPIRY_MINUTES = 10
GUEST_OTP_MAX_ATTEMPTS = 5
GUEST_OTP_RESEND_COOLDOWN_SECONDS = 60
GUEST_OTP_HOURLY_TARGET_LIMIT = 5
GUEST_TRACKING_CHALLENGE_SALT = "medicare.guest-appointment-tracking-challenge.v1"
GUEST_TRACKING_ACCESS_SALT = "medicare.guest-appointment-tracking-access.v1"
GUEST_TRACKING_CHALLENGE_MAX_AGE_SECONDS = 600
GUEST_TRACKING_ACCESS_MAX_AGE_SECONDS = 300
GUEST_TRACKING_GENERIC_MESSAGE = (
    "If those details match a guest appointment, a verification code will be sent to the contact on file."
)
MAX_GUEST_SLOT_DAYS_AHEAD = 180

PHONE_CLEAN_RE = re.compile(r"[\s\-().]+")
PHONE_DIGITS_RE = re.compile(r"^\+?\d{7,15}$")


class BookingProposalError(Exception):
    """Expected validation/conflict error returned by proposal and confirmation flows."""

    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _require_patient_booking_permissions(actor) -> None:
    if getattr(actor, "primary_role", None) != PrimaryRole.PATIENT:
        raise PermissionDenied("Only authenticated patient accounts can book appointments.")
    if not RBACService.has_permission(actor, "doctor.availability.view"):
        raise PermissionDenied("You are not allowed to view doctor availability.")
    if not RBACService.has_permission(actor, "appointment.book_own"):
        raise PermissionDenied("You are not allowed to book appointments.")


def create_booking_proposal(
    *,
    actor,
    doctor_id,
    appointment_date: date,
    start_time: time,
    reason: str = "",
) -> dict:
    """Validate a doctor slot and return a short-lived token bound to the patient."""
    _require_patient_booking_permissions(actor)

    doctor = get_object_or_404(
        DoctorProfile.objects.select_related("user", "department"),
        pk=doctor_id,
        user__is_active=True,
        user__is_deleted=False,
        department__is_active=True,
        is_available=True,
    )
    slots = DoctorAvailabilityService.get_available_slots(doctor, appointment_date)
    selected = next((slot for slot in slots if slot["start_time"] == start_time), None)
    if selected is None:
        raise BookingProposalError(
            "That slot is no longer available. Refresh availability and choose another time.",
            status_code=409,
        )

    payload = {
        "user_id": str(actor.pk),
        "doctor_id": str(doctor.pk),
        "appointment_date": appointment_date.isoformat(),
        "start_time": selected["start_time"].isoformat(),
        "reason": (reason or "").strip()[:255],
    }
    return {
        "confirmation_required": True,
        "proposal_token": signing.dumps(payload, salt=PROPOSAL_SALT, compress=True),
        "doctor_id": str(doctor.pk),
        "doctor_name": doctor.user.full_name,
        "department_name": doctor.department.name,
        "appointment_date": payload["appointment_date"],
        "start_time": selected["start_time"].strftime("%H:%M"),
        "end_time": selected["end_time"].strftime("%H:%M"),
        "reason": payload["reason"],
    }


def create_booking_proposal_from_data(*, actor, data: dict) -> dict:
    """Serializer-adapter used by the existing REST proposal endpoint."""
    serializer = BookingProposalSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    validated = serializer.validated_data
    return create_booking_proposal(
        actor=actor,
        doctor_id=validated["doctor_id"],
        appointment_date=validated["appointment_date"],
        start_time=validated["start_time"],
        reason=validated.get("reason", ""),
    )


def serialize_appointment_summary(appointment) -> dict:
    """Return a minimal appointment summary without patient identifiers or clinical notes."""
    return {
        "reference_number": appointment.reference_number,
        "booking_number": appointment.booking_number,
        "doctor_name": appointment.doctor.user.full_name,
        "department_name": appointment.department.name,
        "appointment_date": appointment.appointment_date.isoformat(),
        "start_time": appointment.start_time.strftime("%H:%M"),
        "end_time": appointment.end_time.strftime("%H:%M"),
        "status": appointment.status,
    }


def confirm_booking_proposal(*, actor, proposal_token: str, confirmed: bool):
    """Create an appointment only after explicit confirmation of a valid proposal."""
    if not confirmed:
        return None

    if getattr(actor, "primary_role", None) != PrimaryRole.PATIENT:
        raise PermissionDenied("Only authenticated patient accounts can book appointments.")
    if not RBACService.has_permission(actor, "appointment.book_own"):
        raise PermissionDenied("You are not allowed to book appointments.")

    try:
        proposal = signing.loads(
            proposal_token, salt=PROPOSAL_SALT, max_age=PROPOSAL_MAX_AGE_SECONDS
        )
    except signing.SignatureExpired as exc:
        raise BookingProposalError(
            "This booking proposal expired. Please check availability again."
        ) from exc
    except signing.BadSignature as exc:
        raise BookingProposalError(
            "This booking proposal is invalid. Please check availability again."
        ) from exc

    if not isinstance(proposal, dict) or proposal.get("user_id") != str(actor.pk):
        raise PermissionDenied("This booking proposal belongs to a different patient account.")

    doctor = get_object_or_404(
        DoctorProfile.objects.select_related("user", "department"),
        pk=proposal.get("doctor_id"),
        user__is_active=True,
        user__is_deleted=False,
        department__is_active=True,
        is_available=True,
    )
    try:
        return AppointmentService.book_appointment(
            actor=actor,
            patient=PatientProfile.objects.get_or_create(user=actor)[0],
            doctor=doctor,
            appointment_date=date.fromisoformat(proposal["appointment_date"]),
            start_time=time.fromisoformat(proposal["start_time"]),
            reason=proposal.get("reason", ""),
        )
    except DjangoValidationError as exc:
        raise BookingProposalError(exc.messages[0]) from exc


def _normalize_guest_name(value: str) -> str:
    clean = " ".join((value or "").split()).strip()
    if len(clean) < 2 or len(clean) > 150:
        raise BookingProposalError("Please provide a valid patient name (2 to 150 characters).")
    return clean


def _normalize_guest_email(value: str) -> str:
    clean = (value or "").strip().lower()
    if not clean:
        return ""
    try:
        validate_email(clean)
    except DjangoValidationError as exc:
        raise BookingProposalError("Please provide a valid email address.") from exc
    return clean


def _normalize_guest_phone(value: str) -> str:
    clean = PHONE_CLEAN_RE.sub("", (value or "").strip())
    if not clean:
        return ""
    if not PHONE_DIGITS_RE.match(clean):
        raise BookingProposalError("Please provide a valid mobile number (7 to 15 digits).")
    return clean


def _mask_contact(channel: str, target: str) -> str:
    if channel == GuestOTPChannel.EMAIL and "@" in target:
        local, domain = target.split("@", 1)
        prefix = local[:1] if local else "*"
        return f"{prefix}***@{domain}"
    if len(target) >= 4:
        return f"{'*' * max(2, len(target) - 4)}{target[-4:]}"
    return "****"


def _validate_guest_date(appointment_date: date) -> None:
    today = timezone.localdate()
    if appointment_date < today:
        raise BookingProposalError("Please choose today or a future date.")
    if appointment_date > today + timedelta(days=MAX_GUEST_SLOT_DAYS_AHEAD):
        raise BookingProposalError("Please choose a date within the next 180 days.")


def _get_active_doctor_or_404(doctor_id) -> DoctorProfile:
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
        raise BookingProposalError(
            "The selected doctor was not found or is currently unavailable.",
            status_code=404,
        )
    return doctor


def _load_guest_proposal(proposal_token: str) -> dict:
    try:
        proposal = signing.loads(
            proposal_token,
            salt=GUEST_PROPOSAL_SALT,
            max_age=GUEST_PROPOSAL_MAX_AGE_SECONDS,
        )
    except signing.SignatureExpired as exc:
        raise BookingProposalError(
            "This booking proposal expired. Please check availability and start again."
        ) from exc
    except signing.BadSignature as exc:
        raise BookingProposalError(
            "This booking proposal is invalid. Please check availability and start again."
        ) from exc

    if not isinstance(proposal, dict) or proposal.get("kind") != "guest_booking":
        raise BookingProposalError("This booking proposal is invalid.")

    required_keys = ("challenge_id", "doctor_id", "appointment_date", "start_time", "guest_name")
    if any(not proposal.get(key) for key in required_keys):
        raise BookingProposalError("This booking proposal is incomplete.")
    if not (proposal.get("guest_email") or proposal.get("guest_phone")):
        raise BookingProposalError("Guest contact information is missing from this proposal.")
    return proposal


def _send_guest_otp_message(*, channel: str, target: str, guest_name: str, code: str) -> None:
    if channel == GuestOTPChannel.EMAIL:
        body = (
            f"Hello {guest_name},\n\n"
            f"Your MediCare guest appointment verification code is: {code}\n"
            f"This code expires in {GUEST_OTP_EXPIRY_MINUTES} minutes.\n\n"
            "If you did not request this appointment booking, please ignore this email.\n"
        )
        try:
            sent_count = send_mail(
                subject="MediCare Appointment Verification Code",
                message=body,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[target],
                fail_silently=False,
            )
            if sent_count != 1:
                raise RuntimeError("Email backend did not accept the guest OTP message.")
        except Exception as exc:
            logger.error("Guest OTP email delivery failed (error_type=%s).", type(exc).__name__)
            raise BookingProposalError(
                "Unable to send verification email right now. Please try again shortly.",
                status_code=503,
            ) from exc
        return

    sms_body = (
        f"Your MediCare appointment verification code is: {code}. "
        f"It expires in {GUEST_OTP_EXPIRY_MINUTES} minutes."
    )
    if not SMSService.send_sms(target, sms_body):
        raise BookingProposalError(
            "Unable to deliver SMS verification code right now. Please try again shortly.",
            status_code=503,
        )


def serialize_guest_appointment_summary(appointment) -> dict:
    """Return minimal guest booking confirmation details without internal secrets."""
    return {
        "reference_number": appointment.reference_number,
        "booking_number": appointment.booking_number,
        "patient_name": appointment.display_patient_name,
        "doctor_name": appointment.doctor.user.full_name,
        "department_name": appointment.department.name,
        "appointment_date": appointment.appointment_date.isoformat(),
        "start_time": appointment.start_time.strftime("%H:%M"),
        "end_time": appointment.end_time.strftime("%H:%M"),
        "status": appointment.status,
    }


def request_guest_appointment_tracking_otp(*, reference_number: str, contact: str) -> dict:
    """Send a hashed OTP to the contact already attached to a matching guest appointment.

    The same response is returned for a missing appointment, mismatched contact,
    or suppressed delivery so this endpoint cannot be used to enumerate bookings.
    """
    challenge_id = uuid4()
    appointment_id = None
    channel = None
    target = None
    guest_name = "Guest"
    reference = (reference_number or "").strip().upper()
    supplied_contact = (contact or "").strip()

    appointment = Appointment.objects.select_related("doctor", "department").filter(
        reference_number__iexact=reference,
        is_guest=True,
    ).first()
    if appointment:
        if "@" in supplied_contact:
            try:
                normalized = _normalize_guest_email(supplied_contact)
            except BookingProposalError:
                normalized = ""
            if appointment.guest_email and hmac.compare_digest(normalized, appointment.guest_email.strip().lower()):
                channel, target = GuestOTPChannel.EMAIL, appointment.guest_email.strip().lower()
        else:
            try:
                normalized = _normalize_guest_phone(supplied_contact)
            except BookingProposalError:
                normalized = ""
            if appointment.guest_phone and hmac.compare_digest(normalized, appointment.guest_phone.strip()):
                channel, target = GuestOTPChannel.SMS, appointment.guest_phone.strip()
        if channel:
            appointment_id = appointment.pk
            guest_name = appointment.guest_name

    # The signed challenge contains no appointment UUID or contact. A random
    # challenge is returned for every request, including unmatched requests.
    challenge_token = signing.dumps(
        {"kind": "guest_appointment_tracking", "challenge_id": str(challenge_id)},
        salt=GUEST_TRACKING_CHALLENGE_SALT,
        compress=True,
    )

    if appointment_id and channel and target:
        now = timezone.now()
        target_limit_reached = GuestBookingOTP.objects.filter(
            contact_target=target,
            created_at__gte=now - timedelta(hours=1),
        ).count() >= GUEST_OTP_HOURLY_TARGET_LIMIT
        if not target_limit_reached:
            from django.contrib.auth.hashers import make_password

            code = OTPService._generate_code()
            otp_record = GuestBookingOTP.objects.create(
                challenge_id=challenge_id,
                use=GuestOTPUse.APPOINTMENT_TRACKING,
                appointment=appointment,
                contact_channel=channel,
                contact_target=target,
                otp_hash=make_password(code),
                expires_at=now + timedelta(minutes=GUEST_OTP_EXPIRY_MINUTES),
            )
            try:
                _send_guest_otp_message(
                    channel=channel,
                    target=target,
                    guest_name=guest_name,
                    code=code,
                )
            except BookingProposalError:
                otp_record.consumed_at = timezone.now()
                otp_record.save(update_fields=["consumed_at"])
            else:
                logger.info("guest_appointment_tracking_otp_issued channel=%s", channel)
    else:
        logger.info("guest_appointment_tracking_challenge_requested")

    return {"message": GUEST_TRACKING_GENERIC_MESSAGE, "challenge_token": challenge_token}


def _load_guest_tracking_challenge(challenge_token: str) -> UUID:
    try:
        payload = signing.loads(
            challenge_token,
            salt=GUEST_TRACKING_CHALLENGE_SALT,
            max_age=GUEST_TRACKING_CHALLENGE_MAX_AGE_SECONDS,
        )
        if payload.get("kind") != "guest_appointment_tracking":
            raise ValueError("incorrect challenge purpose")
        return UUID(payload["challenge_id"])
    except (signing.BadSignature, signing.SignatureExpired, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise BookingProposalError("Invalid or expired verification challenge.") from exc


def verify_guest_appointment_tracking_otp(*, challenge_token: str, otp: str) -> dict:
    """Consume a valid OTP and issue a short-lived token scoped to one appointment."""
    from django.contrib.auth.hashers import check_password

    challenge_id = _load_guest_tracking_challenge(challenge_token)
    code = (otp or "").strip()
    failure_status = None
    with transaction.atomic():
        record = (
            GuestBookingOTP.objects.select_for_update()
            .filter(challenge_id=challenge_id, use=GuestOTPUse.APPOINTMENT_TRACKING)
            .order_by("-created_at")
            .first()
        )
        if record is None or record.appointment_id is None:
            raise BookingProposalError("Invalid or expired verification code.")
        if record.consumed_at is not None or record.is_expired():
            if record.is_expired() and record.consumed_at is None:
                record.consumed_at = timezone.now()
                record.save(update_fields=["consumed_at"])
            failure_status = 400
        else:
            valid_format = len(code) == 6 and code.isdigit()
            is_valid = valid_format and check_password(code, record.otp_hash)
        if failure_status is None and not is_valid:
            record.attempt_count += 1
            update_fields = ["attempt_count"]
            if record.attempt_count >= GUEST_OTP_MAX_ATTEMPTS:
                record.consumed_at = timezone.now()
                update_fields.append("consumed_at")
            record.save(update_fields=update_fields)
            failure_status = 429 if record.attempt_count >= GUEST_OTP_MAX_ATTEMPTS else 400
        elif failure_status is None:
            now = timezone.now()
            record.verified_at = now
            record.consumed_at = now
            record.save(update_fields=["verified_at", "consumed_at"])
            token = signing.dumps(
                {"kind": "guest_appointment_tracking", "challenge_id": str(challenge_id)},
                salt=GUEST_TRACKING_ACCESS_SALT,
                compress=True,
            )
    if failure_status is not None:
        raise BookingProposalError("Invalid or expired verification code.", status_code=failure_status)
    logger.info("guest_appointment_tracking_otp_verified")
    return {"tracking_token": token, "expires_in_seconds": GUEST_TRACKING_ACCESS_MAX_AGE_SECONDS}


def get_guest_appointment_tracking_details(*, tracking_token: str) -> dict:
    """Return a minimal summary for the single appointment whose OTP was verified."""
    try:
        payload = signing.loads(
            tracking_token,
            salt=GUEST_TRACKING_ACCESS_SALT,
            max_age=GUEST_TRACKING_ACCESS_MAX_AGE_SECONDS,
        )
        if payload.get("kind") != "guest_appointment_tracking":
            raise ValueError("incorrect token purpose")
        challenge_id = UUID(payload["challenge_id"])
    except (signing.BadSignature, signing.SignatureExpired, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise BookingProposalError("Invalid or expired tracking session.") from exc

    record = (
        GuestBookingOTP.objects.select_related("appointment__doctor__user", "appointment__department")
        .filter(
            challenge_id=challenge_id,
            use=GuestOTPUse.APPOINTMENT_TRACKING,
            verified_at__isnull=False,
            appointment__is_guest=True,
        )
        .first()
    )
    if record is None:
        raise BookingProposalError("Invalid or expired tracking session.")

    appointment = record.appointment
    return {
        "reference_number": appointment.reference_number,
        "booking_number": appointment.booking_number,
        "doctor_name": appointment.doctor.user.full_name,
        "department_name": appointment.department.name,
        "appointment_date": appointment.appointment_date.isoformat(),
        "start_time": appointment.start_time.strftime("%H:%M"),
        "end_time": appointment.end_time.strftime("%H:%M"),
        "status": appointment.status,
        "confirmation_message": "This is the current booking information recorded by MediCare.",
    }


def create_guest_booking_proposal(
    *,
    doctor_id,
    appointment_date: date,
    start_time: time,
    guest_name: str,
    guest_email: str = "",
    guest_phone: str = "",
    reason: str = "",
) -> dict:
    """Validate doctor/slot and guest details, returning a signed guest confirmation proposal."""
    _validate_guest_date(appointment_date)
    clean_name = _normalize_guest_name(guest_name)
    clean_email = _normalize_guest_email(guest_email)
    clean_phone = _normalize_guest_phone(guest_phone)
    if not (clean_email or clean_phone):
        raise BookingProposalError("Please provide an email address or mobile number for verification.")

    doctor = _get_active_doctor_or_404(doctor_id)
    slots = DoctorAvailabilityService.get_available_slots(doctor, appointment_date)
    selected = next((slot for slot in slots if slot["start_time"] == start_time), None)
    if selected is None:
        raise BookingProposalError(
            "That slot is no longer available. Refresh availability and choose another time.",
            status_code=409,
        )

    available_channels = []
    if clean_email:
        available_channels.append(GuestOTPChannel.EMAIL)
    if clean_phone:
        available_channels.append(GuestOTPChannel.SMS)

    clean_reason = (reason or "").strip()[:255]
    payload = {
        "kind": "guest_booking",
        "challenge_id": str(uuid4()),
        "doctor_id": str(doctor.pk),
        "appointment_date": appointment_date.isoformat(),
        "start_time": selected["start_time"].isoformat(),
        "guest_name": clean_name,
        "guest_email": clean_email,
        "guest_phone": clean_phone,
        "reason": clean_reason,
    }
    return {
        "confirmation_required": True,
        "otp_required": True,
        "is_guest": True,
        "proposal_token": signing.dumps(payload, salt=GUEST_PROPOSAL_SALT, compress=True),
        "doctor_id": str(doctor.pk),
        "doctor_name": doctor.user.full_name,
        "department_name": doctor.department.name,
        "appointment_date": payload["appointment_date"],
        "start_time": selected["start_time"].strftime("%H:%M"),
        "end_time": selected["end_time"].strftime("%H:%M"),
        "patient_name": clean_name,
        "guest_name": clean_name,
        "guest_email": clean_email,
        "guest_phone": clean_phone,
        "available_channels": available_channels,
        "reason": clean_reason,
    }


def send_guest_booking_otp(*, proposal_token: str, channel: str = "") -> dict:
    """Issue and deliver a rate-limited, hashed 6-digit OTP bound to a guest booking proposal."""
    proposal = _load_guest_proposal(proposal_token)
    doctor = _get_active_doctor_or_404(proposal["doctor_id"])
    appointment_date = date.fromisoformat(proposal["appointment_date"])
    start_time = time.fromisoformat(proposal["start_time"])

    slots = DoctorAvailabilityService.get_available_slots(doctor, appointment_date)
    if not any(slot["start_time"] == start_time for slot in slots):
        raise BookingProposalError(
            "That slot is no longer available. Please choose another available time.",
            status_code=409,
        )

    requested_channel = (channel or "").strip().upper()
    guest_email = proposal.get("guest_email", "")
    guest_phone = proposal.get("guest_phone", "")
    if requested_channel:
        if requested_channel == GuestOTPChannel.EMAIL and guest_email:
            contact_channel, contact_target = GuestOTPChannel.EMAIL, guest_email
        elif requested_channel == GuestOTPChannel.SMS and guest_phone:
            contact_channel, contact_target = GuestOTPChannel.SMS, guest_phone
        else:
            raise BookingProposalError("Requested verification channel is unavailable for this booking.")
    elif guest_email:
        contact_channel, contact_target = GuestOTPChannel.EMAIL, guest_email
    else:
        contact_channel, contact_target = GuestOTPChannel.SMS, guest_phone

    challenge_id = UUID(proposal["challenge_id"])
    now = timezone.now()

    recent_challenge = GuestBookingOTP.objects.filter(
        challenge_id=challenge_id,
        use=GuestOTPUse.BOOKING,
        consumed_at__isnull=True,
        created_at__gte=now - timedelta(seconds=GUEST_OTP_RESEND_COOLDOWN_SECONDS),
    ).exists()
    if recent_challenge:
        raise BookingProposalError(
            "Please wait before requesting another verification code.",
            status_code=429,
        )

    hourly_count = GuestBookingOTP.objects.filter(
        contact_target=contact_target,
        created_at__gte=now - timedelta(hours=1),
    ).count()
    if hourly_count >= GUEST_OTP_HOURLY_TARGET_LIMIT:
        raise BookingProposalError(
            "Too many verification codes requested for this contact. Please try again later.",
            status_code=429,
        )

    raw_code = OTPService._generate_code()
    from django.contrib.auth.hashers import make_password

    with transaction.atomic():
        GuestBookingOTP.objects.filter(
            challenge_id=challenge_id,
            use=GuestOTPUse.BOOKING,
            consumed_at__isnull=True,
        ).update(consumed_at=now)
        GuestBookingOTP.objects.create(
            challenge_id=challenge_id,
            use=GuestOTPUse.BOOKING,
            contact_channel=contact_channel,
            contact_target=contact_target,
            otp_hash=make_password(raw_code),
            expires_at=now + timedelta(minutes=GUEST_OTP_EXPIRY_MINUTES),
        )
        _send_guest_otp_message(
            channel=contact_channel,
            target=contact_target,
            guest_name=proposal["guest_name"],
            code=raw_code,
        )
    logger.info("guest_otp_issued channel=%s", contact_channel)

    return {
        "otp_sent": True,
        "channel": contact_channel,
        "masked_destination": _mask_contact(contact_channel, contact_target),
        "expires_in_minutes": GUEST_OTP_EXPIRY_MINUTES,
    }


def confirm_guest_booking_proposal(*, proposal_token: str, otp: str = "", confirmed: bool = True):
    """Verify the guest OTP and create the appointment using AppointmentService."""
    from django.contrib.auth.hashers import check_password

    proposal = _load_guest_proposal(proposal_token)
    challenge_id = UUID(proposal["challenge_id"])

    if not confirmed:
        GuestBookingOTP.objects.filter(
            challenge_id=challenge_id,
            use=GuestOTPUse.BOOKING,
            consumed_at__isnull=True,
        ).update(consumed_at=timezone.now())
        return None

    otp_code = (otp or "").strip()
    if len(otp_code) != 6 or not otp_code.isdigit():
        raise BookingProposalError("Please enter the 6-digit verification code sent to your contact.")

    otp_record = (
        GuestBookingOTP.objects.filter(
            challenge_id=challenge_id,
            use=GuestOTPUse.BOOKING,
            consumed_at__isnull=True,
        )
        .order_by("-created_at")
        .first()
    )
    if otp_record is None or otp_record.is_expired():
        raise BookingProposalError("Invalid or expired verification code.")

    if otp_record.attempt_count >= GUEST_OTP_MAX_ATTEMPTS:
        otp_record.consumed_at = timezone.now()
        otp_record.save(update_fields=["consumed_at"])
        raise BookingProposalError(
            "Maximum verification attempts exceeded. Please request a new code.",
            status_code=429,
        )

    if not check_password(otp_code, otp_record.otp_hash):
        otp_record.attempt_count += 1
        update_fields = ["attempt_count"]
        if otp_record.attempt_count >= GUEST_OTP_MAX_ATTEMPTS:
            otp_record.consumed_at = timezone.now()
            update_fields.append("consumed_at")
        otp_record.save(update_fields=update_fields)
        if otp_record.attempt_count >= GUEST_OTP_MAX_ATTEMPTS:
            raise BookingProposalError(
                "Maximum verification attempts exceeded. Please request a new code.",
                status_code=429,
            )
        raise BookingProposalError("Invalid or expired verification code.")

    with transaction.atomic():
        locked_otp = GuestBookingOTP.objects.select_for_update().get(pk=otp_record.pk)
        if locked_otp.consumed_at is not None or locked_otp.is_expired():
            raise BookingProposalError("Invalid or expired verification code.")

        now = timezone.now()
        locked_otp.verified_at = now
        locked_otp.consumed_at = now
        locked_otp.save(update_fields=["verified_at", "consumed_at"])

        doctor = _get_active_doctor_or_404(proposal["doctor_id"])
        try:
            return AppointmentService.book_guest_appointment(
                guest_name=proposal["guest_name"],
                guest_email=proposal.get("guest_email", ""),
                guest_phone=proposal.get("guest_phone", ""),
                doctor=doctor,
                appointment_date=date.fromisoformat(proposal["appointment_date"]),
                start_time=time.fromisoformat(proposal["start_time"]),
                reason=proposal.get("reason", ""),
            )
        except DjangoValidationError as exc:
            raise BookingProposalError(exc.messages[0], status_code=409) from exc
