"""API views for admin dashboard summary, daily reports, and PDF/Excel downloads."""
from datetime import date

from django.http import HttpResponse
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import serializers
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema, inline_serializer

from apps.audit.services import ActivityAuditService
from apps.rbac.permissions import require_permission
from apps.reports.services import ReportService
from apps.schema_serializers import DetailResponseSerializer


REPORT_DATE_PARAMETER = OpenApiParameter("date", OpenApiTypes.DATE, required=False, description="Report date (YYYY-MM-DD). Defaults to today.")
REPORT_ROW_FIELDS = {"doctor_id": serializers.UUIDField(required=False), "doctor_name": serializers.CharField(required=False), "department_id": serializers.UUIDField(required=False), "department_name": serializers.CharField(required=False), "department_code": serializers.CharField(required=False), "total": serializers.IntegerField(), "booked": serializers.IntegerField(), "confirmed": serializers.IntegerField(), "completed": serializers.IntegerField(), "cancelled": serializers.IntegerField(), "affected_by_leave": serializers.IntegerField()}
DAILY_REPORT_RESPONSE = inline_serializer(name="DailyReportResponse", fields={"date": serializers.DateField(), "doctor_wise": inline_serializer(name="DoctorReportRow", fields=REPORT_ROW_FIELDS, many=True), "department_wise": inline_serializer(name="DepartmentReportRow", fields=REPORT_ROW_FIELDS, many=True)})


def _parse_report_date(request) -> date | None:
    date_str = request.query_params.get("date")
    if not date_str:
        return None
    return date.fromisoformat(date_str)


class AdminDashboardSummaryView(APIView):
    permission_classes = [require_permission("report.view_daily")]

    @extend_schema(parameters=[REPORT_DATE_PARAMETER], responses={200: inline_serializer(name="AdminDashboardSummaryResponse", fields={"date": serializers.DateField(), "totals": serializers.DictField(child=serializers.IntegerField()), "today_appointments": serializers.DictField(child=serializers.IntegerField()), "pending_doctor_leaves": serializers.IntegerField(), "pharmacy_alerts": serializers.DictField(child=serializers.IntegerField())}), 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer}, description="Authenticated; requires report.view_daily.")

    def get(self, request):
        try:
            target = _parse_report_date(request)
        except ValueError:
            return Response({"detail": "Invalid date format. Use YYYY-MM-DD."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ReportService.get_admin_dashboard_summary(target), status=status.HTTP_200_OK)


class DailyReportView(APIView):
    permission_classes = [require_permission("report.view_daily")]

    @extend_schema(parameters=[REPORT_DATE_PARAMETER], responses={200: DAILY_REPORT_RESPONSE, 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer}, description="Authenticated; requires report.view_daily.")

    def get(self, request):
        try:
            target = _parse_report_date(request)
        except ValueError:
            return Response({"detail": "Invalid date format. Use YYYY-MM-DD."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ReportService.get_daily_report_data(target), status=status.HTTP_200_OK)


class DailyReportExportView(APIView):
    permission_classes = [require_permission("report.export")]

    @extend_schema(
        parameters=[REPORT_DATE_PARAMETER, OpenApiParameter("export_format", OpenApiTypes.STR, enum=["pdf", "excel"], required=False, description="Export format; defaults to pdf.")],
        responses={200: OpenApiResponse(response=OpenApiTypes.BINARY, description="PDF or XLSX report download."), 400: DetailResponseSerializer, 401: DetailResponseSerializer, 403: DetailResponseSerializer},
        description="Authenticated; requires report.export. Returns a PDF or XLSX file based on export_format.",
    )

    def get(self, request):
        try:
            target = _parse_report_date(request)
        except ValueError:
            return Response({"detail": "Invalid date format. Use YYYY-MM-DD."}, status=status.HTTP_400_BAD_REQUEST)

        fmt = request.query_params.get("export_format", "pdf").lower()
        date_label = (target or date.today()).isoformat()

        if fmt == "excel":
            content = ReportService.export_excel(target)
            response = HttpResponse(
                content,
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            response["Content-Disposition"] = f'attachment; filename="medicare_report_{date_label}.xlsx"'
        elif fmt == "pdf":
            content = ReportService.export_pdf(target)
            response = HttpResponse(content, content_type="application/pdf")
            response["Content-Disposition"] = f'attachment; filename="medicare_report_{date_label}.pdf"'
        else:
            return Response(
                {"detail": "Unsupported export_format. Use 'pdf' or 'excel'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ActivityAuditService.log(
            actor=request.user,
            action="REPORT_EXPORTED",
            resource_type="DailyReport",
            resource_id=date_label,
            summary=f"Exported daily {fmt.upper()} report for {date_label}",
        )
        return response


class OPPaymentReportView(APIView):
    permission_classes = [require_permission("report.view_daily")]

    def get(self, request):
        try:
            start = date.fromisoformat(request.query_params["start_date"]) if request.query_params.get("start_date") else None
            end = date.fromisoformat(request.query_params["end_date"]) if request.query_params.get("end_date") else None
        except ValueError:
            return Response({"detail": "Dates must use YYYY-MM-DD format."}, status=status.HTTP_400_BAD_REQUEST)
        if start and end and start > end:
            return Response({"detail": "Start date cannot follow end date."}, status=status.HTTP_400_BAD_REQUEST)
        return Response(ReportService.get_op_payment_report(start, end), status=status.HTTP_200_OK)
