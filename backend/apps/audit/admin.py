"""Django admin registration for system activity logs."""
from django.contrib import admin

from apps.audit.models import ActivityLog


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ["created_at", "action", "resource_type", "actor_email", "summary"]
    list_filter = ["action", "resource_type"]
    search_fields = ["actor_email", "summary", "resource_id"]
    readonly_fields = [
        "id", "actor", "actor_email", "actor_role", "action", "resource_type",
        "resource_id", "summary", "metadata", "ip_address", "created_at",
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
