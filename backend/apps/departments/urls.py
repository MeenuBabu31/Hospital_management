"""URL routes for hospital departments."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.departments.views import DepartmentViewSet, PublicDepartmentListView

app_name = "departments"

router = DefaultRouter()
router.register("public", PublicDepartmentListView, basename="public-department")
router.register("", DepartmentViewSet, basename="department")

urlpatterns = [
    path("", include(router.urls)),
]
