"""Authentication and OTP services for MediCare users."""
from datetime import timedelta
import logging
import secrets

from django.conf import settings
from django.contrib.auth import authenticate
from django.contrib.auth.hashers import check_password, make_password
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework_simplejwt.tokens import RefreshToken

from apps.notifications.services import EmailDeliveryService, SMSService
from apps.users.models import EmailOTP, OTPPurpose, PrimaryRole, StaffSubtype, User

logger = logging.getLogger(__name__)

OTP_EXPIRY_MINUTES = 10
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_COOLDOWN_SECONDS = 60


class OTPService:
    """Issues and verifies time-limited email OTP codes."""

    @staticmethod
    def _generate_code() -> str:
        return "".join(secrets.choice("0123456789") for _ in range(6))

    @classmethod
    def issue_otp(cls, user: User, purpose: str = OTPPurpose.VERIFY_EMAIL, enforce_cooldown: bool = False) -> str:
        now = timezone.now()
        if enforce_cooldown:
            recent = EmailOTP.objects.filter(
                user=user,
                purpose=purpose,
                created_at__gte=now - timedelta(seconds=OTP_RESEND_COOLDOWN_SECONDS),
            ).first()
            if recent:
                raise ValidationError("Please wait before requesting another verification code.")

        raw_code = cls._generate_code()
        with transaction.atomic():
            EmailOTP.objects.filter(
                user=user,
                purpose=purpose,
                consumed_at__isnull=True,
            ).update(consumed_at=now)
            EmailOTP.objects.create(
                user=user,
                purpose=purpose,
                otp_hash=make_password(raw_code),
                expires_at=now + timedelta(minutes=OTP_EXPIRY_MINUTES),
            )
            # Keep storage and delivery in the same transaction. If SMTP rejects the
            # message, registration rolls back and a resend does not consume the
            # previously issued code or leave a fresh, undelivered OTP behind.
        cls._send_otp(user=user, code=raw_code, purpose=purpose)
        return raw_code

    @staticmethod
    def _send_otp(user: User, code: str, purpose: str) -> None:
        subject = (
            "MediCare Password Reset Code"
            if purpose == OTPPurpose.PASSWORD_RESET
            else "MediCare Change Password Code" if purpose == OTPPurpose.CHANGE_PASSWORD
            else "MediCare Email Verification Code"
        )
        body = (
            f"Hello {user.full_name},\n\n"
            f"Your MediCare verification code is: {code}\n"
            f"This code expires in {OTP_EXPIRY_MINUTES} minutes.\n"
        )
        if user.registration_number and purpose == OTPPurpose.VERIFY_EMAIL:
            body += f"\nYour Patient Registration Number is: {user.registration_number}\n"

        try:
            sent = EmailDeliveryService.send_email(
                subject=subject,
                message=body,
                recipient=user.email,
            )
            if not sent:
                raise RuntimeError("Configured email backend did not accept the OTP message.")
        except Exception as exc:
            # SMTP exception text may contain mailbox or server details; log only a
            # coarse error type and purpose, never the recipient, OTP, or exception.
            logger.error(
                "OTP email delivery failed (purpose=%s, error_type=%s).",
                purpose,
                type(exc).__name__,
            )
            raise

        # SMS delivery is an optional future channel. It is disabled by default;
        # email remains authoritative and a failed optional SMS never blocks OTP use.
        if getattr(settings, "OTP_SMS_ENABLED", False) and user.phone:
            SMSService.send_sms(user.phone, body)

    @classmethod
    def verify_otp(cls, email: str, code: str, purpose: str = OTPPurpose.VERIFY_EMAIL) -> User:
        normalized_email = email.strip().lower()
        user = User.objects.filter(email__iexact=normalized_email).first()
        if not user:
            raise ValidationError("Invalid or expired verification code.")

        otp_record = (
            EmailOTP.objects.filter(user=user, purpose=purpose, consumed_at__isnull=True)
            .order_by("-created_at")
            .first()
        )
        if not otp_record or otp_record.is_expired():
            raise ValidationError("Invalid or expired verification code.")

        if otp_record.attempt_count >= OTP_MAX_ATTEMPTS:
            otp_record.consumed_at = timezone.now()
            otp_record.save(update_fields=["consumed_at"])
            raise ValidationError("Maximum verification attempts exceeded. Request a new code.")

        if not check_password(code.strip(), otp_record.otp_hash):
            otp_record.attempt_count += 1
            otp_record.save(update_fields=["attempt_count"])
            raise ValidationError("Invalid or expired verification code.")

        with transaction.atomic():
            locked = EmailOTP.objects.select_for_update().filter(pk=otp_record.pk, consumed_at__isnull=True).first()
            if not locked or locked.is_expired():
                raise ValidationError("Invalid or expired verification code.")
            locked.consumed_at = timezone.now()
            locked.save(update_fields=["consumed_at"])
            if purpose == OTPPurpose.VERIFY_EMAIL and not user.is_email_verified:
                user.is_email_verified = True
                user.save(update_fields=["is_email_verified", "updated_at"])

        return user

    @classmethod
    def verify_user_otp(cls, user: User, code: str, purpose: str) -> User:
        """Verify a code bound to the authenticated user, without accepting an email target."""
        if not user.is_active or user.is_deleted:
            raise ValidationError("Invalid or expired verification code.")
        otp_record = (
            EmailOTP.objects.filter(user=user, purpose=purpose, consumed_at__isnull=True)
            .order_by("-created_at")
            .first()
        )
        if not otp_record or otp_record.is_expired():
            raise ValidationError("Invalid or expired verification code.")
        if otp_record.attempt_count >= OTP_MAX_ATTEMPTS:
            otp_record.consumed_at = timezone.now()
            otp_record.save(update_fields=["consumed_at"])
            raise ValidationError("Maximum verification attempts exceeded. Request a new code.")
        if not check_password(code.strip(), otp_record.otp_hash):
            otp_record.attempt_count += 1
            otp_record.save(update_fields=["attempt_count"])
            raise ValidationError("Invalid or expired verification code.")
        with transaction.atomic():
            locked = EmailOTP.objects.select_for_update().filter(pk=otp_record.pk, consumed_at__isnull=True).first()
            if not locked or locked.is_expired():
                raise ValidationError("Invalid or expired verification code.")
            locked.consumed_at = timezone.now()
            locked.save(update_fields=["consumed_at"])
        return user


class AuthService:
    """Handles registration, dual-identifier login, and minimal-claim JWT issuance."""

    @staticmethod
    def register_patient(*, email: str, password: str, full_name: str, phone: str = "") -> User:
        """Public self-registration is strictly restricted to PATIENT accounts."""
        with transaction.atomic():
            user = User.objects.create_user(
                email=email,
                password=password,
                full_name=full_name.strip(),
                phone=phone.strip(),
                primary_role=PrimaryRole.PATIENT,
                staff_subtype=StaffSubtype.NONE,
                is_email_verified=False,
                is_active=True,
            )
            OTPService.issue_otp(user, purpose=OTPPurpose.VERIFY_EMAIL)
        return user

    @staticmethod
    def authenticate_by_identifier(*, identifier: str, password: str) -> User:
        """Authenticate using either email or Patient Registration Number."""
        lookup = identifier.strip()
        candidate = User.objects.filter(
            Q(email__iexact=lookup) | Q(registration_number__iexact=lookup)
        ).first()
        if not candidate:
            raise ValidationError("Invalid login credentials.")

        user = authenticate(username=candidate.email, password=password)
        if not user:
            raise ValidationError("Invalid login credentials.")
        if not user.is_active or user.is_deleted:
            raise ValidationError("This account is inactive.")
        if not user.is_email_verified:
            raise ValidationError("Email address must be verified before signing in.")
        return user

    @staticmethod
    def issue_tokens(user: User) -> dict[str, str]:
        """Issue JWT tokens containing only identity claims (no permission claims)."""
        refresh = RefreshToken.for_user(user)
        refresh["token_version"] = user.token_version
        access = refresh.access_token
        access["token_version"] = user.token_version
        return {
            "access": str(access),
            "refresh": str(refresh),
        }
