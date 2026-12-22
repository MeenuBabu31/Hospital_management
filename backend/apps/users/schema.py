"""OpenAPI extensions for MediCare's custom DRF authentication."""
from drf_spectacular.extensions import OpenApiAuthenticationExtension


class MediCareJWTAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = "apps.users.authentication.MediCareJWTAuthentication"
    name = "jwtAuth"

    def get_security_definition(self, auto_schema):
        return {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
        }
