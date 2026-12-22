"""URL routes for staff and tasks."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.staff.views import StaffProfileViewSet, StaffTaskViewSet

app_name = "staff"

router = DefaultRouter()
router.register("tasks", StaffTaskViewSet, basename="task")
router.register("", StaffProfileViewSet, basename="staff")

urlpatterns = [
    path("", include(router.urls)),
]
