"""Core Hybrid RBAC service enforcing catalogue rules, anti-escalation, and live resolution."""
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from rest_framework.exceptions import PermissionDenied

from apps.rbac.catalog import CATALOG_BY_CODE, DEFAULT_ROLE_PERMISSIONS, PERMISSION_CATALOG
from apps.rbac.models import AuditAction, CustomRole, Permission, PermissionAuditLog, RolePermissionAssignment
from apps.users.models import PrimaryRole, StaffSubtype, User

RBAC_CACHE_VERSION_KEY = "rbac:cache_version"
RBAC_CACHE_TTL_SECONDS = 300


class RBACService:
    """Centralized service for Hybrid RBAC synchronization, resolution, and governance."""

    @staticmethod
    def _get_cache_version() -> int:
        version = cache.get(RBAC_CACHE_VERSION_KEY)
        if version is None:
            cache.set(RBAC_CACHE_VERSION_KEY, 1, timeout=None)
            return 1
        return int(version)

    @classmethod
    def invalidate_cache(cls) -> None:
        """Immediately invalidate cached role permission sets across requests."""
        try:
            cache.incr(RBAC_CACHE_VERSION_KEY)
        except ValueError:
            cache.set(RBAC_CACHE_VERSION_KEY, 2, timeout=None)

    @classmethod
    def sync_catalogue(cls) -> dict[str, int]:
        """Synchronize the developer-defined permission catalogue into the database."""
        active_codes = set()
        created_count = 0
        updated_count = 0

        with transaction.atomic():
            for item in PERMISSION_CATALOG:
                active_codes.add(item.code)
                _, created = Permission.objects.update_or_create(
                    code=item.code,
                    defaults={
                        "name": item.name,
                        "description": item.description,
                        "module": item.module,
                        "is_active": True,
                    },
                )
                if created:
                    created_count += 1
                else:
                    updated_count += 1

            deactivated_count = Permission.objects.exclude(code__in=active_codes).filter(is_active=True).update(
                is_active=False
            )

        cls.invalidate_cache()
        return {
            "created": created_count,
            "updated": updated_count,
            "deactivated": deactivated_count,
        }

    @classmethod
    def seed_default_assignments(cls, actor: User | None = None) -> int:
        """Idempotently populate baseline role/subtype permission assignments."""
        cls.sync_catalogue()
        added = 0
        with transaction.atomic():
            for (primary_role, staff_subtype), codes in DEFAULT_ROLE_PERMISSIONS.items():
                for code in codes:
                    perm = Permission.objects.get(code=code, is_active=True)
                    _, created = RolePermissionAssignment.objects.get_or_create(
                        primary_role=primary_role,
                        staff_subtype=staff_subtype,
                        permission=perm,
                        defaults={"assigned_by": actor},
                    )
                    if created:
                        added += 1
        cls.invalidate_cache()
        return added

    @classmethod
    def get_effective_permissions(cls, user: User | None) -> frozenset[str]:
        """Resolve live permissions for a user directly from DB/invalidated cache."""
        if not user or not user.is_authenticated or not user.is_active:
            return frozenset()

        if user.is_superuser:
            return frozenset(item.code for item in PERMISSION_CATALOG)

        version = cls._get_cache_version()
        custom_role_id = getattr(user, "custom_role_id", None)
        cache_key = f"rbac:perms:v{version}:{user.primary_role}:{user.staff_subtype}:{custom_role_id}"
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        role_filter = Q(primary_role=user.primary_role, staff_subtype=StaffSubtype.NONE)
        if user.primary_role == PrimaryRole.STAFF and user.staff_subtype != StaffSubtype.NONE:
            role_filter |= Q(primary_role=PrimaryRole.STAFF, staff_subtype=user.staff_subtype)

        codes = frozenset(
            RolePermissionAssignment.objects.filter(role_filter, permission__is_active=True)
            .values_list("permission_id", flat=True)
            .distinct()
        )
        if user.primary_role == PrimaryRole.STAFF and custom_role_id:
            custom_role = CustomRole.objects.filter(pk=custom_role_id, is_active=True).first()
            if custom_role:
                codes = codes | frozenset(
                    custom_role.permissions.filter(is_active=True).values_list("code", flat=True)
                )
        cache.set(cache_key, codes, timeout=RBAC_CACHE_TTL_SECONDS)
        return codes

    @classmethod
    def has_permission(cls, user: User | None, permission_code: str) -> bool:
        """Return True if the user currently holds the requested permission code."""
        if permission_code not in CATALOG_BY_CODE:
            return False
        return permission_code in cls.get_effective_permissions(user)

    @staticmethod
    def _record_audit(
        *,
        actor: User | None,
        action: str,
        target_primary_role: str,
        target_staff_subtype: str,
        permission_code: str,
        reason: str = "",
        ip_address: str | None = None,
    ) -> PermissionAuditLog:
        return PermissionAuditLog.objects.create(
            actor=actor,
            actor_email=actor.email if actor else "system",
            action=action,
            target_primary_role=target_primary_role,
            target_staff_subtype=target_staff_subtype,
            permission_code=permission_code,
            reason=reason[:255],
            ip_address=ip_address,
        )

    @classmethod
    def _validate_mutation(
        cls,
        *,
        actor: User,
        required_actor_perm: str,
        target_primary_role: str,
        target_staff_subtype: str,
        permission_code: str,
        reason: str,
        ip_address: str | None,
    ) -> Permission:
        if not actor or not actor.is_authenticated or not actor.is_active:
            raise PermissionDenied("Authentication is required.")

        if target_primary_role not in PrimaryRole.values:
            raise ValidationError("Invalid target primary role.")
        if target_staff_subtype not in StaffSubtype.values:
            raise ValidationError("Invalid target staff subtype.")
        if target_primary_role != PrimaryRole.STAFF and target_staff_subtype != StaffSubtype.NONE:
            raise ValidationError("Non-STAFF roles cannot specify a staff subtype.")

        definition = CATALOG_BY_CODE.get(permission_code)
        if not definition:
            raise ValidationError(f"Permission '{permission_code}' is not in the developer catalogue.")
        if not definition.is_target_allowed(target_primary_role, target_staff_subtype):
            raise ValidationError(
                f"Permission '{permission_code}' cannot be assigned to {target_primary_role}:{target_staff_subtype}."
            )

        # Authorization & anti-escalation checks
        if not cls.has_permission(actor, required_actor_perm):
            cls._record_audit(
                actor=actor,
                action=AuditAction.DENIED_ATTEMPT,
                target_primary_role=target_primary_role,
                target_staff_subtype=target_staff_subtype,
                permission_code=permission_code,
                reason=f"Missing {required_actor_perm}",
                ip_address=ip_address,
            )
            raise PermissionDenied("You do not have permission to manage role assignments.")

        if not actor.is_superuser:
            if target_primary_role == actor.primary_role:
                cls._record_audit(
                    actor=actor,
                    action=AuditAction.DENIED_ATTEMPT,
                    target_primary_role=target_primary_role,
                    target_staff_subtype=target_staff_subtype,
                    permission_code=permission_code,
                    reason="Blocked self-role permission modification",
                    ip_address=ip_address,
                )
                raise PermissionDenied("Administrators cannot modify permissions for their own primary role.")

            actor_perms = cls.get_effective_permissions(actor)
            if permission_code not in actor_perms:
                cls._record_audit(
                    actor=actor,
                    action=AuditAction.DENIED_ATTEMPT,
                    target_primary_role=target_primary_role,
                    target_staff_subtype=target_staff_subtype,
                    permission_code=permission_code,
                    reason="Blocked privilege escalation beyond actor authority",
                    ip_address=ip_address,
                )
                raise PermissionDenied("You cannot grant or revoke a permission beyond your own authority.")

        permission_obj, _ = Permission.objects.get_or_create(
            code=definition.code,
            defaults={
                "name": definition.name,
                "description": definition.description,
                "module": definition.module,
                "is_active": True,
            },
        )
        if not permission_obj.is_active:
            raise ValidationError(f"Permission '{permission_code}' is inactive.")
        return permission_obj

    @classmethod
    def assign_permission(
        cls,
        *,
        actor: User,
        target_primary_role: str,
        target_staff_subtype: str,
        permission_code: str,
        reason: str = "",
        ip_address: str | None = None,
    ) -> tuple[RolePermissionAssignment, bool]:
        """Assign an approved catalogue permission to a role or staff subtype."""
        permission_obj = cls._validate_mutation(
            actor=actor,
            required_actor_perm="rbac.assign_permission",
            target_primary_role=target_primary_role,
            target_staff_subtype=target_staff_subtype,
            permission_code=permission_code,
            reason=reason,
            ip_address=ip_address,
        )

        with transaction.atomic():
            assignment, created = RolePermissionAssignment.objects.get_or_create(
                primary_role=target_primary_role,
                staff_subtype=target_staff_subtype,
                permission=permission_obj,
                defaults={"assigned_by": actor},
            )
            if created:
                cls._record_audit(
                    actor=actor,
                    action=AuditAction.GRANT,
                    target_primary_role=target_primary_role,
                    target_staff_subtype=target_staff_subtype,
                    permission_code=permission_code,
                    reason=reason,
                    ip_address=ip_address,
                )
        if created:
            cls.invalidate_cache()
        return assignment, created

    @classmethod
    def revoke_permission(
        cls,
        *,
        actor: User,
        target_primary_role: str,
        target_staff_subtype: str,
        permission_code: str,
        reason: str = "",
        ip_address: str | None = None,
    ) -> bool:
        """Revoke an existing permission assignment from a role or staff subtype."""
        permission_obj = cls._validate_mutation(
            actor=actor,
            required_actor_perm="rbac.revoke_permission",
            target_primary_role=target_primary_role,
            target_staff_subtype=target_staff_subtype,
            permission_code=permission_code,
            reason=reason,
            ip_address=ip_address,
        )

        with transaction.atomic():
            deleted_count, _ = RolePermissionAssignment.objects.filter(
                primary_role=target_primary_role,
                staff_subtype=target_staff_subtype,
                permission=permission_obj,
            ).delete()
            if deleted_count:
                cls._record_audit(
                    actor=actor,
                    action=AuditAction.REVOKE,
                    target_primary_role=target_primary_role,
                    target_staff_subtype=target_staff_subtype,
                    permission_code=permission_code,
                    reason=reason,
                    ip_address=ip_address,
                )
        if deleted_count:
            cls.invalidate_cache()
        return bool(deleted_count)
