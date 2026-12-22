"""Django admin configuration for custom User and EmailOTP."""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from apps.users.models import EmailOTP, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ["-date_joined"]
    list_display = ["email", "registration_number", "full_name", "primary_role", "staff_subtype", "is_email_verified", "is_active"]
    list_filter = ["primary_role", "staff_subtype", "is_email_verified", "is_active"]
    search_fields = ["email", "registration_number", "full_name"]
    readonly_fields = ["id", "date_joined", "updated_at", "last_login", "token_version"]

    fieldsets = (
        (None, {"fields": ("id", "email", "password")}),
        ("Identity & Role", {"fields": ("full_name", "phone", "registration_number", "primary_role", "staff_subtype")}),
        ("Status & Security", {"fields": ("is_email_verified", "is_active", "is_staff", "is_superuser", "token_version")}),
        ("Timestamps", {"fields": ("last_login", "date_joined", "updated_at")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "full_name", "primary_role", "staff_subtype", "password1", "password2"),
            },
        ),
    )


@admin.register(EmailOTP)
class EmailOTPAdmin(admin.ModelAdmin):
    list_display = ["user", "purpose", "expires_at", "consumed_at", "attempt_count", "created_at"]
    list_filter = ["purpose"]
    search_fields = ["user__email"]
    readonly_fields = ["id", "user", "purpose", "otp_hash", "expires_at", "consumed_at", "attempt_count", "created_at"]
