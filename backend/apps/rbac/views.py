"""API views for managing and inspecting Hybrid RBAC."""
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Count
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import serializers
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer

from apps.rbac.catalog import CATALOG_BY_CODE
from apps.rbac.models import CustomRole, PermissionAuditLog, RolePermissionAssignment
from apps.rbac.permissions import require_permission
from apps.rbac.serializers import (
    PermissionAuditLogSerializer,
    PermissionCatalogSerializer,
    PermissionMutationSerializer,
    RolePermissionAssignmentSerializer,
    CustomRoleSerializer,
)
from apps.rbac.services import RBACService
from apps.users.models import PrimaryRole, User
from apps.audit.services import ActivityAuditService
from apps.schema_serializers import DetailResponseSerializer


def _get_client_ip(request) -> str | None:
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


class PermissionCatalogListView(APIView):
    """List the read-only developer-defined permission catalogue."""

    permission_classes = [require_permission("rbac.view_catalog")]

    @extend_schema(
        parameters=[OpenApiParameter("module", str, required=False, description="Filter permissions by module code.")],
        responses={200: inline_serializer(name="PermissionCatalogResponse", fields={"count": serializers.IntegerField(), "results": PermissionCatalogSerializer(many=True)}), 401: DetailResponseSerializer, 403: DetailResponseSerializer},
        summary="List permission catalogue", description="Requires the rbac.view_catalog permission.",
    )

    def get(self, request):
        module = request.query_params.get("module")
        data = PermissionCatalogSerializer.serialize_catalog(module=module)
        return Response({"count": len(data), "results": data}, status=status.HTTP_200_OK)


class RoleAssignmentListView(generics.ListAPIView):
    """List permission assignments filtered by role, subtype, or module."""

    permission_classes = [require_permission("rbac.view_assignments")]
    serializer_class = RolePermissionAssignmentSerializer
    queryset = RolePermissionAssignment.objects.select_related("permission", "assigned_by").all()
    filterset_fields = ["primary_role", "staff_subtype", "permission__module"]
    search_fields = ["permission__code", "permission__name"]


class GrantPermissionView(APIView):
    """Assign an approved catalogue permission to a role or staff subtype."""

    permission_classes = [require_permission("rbac.assign_permission")]

    @extend_schema(
        request=PermissionMutationSerializer,
        responses={200: inline_serializer(name="PermissionGrantExistingResponse", fields={"created": serializers.BooleanField(), "assignment": RolePermissionAssignmentSerializer()}), 201: inline_serializer(name="PermissionGrantResponse", fields={"created": serializers.BooleanField(), "assignment": RolePermissionAssignmentSerializer()}), 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer},
        summary="Grant a permission", description="Requires rbac.assign_permission; Hybrid RBAC anti-escalation rules apply.",
    )

    def post(self, request):
        serializer = PermissionMutationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            assignment, created = RBACService.assign_permission(
                actor=request.user,
                target_primary_role=data["primary_role"],
                target_staff_subtype=data["staff_subtype"],
                permission_code=data["permission_code"],
                reason=data["reason"],
                ip_address=_get_client_ip(request),
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "created": created,
                "assignment": RolePermissionAssignmentSerializer(assignment).data,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class RevokePermissionView(APIView):
    """Revoke an assigned permission from a role or staff subtype."""

    permission_classes = [require_permission("rbac.revoke_permission")]

    @extend_schema(
        request=PermissionMutationSerializer,
        responses={200: inline_serializer(name="PermissionRevokeResponse", fields={"revoked": serializers.BooleanField()}), 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer},
        summary="Revoke a permission", description="Requires rbac.revoke_permission; Hybrid RBAC anti-escalation rules apply.",
    )

    def post(self, request):
        serializer = PermissionMutationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            revoked = RBACService.revoke_permission(
                actor=request.user,
                target_primary_role=data["primary_role"],
                target_staff_subtype=data["staff_subtype"],
                permission_code=data["permission_code"],
                reason=data["reason"],
                ip_address=_get_client_ip(request),
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)

        if not revoked:
            return Response(
                {"detail": "Permission assignment was not present for the specified role."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response({"revoked": True}, status=status.HTTP_200_OK)


class PermissionAuditLogListView(generics.ListAPIView):
    """List immutable RBAC permission-change audit logs."""

    permission_classes = [require_permission("rbac.view_audit_logs")]
    serializer_class = PermissionAuditLogSerializer
    queryset = PermissionAuditLog.objects.select_related("actor").all()
    filterset_fields = ["action", "target_primary_role", "target_staff_subtype", "permission_code"]
    search_fields = ["actor_email", "permission_code", "reason"]


class CustomRoleListCreateView(APIView):
    permission_classes = [require_permission("rbac.view_assignments")]

    def get(self, request):
        system_roles = []
        for role, label in PrimaryRole.choices:
            assignments = RolePermissionAssignment.objects.filter(
                primary_role=role, permission__is_active=True,
            ).select_related("permission")
            if role != PrimaryRole.STAFF:
                assignments = assignments.filter(staff_subtype="NONE")
            system_roles.append({
                "id": f"system-{role.lower()}", "name": label, "description": "Protected system role",
                "is_active": True, "is_system": True,
                "user_count": User.objects.filter(primary_role=role, is_deleted=False).count(),
                "permissions": [a.permission.code for a in assignments],
                "assigned_users": list(User.objects.filter(primary_role=role, is_deleted=False).values("id", "full_name", "email")[:100]),
            })
        custom = CustomRole.objects.annotate(user_count=Count("users", distinct=True)).prefetch_related("permissions", "users")
        return Response({"count": len(system_roles) + custom.count(), "results": system_roles + list(CustomRoleSerializer(custom, many=True).data)})

    def post(self, request):
        if not RBACService.has_permission(request.user, "rbac.assign_permission"):
            return Response({"detail": "You are not authorized to create roles."}, status=status.HTTP_403_FORBIDDEN)
        serializer = CustomRoleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        permissions = serializer.validated_data.get("permissions", [])
        error = self._validate_permissions(request.user, permissions)
        if error:
            return Response({"detail": error}, status=status.HTTP_400_BAD_REQUEST)
        role = serializer.save(created_by=request.user)
        ActivityAuditService.log(actor=request.user, action="RBAC_CUSTOM_ROLE_CREATED", resource_type="CustomRole", resource_id=str(role.pk), summary=f"Created custom role {role.name}")
        RBACService.invalidate_cache()
        return Response(CustomRoleSerializer(role).data, status=status.HTTP_201_CREATED)

    @staticmethod
    def _validate_permissions(actor, permissions):
        actor_permissions = RBACService.get_effective_permissions(actor)
        for permission in permissions:
            definition = CATALOG_BY_CODE.get(permission.code)
            if not definition or PrimaryRole.STAFF not in definition.allowed_roles:
                return f"Permission '{permission.code}' is not assignable to a staff custom role."
            if not actor.is_superuser and permission.code not in actor_permissions:
                return f"You cannot grant permission '{permission.code}' beyond your own authority."
        return None


class CustomRoleDetailView(APIView):
    permission_classes = [require_permission("rbac.view_assignments")]

    def get_object(self, pk):
        return CustomRole.objects.annotate(user_count=Count("users", distinct=True)).prefetch_related("permissions", "users").filter(pk=pk).first()

    def get(self, request, pk):
        role = self.get_object(pk)
        return Response(CustomRoleSerializer(role).data) if role else Response({"detail": "Role not found."}, status=status.HTTP_404_NOT_FOUND)

    def patch(self, request, pk):
        role = self.get_object(pk)
        if not role:
            return Response({"detail": "Role not found."}, status=status.HTTP_404_NOT_FOUND)
        if not RBACService.has_permission(request.user, "rbac.assign_permission"):
            return Response({"detail": "You are not authorized to manage roles."}, status=status.HTTP_403_FORBIDDEN)
        serializer = CustomRoleSerializer(role, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        permissions = serializer.validated_data.get("permissions")
        if permissions is not None:
            error = CustomRoleListCreateView._validate_permissions(request.user, permissions)
            if error:
                return Response({"detail": error}, status=status.HTTP_400_BAD_REQUEST)
        role = serializer.save()
        ActivityAuditService.log(actor=request.user, action="RBAC_CUSTOM_ROLE_UPDATED", resource_type="CustomRole", resource_id=str(role.pk), summary=f"Updated custom role {role.name}")
        RBACService.invalidate_cache()
        return Response(CustomRoleSerializer(role).data)
