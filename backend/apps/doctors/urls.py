"""URL routes for doctors, schedules, slots, and leave endpoints."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.doctors.views import (
    AdminDoctorLeaveListView,
    AdminDoctorLeaveReviewView,
    AdminDoctorOverrideViewSet,
    AdminDoctorScheduleViewSet,
    AdminDoctorRoundsScheduleViewSet,
    DoctorOwnLeaveListCreateView,
    DoctorDashboardView,
    DoctorOnboardingView,
    DoctorDepartmentCorrectionView,
    AdminDepartmentCorrectionView,
    DoctorOwnOverrideViewSet,
    DoctorOwnScheduleViewSet,
    DoctorOwnRoundsScheduleViewSet,
    DoctorViewSet,
    PublicDoctorListView,
)

app_name = "doctors"

router = DefaultRouter()
router.register("public", PublicDoctorListView, basename="public-doctor")
router.register("me/schedules", DoctorOwnScheduleViewSet, basename="own-schedule")
router.register("me/rounds", DoctorOwnRoundsScheduleViewSet, basename="own-rounds")
router.register("me/overrides", DoctorOwnOverrideViewSet, basename="own-override")
router.register("admin/schedules", AdminDoctorScheduleViewSet, basename="admin-schedule")
router.register("admin/rounds", AdminDoctorRoundsScheduleViewSet, basename="admin-rounds")
router.register("admin/overrides", AdminDoctorOverrideViewSet, basename="admin-override")
router.register("", DoctorViewSet, basename="doctor")

urlpatterns = [
    path("me/dashboard/", DoctorDashboardView.as_view(), name="doctor-dashboard"),
    path("me/onboarding/", DoctorOnboardingView.as_view(), name="doctor-onboarding"),
    path("me/department-correction/", DoctorDepartmentCorrectionView.as_view(), name="doctor-department-correction"),
    path("admin/department-corrections/", AdminDepartmentCorrectionView.as_view(), name="department-corrections"),
    path("admin/department-corrections/<uuid:pk>/review/", AdminDepartmentCorrectionView.as_view(), name="department-correction-review"),
    path("me/leaves/", DoctorOwnLeaveListCreateView.as_view(), name="own-leaves"),
    path("leaves/", AdminDoctorLeaveListView.as_view(), name="admin-leaves"),
    path("leaves/<uuid:pk>/review/", AdminDoctorLeaveReviewView.as_view(), name="review-leave"),
    path("", include(router.urls)),
]
