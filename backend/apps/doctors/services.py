"""Doctor account, availability calculation, and leave cascade services."""
import logging
from datetime import date, time

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from apps.audit.services import ActivityAuditService
from apps.doctors.models import (
    DoctorDepartmentCorrectionRequest,
    DoctorLeave,
    DoctorProfile,
    DoctorSchedule,
    DoctorSlotOverride,
    LeaveStatus,
    LeaveType,
    generate_time_slots,
)
from apps.notifications.models import Notification, NotificationCategory
from apps.notifications.services import NotificationService
from apps.users.models import PrimaryRole, StaffSubtype, User

logger = logging.getLogger(__name__)


def _send_doctor_welcome_email(*, email: str, name: str, department: str, specialization: str) -> None:
    try:
        duties = (
            f"Provide medical consultations and clinical care within your assigned {specialization} specialization, "
            "manage appointments, and maintain required consultation records in MediCare."
        )
        body = (
            f"Hello {name},\n\nWelcome to MediCare. Your doctor account has been created.\n\n"
            f"Assigned position: Doctor — {specialization}\nDepartment: {department}\n\n"
            f"Assigned duties and responsibilities:\n{duties}\n\n"
            "Next steps: sign in using your registered email address and the password provided to you by hospital administration. "
            "Review your profile and configure your consulting schedule in MediCare. For account access help, contact hospital administration.\n\n"
            "MediCare Hospital Administration"
        )
        send_mail("Welcome to MediCare", body, settings.DEFAULT_FROM_EMAIL, [email], fail_silently=False)
    except Exception as exc:
        logger.error("Doctor welcome email delivery failed (error_type=%s).", type(exc).__name__)


class DoctorAccountService:
    """Admin operations for creating and managing doctor accounts."""

    @staticmethod
    def create_doctor_account(
        *,
        actor: User,
        email: str,
        password: str,
        full_name: str,
        phone: str = "",
        department,
        specialization: str,
        qualification: str = "",
        license_number: str,
        consultation_duration_minutes: int = 15,
        bio: str = "",
        profile_picture=None,
    ) -> DoctorProfile:
        with transaction.atomic():
            user = User.objects.create_user(
                email=email,
                password=password,
                full_name=full_name.strip(),
                phone=phone.strip(),
                primary_role=PrimaryRole.DOCTOR,
                staff_subtype=StaffSubtype.NONE,
                is_email_verified=True,
                is_active=True,
                profile_picture=profile_picture,
            )
            profile = DoctorProfile.objects.create(
                user=user,
                department=department,
                specialization=specialization.strip(),
                qualification=qualification.strip(),
                license_number=license_number.strip(),
                consultation_duration_minutes=consultation_duration_minutes,
                bio=bio.strip(),
            )
            transaction.on_commit(lambda: _send_doctor_welcome_email(
                email=user.email,
                name=user.full_name,
                department=department.name,
                specialization=profile.specialization,
            ))
        ActivityAuditService.log(
            actor=actor,
            action="DOCTOR_CREATED",
            resource_type="DoctorProfile",
            resource_id=str(profile.id),
            summary=f"Created doctor account for {user.full_name} ({department.name})",
        )
        doctor_name = user.full_name if user.full_name.strip().lower().startswith("dr.") else f"Dr. {user.full_name}"
        welcome_message = (
            f"Dear {doctor_name},\n\n"
            "Your doctor account has been successfully created in MediCare Hospital.\n\n"
            f"You have been assigned to the {department.name} department.\n\n"
            "Please log in to your doctor account and verify your professional information, department, "
            "specialization, contact information, weekly consulting days, consulting hours, and available appointment slots.\n\n"
            "Please complete your consulting schedule so patients can book appointments with you. "
            "Your profile and consulting schedule will be used for patient appointment booking.\n\n"
            "Thank you,\nMediCare Hospital Administration"
        )
        NotificationService.notify_user(
            recipient=user,
            title="Welcome to MediCare - Doctor Account Created",
            message=welcome_message,
            category=NotificationCategory.SYSTEM,
            email_subject="Welcome to MediCare - Doctor Account Created",
            send_email=False,
        )
        return profile

    @staticmethod
    def refresh_schedule_verification(doctor: DoctorProfile) -> DoctorProfile:
        is_verified = doctor.schedules.filter(is_active=True).exists()
        if doctor.schedule_verified != is_verified:
            doctor.schedule_verified = is_verified
            doctor.save(update_fields=["schedule_verified", "updated_at"])
        return doctor

    @staticmethod
    def request_department_correction(*, doctor: DoctorProfile, requested_department, reason: str, actor: User):
        if requested_department.pk == doctor.department_id:
            raise ValidationError("Select a department different from the current assignment.")
        if DoctorDepartmentCorrectionRequest.objects.filter(
            doctor=doctor, status="PENDING"
        ).exists():
            raise ValidationError("A department correction request is already awaiting review.")
        request = DoctorDepartmentCorrectionRequest.objects.create(
            doctor=doctor,
            current_department=doctor.department,
            requested_department=requested_department,
            reason=reason.strip(),
        )
        admins = User.objects.filter(primary_role=PrimaryRole.ADMIN, is_active=True)
        for admin in admins:
            NotificationService.notify_user(
                recipient=admin,
                title="Doctor department correction requested",
                message=f"{doctor.user.full_name} requested review of a department assignment. Request reference: {request.pk}.",
                category=NotificationCategory.SYSTEM,
                send_email=True,
            )
        ActivityAuditService.log(
            actor=actor,
            action="DOCTOR_DEPARTMENT_CORRECTION_REQUESTED",
            resource_type="DoctorDepartmentCorrectionRequest",
            resource_id=str(request.pk),
            summary="Submitted a doctor department correction request",
        )
        return request

    @staticmethod
    def deactivate_doctor(*, actor: User, doctor: DoctorProfile) -> DoctorProfile:
        with transaction.atomic():
            doctor.is_available = False
            doctor.save(update_fields=["is_available", "updated_at"])
            doctor.user.is_active = False
            doctor.user.token_version += 1
            doctor.user.save(update_fields=["is_active", "token_version", "updated_at"])
        ActivityAuditService.log(
            actor=actor,
            action="DOCTOR_DEACTIVATED",
            resource_type="DoctorProfile",
            resource_id=str(doctor.id),
            summary=f"Deactivated doctor account {doctor.user.email}",
        )
        return doctor


class DoctorAvailabilityService:
    """Computes open consultation slots considering schedules, holidays, leaves, and bookings."""

    @staticmethod
    def next_available_slot(doctor: DoctorProfile, target_date: date, *, days_ahead: int = 30) -> dict | None:
        from datetime import timedelta

        for offset in range(1, days_ahead + 1):
            candidate_date = target_date + timedelta(days=offset)
            slots = DoctorAvailabilityService.get_available_slots(doctor, candidate_date)
            if slots:
                first = slots[0]
                return {
                    "date": candidate_date.isoformat(),
                    "start_time": first["start_time"].strftime("%H:%M"),
                    "end_time": first["end_time"].strftime("%H:%M"),
                }
        return None

    @staticmethod
    def explain_unavailability(doctor: DoctorProfile, target_date: date, requested_start: time | None = None) -> str:
        if not doctor.is_available or not doctor.user.is_active or doctor.user.is_deleted or not doctor.department.is_active:
            return "This doctor is not currently accepting appointments."
        if target_date < timezone.localdate():
            return "The selected date has already passed."
        if DoctorLeave.objects.filter(
            doctor=doctor, status__in=[LeaveStatus.APPROVED, LeaveStatus.AUTO_APPROVED],
            start_date__lte=target_date, end_date__gte=target_date,
        ).exists():
            return "The doctor has approved leave on this date."
        overrides = list(DoctorSlotOverride.objects.filter(doctor=doctor, date=target_date))
        if any(not item.is_available and item.start_time is None for item in overrides):
            return "The doctor is unavailable for the full day on this date."
        has_schedule = DoctorSchedule.objects.filter(
            doctor=doctor, day_of_week=target_date.weekday(), is_active=True,
        ).exists()
        if not has_schedule and not any(item.is_available and item.start_time for item in overrides):
            return "The doctor has no consulting hours scheduled for this date."
        if requested_start is not None:
            slot = next((item for item in DoctorAvailabilityService.get_available_slots(doctor, target_date)
                         if item["start_time"] == requested_start), None)
            if slot:
                return "The selected time is available."
            return "The selected time is outside consulting hours, blocked by a schedule break or date override, or has passed."
        return "All consulting times on this date are blocked or have passed."

    @staticmethod
    def get_available_slots(
        doctor: DoctorProfile,
        target_date: date,
        *,
        exclude_past: bool = True,
    ) -> list[dict[str, time]]:
        if not doctor.is_available or not doctor.user.is_active or doctor.user.is_deleted or not doctor.department.is_active:
            return []
        if target_date < timezone.localdate():
            return []

        has_active_leave = DoctorLeave.objects.filter(
            doctor=doctor,
            status__in=[LeaveStatus.APPROVED, LeaveStatus.AUTO_APPROVED],
            start_date__lte=target_date,
            end_date__gte=target_date,
        ).exists()
        if has_active_leave:
            return []

        overrides = list(DoctorSlotOverride.objects.filter(doctor=doctor, date=target_date))
        if any(not ov.is_available and ov.start_time is None for ov in overrides):
            return []

        candidate_slots: dict[time, time] = {}
        break_windows = []
        schedules = DoctorSchedule.objects.filter(
            doctor=doctor,
            day_of_week=target_date.weekday(),
            is_active=True,
        )
        for sched in schedules:
            duration = sched.slot_duration_minutes or doctor.consultation_duration_minutes
            if sched.break_start_time and sched.break_end_time:
                break_windows.append((sched.break_start_time, sched.break_end_time))
            for s_time, e_time in generate_time_slots(sched.start_time, sched.end_time, duration):
                candidate_slots[s_time] = e_time

        for ov in overrides:
            if ov.is_available and ov.start_time and ov.end_time:
                for s_time, e_time in generate_time_slots(
                    ov.start_time, ov.end_time, doctor.consultation_duration_minutes
                ):
                    candidate_slots[s_time] = e_time

        blocked_windows = break_windows + [
            (ov.start_time, ov.end_time)
            for ov in overrides
            if not ov.is_available and ov.start_time and ov.end_time
        ]

        now_local = timezone.localtime()
        is_today = target_date == now_local.date()

        available: list[dict[str, time]] = []
        for s_time in sorted(candidate_slots.keys()):
            e_time = candidate_slots[s_time]
            if any(s_time < b_end and e_time > b_start for b_start, b_end in blocked_windows):
                continue
            if exclude_past and is_today and s_time <= now_local.time():
                continue
            available.append(
                {
                    "start_time": s_time,
                    "end_time": e_time,
                }
            )
        return available


class DoctorLeaveService:
    """Handles normal and emergency leave workflows plus affected-appointment cascades."""

    @classmethod
    def apply_leave(
        cls,
        *,
        doctor: DoctorProfile,
        leave_type: str,
        start_date: date,
        end_date: date,
        reason: str,
    ) -> tuple[DoctorLeave, int]:
        if start_date > end_date:
            raise ValidationError("End date cannot precede start date.")

        initial_status = (
            LeaveStatus.AUTO_APPROVED if leave_type == LeaveType.EMERGENCY else LeaveStatus.PENDING
        )
        with transaction.atomic():
            leave = DoctorLeave.objects.create(
                doctor=doctor,
                leave_type=leave_type,
                start_date=start_date,
                end_date=end_date,
                reason=reason.strip(),
                status=initial_status,
            )
            affected_count = 0
            if leave_type == LeaveType.EMERGENCY:
                affected_count = cls._cascade_approved_leave(leave)

        ActivityAuditService.log(
            actor=doctor.user,
            action="DOCTOR_EMERGENCY_LEAVE" if leave_type == LeaveType.EMERGENCY else "DOCTOR_LEAVE_APPLIED",
            resource_type="DoctorLeave",
            resource_id=str(leave.id),
            summary=f"Dr. {doctor.user.full_name} submitted {leave_type} leave ({start_date}..{end_date})",
            metadata={"affected_appointments": affected_count},
        )
        return leave, affected_count

    @classmethod
    def review_leave(
        cls,
        *,
        leave: DoctorLeave,
        reviewer: User,
        approve: bool,
    ) -> tuple[DoctorLeave, int]:
        if leave.status != LeaveStatus.PENDING:
            raise ValidationError("Only pending leave requests can be reviewed.")

        with transaction.atomic():
            leave.status = LeaveStatus.APPROVED if approve else LeaveStatus.REJECTED
            leave.reviewed_by = reviewer
            leave.reviewed_at = timezone.now()
            leave.save(update_fields=["status", "reviewed_by", "reviewed_at"])
            affected_count = cls._cascade_approved_leave(leave) if approve else 0

        NotificationService.notify_user(
            recipient=leave.doctor.user,
            title=f"Leave Request {leave.get_status_display()}",
            message=f"Your leave request for {leave.start_date} to {leave.end_date} has been {leave.status.lower()}.",
            category=NotificationCategory.SYSTEM,
            send_email=True,
        )
        ActivityAuditService.log(
            actor=reviewer,
            action="DOCTOR_LEAVE_REVIEWED",
            resource_type="DoctorLeave",
            resource_id=str(leave.id),
            summary=f"Leave {leave.status} for Dr. {leave.doctor.user.full_name}",
            metadata={"affected_appointments": affected_count},
        )
        return leave, affected_count

    @staticmethod
    def _cascade_approved_leave(leave: DoctorLeave) -> int:
        from apps.appointments.services import AppointmentService

        affected_appointments = AppointmentService.flag_appointments_for_leave(leave)

        # Notify admins for emergency leaves (or any leave impacting active appointments)
        if leave.leave_type == LeaveType.EMERGENCY or affected_appointments:
            admins = User.objects.filter(primary_role=PrimaryRole.ADMIN, is_active=True)
            for admin_user in admins:
                NotificationService.notify_user(
                    recipient=admin_user,
                    title=f"Doctor {leave.get_leave_type_display()} Alert",
                    message=(
                        f"Dr. {leave.doctor.user.full_name} ({leave.doctor.department.name}) is on "
                        f"{leave.get_leave_type_display()} from {leave.start_date} to {leave.end_date}. "
                        f"Affected appointments: {len(affected_appointments)}."
                    ),
                    category=NotificationCategory.EMERGENCY_LEAVE,
                    send_email=True,
                    metadata={
                        "leave_id": str(leave.id),
                        "doctor_id": str(leave.doctor.id),
                        "affected_count": len(affected_appointments),
                    },
                )

        # Notify every affected patient via email, SMS, and in-app dashboard (or guest contact channels)
        for appt in affected_appointments:
            leave_msg = (
                f"Your appointment {appt.reference_number} with Dr. {leave.doctor.user.full_name} "
                f"on {appt.appointment_date} at {appt.start_time.strftime('%H:%M')} is affected by doctor leave. "
                f"Please contact hospital staff or choose another available doctor in {appt.department.name} "
                f"or reschedule with Dr. {leave.doctor.user.full_name} for another date."
            )
            if appt.patient_id:
                NotificationService.notify_user(
                    recipient=appt.patient.user,
                    title="Appointment Affected by Doctor Leave",
                    message=(
                        f"Your appointment {appt.reference_number} with Dr. {leave.doctor.user.full_name} "
                        f"on {appt.appointment_date} at {appt.start_time.strftime('%H:%M')} is affected by doctor leave. "
                        f"Please log in to choose another available doctor in {appt.department.name} "
                        f"or reschedule with Dr. {leave.doctor.user.full_name} for another date."
                    ),
                    category=NotificationCategory.EMERGENCY_LEAVE,
                    send_email=True,
                    send_sms=True,
                    metadata={
                        "appointment_id": str(appt.id),
                        "reference_number": appt.reference_number,
                        "department_id": str(appt.department_id),
                        "doctor_id": str(appt.doctor_id),
                    },
                )
            else:
                NotificationService.notify_guest(
                    email=appt.guest_email,
                    phone=appt.guest_phone,
                    title="Appointment Affected by Doctor Leave",
                    message=leave_msg,
                )
        return len(affected_appointments)
