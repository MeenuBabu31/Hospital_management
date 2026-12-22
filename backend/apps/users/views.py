"""Authentication and user profile views."""
import hashlib
import logging

from django.contrib.auth.password_validation import validate_password
from django.core import signing
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers

from apps.users.models import OTPPurpose, User
from apps.users.serializers import (
    ChangePasswordSerializer,
    ChangePasswordOTPSerializer,
    LoginSerializer,
    LogoutSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    PasswordResetVerifySerializer,
    PatientRegistrationSerializer,
    ResendOTPSerializer,
    UserProfileUpdateSerializer,
    CurrentUserProfileSerializer,
    UserSummarySerializer,
    VerifyEmailSerializer,
)
from apps.users.services import AuthService, OTPService
from apps.schema_serializers import DetailResponseSerializer, MessageResponseSerializer
from apps.audit.services import ActivityAuditService

logger = logging.getLogger(__name__)


RegisterResponseSerializer = inline_serializer(
    name="PatientRegisterResponse",
    fields={
        "message": serializers.CharField(),
        "user": inline_serializer(
            name="RegisteredPatient",
            fields={
                "id": serializers.UUIDField(), "email": serializers.EmailField(),
                "registration_number": serializers.CharField(), "primary_role": serializers.CharField(),
                "is_email_verified": serializers.BooleanField(),
            },
        ),
    },
)
LoginResponseSerializer = inline_serializer(
    name="LoginResponse",
    fields={
        "access": serializers.CharField(), "refresh": serializers.CharField(),
        "user": UserSummarySerializer,
    },
)


class PatientRegisterView(APIView):
    """Register a new patient account and send an email OTP."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_public"

    @extend_schema(
        request=PatientRegistrationSerializer, responses={201: RegisterResponseSerializer, 400: DetailResponseSerializer},
        summary="Register a patient", description="Public endpoint; creates only patient accounts and sends a verification OTP.",
    )

    def post(self, request):
        serializer = PatientRegistrationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = AuthService.register_patient(**serializer.validated_data)
        return Response(
            {
                "message": "Registration successful. Please verify your email using the OTP sent to your inbox.",
                "user": {
                    "id": str(user.id),
                    "email": user.email,
                    "registration_number": user.registration_number,
                    "primary_role": user.primary_role,
                    "is_email_verified": user.is_email_verified,
                },
            },
            status=status.HTTP_201_CREATED,
        )


class VerifyEmailOTPView(APIView):
    """Verify a user's email address with a 6-digit OTP."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_public"

    @extend_schema(
        request=VerifyEmailSerializer,
        responses={200: inline_serializer(name="VerifyEmailResponse", fields={"message": serializers.CharField(), "registration_number": serializers.CharField(allow_null=True)}), 400: DetailResponseSerializer},
        summary="Verify email address", description="Public endpoint requiring the email verification OTP.",
    )

    def post(self, request):
        serializer = VerifyEmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = OTPService.verify_otp(
                email=serializer.validated_data["email"],
                code=serializer.validated_data["otp"],
                purpose=OTPPurpose.VERIFY_EMAIL,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "message": "Email verified successfully.",
                "registration_number": user.registration_number,
            },
            status=status.HTTP_200_OK,
        )


class ResendOTPView(APIView):
    """Resend email verification OTP without leaking account existence."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_public"

    @extend_schema(
        request=ResendOTPSerializer, responses={200: MessageResponseSerializer, 429: DetailResponseSerializer},
        summary="Resend verification OTP", description="Public endpoint with a generic response that does not reveal account existence.",
    )

    def post(self, request):
        serializer = ResendOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"].strip().lower()
        user = User.objects.filter(email__iexact=email, is_email_verified=False, is_active=True, is_deleted=False).first()
        if user:
            try:
                OTPService.issue_otp(user, purpose=OTPPurpose.VERIFY_EMAIL, enforce_cooldown=True)
            except Exception as exc:
                # Keep cooldown and delivery failures indistinguishable from an
                # unknown address so this endpoint cannot confirm account existence.
                logger.warning("Password reset request was not delivered (error_type=%s).", type(exc).__name__)

        return Response(
            {"message": "If an unverified account matches that email, a verification code has been sent."},
            status=status.HTTP_200_OK,
        )


class LoginView(APIView):
    """Authenticate with email or registration number + password and return minimal-claim JWTs."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_public"

    @extend_schema(
        request=LoginSerializer, responses={200: LoginResponseSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer},
        summary="Sign in", description="Public endpoint accepting an email or patient registration number and password.",
    )

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = AuthService.authenticate_by_identifier(**serializer.validated_data)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_401_UNAUTHORIZED)

        tokens = AuthService.issue_tokens(user)
        return Response(
            {
                **tokens,
                "user": UserSummarySerializer(user).data,
            },
            status=status.HTTP_200_OK,
        )


@extend_schema(request=TokenRefreshSerializer, responses={200: inline_serializer(name="TokenRefreshResponse", fields={"access": serializers.CharField(), "refresh": serializers.CharField(required=False)}), 400: DetailResponseSerializer}, summary="Refresh access token", description="Public token endpoint. Supply the refresh token in the request body.")
class RefreshTokenView(TokenRefreshView):
    """Issue a fresh access token (still without permission claims)."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_public"

    def get_serializer(self, *args, **kwargs):
        return DeletedAwareTokenRefreshSerializer(*args, **kwargs)


class DeletedAwareTokenRefreshSerializer(TokenRefreshSerializer):
    """Reject refresh tokens after account deletion, deactivation, or password rotation."""

    def validate(self, attrs):
        token = RefreshToken(attrs["refresh"])
        user = User.objects.filter(pk=token.get("user_id")).first()
        if (not user or not user.is_active or user.is_deleted
                or token.get("token_version") != user.token_version):
            raise serializers.ValidationError({"detail": "Token is no longer valid. Please sign in again."})
        return super().validate(attrs)

class LogoutView(APIView):
    """Revoke the provided refresh token."""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        request=LogoutSerializer, responses={200: MessageResponseSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer},
        summary="Sign out", description="Authenticated endpoint; blacklists the submitted refresh token.",
    )

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            token = RefreshToken(serializer.validated_data["refresh"])
            token.blacklist()
        except TokenError:
            return Response({"detail": "Invalid or expired refresh token."}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"message": "Logged out successfully."}, status=status.HTTP_200_OK)


class MeView(APIView):
    """Retrieve or update the authenticated user's allowed personal details."""

    permission_classes = [IsAuthenticated]

    @extend_schema(responses={200: CurrentUserProfileSerializer, 401: DetailResponseSerializer}, summary="Get current user profile", description="Returns the authenticated user's profile and read-only role details.")

    def get(self, request):
        return Response(CurrentUserProfileSerializer(request.user, context={"request": request}).data, status=status.HTTP_200_OK)

    @extend_schema(request=UserProfileUpdateSerializer, responses={200: CurrentUserProfileSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer}, summary="Update current user profile", description="Updates only personal and role-specific fields permitted for the authenticated user, with validated image uploads.")
    def patch(self, request):
        serializer = UserProfileUpdateSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updated = serializer.save()
        ActivityAuditService.log(
            actor=request.user,
            action="USER_PROFILE_UPDATED",
            resource_type="User",
            resource_id=str(request.user.id),
            summary="Updated own profile details",
            metadata={"fields": sorted(serializer.validated_data.keys())},
            ip_address=request.META.get("REMOTE_ADDR"),
        )
        return Response(CurrentUserProfileSerializer(updated, context={"request": request}).data, status=status.HTTP_200_OK)


class PasswordResetRequestView(APIView):
    """Send a password reset OTP without revealing account existence."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_public"

    @extend_schema(request=PasswordResetRequestSerializer, responses={200: MessageResponseSerializer, 429: DetailResponseSerializer}, summary="Request password reset", description="Public endpoint. The response does not reveal whether the email belongs to an active account.")

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"].strip().lower()
        user = User.objects.filter(email__iexact=email, is_active=True, is_deleted=False).first()
        if user:
            try:
                OTPService.issue_otp(user, purpose=OTPPurpose.PASSWORD_RESET, enforce_cooldown=True)
            except Exception as exc:
                # Keep cooldown and delivery failures indistinguishable from an
                # unknown address so this endpoint cannot confirm account existence.
                logger.warning("Password reset request was not delivered (error_type=%s).", type(exc).__name__)
        return Response(
            {"message": "If an active account matches that email, a password reset code has been sent."},
            status=status.HTTP_200_OK,
        )


PASSWORD_RESET_TOKEN_SALT = "medicare.password_reset"
CHANGE_PASSWORD_TOKEN_SALT = "medicare.authenticated_password_change"
PASSWORD_RESET_TOKEN_MAX_AGE_SECONDS = 600


def _password_fingerprint(user: User) -> str:
    return hashlib.sha256(user.password.encode("utf-8")).hexdigest()[:16]


def _make_password_reset_token(user: User) -> str:
    return signing.dumps(
        {
            "user_id": str(user.id),
            "tv": user.token_version,
            "pw": _password_fingerprint(user),
        },
        salt=PASSWORD_RESET_TOKEN_SALT,
    )


def _load_user_from_reset_token(token: str) -> User:
    try:
        payload = signing.loads(
            token,
            salt=PASSWORD_RESET_TOKEN_SALT,
            max_age=PASSWORD_RESET_TOKEN_MAX_AGE_SECONDS,
        )
    except signing.SignatureExpired as exc:
        raise DjangoValidationError("Reset session has expired. Please request a new code.") from exc
    except signing.BadSignature as exc:
        raise DjangoValidationError("Invalid or expired reset token.") from exc

    user = User.objects.filter(pk=payload.get("user_id"), is_active=True, is_deleted=False).first()
    if (
        not user
        or payload.get("tv") != user.token_version
        or payload.get("pw") != _password_fingerprint(user)
    ):
        raise DjangoValidationError("Invalid or expired reset token.")
    return user


class PasswordResetVerifyView(APIView):
    """Verify a password reset OTP and return a short-lived single-use reset token (never logs user in)."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_public"

    @extend_schema(
        request=PasswordResetVerifySerializer,
        responses={200: inline_serializer(name="PasswordResetVerifyResponse", fields={"message": serializers.CharField(), "reset_token": serializers.CharField()}), 400: DetailResponseSerializer},
        summary="Verify password reset OTP",
        description="Public endpoint. Verifies the 6-digit password reset OTP and issues a short-lived reset token without signing the user in.",
    )
    def post(self, request):
        serializer = PasswordResetVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user = OTPService.verify_otp(
                email=serializer.validated_data["email"],
                code=serializer.validated_data["otp"],
                purpose=OTPPurpose.PASSWORD_RESET,
            )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)

        if not user.is_active:
            return Response({"detail": "Invalid or expired verification code."}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "message": "Verification code confirmed. You may now set a new password.",
                "reset_token": _make_password_reset_token(user),
            },
            status=status.HTTP_200_OK,
        )


class PasswordResetConfirmView(APIView):
    """Set a new password using a verified reset token (or email + OTP), and invalidate existing tokens."""

    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_public"

    @extend_schema(request=PasswordResetConfirmSerializer, responses={200: MessageResponseSerializer, 400: DetailResponseSerializer}, summary="Confirm password reset", description="Public endpoint requiring a verified reset_token (or email and OTP) and matching new password.")

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            if data.get("reset_token"):
                user = _load_user_from_reset_token(data["reset_token"])
            else:
                user = OTPService.verify_otp(
                    email=data["email"],
                    code=data["otp"],
                    purpose=OTPPurpose.PASSWORD_RESET,
                )
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)

        try:
            validate_password(data["new_password"], user=user)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)

        from django.utils import timezone as django_timezone
        from apps.users.models import EmailOTP

        user.set_password(data["new_password"])
        user.token_version += 1
        user.save(update_fields=["password", "token_version", "updated_at"])
        EmailOTP.objects.filter(
            user=user,
            purpose=OTPPurpose.PASSWORD_RESET,
            consumed_at__isnull=True,
        ).update(consumed_at=django_timezone.now())
        return Response({"message": "Password reset successfully. Please sign in with your new password."}, status=status.HTTP_200_OK)


class ChangePasswordView(APIView):
    """Request an OTP for the currently authenticated user's own email."""

    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_change_password"

    @extend_schema(responses={200: MessageResponseSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer}, summary="Request change password OTP", description="Sends a throttled OTP to the authenticated user's registered email address.")

    def post(self, request):
        user = User.objects.filter(pk=request.user.pk, is_active=True, is_deleted=False).first()
        if not user:
            return Response({"detail": "This account cannot change its password."}, status=status.HTTP_403_FORBIDDEN)
        try:
            OTPService.issue_otp(user, purpose=OTPPurpose.CHANGE_PASSWORD, enforce_cooldown=True)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_429_TOO_MANY_REQUESTS)
        return Response({"message": "A verification code was sent to your registered email address.", "email": user.email}, status=status.HTTP_200_OK)


class ChangePasswordVerifyView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_change_password"

    @extend_schema(request=ChangePasswordOTPSerializer, responses={200: inline_serializer(name="ChangePasswordVerifyResponse", fields={"message": serializers.CharField(), "reset_token": serializers.CharField()}), 400: DetailResponseSerializer}, summary="Verify change password OTP")
    def post(self, request):
        payload = ChangePasswordOTPSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        user = User.objects.filter(pk=request.user.pk, is_active=True, is_deleted=False).first()
        if not user:
            return Response({"detail": "Invalid or expired verification code."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            user = OTPService.verify_user_otp(user, payload.validated_data["otp"], OTPPurpose.CHANGE_PASSWORD)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)
        token = signing.dumps({"user_id": str(user.pk), "tv": user.token_version, "pw": _password_fingerprint(user)}, salt=CHANGE_PASSWORD_TOKEN_SALT)
        return Response({"message": "Verification code confirmed. Set your new password.", "reset_token": token}, status=status.HTTP_200_OK)


class ChangePasswordConfirmView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_change_password"

    @extend_schema(request=ChangePasswordSerializer, responses={200: MessageResponseSerializer, 400: DetailResponseSerializer, 401: DetailResponseSerializer}, summary="Confirm authenticated password change")
    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        try:
            payload = signing.loads(data["reset_token"], salt=CHANGE_PASSWORD_TOKEN_SALT, max_age=PASSWORD_RESET_TOKEN_MAX_AGE_SECONDS)
        except signing.SignatureExpired:
            return Response({"detail": "Verification session has expired. Request a new code."}, status=status.HTTP_400_BAD_REQUEST)
        except signing.BadSignature:
            return Response({"detail": "Invalid or expired verification session."}, status=status.HTTP_400_BAD_REQUEST)
        user = User.objects.filter(pk=request.user.pk, is_active=True, is_deleted=False).first()
        if not user:
            return Response({"detail": "Invalid or expired verification session."}, status=status.HTTP_400_BAD_REQUEST)
        if (not user.is_active or user.is_deleted or payload.get("user_id") != str(user.pk)
                or payload.get("tv") != user.token_version or payload.get("pw") != _password_fingerprint(user)):
            return Response({"detail": "Invalid or expired verification session."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_password(data["new_password"], user=user)
        except DjangoValidationError as exc:
            return Response({"detail": exc.messages[0]}, status=status.HTTP_400_BAD_REQUEST)

        user.set_password(data["new_password"])
        user.token_version += 1
        user.save(update_fields=["password", "token_version", "updated_at"])
        ActivityAuditService.log(
            actor=user,
            action="USER_PASSWORD_CHANGED",
            resource_type="User",
            resource_id=str(user.pk),
            summary="User changed their password after email OTP verification",
            ip_address=request.META.get("REMOTE_ADDR"),
        )
        return Response({"message": "Password changed successfully. Please sign in again."}, status=status.HTTP_200_OK)
