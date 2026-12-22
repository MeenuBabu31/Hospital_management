"""Root URL configuration for MediCare backend."""
from django.contrib import admin
from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.views import SpectacularAPIView, SpectacularRedocView, SpectacularSwaggerView
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from drf_spectacular.utils import inline_serializer


class HealthCheckView(APIView):
    """Lightweight API health check endpoint."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(
        responses={200: inline_serializer(name="HealthCheckResponse", fields={"status": serializers.CharField(), "service": serializers.CharField()})},
        summary="Health check", description="Public service health endpoint.",
    )

    def get(self, request):
        return Response({"status": "ok", "service": "medicare-django-backend"})


urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("swagger/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("redoc/", SpectacularRedocView.as_view(url_name="schema"), name="redoc"),
    path("api/v1/health/", HealthCheckView.as_view(), name="health-check"),
    path("api/v1/auth/", include("apps.users.urls")),
    path("api/v1/users/", include("apps.users.admin_urls")),
    path("api/v1/rbac/", include("apps.rbac.urls")),
    path("api/v1/audit/", include("apps.audit.urls")),
    path("api/v1/notifications/", include("apps.notifications.urls")),
    path("api/v1/departments/", include("apps.departments.urls")),
    path("api/v1/doctors/", include("apps.doctors.urls")),
    path("api/v1/patients/", include("apps.patients.urls")),
    path("api/v1/appointments/", include("apps.appointments.urls")),
    path("api/v1/prescriptions/", include("apps.prescriptions.urls")),
    path("api/v1/staff/", include("apps.staff.urls")),
    path("api/v1/pharmacy/", include("apps.pharmacy.urls")),
    path("api/v1/reports/", include("apps.reports.urls")),
    path("api/v1/chatbot/", include("apps.chatbot.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
