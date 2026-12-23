"""Admin-only services for user account management."""
import logging
import secrets

from django.conf import settings
from django.core.mail import send_mail
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.services import ActivityAuditService
from apps.users.models import PrimaryRole, StaffSubtype, User

logger = logging.getLogger(__name__)


class UserAdminService:
    """Secure account lifecycle operations for authorized administrators."""

    @staticmethod
    def _log(actor, action: str, *, target_id, email: str, summary: str, metadata: dict | None = None, ip_address=None):
        ActivityAuditService.log(
            actor=actor,
            action=action,
            resource_type="User",
            resource_id=str(target_id),
            summary=summary,
            metadata={"email": email, **(metadata or {})},
            ip_address=ip_address,
        )

    @staticmethod
    def _sync_profile_status(user: User, is_active: bool) -> None:
        if user.primary_role == PrimaryRole.STAFF and hasattr(user, "staff_profile"):
            profile = user.staff_profile
            profile.is_active = is_active
            profile.save(update_fields=["is_active", "updated_at"])
        if user.primary_role == PrimaryRole.DOCTOR and hasattr(user, "doctor_profile"):
            profile = user.doctor_profile
            profile.is_available = is_active
            profile.save(update_fields=["is_available", "updated_at"])

    @staticmethod
    def _ensure_staff_profile(user: User) -> tuple[bool, object | None]:
        if user.primary_role != PrimaryRole.STAFF or hasattr(user, "staff_profile"):
            return False, getattr(user, "staff_profile", None)
        from apps.staff.models import StaffProfile
        from apps.staff.services import STAFF_DUTIES

        duties = STAFF_DUTIES.get(user.staff_subtype, "")
        for _ in range(20):
            code = "EMP-" + "".join(secrets.choice("0123456789ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(8))
            if not StaffProfile.objects.filter(employee_code__iexact=code).exists():
                profile = StaffProfile.objects.create(
                    user=user,
                    employee_code=code,
                    duties_description=duties,
                )
                return True, profile
        raise ValidationError("Unable to generate a unique staff employee code.")

    @staticmethod
    def _ensure_not_last_active_admin(user: User) -> None:
        if user.primary_role != PrimaryRole.ADMIN or not user.is_active:
            return
        remaining = User.objects.filter(
            primary_role=PrimaryRole.ADMIN,
            is_active=True,
            is_deleted=False,
        ).exclude(pk=user.pk)
        if not remaining.exists():
            raise ValidationError("At least one active administrator account must remain.")

    @staticmethod
    def _send_deleted_account_notice(email: str) -> None:
        """Notify the account holder without including credentials or medical data."""
        try:
            send_mail(
                subject="Your MediCare Account Has Been Deleted",
                message=(
                    "Your MediCare account has been deleted by the hospital administrator.\n\n"
                    "This account can no longer be used to log in. Historical hospital records may be "
                    "retained according to hospital record-retention requirements.\n\n"
                    "Please contact the hospital administration for assistance."
                ),
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[email],
                fail_silently=False,
            )
        except Exception as exc:
            # Avoid logging the email address, message body, or SMTP exception text.
            logger.warning("Deleted-account email delivery failed (error_type=%s).", type(exc).__name__)

    @staticmethod
    def _remove_profile_picture(storage, name: str) -> None:
        try:
            storage.delete(name)
        except Exception as exc:
            logger.warning("Deleted-account profile image cleanup failed (error_type=%s).", type(exc).__name__)

    @classmethod
    def create_user(
        cls,
        *,
        actor: User,
        serializer_data: dict,
        ip_address: str | None = None,
    ) -> User:
        password = serializer_data.pop("password")
        with transaction.atomic():
            user = User.objects.create_user(
                email=serializer_data["email"],
                password=password,
                full_name=serializer_data["full_name"],
                phone=serializer_data.get("phone", ""),
                primary_role=serializer_data.get("primary_role", PrimaryRole.PATIENT),
                staff_subtype=serializer_data.get("staff_subtype", StaffSubtype.NONE),
                is_active=serializer_data.get("is_active", True),
                is_email_verified=serializer_data.get("is_email_verified", True),
            )
            if not user.is_active:
                user.token_version += 1
                user.save(update_fields=["token_version", "updated_at"])
            created_profile, staff_profile = cls._ensure_staff_profile(user)
            if created_profile and staff_profile is not None and user.staff_subtype != StaffSubtype.NONE:
                from apps.staff.services import _send_staff_welcome_email

                transaction.on_commit(lambda email=user.email, full_name=user.full_name, subtype=user.staff_subtype, duties=staff_profile.duties_description: _send_staff_welcome_email(
                    email=email,
                    full_name=full_name,
                    subtype=subtype,
                    department_name="",
                    duties=duties,
                ))

        cls._log(
            actor,
            "USER_CREATED",
            target_id=user.id,
            email=user.email,
            summary=f"Created {user.primary_role} account {user.full_name} ({user.email})",
            metadata={"primary_role": user.primary_role, "staff_subtype": user.staff_subtype},
            ip_address=ip_address,
        )
        return user

    @classmethod
    def update_user(
        cls,
        *,
        actor: User,
        user: User,
        changes: dict,
        ip_address: str | None = None,
    ) -> User:
        changes = dict(changes)
        password = changes.pop("password", None)
        requested_active = changes.pop("is_active", None)

        if user.pk == actor.pk and "primary_role" in changes and changes["primary_role"] != user.primary_role:
            raise ValidationError("Administrators cannot change their own primary role.")
        if user.pk == actor.pk and "staff_subtype" in changes and changes["staff_subtype"] != user.staff_subtype:
            raise ValidationError("Administrators cannot change their own staff subtype.")
        if requested_active is False and user.pk == actor.pk:
            raise ValidationError("You cannot deactivate your own account.")
        if requested_active is False:
            cls._ensure_not_last_active_admin(user)

        old_primary_role = user.primary_role
        status_changed = requested_active is not None and requested_active != user.is_active

        with transaction.atomic():
            for field in ("email", "full_name", "phone", "primary_role", "staff_subtype", "custom_role"):
                if field in changes:
                    setattr(user, field, changes[field])

            if user.primary_role != PrimaryRole.STAFF:
                user.custom_role = None

            if user.primary_role != PrimaryRole.PATIENT:
                user.registration_number = None
            elif old_primary_role != PrimaryRole.PATIENT and not user.registration_number:
                user.registration_number = User.objects.next_unique_registration_number()

            if requested_active is not None:
                user.is_active = requested_active

            if password:
                user.set_password(password)
                user.token_version += 1
            if status_changed:
                if not user.is_active:
                    user.token_version += 1
                elif password is None:
                    # Ensure any session issued while the account was inactive stays invalid.
                    user.token_version += 1

            user.full_clean()
            user.save()

            if status_changed:
                cls._sync_profile_status(user, user.is_active)
            if user.primary_role == PrimaryRole.STAFF:
                created_profile, staff_profile = cls._ensure_staff_profile(user)
                if created_profile and staff_profile is not None and user.staff_subtype != StaffSubtype.NONE:
                    from apps.staff.services import _send_staff_welcome_email

                    transaction.on_commit(lambda email=user.email, full_name=user.full_name, subtype=user.staff_subtype, duties=staff_profile.duties_description: _send_staff_welcome_email(
                        email=email,
                        full_name=full_name,
                        subtype=subtype,
                        department_name="",
                        duties=duties,
                    ))

        if status_changed:
            action = "USER_ACTIVATED" if user.is_active else "USER_DEACTIVATED"
        elif password:
            action = "USER_PASSWORD_RESET"
        else:
            action = "USER_UPDATED"
        cls._log(
            actor,
            action,
            target_id=user.id,
            email=user.email,
            summary=f"{action.replace('_', ' ').title()} for {user.email}",
            metadata={"primary_role": user.primary_role, "staff_subtype": user.staff_subtype},
            ip_address=ip_address,
        )
        return user

    @classmethod
    def deactivate_user(
        cls,
        *,
        actor: User,
        user: User,
        ip_address: str | None = None,
    ) -> User:
        if user.pk == actor.pk:
            raise ValidationError("You cannot deactivate your own account.")
        cls._ensure_not_last_active_admin(user)

        with transaction.atomic():
            user.is_active = False
            user.token_version += 1
            user.save(update_fields=["is_active", "token_version", "updated_at"])
            cls._sync_profile_status(user, False)

        cls._log(
            actor,
            "USER_DEACTIVATED",
            target_id=user.id,
            email=user.email,
            summary=f"Deactivated user account {user.email}",
            ip_address=ip_address,
        )
        return user

    @classmethod
    def activate_user(
        cls,
        *,
        actor: User,
        user: User,
        ip_address: str | None = None,
    ) -> User:
        with transaction.atomic():
            user.is_active = True
            # Bump version so tokens from before deactivation can never be reused.
            user.token_version += 1
            user.save(update_fields=["is_active", "token_version", "updated_at"])
            cls._sync_profile_status(user, True)

        cls._log(
            actor,
            "USER_ACTIVATED",
            target_id=user.id,
            email=user.email,
            summary=f"Reactivated user account {user.email}",
            ip_address=ip_address,
        )
        return user

    @classmethod
    def delete_user(
        cls,
        *,
        actor: User,
        user: User,
        ip_address: str | None = None,
    ) -> None:
        from apps.rbac.services import RBACService

        with transaction.atomic():
            if actor.primary_role != PrimaryRole.ADMIN or not RBACService.has_permission(actor, "user.manage"):
                raise ValidationError("An active ADMIN with user.manage permission is required to delete accounts.")

            # Lock active admins in a stable order before locking the target. This
            # serializes deletions and prevents concurrent admin deletes from both
            # passing the last-active-admin check.
            list(User.objects.select_for_update().filter(
                primary_role=PrimaryRole.ADMIN, is_active=True, is_deleted=False,
            ).order_by("pk").values_list("pk", flat=True))
            user = User.objects.select_for_update().get(pk=user.pk)
            if user.pk == actor.pk:
                raise ValidationError("You cannot delete your own account.")
            if user.is_superuser:
                raise ValidationError("Superuser accounts cannot be deleted.")
            if user.is_deleted:
                raise ValidationError("This account has already been deleted.")
            cls._ensure_not_last_active_admin(user)

            target_id = user.id
            email = user.email
            role = user.primary_role
            subtype = user.staff_subtype
            profile_picture_name = user.profile_picture.name if user.profile_picture else None
            profile_picture_storage = user.profile_picture.storage if user.profile_picture else None

            # Keep the identity row and profile relations as historical anchors.
            # Scrub contact/login identifiers, preserve the minimum name and role
            # needed by appointments, prescriptions, pharmacy, staff, and audit views.
            user.is_active = False
            user.is_deleted = True
            user.deleted_at = timezone.now()
            user.is_email_verified = False
            user.token_version += 1
            user.set_unusable_password()
            user.email = f"deleted+{user.pk}@accounts.invalid"
            user.phone = ""
            user.profile_picture = None
            user.save(update_fields=[
                "is_active", "is_deleted", "deleted_at", "is_email_verified",
                "token_version", "password", "email", "phone", "profile_picture", "updated_at",
            ])
            cls._sync_profile_status(user, False)

            # Retain the administrator actor and target UUID without copying the
            # removed account's email into another long-lived record.
            ActivityAuditService.log(
                actor=actor,
                action="USER_DELETED",
                resource_type="User",
                resource_id=str(target_id),
                summary=f"Removed access for {role} account; historical records retained",
                metadata={"primary_role": role, "staff_subtype": subtype},
                ip_address=ip_address,
            )
            # on_commit guarantees no notification for rolled-back deletions. The
            # email address exists only in this callback and is not stored again.
            transaction.on_commit(lambda: cls._send_deleted_account_notice(email))
            if profile_picture_name:
                transaction.on_commit(
                    lambda storage=profile_picture_storage, name=profile_picture_name:
                        cls._remove_profile_picture(storage, name)
                )
