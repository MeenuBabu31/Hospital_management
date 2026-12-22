"""URL routes for audit logs."""
from django.urls import path

from apps.audit.views import ActivityLogListView

app_name = "audit"

urlpatterns = [
    path("activities/", ActivityLogListView.as_view(), name="activities"),
]
