"""Post-process generated OpenAPI operations with common errors and access notes."""
import re


def _permission_for(callback, method):
    view_class = getattr(callback, "cls", None)
    if view_class is None:
        return None
    action = getattr(callback, "actions", {}).get(method.lower())
    permission_map = getattr(view_class, "permission_map", {}) or {}
    if action in permission_map:
        return permission_map[action]
    for permission_class in getattr(view_class, "permission_classes", ()):
        code = getattr(permission_class, "required_permission", None)
        if code:
            return code
    return None


def add_common_api_documentation(result, generator, request, public):
    """Describe common DRF error responses and each operation's access model."""
    endpoint_info = {}
    for path, _path_regex, method, callback in getattr(generator, "endpoints", ()):
        normalized_path = re.sub(r"<[^>]+>|\{[^}]+\}", "{id}", path)
        endpoint_info[("/" + normalized_path.lstrip("/"), method.lower())] = callback

    generic_error = {
        "description": "Request or access error. The object contains DRF error details.",
        "content": {"application/json": {"schema": {"type": "object"}}},
    }
    for path, path_item in result.get("paths", {}).items():
        for method, operation in path_item.items():
            if method not in {"get", "post", "put", "patch", "delete", "options", "head"}:
                continue
            callback = endpoint_info.get((path, method))
            protected = any(bool(requirement) for requirement in operation.get("security", []))
            permission = _permission_for(callback, method) if callback else None
            description = operation.get("description", "").strip()
            access = (
                "Authentication: Bearer JWT. Access is also subject to Hybrid RBAC and object-level permissions."
                if protected else "Authentication: public endpoint."
            )
            if permission:
                access += f" Required permission: `{permission}`."
            elif protected:
                access += " The required permission is resolved from the active role, staff subtype, and resource assignment."
            operation["description"] = (description + "\n\n" + access).strip()
            if permission:
                operation["x-required-permission"] = permission

            responses = operation.setdefault("responses", {})
            if protected:
                responses.setdefault("401", {**generic_error, "description": "Authentication credentials are missing or invalid."})
                responses.setdefault("403", {**generic_error, "description": "The authenticated user lacks the required Hybrid RBAC permission."})
            has_query_parameters = any(param.get("in") == "query" for param in operation.get("parameters", []))
            if (method in {"post", "put", "patch"} and "requestBody" in operation) or has_query_parameters:
                responses.setdefault("400", {**generic_error, "description": "Request validation failed."})
            if "{" in path:
                responses.setdefault("404", {**generic_error, "description": "The requested resource was not found or is outside the caller's access scope."})
    return result
