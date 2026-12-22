"""App configuration for Hybrid RBAC."""
from django.apps import AppConfig


class RbacConfig(AppConfig):
    """Configuration for the RBAC application."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.rbac"
    verbose_name = "Hybrid RBAC"
