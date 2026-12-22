"""URL routes for prescriptions."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.prescriptions.views import PrescriptionViewSet

app_name = "prescriptions"

router = DefaultRouter()
router.register("", PrescriptionViewSet, basename="prescription")

urlpatterns = [
    path("", include(router.urls)),
]
