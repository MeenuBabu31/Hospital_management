"""Django admin registrations for Hybrid RBAC models."""
from django.contrib import admin

from apps.rbac.models import Permission, PermissionAuditLog, RolePermissionAssignment


@admin.register(Permission)
class PermissionAdmin(admin.ModelAdmin):
    list_display = ["code", "name", "module", "is_active", "updated_at"]
    list_filter = ["module", "is_active"]
    search_fields = ["code", "name"]
    readonly_fields = ["code", "name", "description", "module", "is_active", "updated_at"]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(RolePermissionAssignment)
class RolePermissionAssignmentAdmin(admin.ModelAdmin):
    list_display = ["primary_role", "staff_subtype", "permission", "assigned_by", "updated_at"]
    list_filter = ["primary_role", "staff_subtype", "permission__module"]
    search_fields = ["permission__code", "assigned_by__email"]


@admin.register(PermissionAuditLog)
class PermissionAuditLogAdmin(admin.ModelAdmin):
    list_display = ["created_at", "action", "actor_email", "target_primary_role", "target_staff_subtype", "permission_code"]
    list_filter = ["action", "target_primary_role", "target_staff_subtype"]
    search_fields = ["actor_email", "permission_code", "reason"]
    readonly_fields = [
        "id",
        "actor",
        "actor_email",
        "action",
        "target_primary_role",
        "target_staff_subtype",
        "permission_code",
        "reason",
        "ip_address",
        "created_at",
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
