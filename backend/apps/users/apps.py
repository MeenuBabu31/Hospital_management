"""App configuration for users."""
from django.apps import AppConfig


class UsersConfig(AppConfig):
    """Configuration for the users application."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.users"
    verbose_name = "Users & Authentication"

    def ready(self):
        from apps.users import schema  # noqa: F401
