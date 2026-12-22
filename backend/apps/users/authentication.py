"""Custom JWT authentication checking live account status and token version."""
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed


class MediCareJWTAuthentication(JWTAuthentication):
    """Validates JWT tokens without relying on embedded permission claims."""

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        token_version = validated_token.get("token_version")
        if token_version is None or token_version != user.token_version:
            raise AuthenticationFailed("Token is no longer valid. Please sign in again.")
        if not user.is_active or user.is_deleted:
            raise AuthenticationFailed("User account is inactive or deleted.")
        return user
