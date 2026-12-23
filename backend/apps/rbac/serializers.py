"""Serializers for Hybrid RBAC catalogue, assignments, and audit logs."""
from rest_framework import serializers

from apps.rbac.catalog import PERMISSION_CATALOG
from apps.rbac.models import CustomRole, Permission, PermissionAuditLog, RolePermissionAssignment
from apps.users.models import PrimaryRole, StaffSubtype


class PermissionCatalogSerializer(serializers.Serializer):
    """Read-only serializer representing developer-defined catalogue items."""

    code = serializers.CharField(read_only=True)
    name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    module = serializers.CharField(read_only=True)
    allowed_roles = serializers.ListField(child=serializers.CharField(), read_only=True)
    allowed_subtypes = serializers.ListField(child=serializers.CharField(), read_only=True)

    @classmethod
    def serialize_catalog(cls, module: str | None = None) -> list[dict]:
        items = PERMISSION_CATALOG
        if module:
            items = tuple(item for item in items if item.module == module)
        return cls(items, many=True).data


class RolePermissionAssignmentSerializer(serializers.ModelSerializer):
    """Read serializer for current role/staff-subtype permission assignments."""

    permission_code = serializers.CharField(source="permission.code", read_only=True)
    permission_name = serializers.CharField(source="permission.name", read_only=True)
    module = serializers.CharField(source="permission.module", read_only=True)
    assigned_by_email = serializers.CharField(source="assigned_by.email", read_only=True, default=None)

    class Meta:
        model = RolePermissionAssignment
        fields = [
            "id",
            "primary_role",
            "staff_subtype",
            "permission_code",
            "permission_name",
            "module",
            "assigned_by_email",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class PermissionMutationSerializer(serializers.Serializer):
    """Input payload for assigning or revoking a catalogue permission."""

    primary_role = serializers.ChoiceField(choices=PrimaryRole.choices)
    staff_subtype = serializers.ChoiceField(
        choices=StaffSubtype.choices,
        required=False,
        default=StaffSubtype.NONE,
    )
    permission_code = serializers.CharField(max_length=100)
    reason = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class PermissionAuditLogSerializer(serializers.ModelSerializer):
    """Read-only serializer for immutable RBAC audit trail records."""

    class Meta:
        model = PermissionAuditLog
        fields = [
            "id",
            "actor_email",
            "action",
            "target_primary_role",
            "target_staff_subtype",
            "permission_code",
            "reason",
            "ip_address",
            "created_at",
        ]
        read_only_fields = fields


class CustomRoleSerializer(serializers.ModelSerializer):
    permissions = serializers.SlugRelatedField(
        many=True, slug_field="code", queryset=Permission.objects.filter(is_active=True),
    )
    user_count = serializers.IntegerField(read_only=True)
    assigned_users = serializers.SerializerMethodField()
    is_system = serializers.SerializerMethodField()

    class Meta:
        model = CustomRole
        fields = ["id", "name", "description", "is_active", "is_system", "user_count", "permissions", "assigned_users", "created_at", "updated_at"]
        read_only_fields = ["id", "is_system", "user_count", "assigned_users", "created_at", "updated_at"]
        extra_kwargs = {"permissions": {"required": False}}

    def get_is_system(self, obj):
        return False

    def get_assigned_users(self, obj):
        return list(obj.users.filter(is_deleted=False).values("id", "full_name", "email"))
