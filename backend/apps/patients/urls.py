"""URL routes for patients."""
from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.patients.views import (
    OPPaymentReceiptView, OPPaymentWebhookView, PatientOPOnlineOrderView,
    PatientOPOnlineVerifyView, PatientOPStatusView, PatientProfileViewSet,
    ReceptionOPCashPaymentView, ReceptionOPPaymentStatusView,
)

app_name = "patients"

router = DefaultRouter()
router.register("", PatientProfileViewSet, basename="patient")

urlpatterns = [
    path("op/", PatientOPStatusView.as_view(), name="op-status"),
    path("op/payments/online/", PatientOPOnlineOrderView.as_view(), name="op-online-order"),
    path("op/payments/verify/", PatientOPOnlineVerifyView.as_view(), name="op-online-verify"),
    path("op/payments/<uuid:payment_id>/receipt/", OPPaymentReceiptView.as_view(), name="op-receipt"),
    path("op/appointments/<uuid:appointment_id>/cash/", ReceptionOPCashPaymentView.as_view(), name="op-cash-payment"),
    path("op/appointments/<uuid:appointment_id>/payment-status/", ReceptionOPPaymentStatusView.as_view(), name="op-reception-payment-status"),
    path("op/webhook/razorpay/", OPPaymentWebhookView.as_view(), name="op-razorpay-webhook"),
    path("", include(router.urls)),
]
