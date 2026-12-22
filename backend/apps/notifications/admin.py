"""Django admin registration for notifications."""
from django.contrib import admin

from apps.notifications.models import Notification


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ["created_at", "recipient", "category", "title", "is_read", "channel_email_sent", "channel_sms_sent"]
    list_filter = ["category", "is_read", "channel_email_sent", "channel_sms_sent"]
    search_fields = ["recipient__email", "title", "message"]
