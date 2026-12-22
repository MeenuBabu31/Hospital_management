"""API views for reviewing system activity logs."""
from rest_framework import generics

from apps.audit.models import ActivityLog
from apps.audit.serializers import ActivityLogSerializer
from apps.rbac.permissions import require_permission


class ActivityLogListView(generics.ListAPIView):
    """List important hospital system activity records."""

    permission_classes = [require_permission("audit.view_activity")]
    serializer_class = ActivityLogSerializer
    queryset = ActivityLog.objects.all()
    filterset_fields = ["action", "resource_type"]
    search_fields = ["actor_email", "action", "summary", "resource_id"]
