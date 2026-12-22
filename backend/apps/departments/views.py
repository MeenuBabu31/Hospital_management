"""Views for hospital department CRUD and public catalog."""
from rest_framework import viewsets
from rest_framework.permissions import AllowAny
from drf_spectacular.utils import extend_schema, extend_schema_view

from apps.audit.services import ActivityAuditService
from apps.departments.models import Department
from apps.departments.serializers import DepartmentSerializer
from apps.rbac.permissions import HasPermissionCode
from apps.rbac.services import RBACService
from apps.schema_serializers import DetailResponseSerializer


@extend_schema_view(
    create=extend_schema(request=DepartmentSerializer, responses={201: DepartmentSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer}, description="Requires department.manage."),
    update=extend_schema(request=DepartmentSerializer, responses={200: DepartmentSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer}, description="Requires department.manage."),
    partial_update=extend_schema(request=DepartmentSerializer, responses={200: DepartmentSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer}, description="Requires department.manage."),
    destroy=extend_schema(responses={204: None, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer}, description="Requires department.manage; deactivates the department."),
)
class DepartmentViewSet(viewsets.ModelViewSet):
    """Manage or browse hospital departments subject to Hybrid RBAC."""

    serializer_class = DepartmentSerializer
    permission_classes = [HasPermissionCode]
    permission_map = {
        "list": "department.view",
        "retrieve": "department.view",
        "create": "department.manage",
        "update": "department.manage",
        "partial_update": "department.manage",
        "destroy": "department.manage",
    }
    filterset_fields = ["is_active"]
    search_fields = ["name", "code", "description"]

    def get_queryset(self):
        qs = Department.objects.all()
        if not RBACService.has_permission(self.request.user, "department.manage"):
            qs = qs.filter(is_active=True)
        return qs

    def perform_create(self, serializer):
        dept = serializer.save()
        ActivityAuditService.log(
            actor=self.request.user,
            action="DEPARTMENT_CREATED",
            resource_type="Department",
            resource_id=str(dept.id),
            summary=f"Created department {dept.name} ({dept.code})",
        )

    def perform_update(self, serializer):
        dept = serializer.save()
        ActivityAuditService.log(
            actor=self.request.user,
            action="DEPARTMENT_UPDATED",
            resource_type="Department",
            resource_id=str(dept.id),
            summary=f"Updated department {dept.name} ({dept.code})",
        )

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])
        ActivityAuditService.log(
            actor=self.request.user,
            action="DEPARTMENT_DEACTIVATED",
            resource_type="Department",
            resource_id=str(instance.id),
            summary=f"Deactivated department {instance.name} ({instance.code})",
        )


class PublicDepartmentListView(viewsets.ReadOnlyModelViewSet):
    """Public read-only list of active hospital departments for portals and info views."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = DepartmentSerializer
    queryset = Department.objects.filter(is_active=True)
    search_fields = ["name", "code", "description"]
