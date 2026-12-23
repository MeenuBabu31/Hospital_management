"""Database models for Hybrid RBAC assignments and audit logging."""
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.users.models import PrimaryRole, StaffSubtype


class CustomRole(models.Model):
    """Administrator-managed permission bundle assignable to staff accounts."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="created_custom_roles",
    )
    permissions = models.ManyToManyField("rbac.Permission", related_name="custom_roles", blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "rbac_custom_role"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Permission(models.Model):
    """Database mirror of the developer-defined permission catalogue."""

    code = models.CharField(max_length=100, primary_key=True)
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    module = models.CharField(max_length=50, db_index=True)
    is_active = models.BooleanField(default=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "rbac_permission"
        ordering = ["module", "code"]

    def __str__(self) -> str:
        return f"{self.code} ({self.name})"


class RolePermissionAssignment(models.Model):
    """Links an approved permission to a primary role or staff subtype."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    primary_role = models.CharField(max_length=20, choices=PrimaryRole.choices, db_index=True)
    staff_subtype = models.CharField(
        max_length=20,
        choices=StaffSubtype.choices,
        default=StaffSubtype.NONE,
        db_index=True,
    )
    permission = models.ForeignKey(
        Permission,
        on_delete=models.CASCADE,
        related_name="role_assignments",
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="granted_role_permissions",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "rbac_role_permission_assignment"
        ordering = ["primary_role", "staff_subtype", "permission_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["primary_role", "staff_subtype", "permission"],
                name="rbac_unique_role_subtype_permission",
            ),
            models.CheckConstraint(
                condition=(
                    Q(primary_role=PrimaryRole.STAFF)
                    | (~Q(primary_role=PrimaryRole.STAFF) & Q(staff_subtype=StaffSubtype.NONE))
                ),
                name="rbac_valid_target_role_subtype",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if self.primary_role != PrimaryRole.STAFF and self.staff_subtype != StaffSubtype.NONE:
            raise ValidationError({"staff_subtype": "Only STAFF role assignments may specify a staff subtype."})

    def __str__(self) -> str:
        target = (
            f"{self.primary_role}:{self.staff_subtype}"
            if self.primary_role == PrimaryRole.STAFF
            else self.primary_role
        )
        return f"{target} -> {self.permission_id}"


class AuditAction(models.TextChoices):
    """Audit log actions for RBAC mutations and blocked attempts."""

    GRANT = "GRANT", "Grant Permission"
    REVOKE = "REVOKE", "Revoke Permission"
    DENIED_ATTEMPT = "DENIED_ATTEMPT", "Denied Escalation/Unauthorized Attempt"


class PermissionAuditLog(models.Model):
    """Append-only audit trail for permission assignment changes."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="rbac_audit_entries",
    )
    actor_email = models.CharField(max_length=254, blank=True)
    action = models.CharField(max_length=24, choices=AuditAction.choices, db_index=True)
    target_primary_role = models.CharField(max_length=20, choices=PrimaryRole.choices)
    target_staff_subtype = models.CharField(
        max_length=20,
        choices=StaffSubtype.choices,
        default=StaffSubtype.NONE,
    )
    permission_code = models.CharField(max_length=100, db_index=True)
    reason = models.CharField(max_length=255, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "rbac_permission_audit_log"
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError("PermissionAuditLog entries are immutable and cannot be modified.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("PermissionAuditLog entries cannot be deleted.")

    def __str__(self) -> str:
        return f"[{self.action}] {self.actor_email} -> {self.target_primary_role}:{self.target_staff_subtype} ({self.permission_code})"
