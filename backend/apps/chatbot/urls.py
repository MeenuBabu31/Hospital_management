from django.urls import path

from apps.chatbot.views import (
    GuestAvailableSlotsView,
    GuestBookingConfirmView,
    GuestBookingOTPSendView,
    GuestAppointmentTrackingDetailsView,
    GuestAppointmentTrackingOTPView,
    GuestAppointmentTrackingVerifyView,
    GuestBookingProposalView,
    PatientBookingConfirmView,
    PatientBookingProposalView,
    PatientChatView,
    PublicChatView,
)

app_name = "chatbot"

urlpatterns = [
    path("public/message/", PublicChatView.as_view(), name="public-message"),
    path("guest/slots/", GuestAvailableSlotsView.as_view(), name="guest-slots"),
    path("guest/proposal/", GuestBookingProposalView.as_view(), name="guest-proposal"),
    path("guest/otp/send/", GuestBookingOTPSendView.as_view(), name="guest-otp-send"),
    path("guest/confirm/", GuestBookingConfirmView.as_view(), name="guest-confirm"),
    path("guest/tracking/otp/send/", GuestAppointmentTrackingOTPView.as_view(), name="guest-tracking-otp-send"),
    path("guest/tracking/otp/verify/", GuestAppointmentTrackingVerifyView.as_view(), name="guest-tracking-otp-verify"),
    path("guest/tracking/details/", GuestAppointmentTrackingDetailsView.as_view(), name="guest-tracking-details"),
    path("patient/message/", PatientChatView.as_view(), name="patient-message"),
    path("patient/proposal/", PatientBookingProposalView.as_view(), name="patient-proposal"),
    path("patient/confirm/", PatientBookingConfirmView.as_view(), name="patient-confirm"),
]
