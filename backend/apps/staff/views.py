"""Views for hospital staff profiles and assigned task dashboards."""
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response
from rest_framework import serializers
from drf_spectacular.utils import extend_schema, inline_serializer, PolymorphicProxySerializer

from apps.audit.services import ActivityAuditService
from apps.notifications.models import NotificationCategory
from apps.notifications.services import NotificationService
from apps.rbac.permissions import HasPermissionCode
from apps.rbac.services import RBACService
from apps.staff.models import StaffProfile, StaffTask, TaskStatus
from apps.staff.serializers import (
    StaffCreateSerializer,
    StaffProfileSerializer,
    StaffTaskSelfUpdateSerializer,
    StaffTaskSerializer,
    StaffTaskStatusUpdateSerializer,
)
from apps.staff.services import StaffAccountService
from apps.users.models import PrimaryRole
from apps.schema_serializers import DetailResponseSerializer


class StaffProfileViewSet(viewsets.ModelViewSet):
    """Administer staff accounts and allow staff to view/update allowed personal details."""

    serializer_class = StaffProfileSerializer
    permission_classes = [HasPermissionCode]
    permission_map = {
        "list": "staff.view_all",
        "retrieve": "staff.view_all",
        "create": "staff.manage",
        "update": "staff.manage",
        "partial_update": "staff.manage",
        "destroy": "staff.manage",
        "me": "staff.task.view_own",
    }
    filterset_fields = ["is_active", "department", "user__staff_subtype"]
    search_fields = ["user__full_name", "user__email", "employee_code"]

    def get_queryset(self):
        return StaffProfile.objects.select_related("user", "department").filter(
            user__is_deleted=False,
        )

    @extend_schema(request=StaffCreateSerializer, responses={201: StaffProfileSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer}, description="Requires staff.manage.")
    def create(self, request, *args, **kwargs):
        serializer = StaffCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = StaffAccountService.create_staff_account(actor=request.user, **serializer.validated_data)
        return Response(StaffProfileSerializer(profile).data, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        StaffAccountService.deactivate_staff(actor=self.request.user, staff_profile=instance)

    @extend_schema(methods=["GET"], responses={200: StaffProfileSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer}, description="Authenticated staff profile; requires staff.task.view_own.")
    @extend_schema(methods=["PATCH"], request=inline_serializer(name="StaffSelfProfileUpdate", fields={"full_name": serializers.CharField(max_length=150, required=False), "phone": serializers.CharField(max_length=20, required=False, allow_blank=True)}), responses={200: StaffProfileSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer}, description="Authenticated staff profile; only full_name and phone are accepted.")
    @action(detail=False, methods=["get", "patch"], url_path="me")
    def me(self, request):
        if request.user.primary_role != PrimaryRole.STAFF or not hasattr(request.user, "staff_profile"):
            raise PermissionDenied("Authenticated staff profile is required.")
        profile = request.user.staff_profile
        if request.method == "GET":
            return Response(self.get_serializer(profile).data, status=status.HTTP_200_OK)
        # Staff may only update allowed personal fields (full_name, phone)
        allowed_payload = {k: v for k, v in request.data.items() if k in ("full_name", "phone")}
        serializer = self.get_serializer(profile, data=allowed_payload, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)


class StaffTaskViewSet(viewsets.ModelViewSet):
    """Assign tasks (Admin) and view/update own assigned work (Staff)."""

    serializer_class = StaffTaskSerializer
    permission_classes = [HasPermissionCode]
    filterset_fields = ["status", "priority", "assigned_to", "department"]
    search_fields = ["title", "description", "assigned_to__employee_code"]

    @extend_schema(request=StaffTaskSerializer, responses={201: StaffTaskSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer}, description="Requires staff.task.assign.")
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @extend_schema(request=PolymorphicProxySerializer(component_name="StaffTaskUpdate", serializers=[StaffTaskSerializer, StaffTaskSelfUpdateSerializer], resource_type_field_name=None), responses={200: StaffTaskSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer}, description="Admin task assignment permission accepts task fields; assigned staff may update status only.")
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @extend_schema(request=PolymorphicProxySerializer(component_name="StaffTaskPartialUpdate", serializers=[StaffTaskSerializer, StaffTaskSelfUpdateSerializer], resource_type_field_name=None), responses={200: StaffTaskSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer}, description="Admin task assignment permission accepts task fields; assigned staff may update status only.")
    def partial_update(self, request, *args, **kwargs):
        return super().partial_update(request, *args, **kwargs)

    def initial(self, request, *args, **kwargs):
        action_name = getattr(self, "action", None)
        if action_name in ("list", "retrieve"):
            self.required_permission = (
                "staff.task.assign"
                if RBACService.has_permission(request.user, "staff.task.assign")
                else "staff.task.view_own"
            )
        elif action_name in ("create", "destroy"):
            self.required_permission = "staff.task.assign"
        elif action_name in ("update", "partial_update", "update_status"):
            self.required_permission = (
                "staff.task.assign"
                if RBACService.has_permission(request.user, "staff.task.assign")
                else "staff.task.update_own"
            )
        super().initial(request, *args, **kwargs)

    def get_serializer_class(self):
        if (
            self.action in ("update", "partial_update")
            and not RBACService.has_permission(self.request.user, "staff.task.assign")
        ):
            return StaffTaskSelfUpdateSerializer
        return StaffTaskSerializer

    def get_queryset(self):
        user = self.request.user
        qs = StaffTask.objects.select_related("assigned_to__user", "department", "assigned_by")
        qs = qs.filter(assigned_to__user__is_deleted=False)
        if RBACService.has_permission(user, "staff.task.assign"):
            return qs
        if RBACService.has_permission(user, "staff.task.view_own"):
            return qs.filter(assigned_to__user=user)
        return qs.none()

    def perform_update(self, serializer):
        new_status = serializer.validated_data.get("status", serializer.instance.status)
        completed_at = timezone.now() if new_status == TaskStatus.COMPLETED else None
        if "status" in serializer.validated_data:
            serializer.save(completed_at=completed_at)
        else:
            serializer.save()

    def perform_create(self, serializer):
        task = serializer.save(assigned_by=self.request.user)
        NotificationService.notify_user(
            recipient=task.assigned_to.user,
            title="New Work Task Assigned",
            message=f"You have been assigned task: {task.title} (Priority: {task.priority}).",
            category=NotificationCategory.SYSTEM,
            send_email=True,
        )
        ActivityAuditService.log(
            actor=self.request.user,
            action="STAFF_TASK_ASSIGNED",
            resource_type="StaffTask",
            resource_id=str(task.id),
            summary=f"Assigned task '{task.title}' to {task.assigned_to.employee_code}",
        )

    @extend_schema(request=StaffTaskStatusUpdateSerializer, responses={200: StaffTaskSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer, 404: DetailResponseSerializer}, description="Assigned staff may change only status; requires staff.task.update_own or staff.task.assign.")
    @action(detail=True, methods=["post"], url_path="status")
    def update_status(self, request, pk=None):
        task = self.get_object()
        if (
            task.assigned_to.user_id != request.user.id
            and not RBACService.has_permission(request.user, "staff.task.assign")
        ):
            raise PermissionDenied("You may only update status on tasks assigned to you.")
        if set(request.data.keys()) != {"status"}:
            return Response({"detail": "Only the status field may be updated here."}, status=status.HTTP_400_BAD_REQUEST)
        serializer = StaffTaskStatusUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_status = serializer.validated_data["status"]
        task.status = new_status
        task.completed_at = timezone.now() if new_status == TaskStatus.COMPLETED else None
        task.save(update_fields=["status", "completed_at", "updated_at"])
        return Response(StaffTaskSerializer(task).data, status=status.HTTP_200_OK)
