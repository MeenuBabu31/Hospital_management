"""Report aggregation and PDF/Excel generation services."""
from datetime import date
from io import BytesIO

from django.db.models import Count, Q, Sum
from django.utils import timezone
from openpyxl import Workbook
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.appointments.models import Appointment, AppointmentStatus
from apps.departments.models import Department
from apps.doctors.models import DoctorLeave, DoctorProfile, LeaveStatus
from apps.patients.models import PatientProfile
from apps.pharmacy.services import PharmacyService
from apps.staff.models import StaffProfile
from apps.patients.models import OPPayment


class ReportService:
    """Aggregates hospital KPIs and generates daily doctor-wise and department-wise exports."""

    @staticmethod
    def get_admin_dashboard_summary(target_date: date | None = None) -> dict:
        target = target_date or timezone.localdate()
        alerts = PharmacyService.get_alerts(expiry_days=30)
        today_appts = Appointment.objects.filter(appointment_date=target).filter(
            Q(patient__isnull=True) | Q(patient__user__is_deleted=False),
            doctor__user__is_deleted=False,
        )

        return {
            "date": target.isoformat(),
            "totals": {
                "departments": Department.objects.filter(is_active=True).count(),
                "doctors": DoctorProfile.objects.filter(user__is_active=True, user__is_deleted=False).count(),
                "patients": PatientProfile.objects.filter(user__is_active=True, user__is_deleted=False).count(),
                "staff": StaffProfile.objects.filter(is_active=True, user__is_active=True, user__is_deleted=False).count(),
            },
            "today_appointments": {
                "total": today_appts.count(),
                "booked": today_appts.filter(status=AppointmentStatus.BOOKED).count(),
                "confirmed": today_appts.filter(status=AppointmentStatus.CONFIRMED).count(),
                "completed": today_appts.filter(status=AppointmentStatus.COMPLETED).count(),
                "cancelled": today_appts.filter(status=AppointmentStatus.CANCELLED).count(),
                "affected_by_leave": today_appts.filter(status=AppointmentStatus.AFFECTED_BY_LEAVE).count(),
            },
            "pending_doctor_leaves": DoctorLeave.objects.filter(status=LeaveStatus.PENDING).count(),
            "pharmacy_alerts": {
                "low_stock_count": len(alerts["low_stock"]),
                "expiring_soon_count": len(alerts["expiring_soon"]),
                "expired_count": len(alerts["expired_batches"]),
            },
        }

    @staticmethod
    def get_op_payment_report(start_date: date | None = None, end_date: date | None = None) -> dict:
        payments = OPPayment.objects.select_related("patient__user", "recorded_by")
        if start_date:
            payments = payments.filter(created_at__date__gte=start_date)
        if end_date:
            payments = payments.filter(created_at__date__lte=end_date)
        paid = OPPayment.objects.filter(status=OPPayment.Status.PAID)
        if start_date:
            paid = paid.filter(paid_at__date__gte=start_date)
        if end_date:
            paid = paid.filter(paid_at__date__lte=end_date)

        def total(queryset):
            return queryset.aggregate(value=Sum("amount"))["value"] or 0

        rows = list(payments.order_by("-created_at"))
        return {
            "start_date": start_date,
            "end_date": end_date,
            "collections": {
                "initial": total(paid.filter(cycle_number=1)),
                "renewal": total(paid.filter(cycle_number__gt=1)),
                "cash": total(paid.filter(method=OPPayment.Method.CASH)),
                "online": total(paid.filter(method=OPPayment.Method.ONLINE)),
            },
            "pending_amount": total(payments.filter(status=OPPayment.Status.PENDING)),
            "failed_amount": total(payments.filter(status=OPPayment.Status.FAILED)),
            "payments": [
                {
                    "id": str(item.pk),
                    "reference": item.transaction_reference,
                    "patient_name": "Deleted Patient" if item.patient.user.is_deleted else item.patient.user.full_name,
                    "patient_id": str(item.patient_id),
                    "cycle_number": item.cycle_number,
                    "payment_type": item.payment_type,
                    "amount": item.amount,
                    "status": item.status,
                    "method": item.method,
                    "created_at": item.created_at,
                    "paid_at": item.paid_at,
                    "recorded_by": item.recorded_by.full_name if item.recorded_by_id else None,
                }
                for item in rows
            ],
        }

    @staticmethod
    def get_daily_report_data(target_date: date | None = None) -> dict:
        target = target_date or timezone.localdate()
        base = Appointment.objects.filter(appointment_date=target)

        doctor_rows = list(
            base.values("doctor_id", "doctor__user__full_name", "department__name")
            .annotate(
                total=Count("id"),
                booked=Count("id", filter=Q(status=AppointmentStatus.BOOKED)),
                confirmed=Count("id", filter=Q(status=AppointmentStatus.CONFIRMED)),
                completed=Count("id", filter=Q(status=AppointmentStatus.COMPLETED)),
                cancelled=Count("id", filter=Q(status=AppointmentStatus.CANCELLED)),
                affected_by_leave=Count("id", filter=Q(status=AppointmentStatus.AFFECTED_BY_LEAVE)),
            )
            .order_by("doctor__user__full_name")
        )

        department_rows = list(
            base.values("department_id", "department__name", "department__code")
            .annotate(
                total=Count("id"),
                booked=Count("id", filter=Q(status=AppointmentStatus.BOOKED)),
                confirmed=Count("id", filter=Q(status=AppointmentStatus.CONFIRMED)),
                completed=Count("id", filter=Q(status=AppointmentStatus.COMPLETED)),
                cancelled=Count("id", filter=Q(status=AppointmentStatus.CANCELLED)),
                affected_by_leave=Count("id", filter=Q(status=AppointmentStatus.AFFECTED_BY_LEAVE)),
            )
            .order_by("department__name")
        )

        return {
            "date": target.isoformat(),
            "doctor_wise": [
                {
                    "doctor_id": str(row["doctor_id"]),
                    "doctor_name": row["doctor__user__full_name"],
                    "department_name": row["department__name"],
                    "total": row["total"],
                    "booked": row["booked"],
                    "confirmed": row["confirmed"],
                    "completed": row["completed"],
                    "cancelled": row["cancelled"],
                    "affected_by_leave": row["affected_by_leave"],
                }
                for row in doctor_rows
            ],
            "department_wise": [
                {
                    "department_id": str(row["department_id"]),
                    "department_name": row["department__name"],
                    "department_code": row["department__code"],
                    "total": row["total"],
                    "booked": row["booked"],
                    "confirmed": row["confirmed"],
                    "completed": row["completed"],
                    "cancelled": row["cancelled"],
                    "affected_by_leave": row["affected_by_leave"],
                }
                for row in department_rows
            ],
        }

    @classmethod
    def export_excel(cls, target_date: date | None = None) -> bytes:
        report = cls.get_daily_report_data(target_date)
        wb = Workbook()

        ws_doc = wb.active
        ws_doc.title = "Doctor-Wise"
        ws_doc.append(["Date", "Doctor", "Department", "Total", "Booked", "Confirmed", "Completed", "Cancelled", "Affected by Leave"])
        for row in report["doctor_wise"]:
            ws_doc.append([
                report["date"],
                row["doctor_name"],
                row["department_name"],
                row["total"],
                row["booked"],
                row["confirmed"],
                row["completed"],
                row["cancelled"],
                row["affected_by_leave"],
            ])

        ws_dept = wb.create_sheet(title="Department-Wise")
        ws_dept.append(["Date", "Department", "Code", "Total", "Booked", "Confirmed", "Completed", "Cancelled", "Affected by Leave"])
        for row in report["department_wise"]:
            ws_dept.append([
                report["date"],
                row["department_name"],
                row["department_code"],
                row["total"],
                row["booked"],
                row["confirmed"],
                row["completed"],
                row["cancelled"],
                row["affected_by_leave"],
            ])

        buffer = BytesIO()
        wb.save(buffer)
        return buffer.getvalue()

    @classmethod
    def export_pdf(cls, target_date: date | None = None) -> bytes:
        report = cls.get_daily_report_data(target_date)
        buffer = BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=letter)
        styles = getSampleStyleSheet()
        elements = [
            Paragraph(f"MediCare Daily Hospital Report - {report['date']}", styles["Title"]),
            Spacer(1, 12),
            Paragraph("Doctor-Wise Appointment Summary", styles["Heading2"]),
        ]

        doc_table_data = [["Doctor", "Department", "Total", "Booked", "Confirmed", "Completed", "Cancelled", "Leave Impact"]]
        for row in report["doctor_wise"]:
            doc_table_data.append([
                row["doctor_name"],
                row["department_name"],
                row["total"],
                row["booked"],
                row["confirmed"],
                row["completed"],
                row["cancelled"],
                row["affected_by_leave"],
            ])
        if len(doc_table_data) == 1:
            doc_table_data.append(["No appointments recorded", "-", 0, 0, 0, 0, 0, 0])

        table_style = TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.whitesmoke),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
        ])
        doc_table = Table(doc_table_data, repeatRows=1)
        doc_table.setStyle(table_style)
        elements.extend([doc_table, Spacer(1, 16), Paragraph("Department-Wise Appointment Summary", styles["Heading2"])])

        dept_table_data = [["Department", "Code", "Total", "Booked", "Confirmed", "Completed", "Cancelled", "Leave Impact"]]
        for row in report["department_wise"]:
            dept_table_data.append([
                row["department_name"],
                row["department_code"],
                row["total"],
                row["booked"],
                row["confirmed"],
                row["completed"],
                row["cancelled"],
                row["affected_by_leave"],
            ])
        if len(dept_table_data) == 1:
            dept_table_data.append(["No appointments recorded", "-", 0, 0, 0, 0, 0, 0])

        dept_table = Table(dept_table_data, repeatRows=1)
        dept_table.setStyle(table_style)
        elements.append(dept_table)

        doc.build(elements)
        return buffer.getvalue()
