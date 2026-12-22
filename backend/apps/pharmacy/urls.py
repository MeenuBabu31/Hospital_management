"""URL routes for pharmacy operations."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.pharmacy.views import (
    MedicineBatchListView,
    MedicineCategoryViewSet,
    MedicineDispenseListCreateView,
    MedicinePurchaseListCreateView,
    MedicineViewSet,
    PharmacyAlertsView,
    PharmacyDashboardView,
)

app_name = "pharmacy"

router = DefaultRouter()
router.register("categories", MedicineCategoryViewSet, basename="category")
router.register("medicines", MedicineViewSet, basename="medicine")

urlpatterns = [
    path("dashboard/", PharmacyDashboardView.as_view(), name="dashboard"),
    path("alerts/", PharmacyAlertsView.as_view(), name="alerts"),
    path("batches/", MedicineBatchListView.as_view(), name="batches"),
    path("purchases/", MedicinePurchaseListCreateView.as_view(), name="purchases"),
    path("dispenses/", MedicineDispenseListCreateView.as_view(), name="dispenses"),
    path("", include(router.urls)),
]
