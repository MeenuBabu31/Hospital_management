"""API views for viewing and acknowledging own notifications."""
from django.utils import timezone
from rest_framework import generics, status
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import OpenApiParameter, extend_schema

from apps.notifications.models import Notification
from apps.notifications.serializers import NotificationSerializer
from apps.notifications.services import NotificationService
from apps.rbac.permissions import require_permission
from apps.schema_serializers import DetailResponseSerializer, MarkedReadResponseSerializer


class NotificationListView(generics.ListAPIView):
    """Return notifications strictly belonging to the logged-in user."""

    permission_classes = [require_permission("notification.view_own")]
    serializer_class = NotificationSerializer
    filterset_fields = ["category", "is_read"]

    @extend_schema(
        parameters=[OpenApiParameter("category", str, required=False), OpenApiParameter("is_read", bool, required=False), OpenApiParameter("page", int, required=False)],
        description="Authenticated; requires notification.view_own and returns only the current user's notifications.",
    )

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return Notification.objects.none()
        return Notification.objects.filter(recipient=self.request.user)


class NotificationMarkReadView(APIView):
    """Mark one of the user's own notifications as read."""

    permission_classes = [require_permission("notification.view_own")]

    @extend_schema(request=None, responses={200: NotificationSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer}, summary="Mark notification as read", description="Authenticated; requires notification.view_own. The notification UUID must belong to the current user.")

    def post(self, request, pk):
        notification = generics.get_object_or_404(
            Notification.objects.filter(recipient=request.user),
            pk=pk,
        )
        NotificationService.mark_read(notification)
        return Response(NotificationSerializer(notification).data, status=status.HTTP_200_OK)


class NotificationMarkAllReadView(APIView):
    """Mark all unread notifications for the logged-in user as read."""

    permission_classes = [require_permission("notification.view_own")]

    @extend_schema(request=None, responses={200: MarkedReadResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer}, summary="Mark all notifications as read", description="Authenticated; requires notification.view_own.")

    def post(self, request):
        updated = Notification.objects.filter(recipient=request.user, is_read=False).update(
            is_read=True,
            read_at=timezone.now(),
        )
        return Response({"marked_read": updated}, status=status.HTTP_200_OK)
