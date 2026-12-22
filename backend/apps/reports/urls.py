"""URL routes for hospital reports."""
from django.urls import path

from apps.reports.views import AdminDashboardSummaryView, DailyReportExportView, DailyReportView, OPPaymentReportView

app_name = "reports"

urlpatterns = [
    path("dashboard/", AdminDashboardSummaryView.as_view(), name="dashboard"),
    path("daily/", DailyReportView.as_view(), name="daily"),
    path("daily/export/", DailyReportExportView.as_view(), name="daily-export"),
    path("op-payments/", OPPaymentReportView.as_view(), name="op-payments"),
]
