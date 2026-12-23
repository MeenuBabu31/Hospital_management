"""URL routes for Hybrid RBAC administration."""
from django.urls import path

from apps.rbac.views import (
    GrantPermissionView,
    PermissionAuditLogListView,
    PermissionCatalogListView,
    RevokePermissionView,
    RoleAssignmentListView,
    CustomRoleDetailView,
    CustomRoleListCreateView,
)

app_name = "rbac"

urlpatterns = [
    path("roles/", CustomRoleListCreateView.as_view(), name="roles"),
    path("roles/<uuid:pk>/", CustomRoleDetailView.as_view(), name="role-detail"),
    path("catalog/", PermissionCatalogListView.as_view(), name="catalog"),
    path("assignments/", RoleAssignmentListView.as_view(), name="assignments"),
    path("assignments/grant/", GrantPermissionView.as_view(), name="grant"),
    path("assignments/revoke/", RevokePermissionView.as_view(), name="revoke"),
    path("audit-logs/", PermissionAuditLogListView.as_view(), name="audit-logs"),
]
