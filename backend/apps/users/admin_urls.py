"""URL routes for Admin user management endpoints."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.users.admin_views import AdminUserViewSet

app_name = "admin_users"

router = DefaultRouter()
router.register("", AdminUserViewSet, basename="user")

urlpatterns = [
    path("", include(router.urls)),
]
