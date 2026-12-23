"""Transactional appointment booking, cancellation, rescheduling, and leave cascade services."""
from datetime import date, time
import hashlib
import re
import secrets

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Max, Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.appointments.models import (
    ACTIVE_BOOKED_STATUSES,
    Appointment,
    AppointmentStatus,
    generate_appointment_reference,
)
from apps.audit.services import ActivityAuditService
from apps.doctors.models import DoctorLeave, DoctorProfile
from apps.doctors.services import DoctorAvailabilityService
from apps.notifications.models import NotificationCategory
from apps.notifications.services import NotificationService
from apps.patients.models import PatientProfile
from apps.rbac.services import RBACService
from apps.users.models import PrimaryRole, StaffSubtype, User


class AppointmentService:
    """Centralized business rules for appointment lifecycle operations."""

    @staticmethod
    def _next_reference() -> str:
        for _ in range(20):
            ref = generate_appointment_reference()
            if not Appointment.objects.filter(reference_number=ref).exists():
                return ref
        raise RuntimeError("Unable to generate unique appointment reference number.")

    @classmethod
    def _create_locked_appointment(
        cls,
        *,
        doctor: DoctorProfile,
        appointment_date: date,
        start_time: time,
        reason: str = "",
        patient: PatientProfile | None = None,
        actor: User | None = None,
        previous_appointment: Appointment | None = None,
        reschedule_reason: str = "",
        is_guest: bool = False,
        guest_name: str = "",
        guest_email: str = "",
        guest_phone: str = "",
        guest_manage_token_hash: str = "",
    ) -> tuple[Appointment, DoctorProfile]:
        with transaction.atomic():
            locked_doctor = (
                DoctorProfile.objects.select_for_update()
                .select_related("department", "user")
                .get(pk=doctor.pk)
            )
            open_slots = DoctorAvailabilityService.get_available_slots(locked_doctor, appointment_date)
            matched = next((slot for slot in open_slots if slot["start_time"] == start_time), None)
            if not matched:
                raise ValidationError("Sorry, this doctor is currently unavailable for the selected date or time.")

            active_session = Appointment.objects.filter(
                doctor=locked_doctor,
                appointment_date=appointment_date,
                start_time=matched["start_time"],
                status__in=ACTIVE_BOOKED_STATUSES,
            )
            if patient and active_session.filter(patient=patient).exists():
                raise ValidationError("You already have an active appointment with this doctor at that time.")
            if is_guest and guest_name:
                same_guest = active_session.filter(is_guest=True, guest_name=guest_name.strip()[:150])
                contact_match = Q()
                if guest_email:
                    contact_match |= Q(guest_email=guest_email.strip().lower())
                if guest_phone:
                    contact_match |= Q(guest_phone=guest_phone.strip())
                if (guest_email or guest_phone) and same_guest.filter(contact_match).exists():
                    raise ValidationError("This guest already has an active appointment at that time.")

            session_appointments = Appointment.objects.filter(
                doctor=locked_doctor,
                appointment_date=appointment_date,
                start_time=matched["start_time"],
            )
            preferred_number = previous_appointment.booking_number if previous_appointment else None
            if preferred_number is not None and not session_appointments.filter(
                booking_number=preferred_number
            ).exists():
                booking_number = preferred_number
            else:
                booking_number = (session_appointments.aggregate(value=Max("booking_number"))["value"] or 0) + 1

            try:
                appointment = Appointment.objects.create(
                    reference_number=cls._next_reference(),
                    patient=patient,
                    is_guest=is_guest,
                    guest_name=guest_name,
                    guest_email=guest_email,
                    guest_phone=guest_phone,
                    guest_manage_token_hash=guest_manage_token_hash,
                    doctor=locked_doctor,
                    department=locked_doctor.department,
                    appointment_date=appointment_date,
                    start_time=matched["start_time"],
                    end_time=matched["end_time"],
                    booking_number=booking_number,
                    status=AppointmentStatus.BOOKED,
                    reason=reason.strip(),
                    previous_appointment=previous_appointment,
                    reschedule_reason=reschedule_reason[:255],
                    created_by=actor,
                )
            except IntegrityError as exc:
                raise ValidationError("This appointment could not be booked due to a concurrent update. Please retry.") from exc

        return appointment, locked_doctor

    @classmethod
    def book_appointment(
        cls,
        *,
        actor: User,
        patient: PatientProfile,
        doctor: DoctorProfile,
        appointment_date: date,
        start_time: time,
        reason: str = "",
        previous_appointment: Appointment | None = None,
        reschedule_reason: str = "",
    ) -> Appointment:
        from apps.patients.op_services import OPService
        OPService.ensure_initial_payment(patient)
        is_owner = patient.user_id == actor.id
        if not (
            (is_owner and RBACService.has_permission(actor, "appointment.book_own"))
            or (is_owner and previous_appointment and RBACService.has_permission(actor, "appointment.reschedule_own"))
            or RBACService.has_permission(actor, "appointment.manage_all")
        ):
            raise PermissionDenied("You are not authorized to book an appointment for this patient.")

        appointment, locked_doctor = cls._create_locked_appointment(
            doctor=doctor,
            appointment_date=appointment_date,
            start_time=start_time,
            reason=reason,
            patient=patient,
            actor=actor,
            previous_appointment=previous_appointment,
            reschedule_reason=reschedule_reason,
            is_guest=False,
        )

        NotificationService.notify_user(
            recipient=patient.user,
            title="Appointment Booked",
            message=(
                f"Your appointment {appointment.reference_number} with Dr. {locked_doctor.user.full_name} "
                f"({locked_doctor.department.name}) is booked for {appointment_date} at {start_time.strftime('%H:%M')}. "
                f"Booking number: {appointment.booking_number}."
            ),
            category=NotificationCategory.APPOINTMENT,
            send_email=True,
            send_sms=True,
            metadata={"appointment_id": str(appointment.id), "reference_number": appointment.reference_number, "booking_number": appointment.booking_number},
        )
        ActivityAuditService.log(
            actor=actor,
            action="APPOINTMENT_BOOKED",
            resource_type="Appointment",
            resource_id=str(appointment.id),
            summary=f"Booked appointment {appointment.reference_number} for {appointment_date} {start_time.strftime('%H:%M')}",
        )
        return appointment

    @classmethod
    def book_guest_appointment(
        cls,
        *,
        guest_name: str,
        guest_email: str = "",
        guest_phone: str = "",
        doctor: DoctorProfile,
        appointment_date: date,
        start_time: time,
        reason: str = "",
        previous_appointment: Appointment | None = None,
        reschedule_reason: str = "",
    ) -> Appointment:
        """Create an OTP-verified guest appointment through the same slot-locking rules."""
        clean_name = (guest_name or "").strip()
        clean_email = (guest_email or "").strip().lower()
        clean_phone = (guest_phone or "").strip()
        if not clean_name:
            raise ValidationError("Patient name is required for guest booking.")
        if not (clean_email or clean_phone):
            raise ValidationError("An email address or mobile number is required for guest booking.")

        manage_token = secrets.token_urlsafe(32)
        manage_token_hash = hashlib.sha256(manage_token.encode("utf-8")).hexdigest()

        appointment, locked_doctor = cls._create_locked_appointment(
            doctor=doctor,
            appointment_date=appointment_date,
            start_time=start_time,
            reason=reason,
            patient=None,
            actor=None,
            previous_appointment=previous_appointment,
            reschedule_reason=reschedule_reason,
            is_guest=True,
            guest_name=clean_name[:150],
            guest_email=clean_email[:254],
            guest_phone=clean_phone[:20],
            guest_manage_token_hash=manage_token_hash,
        )

        NotificationService.notify_guest(
            email=clean_email,
            phone=clean_phone,
            title="Appointment Booked",
            message=(
                f"Hello {clean_name}, your appointment {appointment.reference_number} with "
                f"Dr. {locked_doctor.user.full_name} ({locked_doctor.department.name}) is booked for "
                f"{appointment_date} at {start_time.strftime('%H:%M')}. Booking number: {appointment.booking_number}."
            ),
        )
        ActivityAuditService.log(
            actor=None,
            action="GUEST_APPOINTMENT_BOOKED",
            resource_type="Appointment",
            resource_id=str(appointment.id),
            summary=f"Booked guest appointment {appointment.reference_number} for {appointment_date} {start_time.strftime('%H:%M')}",
            metadata={"reference_number": appointment.reference_number, "booking_number": appointment.booking_number, "is_guest": True},
        )
        return appointment

    @classmethod
    def cancel_appointment(
        cls,
        *,
        actor: User,
        appointment: Appointment,
        reason: str = "",
    ) -> Appointment:
        is_owner = bool(appointment.patient_id and appointment.patient.user_id == actor.id)
        is_assigned_doctor = appointment.doctor.user_id == actor.id
        can_cancel = (
            (is_owner and RBACService.has_permission(actor, "appointment.cancel_own"))
            or (is_assigned_doctor and RBACService.has_permission(actor, "appointment.update_status_assigned"))
            or RBACService.has_permission(actor, "appointment.manage_all")
        )
        if not can_cancel:
            raise PermissionDenied("You are not authorized to cancel this appointment.")

        if appointment.status in (
            AppointmentStatus.COMPLETED,
            AppointmentStatus.CANCELLED,
            AppointmentStatus.RESCHEDULED,
        ):
            raise ValidationError(f"Cannot cancel an appointment with status {appointment.status}.")

        appointment.status = AppointmentStatus.CANCELLED
        if reason:
            appointment.notes = f"{appointment.notes}\nCancellation reason: {reason.strip()}".strip()
        appointment.save(update_fields=["status", "notes", "updated_at"])

        cancel_message = f"Your appointment {appointment.reference_number} on {appointment.appointment_date} has been cancelled."
        if appointment.patient_id:
            NotificationService.notify_user(
                recipient=appointment.patient.user,
                title="Appointment Cancelled",
                message=cancel_message,
                category=NotificationCategory.APPOINTMENT,
                send_email=True,
                send_sms=True,
                metadata={"appointment_id": str(appointment.id), "reference_number": appointment.reference_number},
            )
        else:
            NotificationService.notify_guest(
                email=appointment.guest_email,
                phone=appointment.guest_phone,
                title="Appointment Cancelled",
                message=cancel_message,
            )
        ActivityAuditService.log(
            actor=actor,
            action="APPOINTMENT_CANCELLED",
            resource_type="Appointment",
            resource_id=str(appointment.id),
            summary=f"Cancelled appointment {appointment.reference_number}",
        )
        return appointment

    @classmethod
    def reschedule_appointment(
        cls,
        *,
        actor: User,
        appointment: Appointment,
        new_doctor: DoctorProfile,
        new_date: date,
        new_start_time: time,
        reason: str = "",
    ) -> Appointment:
        is_owner = bool(appointment.patient_id and appointment.patient.user_id == actor.id)
        can_reschedule = (
            (is_owner and RBACService.has_permission(actor, "appointment.reschedule_own"))
            or RBACService.has_permission(actor, "appointment.manage_all")
        )
        if not can_reschedule:
            raise PermissionDenied("You are not authorized to reschedule this appointment.")

        if appointment.status in (
            AppointmentStatus.COMPLETED,
            AppointmentStatus.CANCELLED,
            AppointmentStatus.RESCHEDULED,
        ):
            raise ValidationError(f"Cannot reschedule an appointment with status {appointment.status}.")

        if appointment.status == AppointmentStatus.AFFECTED_BY_LEAVE:
            same_doctor = new_doctor.id == appointment.doctor_id
            same_department = new_doctor.department_id == appointment.department_id
            if not (same_doctor or same_department):
                raise ValidationError(
                    "For leave-affected appointments, select another doctor in the same department or reschedule with the same doctor."
                )

        with transaction.atomic():
            locked_old = Appointment.objects.select_for_update().get(pk=appointment.pk)
            locked_old.status = AppointmentStatus.RESCHEDULED
            locked_old.reschedule_reason = reason.strip()[:255]
            locked_old.save(update_fields=["status", "reschedule_reason", "updated_at"])

            if locked_old.is_guest or not locked_old.patient_id:
                new_appointment = cls.book_guest_appointment(
                    guest_name=locked_old.guest_name,
                    guest_email=locked_old.guest_email,
                    guest_phone=locked_old.guest_phone,
                    doctor=new_doctor,
                    appointment_date=new_date,
                    start_time=new_start_time,
                    reason=locked_old.reason,
                    previous_appointment=locked_old,
                    reschedule_reason=reason,
                )
            else:
                new_appointment = cls.book_appointment(
                    actor=actor,
                    patient=locked_old.patient,
                    doctor=new_doctor,
                    appointment_date=new_date,
                    start_time=new_start_time,
                    reason=locked_old.reason,
                    previous_appointment=locked_old,
                    reschedule_reason=reason,
                )

        ActivityAuditService.log(
            actor=actor,
            action="APPOINTMENT_RESCHEDULED",
            resource_type="Appointment",
            resource_id=str(new_appointment.id),
            summary=(
                f"Rescheduled {locked_old.reference_number} -> {new_appointment.reference_number}; "
                f"booking number {locked_old.booking_number} -> {new_appointment.booking_number}"
            ),
            metadata={
                "previous_booking_number": locked_old.booking_number,
                "booking_number": new_appointment.booking_number,
                "booking_number_changed": locked_old.booking_number != new_appointment.booking_number,
            },
        )
        return new_appointment

    @classmethod
    def update_status(
        cls,
        *,
        actor: User,
        appointment: Appointment,
        new_status: str,
        notes: str = "",
    ) -> Appointment:
        is_assigned_doctor = appointment.doctor.user_id == actor.id
        can_update = (
            (is_assigned_doctor and RBACService.has_permission(actor, "appointment.update_status_assigned"))
            or RBACService.has_permission(actor, "appointment.manage_all")
        )
        if not can_update:
            raise PermissionDenied("You are not authorized to update this appointment status.")

        is_manager = RBACService.has_permission(actor, "appointment.manage_all")
        is_assigned_doctor = appointment.doctor.user_id == actor.id
        if new_status == AppointmentStatus.IN_CONSULTATION:
            if not is_assigned_doctor:
                raise PermissionDenied("Only the assigned doctor may start this consultation.")
            if appointment.status != AppointmentStatus.CHECKED_IN:
                raise ValidationError("A patient must be checked in before consultation starts.")
            appointment.consultation_started_at = timezone.now()
        elif new_status == AppointmentStatus.COMPLETED:
            if not is_assigned_doctor:
                raise PermissionDenied("Only the assigned doctor may complete this consultation.")
            if appointment.status != AppointmentStatus.IN_CONSULTATION:
                raise ValidationError("A consultation must be in progress before it can be completed.")
            appointment.visited_at = timezone.now()
        elif new_status == AppointmentStatus.NO_SHOW:
            if not is_manager:
                raise PermissionDenied("Only authorized reception staff may mark an appointment as no-show.")
            if appointment.status not in (AppointmentStatus.BOOKED, AppointmentStatus.CONFIRMED):
                raise ValidationError("Only a booked appointment can be marked as no-show.")
        elif new_status == AppointmentStatus.CONFIRMED:
            if not is_manager:
                raise PermissionDenied("You are not authorized to confirm this appointment.")
            if appointment.status != AppointmentStatus.BOOKED:
                raise ValidationError("Only a booked appointment can be confirmed.")
        else:
            raise ValidationError("Invalid status transition target.")

        appointment.status = new_status
        if notes:
            appointment.notes = notes.strip()
        update_fields = ["status", "notes", "updated_at"]
        if new_status == AppointmentStatus.IN_CONSULTATION:
            update_fields.append("consultation_started_at")
        if new_status == AppointmentStatus.COMPLETED:
            update_fields.append("visited_at")
        appointment.save(update_fields=update_fields)

        ActivityAuditService.log(
            actor=actor,
            action="APPOINTMENT_STATUS_UPDATED",
            resource_type="Appointment",
            resource_id=str(appointment.id),
            summary=f"Appointment {appointment.reference_number} marked {new_status}",
            metadata={
                "booking_number": appointment.booking_number,
                "status": new_status,
                "consultation_started_at": appointment.consultation_started_at.isoformat()
                if appointment.consultation_started_at else None,
            },
        )
        if new_status == AppointmentStatus.COMPLETED:
            from apps.prescriptions.services import publish_prescription_for_completed_appointment
            publish_prescription_for_completed_appointment(appointment=appointment, actor=actor)
        return appointment

    @classmethod
    def check_in_appointment(
        cls,
        *,
        actor: User,
        appointment: Appointment,
        registration_number: str = "",
        contact_value: str = "",
    ) -> Appointment:
        """Verify a patient's identity and place them in the assigned doctor's queue."""
        is_receptionist = (
            actor.primary_role == PrimaryRole.STAFF
            and actor.staff_subtype == StaffSubtype.RECEPTIONIST
            and RBACService.has_permission(actor, "appointment.manage_all")
        )
        if not is_receptionist:
            raise PermissionDenied("You are not authorized to check in appointments.")

        supplied_registration = (registration_number or "").strip().upper()
        supplied_email = (contact_value or "").strip().casefold()
        with transaction.atomic():
            doctor = DoctorProfile.objects.select_for_update().get(pk=appointment.doctor_id)
            locked = Appointment.objects.select_for_update(of=("self",)).select_related(
                "patient__user", "doctor", "department"
            ).get(pk=appointment.pk)

            if locked.status not in (AppointmentStatus.BOOKED, AppointmentStatus.CONFIRMED):
                raise ValidationError("Only a booked appointment can be checked in.")
            if locked.patient_id:
                if locked.patient.user.is_deleted or not locked.patient.user.is_active:
                    raise ValidationError("Deleted or inactive patient accounts cannot be checked in.")
                expected_registration = (locked.patient.user.registration_number or "").strip().upper()
                verified = bool(
                    supplied_registration
                    and supplied_registration == expected_registration
                    and locked.patient.user.is_email_verified
                    and supplied_email
                    and supplied_email == (locked.patient.user.email or "").strip().casefold()
                )
            else:
                expected_email = (locked.guest_email or "").strip().lower()
                verified = bool(
                    expected_email and supplied_email == expected_email
                )
            if not verified:
                raise ValidationError("Patient identity could not be verified against the appointment contact details.")

            if locked.patient_id:
                from apps.patients.op_services import OPService
                if not OPService.status(locked.patient)["is_valid"]:
                    raise ValidationError("OP registration is expired or unpaid. Confirm the ₹150 OP payment before check-in.")

            active_queue = Appointment.objects.filter(
                doctor=doctor,
                appointment_date=locked.appointment_date,
                queue_number__isnull=False,
            )
            next_queue_number = (active_queue.aggregate(value=Max("queue_number"))["value"] or 0) + 1
            locked.status = AppointmentStatus.CHECKED_IN
            locked.checked_in_at = timezone.now()
            locked.queue_number = next_queue_number
            locked.save(update_fields=["status", "checked_in_at", "queue_number", "updated_at"])

        ActivityAuditService.log(
            actor=actor,
            action="APPOINTMENT_CHECKED_IN",
            resource_type="Appointment",
            resource_id=str(locked.id),
            summary=f"Checked in appointment {locked.reference_number}",
            metadata={
                "booking_number": locked.booking_number,
                "checked_in_at": locked.checked_in_at.isoformat(),
            },
        )
        return locked

    @staticmethod
    def flag_appointments_for_leave(leave: DoctorLeave) -> list[Appointment]:
        """Flag active booked/confirmed appointments impacted by an approved doctor leave."""
        qs = (
            Appointment.objects.select_for_update(of=("self",))
            .select_related("patient__user", "doctor__user", "department")
            .filter(
                doctor=leave.doctor,
                appointment_date__gte=leave.start_date,
                appointment_date__lte=leave.end_date,
                status__in=ACTIVE_BOOKED_STATUSES,
            )
        )
        affected = list(qs)
        if affected:
            Appointment.objects.filter(id__in=[item.id for item in affected]).update(
                status=AppointmentStatus.AFFECTED_BY_LEAVE,
                affected_by_leave=leave,
            )
            for item in affected:
                item.status = AppointmentStatus.AFFECTED_BY_LEAVE
                item.affected_by_leave = leave
        return affected
