"""URL routes for authentication and user profile endpoints."""
from django.urls import path

from apps.users.views import (
    ChangePasswordView,
    ChangePasswordVerifyView,
    ChangePasswordConfirmView,
    LoginView,
    LogoutView,
    MeView,
    PasswordResetConfirmView,
    PasswordResetRequestView,
    PasswordResetVerifyView,
    PatientRegisterView,
    RefreshTokenView,
    ResendOTPView,
    VerifyEmailOTPView,
)

app_name = "users"

urlpatterns = [
    path("register/", PatientRegisterView.as_view(), name="register"),
    path("verify-email/", VerifyEmailOTPView.as_view(), name="verify-email"),
    path("resend-otp/", ResendOTPView.as_view(), name="resend-otp"),
    path("login/", LoginView.as_view(), name="login"),
    path("token/refresh/", RefreshTokenView.as_view(), name="token-refresh"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("me/", MeView.as_view(), name="me"),
    path("password-reset/request/", PasswordResetRequestView.as_view(), name="password-reset-request"),
    path("password-reset/verify/", PasswordResetVerifyView.as_view(), name="password-reset-verify"),
    path("password-reset/confirm/", PasswordResetConfirmView.as_view(), name="password-reset-confirm"),
    path("change-password/", ChangePasswordView.as_view(), name="change-password"),
    path("change-password/verify/", ChangePasswordVerifyView.as_view(), name="change-password-verify"),
    path("change-password/confirm/", ChangePasswordConfirmView.as_view(), name="change-password-confirm"),
]
