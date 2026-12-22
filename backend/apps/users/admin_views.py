"""Admin-only API views for managing MediCare user accounts."""
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema, inline_serializer

from apps.rbac.permissions import HasPermissionCode
from apps.schema_serializers import DetailResponseSerializer
from apps.users.admin_services import UserAdminService
from apps.users.models import User
from apps.users.serializers import (
    AdminUserCreateSerializer,
    AdminUserSerializer,
    AdminUserUpdateSerializer,
)


def _client_ip(request) -> str | None:
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


class AdminUserViewSet(viewsets.ModelViewSet):
    """List, create, update, activate/deactivate, and safely delete users."""

    serializer_class = AdminUserSerializer
    permission_classes = [HasPermissionCode]
    permission_map = {
        "list": "user.view",
        "retrieve": "user.view",
        "create": "user.manage",
        "update": "user.manage",
        "partial_update": "user.manage",
        "destroy": "user.manage",
        "activate": "user.manage",
        "deactivate": "user.manage",
    }
    http_method_names = ["get", "post", "patch", "put", "delete", "head", "options"]
    filterset_fields = ["primary_role", "staff_subtype", "is_active"]
    search_fields = ["full_name", "email", "registration_number", "phone"]
    ordering_fields = ["full_name", "email", "date_joined", "primary_role", "is_active"]
    ordering = ["-date_joined"]
    queryset = User.objects.all()

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):
            return User.objects.none()
        return User.objects.filter(is_deleted=False).order_by("-date_joined")

    @extend_schema(
        request=AdminUserCreateSerializer,
        responses={201: AdminUserSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer},
        description="Requires user.manage. Creates a patient, doctor, staff, or admin user account.",
    )
    def create(self, request, *args, **kwargs):
        serializer = AdminUserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = UserAdminService.create_user(
                actor=request.user,
                serializer_data=serializer.validated_data,
                ip_address=_client_ip(request),
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(AdminUserSerializer(user).data, status=status.HTTP_201_CREATED)

    @extend_schema(
        request=AdminUserUpdateSerializer,
        responses={200: AdminUserSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer},
        description="Requires user.manage. Updates user details and optionally resets the password.",
    )
    def update(self, request, *args, **kwargs):
        partial = kwargs.pop("partial", False)
        instance = self.get_object()
        serializer = AdminUserUpdateSerializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        try:
            user = UserAdminService.update_user(
                actor=request.user,
                user=instance,
                changes=serializer.validated_data,
                ip_address=_client_ip(request),
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(AdminUserSerializer(user).data, status=status.HTTP_200_OK)

    @extend_schema(
        responses={204: None, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer},
        description="Requires an ADMIN with user.manage. Removes account access while retaining the user identity anchor and historical records.",
    )
    def destroy(self, request, *args, **kwargs):
        if request.user.primary_role != "ADMIN":
            return Response({"detail": "Only ADMIN accounts can delete user accounts."}, status=status.HTTP_403_FORBIDDEN)
        instance = self.get_object()
        try:
            UserAdminService.delete_user(
                actor=request.user,
                user=instance,
                ip_address=_client_ip(request),
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @extend_schema(
        responses={200: inline_serializer(name="AdminUserActivateResponse", fields={"message": serializers.CharField(), "user": AdminUserSerializer()}), 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer},
        description="Requires user.manage. Reactivates an inactive account.",
    )
    @action(detail=True, methods=["post"], url_path="activate")
    def activate(self, request, pk=None):
        user = self.get_object()
        try:
            updated = UserAdminService.activate_user(
                actor=request.user,
                user=user,
                ip_address=_client_ip(request),
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {"message": "User account activated.", "user": AdminUserSerializer(updated).data},
            status=status.HTTP_200_OK,
        )

    @extend_schema(
        responses={200: inline_serializer(name="AdminUserDeactivateResponse", fields={"message": serializers.CharField(), "user": AdminUserSerializer()}), 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer},
        description="Requires user.manage. Deactivates an account and invalidates its JWT sessions.",
    )
    @action(detail=True, methods=["post"], url_path="deactivate")
    def deactivate(self, request, pk=None):
        user = self.get_object()
        try:
            updated = UserAdminService.deactivate_user(
                actor=request.user,
                user=user,
                ip_address=_client_ip(request),
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        return Response(
            {"message": "User account deactivated.", "user": AdminUserSerializer(updated).data},
            status=status.HTTP_200_OK,
        )
