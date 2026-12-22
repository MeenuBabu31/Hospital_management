"""Service helper for recording system activity logs."""
from apps.audit.models import ActivityLog


class ActivityAuditService:
    """Writes structured, non-sensitive activity audit events."""

    @staticmethod
    def log(
        *,
        actor=None,
        action: str,
        resource_type: str,
        resource_id: str = "",
        summary: str,
        metadata: dict | None = None,
        ip_address: str | None = None,
    ) -> ActivityLog:
        actor_role = ""
        if actor and getattr(actor, "is_authenticated", False):
            actor_role = (
                f"{actor.primary_role}:{actor.staff_subtype}"
                if actor.staff_subtype != "NONE"
                else actor.primary_role
            )
        return ActivityLog.objects.create(
            actor=actor if (actor and getattr(actor, "is_authenticated", False)) else None,
            actor_email=getattr(actor, "email", "system") or "system",
            actor_role=actor_role,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id),
            summary=summary[:255],
            metadata=metadata or {},
            ip_address=ip_address,
        )
