"""Isolated test settings for running automated unit/API tests without external DB."""
from .base import *  # noqa: F403

DEBUG = False
SECRET_KEY = "medicare-isolated-test-secret-key-not-for-prod"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": ":memory:",
    }
}

EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

REST_FRAMEWORK = {
    **REST_FRAMEWORK,  # noqa: F405
    "DEFAULT_THROTTLE_RATES": {
        "auth_public": "1000/minute",
        "auth_change_password": "1000/minute",
        "chatbot_public": "1000/minute",
        "chatbot_guest_booking": "1000/minute",
        "chatbot_guest_otp": "1000/minute",
        "guest_tracking_send": "1000/minute",
        "guest_tracking_verify": "1000/minute",
    },
}
