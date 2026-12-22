"""Services for creating staff accounts and assigning/updating tasks."""
import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction

from apps.audit.services import ActivityAuditService
from apps.staff.models import StaffProfile
from apps.users.models import PrimaryRole, StaffSubtype, User

logger = logging.getLogger(__name__)

STAFF_DUTIES = {
    StaffSubtype.NURSE: "Support patient care, monitor patient needs, and assist clinicians as assigned.",
    StaffSubtype.LAB_TECH: "Collect, prepare, and process laboratory samples; maintain testing equipment and records.",
    StaffSubtype.PHARMACIST: "Review, prepare, and dispense medicines in line with hospital procedures.",
    StaffSubtype.RECEPTIONIST: "Welcome patients, manage appointments and check-in, and direct visitors.",
    StaffSubtype.CLEANING: "Maintain assigned hospital areas in a clean and hygienic condition.",
    StaffSubtype.MAINTENANCE: "Inspect and maintain hospital facilities and equipment; report hazards.",
    StaffSubtype.SECURITY: "Support site safety, monitor access, and respond to security incidents.",
    StaffSubtype.OTHER: "Carry out the duties assigned by hospital administration for this position.",
}


def _send_staff_welcome_email(*, email: str, full_name: str, subtype: str, department_name: str, duties: str) -> None:
    try:
        label = StaffSubtype(subtype).label
        body = (
            f"Hello {full_name},\n\nWelcome to MediCare. Your hospital staff account has been created.\n\n"
            f"Assigned position: {label}\nDepartment: {department_name or 'Not assigned'}\n\n"
            f"Assigned duties and responsibilities:\n{duties}\n\n"
            "Next steps: sign in using the registered email address and the password provided to you by hospital administration. "
            "You can then review your staff dashboard and assigned tasks. For account access help, contact hospital administration.\n\n"
            "MediCare Hospital Administration"
        )
        send_mail("Welcome to MediCare", body, settings.DEFAULT_FROM_EMAIL, [email], fail_silently=False)
    except Exception as exc:
        logger.error("Staff welcome email delivery failed (error_type=%s).", type(exc).__name__)


class StaffAccountService:
    """Admin service for staff account provisioning and deactivation."""

    @staticmethod
    def create_staff_account(
        *,
        actor: User,
        email: str,
        password: str,
        full_name: str,
        phone: str = "",
        staff_subtype: str,
        employee_code: str,
        department=None,
        shift: str = "DAY",
        notes: str = "",
        duties_description: str = "",
    ) -> StaffProfile:
        if staff_subtype == StaffSubtype.NONE:
            raise ValueError("Staff accounts require a valid staff subtype.")

        with transaction.atomic():
            user = User.objects.create_user(
                email=email,
                password=password,
                full_name=full_name.strip(),
                phone=phone.strip(),
                primary_role=PrimaryRole.STAFF,
                staff_subtype=staff_subtype,
                is_email_verified=True,
                is_active=True,
            )
            profile = StaffProfile.objects.create(
                user=user,
                employee_code=employee_code.strip().upper(),
                department=department,
                shift=shift.strip(),
                notes=notes.strip(),
                duties_description=duties_description.strip() or STAFF_DUTIES[staff_subtype],
            )
            transaction.on_commit(lambda: _send_staff_welcome_email(
                email=user.email,
                full_name=user.full_name,
                subtype=user.staff_subtype,
                department_name=department.name if department else "",
                duties=profile.duties_description,
            ))
        ActivityAuditService.log(
            actor=actor,
            action="STAFF_CREATED",
            resource_type="StaffProfile",
            resource_id=str(profile.id),
            summary=f"Created staff account {user.full_name} ({staff_subtype})",
        )
        return profile

    @staticmethod
    def deactivate_staff(*, actor: User, staff_profile: StaffProfile) -> StaffProfile:
        with transaction.atomic():
            staff_profile.is_active = False
            staff_profile.save(update_fields=["is_active", "updated_at"])
            staff_profile.user.is_active = False
            staff_profile.user.token_version += 1
            staff_profile.user.save(update_fields=["is_active", "token_version", "updated_at"])
        ActivityAuditService.log(
            actor=actor,
            action="STAFF_DEACTIVATED",
            resource_type="StaffProfile",
            resource_id=str(staff_profile.id),
            summary=f"Deactivated staff account {staff_profile.user.email}",
        )
        return staff_profile
