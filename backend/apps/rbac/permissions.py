"""DRF permission classes for centralized Hybrid RBAC and object-level enforcement."""
from rest_framework.permissions import BasePermission

from apps.rbac.services import RBACService


class HasPermissionCode(BasePermission):
    """Enforces live Hybrid RBAC permissions at the DRF view/action level.

    Views can define either:
      - `required_permission = "module.action"`
      - `permission_map = {"list": "module.view", "create": "module.create", ...}`
    """

    required_permission: str | None = None
    permission_map: dict[str, str] | None = None

    def _resolve_required_code(self, request, view) -> str | None:
        action = getattr(view, "action", None)
        view_map = getattr(view, "permission_map", None) or self.permission_map
        if view_map:
            if action and action in view_map:
                return view_map[action]
            if request.method in view_map:
                return view_map[request.method]
        return getattr(view, "required_permission", None) or self.required_permission

    def has_permission(self, request, view) -> bool:
        if not request.user or not request.user.is_authenticated or not request.user.is_active:
            return False

        code = self._resolve_required_code(request, view)
        if not code:
            return False
        return RBACService.has_permission(request.user, code)


def require_permission(code: str) -> type[HasPermissionCode]:
    """Create a declarative DRF permission class bound to a single permission code."""

    class _BoundPermission(HasPermissionCode):
        required_permission = code

    _BoundPermission.__name__ = f"Require_{code.replace('.', '_')}"
    return _BoundPermission


class IsOwnerOrHasPermission(BasePermission):
    """Reusable object-level guard for record ownership or elevated RBAC permission.

    Views using this guard should pair it with queryset scoping (`get_queryset`) and
    optionally set `owner_lookup_field` (default `"user"`) and `override_permission`.
    """

    override_permission: str | None = None
    owner_lookup_field: str = "user"

    def has_object_permission(self, request, view, obj) -> bool:
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False

        override_code = getattr(view, "override_permission", None) or self.override_permission
        if override_code and RBACService.has_permission(user, override_code):
            return True

        lookup = getattr(view, "owner_lookup_field", self.owner_lookup_field)
        owner = obj if lookup == "self" else getattr(obj, lookup, None)
        return owner == user
