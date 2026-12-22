"""Development settings for MediCare backend."""
import os

from .base import *  # noqa: F403

DEBUG = True
EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND",
    "django.core.mail.backends.smtp.EmailBackend",
)
