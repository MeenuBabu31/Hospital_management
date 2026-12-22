"""LangChain tools for the MediCare hospital and patient appointment assistant.

Tools reuse existing models and services. Patient identity is supplied by the
authenticated JWT-backed request context and is never accepted as tool input.
"""
from dataclasses import dataclass, field
from datetime import date, time, timedelta
import json
import logging
from time import monotonic
from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from langchain_core.tools import BaseTool, tool
from rest_framework.exceptions import PermissionDenied

from apps.appointments.models import Appointment, AppointmentStatus
from apps.chatbot.booking import (
    BookingProposalError,
    confirm_booking_proposal,
    confirm_guest_booking_proposal,
    create_booking_proposal,
    create_guest_booking_proposal,
    send_guest_booking_otp,
    serialize_appointment_summary,
    serialize_guest_appointment_summary,
)
from apps.departments.models import Department
from apps.doctors.models import DoctorProfile, DoctorSchedule, DoctorSlotOverride
from apps.doctors.services import DoctorAvailabilityService


logger = logging.getLogger(__name__)

MAX_QUERY_LENGTH = 100
MAX_TOOL_ITEMS = 20
MAX_PUBLIC_DIRECTORY_ITEMS = 100
MAX_SLOT_DAYS_AHEAD = 180


@dataclass
class ChatToolContext:
    """Request-scoped identity and side-effect tracking for one chatbot turn."""

    actor: object | None = None
    patient_mode: bool = False
    pending_proposal_token: str = ""
    proposal_cache: dict[tuple, dict] = field(default_factory=dict)
    guest_proposal_cache: dict[tuple, dict] = field(default_factory=dict)
    appointment_cache: dict[str, object] = field(default_factory=dict)
    last_proposal: dict | None = None
    proposal_created_this_turn: bool = False
    guest_otp_sent_this_turn: bool = False
    last_confirmed_appointment: object | None = None

    @property
    def scope(self) -> str:
        return "patient" if self.patient_mode and self.actor is not None else "public"


def _json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


def _error(message: str) -> str:
    return _json({"ok": False, "error": message})


def _execute(context: ChatToolContext, tool_name: str, operation):
    """Run a tool with safe error conversion and privacy-preserving logging."""
    started = monotonic()
    try:
        result = operation()
        logger.info(
            "chatbot_tool_execution tool=%s scope=%s outcome=success duration_ms=%d",
            tool_name,
            context.scope,
            int((monotonic() - started) * 1000),
        )
        return result
    except PermissionDenied as exc:
        message = str(exc) or "You are not authorized to use this tool."
        logger.info(
            "chatbot_tool_execution tool=%s scope=%s outcome=denied duration_ms=%d",
            tool_name,
            context.scope,
            int((monotonic() - started) * 1000),
        )
        return _error(message)
    except BookingProposalError as exc:
        logger.info(
            "chatbot_tool_execution tool=%s scope=%s outcome=rejected duration_ms=%d",
            tool_name,
            context.scope,
            int((monotonic() - started) * 1000),
        )
        return _error(str(exc))
    except Http404:
        logger.info(
            "chatbot_tool_execution tool=%s scope=%s outcome=not_found duration_ms=%d",
            tool_name,
            context.scope,
            int((monotonic() - started) * 1000),
        )
        return _error("The requested record was not found or is not available.")
    except (DjangoValidationError, ValueError) as exc:
        message = exc.messages[0] if isinstance(exc, DjangoValidationError) and exc.messages else "Invalid input."
        logger.info(
            "chatbot_tool_execution tool=%s scope=%s outcome=validation_error duration_ms=%d",
            tool_name,
            context.scope,
            int((monotonic() - started) * 1000),
        )
        return _error(str(message) if message else "Invalid input.")
    except Exception as exc:  # noqa: BLE001 - tool errors must never leak internals
        logger.warning(
            "chatbot_tool_execution tool=%s scope=%s outcome=error error_type=%s duration_ms=%d",
            tool_name,
            context.scope,
            type(exc).__name__,
            int((monotonic() - started) * 1000),
        )
        return _error("I could not complete that request. Please try again.")


def _require_patient_context(context: ChatToolContext) -> None:
    if not context.patient_mode or context.actor is None:
        raise PermissionDenied("Sign in to a patient account to use this feature.")
    from apps.users.models import PrimaryRole

    if getattr(context.actor, "primary_role", None) != PrimaryRole.PATIENT:
        raise PermissionDenied("Only authenticated patient accounts can use this feature.")


def _clean_query(value: str | None, *, max_length: int = MAX_QUERY_LENGTH) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError("Search text must be a string.")
    return value.strip()[:max_length]


def _parse_uuid(value: str, label: str) -> UUID:
    try:
        return UUID(str(value).strip())
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError(f"Invalid {label}.") from exc


def _parse_date(value: str):
    try:
        return date.fromisoformat(str(value).strip())
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid date. Use YYYY-MM-DD format.") from exc


def _parse_time(value: str):
    try:
        return time.fromisoformat(str(value).strip())
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid time. Use HH:MM format.") from exc


def _format_time(value) -> str:
    return value.strftime("%H:%M") if hasattr(value, "strftime") else str(value)


def _active_doctor_queryset():
    return DoctorProfile.objects.select_related("user", "department").filter(
        user__is_active=True,
        user__is_deleted=False,
        department__is_active=True,
    )


def _search_departments(query: str = "") -> str:
    query = _clean_query(query)
    departments = Department.objects.filter(is_active=True)
    if query:
        departments = departments.filter(
            Q(name__icontains=query) | Q(code__icontains=query) | Q(description__icontains=query)
        )
    rows = list(
        departments.order_by("name").values(
            "id", "name", "code", "description", "floor_location"
        )[:MAX_PUBLIC_DIRECTORY_ITEMS]
    )
    return _json({"ok": True, "departments": [dict(row, id=str(row["id"])) for row in rows]})


def _filtered_doctors_queryset(query: str = "", department: str = "", available_only: bool = True):
    query = _clean_query(query)
    department = _clean_query(department)
    doctors = _active_doctor_queryset()
    if available_only:
        doctors = doctors.filter(is_available=True)
    if query:
        doctors = doctors.filter(
            Q(user__full_name__icontains=query)
            | Q(specialization__icontains=query)
            | Q(qualification__icontains=query)
            | Q(department__name__icontains=query)
            | Q(department__code__icontains=query)
        )
    if department:
        department_filter = Q(department__name__icontains=department) | Q(
            department__code__iexact=department
        )
        try:
            department_filter |= Q(department_id=UUID(department))
        except ValueError:
            pass
        doctors = doctors.filter(department_filter)
    return doctors


def _search_doctors(query: str = "", department: str = "", available_only: bool = True) -> str:
    doctors = _filtered_doctors_queryset(query=query, department=department, available_only=available_only)

    rows = []
    for doctor in doctors.order_by("user__full_name")[:MAX_TOOL_ITEMS]:
        rows.append(
            {
                "id": str(doctor.id),
                "full_name": doctor.user.full_name,
                "department": doctor.department.name,
                "department_id": str(doctor.department_id),
                "specialization": doctor.specialization,
                "qualification": doctor.qualification,
                "consultation_duration_minutes": doctor.consultation_duration_minutes,
                "bio": (doctor.bio or "")[:300],
                "is_available": doctor.is_available,
            }
        )
    return _json({"ok": True, "doctors": rows})

def _search_public_doctors(
    department: str = "",
    query: str = "",
    available_only: bool = False,
) -> str:
    """Return safe public doctor details, optionally filtered by department or search text."""
    department = _clean_query(department)
    query = _clean_query(query)
    doctors = _active_doctor_queryset()
    if available_only:
        doctors = doctors.filter(is_available=True)
    if department:
        doctors = doctors.filter(
            Q(department__name__icontains=department)
            | Q(department__code__iexact=department)
        )
    if query:
        doctors = doctors.filter(
            Q(user__full_name__icontains=query)
            | Q(specialization__icontains=query)
            | Q(qualification__icontains=query)
            | Q(bio__icontains=query)
            | Q(department__name__icontains=query)
            | Q(department__code__iexact=query)
        )
    rows = [
        {
            "id": str(doctor.id),
            "name": doctor.user.full_name,
            "specialization": doctor.specialization,
            "department": doctor.department.name,
            "qualification": doctor.qualification or None,
            "bio": (doctor.bio or "")[:240] or None,
            "available": doctor.is_available,
        }
        for doctor in doctors.order_by("user__full_name")[:MAX_PUBLIC_DIRECTORY_ITEMS]
    ]
    return _json({"ok": True, "doctors": rows, "count": len(rows)})


def _get_doctor_schedules(doctor_id: str) -> str:
    doctor_uuid = _parse_uuid(doctor_id, "doctor id")
    doctor = _active_doctor_queryset().get(pk=doctor_uuid, is_available=True)
    schedules = DoctorSchedule.objects.filter(doctor=doctor, is_active=True).order_by(
        "day_of_week", "start_time"
    )
    weekly = [
        {
            "day": schedule.get_day_of_week_display(),
            "start_time": _format_time(schedule.start_time),
            "end_time": _format_time(schedule.end_time),
            "break_start_time": _format_time(schedule.break_start_time)
            if schedule.break_start_time
            else None,
            "break_end_time": _format_time(schedule.break_end_time)
            if schedule.break_end_time
            else None,
            "slot_duration_minutes": schedule.slot_duration_minutes
            or doctor.consultation_duration_minutes,
        }
        for schedule in schedules
    ]
    today = timezone.localdate()
    overrides = DoctorSlotOverride.objects.filter(
        doctor=doctor, date__gte=today
    ).order_by("date", "start_time")[:MAX_TOOL_ITEMS]
    date_overrides = [
        {
            "date": override.date.isoformat(),
            "available": override.is_available,
            "start_time": _format_time(override.start_time) if override.start_time else None,
            "end_time": _format_time(override.end_time) if override.end_time else None,
            "all_day_unavailable": override.start_time is None and not override.is_available,
        }
        for override in overrides
    ]
    return _json(
        {
            "ok": True,
            "doctor": {
                "id": str(doctor.id),
                "full_name": doctor.user.full_name,
                "department": doctor.department.name,
                "specialization": doctor.specialization,
            },
            "weekly_schedule": weekly,
            "date_overrides": date_overrides,
        }
    )


def _get_available_slots(doctor_id: str, appointment_date: str) -> str:
    doctor_uuid = _parse_uuid(doctor_id, "doctor id")
    target_date = _parse_date(appointment_date)
    today = timezone.localdate()
    if target_date < today:
        raise ValueError("Please choose today or a future date.")
    if target_date > today + timedelta(days=MAX_SLOT_DAYS_AHEAD):
        raise ValueError("Please choose a date within the next 180 days.")

    doctor = _active_doctor_queryset().get(pk=doctor_uuid, is_available=True)
    slots = DoctorAvailabilityService.get_available_slots(doctor, target_date)
    rows = [
        {
            "start_time": _format_time(slot["start_time"]),
            "end_time": _format_time(slot["end_time"]),
        }
        for slot in slots[:40]
    ]
    return _json(
        {
            "ok": True,
            "doctor": {
                "id": str(doctor.id),
                "full_name": doctor.user.full_name,
                "department": doctor.department.name,
                "specialization": doctor.specialization,
            },
            "appointment_date": target_date.isoformat(),
            "slots": rows,
            "slot_count": len(slots),
            "availability_explanation": (
                "Available appointment times are listed." if slots else
                DoctorAvailabilityService.explain_unavailability(doctor, target_date)
            ),
            "next_available_slot": (
                None if slots else DoctorAvailabilityService.next_available_slot(doctor, target_date)
            ),
        }
    )


def _create_proposal(
    context: ChatToolContext,
    doctor_id: str,
    appointment_date: str,
    start_time: str,
    reason: str = "",
) -> str:
    _require_patient_context(context)
    doctor_uuid = _parse_uuid(doctor_id, "doctor id")
    target_date = _parse_date(appointment_date)
    target_time = _parse_time(start_time)
    reason = (reason or "").strip() if isinstance(reason, str) else ""
    if len(reason) > 255:
        raise ValueError("Reason must be 255 characters or fewer.")

    cache_key = (str(doctor_uuid), target_date.isoformat(), target_time.isoformat(), reason)
    if cache_key in context.proposal_cache:
        proposal = context.proposal_cache[cache_key]
    else:
        proposal = create_booking_proposal(
            actor=context.actor,
            doctor_id=doctor_uuid,
            appointment_date=target_date,
            start_time=target_time,
            reason=reason,
        )
        context.proposal_cache[cache_key] = proposal

    context.last_proposal = proposal
    context.proposal_created_this_turn = True
    # The signed token stays server/client-side for the confirmation step; it is
    # never shown to the LLM or included in the model-facing tool output.
    model_visible_proposal = {
        key: value for key, value in proposal.items() if key != "proposal_token"
    }
    return _json({"ok": True, "confirmation_required": True, "proposal": model_visible_proposal})


def _confirm_proposal(
    context: ChatToolContext,
    confirmed: bool,
) -> str:
    _require_patient_context(context)
    if not confirmed:
        raise BookingProposalError(
            "Explicit patient confirmation is required before an appointment can be created."
        )
    if context.proposal_created_this_turn:
        raise BookingProposalError(
            "Please present the proposal and ask the patient to confirm it before booking."
        )

    token = ""
    if context.pending_proposal_token:
        token = context.pending_proposal_token
    if not token and context.last_proposal:
        token = context.last_proposal.get("proposal_token", "")
    if not token:
        raise BookingProposalError(
            "No pending appointment proposal was found. Please create a booking proposal first."
        )

    if token in context.appointment_cache:
        appointment = context.appointment_cache[token]
    else:
        appointment = confirm_booking_proposal(
            actor=context.actor,
            proposal_token=token,
            confirmed=True,
        )
        context.appointment_cache[token] = appointment

    context.last_confirmed_appointment = appointment
    return _json({"ok": True, "appointment": serialize_appointment_summary(appointment)})


def _get_my_appointments(
    context: ChatToolContext,
    upcoming_only: bool = False,
    status_filter: str = "",
) -> str:
    _require_patient_context(context)
    status_filter = _clean_query(status_filter).upper()
    if status_filter and status_filter not in AppointmentStatus.values:
        raise ValueError("Invalid appointment status filter.")

    appointments = Appointment.objects.select_related(
        "doctor__user", "department"
    ).filter(patient__user=context.actor)
    if status_filter:
        appointments = appointments.filter(status=status_filter)
    if upcoming_only:
        appointments = appointments.filter(appointment_date__gte=timezone.localdate()).order_by(
            "appointment_date", "start_time", "booking_number"
        )
    else:
        appointments = appointments.order_by("-appointment_date", "-start_time", "-booking_number")

    rows = [
        {
            "reference_number": appointment.reference_number,
            "booking_number": appointment.booking_number,
            "appointment_date": appointment.appointment_date.isoformat(),
            "start_time": _format_time(appointment.start_time),
            "end_time": _format_time(appointment.end_time),
            "doctor_name": appointment.doctor.user.full_name,
            "department_name": appointment.department.name,
            "status": appointment.status,
        }
        for appointment in appointments[:MAX_TOOL_ITEMS]
    ]
    return _json({"ok": True, "appointments": rows, "count": len(rows)})


def _require_guest_context(context: ChatToolContext) -> None:
    if context.patient_mode or context.actor is not None:
        raise PermissionDenied("Guest booking tools are only available in public visitor mode.")


def _find_available_doctors_on_date(
    appointment_date: str,
    query: str = "",
    department: str = "",
) -> str:
    target_date = _parse_date(appointment_date)
    today = timezone.localdate()
    if target_date < today:
        raise ValueError("Please choose today or a future date.")
    if target_date > today + timedelta(days=MAX_SLOT_DAYS_AHEAD):
        raise ValueError("Please choose a date within the next 180 days.")

    doctors = _filtered_doctors_queryset(query=query, department=department, available_only=True)
    available_doctors = []
    for doctor in doctors.order_by("user__full_name")[:MAX_TOOL_ITEMS]:
        slots = DoctorAvailabilityService.get_available_slots(doctor, target_date)
        if not slots:
            continue
        available_doctors.append(
            {
                "id": str(doctor.id),
                "name": doctor.user.full_name,
                "department": doctor.department.name,
                "specialization": doctor.specialization,
                "qualification": doctor.qualification or None,
                "available_slots": [
                    {
                        "start_time": _format_time(slot["start_time"]),
                        "end_time": _format_time(slot["end_time"]),
                    }
                    for slot in slots[:12]
                ],
                "slot_count": len(slots),
            }
        )
    return _json(
        {
            "ok": True,
            "appointment_date": target_date.isoformat(),
            "doctors": available_doctors,
            "count": len(available_doctors),
        }
    )


def _create_guest_proposal(
    context: ChatToolContext,
    doctor_id: str,
    appointment_date: str,
    start_time: str,
    guest_name: str,
    guest_email: str = "",
    guest_phone: str = "",
    reason: str = "",
) -> str:
    _require_guest_context(context)
    doctor_uuid = _parse_uuid(doctor_id, "doctor id")
    target_date = _parse_date(appointment_date)
    target_time = _parse_time(start_time)
    clean_reason = (reason or "").strip() if isinstance(reason, str) else ""
    if len(clean_reason) > 255:
        raise ValueError("Reason must be 255 characters or fewer.")

    cache_key = (
        str(doctor_uuid),
        target_date.isoformat(),
        target_time.isoformat(),
        (guest_name or "").strip(),
        (guest_email or "").strip().lower(),
        (guest_phone or "").strip(),
        clean_reason,
    )
    if cache_key in context.guest_proposal_cache:
        proposal = context.guest_proposal_cache[cache_key]
    else:
        proposal = create_guest_booking_proposal(
            doctor_id=doctor_uuid,
            appointment_date=target_date,
            start_time=target_time,
            guest_name=guest_name,
            guest_email=guest_email,
            guest_phone=guest_phone,
            reason=clean_reason,
        )
        context.guest_proposal_cache[cache_key] = proposal

    context.last_proposal = proposal
    context.proposal_created_this_turn = True
    # Keep the signed proposal token server/client-side only; never expose it to the LLM.
    model_visible_proposal = {
        key: value for key, value in proposal.items() if key != "proposal_token"
    }
    return _json({"ok": True, "confirmation_required": True, "proposal": model_visible_proposal})


def _send_guest_otp(context: ChatToolContext, channel: str = "") -> str:
    _require_guest_context(context)
    if context.proposal_created_this_turn:
        raise BookingProposalError(
            "Please show the booking summary and ask the visitor to confirm before sending the verification OTP."
        )
    token = context.pending_proposal_token or (
        context.last_proposal.get("proposal_token", "") if context.last_proposal else ""
    )
    if not token:
        raise BookingProposalError(
            "No pending guest booking proposal was found. Please create a booking proposal first."
        )
    result = send_guest_booking_otp(proposal_token=token, channel=channel)
    context.guest_otp_sent_this_turn = True
    return _json({"ok": True, **result})


def _confirm_guest_proposal(context: ChatToolContext, confirmed: bool, otp: str = "") -> str:
    _require_guest_context(context)
    token = context.pending_proposal_token or (
        context.last_proposal.get("proposal_token", "") if context.last_proposal else ""
    )
    if not confirmed:
        if token:
            confirm_guest_booking_proposal(proposal_token=token, otp="", confirmed=False)
        return _json({"ok": True, "cancelled": True, "message": "Booking cancelled. No appointment was created."})

    if context.proposal_created_this_turn:
        raise BookingProposalError(
            "Please present the booking summary and ask the visitor to confirm and verify via OTP first."
        )
    if not token:
        raise BookingProposalError(
            "No pending guest booking proposal was found. Please create a booking proposal first."
        )

    if token in context.appointment_cache:
        appointment = context.appointment_cache[token]
    else:
        appointment = confirm_guest_booking_proposal(
            proposal_token=token,
            otp=otp,
            confirmed=True,
        )
        context.appointment_cache[token] = appointment

    context.last_confirmed_appointment = appointment
    return _json({"ok": True, "appointment": serialize_guest_appointment_summary(appointment)})


def build_public_tools(context: ChatToolContext | None = None) -> list[BaseTool]:
    """Tools exposed to unauthenticated public visitors (directory + OTP-verified guest booking)."""
    context = context or ChatToolContext()

    @tool
    def search_departments(query: str = "") -> str:
        """List all active departments when query is blank, or find departments matching a name, code, or description."""
        return _execute(
            context,
            "search_departments",
            lambda: _search_departments(query),
        )

    @tool
    def search_doctors(query: str = "", department: str = "", available_only: bool = False) -> str:
        """Search public doctor directory records. Leave query and department blank to list all active doctors. Use query for doctor name, specialization, or qualification; use department for a department filter. Set available_only=true only when asked for doctors who are currently marked available. Returns id, name, specialization, department, qualification, short bio when present, and availability. Never include private contact information or internal IDs in replies."""
        return _execute(
            context,
            "search_doctors",
            lambda: _search_public_doctors(department, query, available_only),
        )

    @tool
    def find_available_doctors_on_date(
        appointment_date: str,
        query: str = "",
        department: str = "",
    ) -> str:
        """Find active doctors who actually have open appointment slots on a given date (YYYY-MM-DD), optionally filtered by doctor/specialty query or department."""
        return _execute(
            context,
            "find_available_doctors_on_date",
            lambda: _find_available_doctors_on_date(appointment_date, query, department),
        )

    @tool
    def get_doctor_schedules(doctor_id: str) -> str:
        """Retrieve a doctor's weekly consulting schedule and upcoming date overrides using the doctor id from search_doctors."""
        return _execute(context, "get_doctor_schedules", lambda: _get_doctor_schedules(doctor_id))

    @tool
    def get_available_appointment_slots(doctor_id: str, appointment_date: str) -> str:
        """Retrieve live available appointment slots for a doctor on a date in YYYY-MM-DD format."""
        return _execute(
            context,
            "get_available_appointment_slots",
            lambda: _get_available_slots(doctor_id, appointment_date),
        )

    @tool
    def create_guest_booking_proposal(
        doctor_id: str,
        appointment_date: str,
        start_time: str,
        guest_name: str,
        guest_email: str = "",
        guest_phone: str = "",
        reason: str = "",
    ) -> str:
        """Validate a doctor, slot, patient name, and email/mobile number to create a guest booking summary for visitor confirmation. Does not send OTP or book the appointment yet."""
        return _execute(
            context,
            "create_guest_booking_proposal",
            lambda: _create_guest_proposal(
                context,
                doctor_id,
                appointment_date,
                start_time,
                guest_name,
                guest_email,
                guest_phone,
                reason,
            ),
        )

    @tool
    def send_guest_booking_otp(channel: str = "") -> str:
        """Send a 6-digit verification OTP to the guest's email or mobile number after the visitor confirms the booking summary. Optional channel: EMAIL or SMS."""
        return _execute(
            context,
            "send_guest_booking_otp",
            lambda: _send_guest_otp(context, channel),
        )

    @tool
    def confirm_guest_booking_proposal(confirmed: bool, otp: str = "") -> str:
        """Verify the 6-digit OTP and create the guest appointment. Call with confirmed=true and the 6-digit otp only after the visitor provides the OTP, or confirmed=false to cancel."""
        return _execute(
            context,
            "confirm_guest_booking_proposal",
            lambda: _confirm_guest_proposal(context, confirmed, otp),
        )

    return [
        search_departments,
        search_doctors,
        find_available_doctors_on_date,
        get_doctor_schedules,
        get_available_appointment_slots,
        create_guest_booking_proposal,
        send_guest_booking_otp,
        confirm_guest_booking_proposal,
    ]


def build_patient_tools(context: ChatToolContext) -> list[BaseTool]:
    """Tools bound to one authenticated patient context."""
    if not context.patient_mode or context.actor is None:
        raise PermissionDenied("Patient tool context requires an authenticated patient.")

    @tool
    def search_departments(query: str = "") -> str:
        """List all active departments when query is blank, or search by department name, code, or description."""
        return _execute(context, "search_departments", lambda: _search_departments(query))

    @tool
    def search_doctors(query: str = "", department: str = "") -> str:
        """Search currently available doctors by name, specialization, qualification, or department. Blank filters list all available doctors."""
        return _execute(context, "search_doctors", lambda: _search_doctors(query, department))

    @tool
    def get_doctor_schedules(doctor_id: str) -> str:
        """Retrieve a doctor's weekly consulting schedule and upcoming date overrides using the doctor id from search_doctors."""
        return _execute(context, "get_doctor_schedules", lambda: _get_doctor_schedules(doctor_id))

    @tool
    def get_available_appointment_slots(doctor_id: str, appointment_date: str) -> str:
        """Retrieve live available appointment slots for a doctor on a date in YYYY-MM-DD format."""
        return _execute(
            context,
            "get_available_appointment_slots",
            lambda: _get_available_slots(doctor_id, appointment_date),
        )

    @tool
    def create_appointment_booking_proposal(
        doctor_id: str,
        appointment_date: str,
        start_time: str,
        reason: str = "",
    ) -> str:
        """Create a non-binding booking proposal for the authenticated patient to review and explicitly confirm. start_time must be HH:MM from the available slots."""
        return _execute(
            context,
            "create_appointment_booking_proposal",
            lambda: _create_proposal(context, doctor_id, appointment_date, start_time, reason),
        )

    @tool
    def confirm_appointment_proposal(confirmed: bool) -> str:
        """Confirm the pending booking proposal and create the appointment. Call only after the patient explicitly confirms the presented proposal; set confirmed=true only then."""
        return _execute(
            context,
            "confirm_appointment_proposal",
            lambda: _confirm_proposal(context, confirmed),
        )

    @tool
    def get_my_appointments(
        upcoming_only: bool = False,
        status_filter: str = "",
    ) -> str:
        """Retrieve only the authenticated patient's own appointments. Optionally filter to upcoming appointments and/or a status such as BOOKED, CONFIRMED, CANCELLED, COMPLETED, RESCHEDULED, or AFFECTED_BY_LEAVE."""
        return _execute(
            context,
            "get_my_appointments",
            lambda: _get_my_appointments(context, upcoming_only, status_filter),
        )

    return [
        search_departments,
        search_doctors,
        get_doctor_schedules,
        get_available_appointment_slots,
        create_appointment_booking_proposal,
        confirm_appointment_proposal,
        get_my_appointments,
    ]


__all__ = [
    "ChatToolContext",
    "build_patient_tools",
    "build_public_tools",
]
