"""Tests for daily doctor-wise/department-wise reports, PDF/Excel exports, staff tasks, and audit logs."""
from datetime import date, time

from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.appointments.models import Appointment
from apps.departments.models import Department
from apps.doctors.services import DoctorAccountService
from apps.patients.models import PatientProfile
from apps.rbac.services import RBACService
from apps.staff.models import TaskStatus
from apps.staff.services import StaffAccountService
from apps.users.models import PrimaryRole, StaffSubtype, User
from apps.users.services import AuthService


class ReportsAndStaffTaskTests(APITestCase):
    def setUp(self):
        RBACService.seed_default_assignments()
        self.admin = User.objects.create_user(
            email="admin@medicare.local",
            password="StrongPassword123!",
            full_name="Hospital Admin",
            primary_role=PrimaryRole.ADMIN,
            is_email_verified=True,
        )
        self.dept = Department.objects.create(name="Orthopedics", code="ORTH")
        self.doctor = DoctorAccountService.create_doctor_account(
            actor=self.admin,
            email="ortho@medicare.local",
            password="StrongPassword123!",
            full_name="Dr. Kiran",
            department=self.dept,
            specialization="Orthopedist",
            license_number="LIC-3001",
        )
        self.nurse = StaffAccountService.create_staff_account(
            actor=self.admin,
            email="nurse@medicare.local",
            password="StrongPassword123!",
            full_name="Nurse Anita",
            staff_subtype=StaffSubtype.NURSE,
            employee_code="EMP-NR-01",
            department=self.dept,
        )
        self.patient_user = User.objects.create_user(
            email="patient@medicare.local",
            password="StrongPassword123!",
            full_name="Patient Leo",
            primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )
        Appointment.objects.create(
            reference_number="APT-20261214-RPT01",
            patient=PatientProfile.objects.get(user=self.patient_user),
            doctor=self.doctor,
            department=self.dept,
            appointment_date=date.today(),
            start_time=time(11, 0),
            end_time=time(11, 15),
            booking_number=1,
        )

    def _auth_as(self, user):
        tokens = AuthService.issue_tokens(user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

    def test_daily_reports_and_pdf_excel_exports(self):
        self._auth_as(self.admin)

        summary_resp = self.client.get(reverse("reports:dashboard"))
        self.assertEqual(summary_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(summary_resp.data["today_appointments"]["total"], 1)

        daily_resp = self.client.get(reverse("reports:daily"))
        self.assertEqual(daily_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(daily_resp.data["doctor_wise"]), 1)
        self.assertEqual(len(daily_resp.data["department_wise"]), 1)

        pdf_resp = self.client.get(f"{reverse('reports:daily-export')}?export_format=pdf")
        self.assertEqual(pdf_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(pdf_resp["Content-Type"], "application/pdf")
        self.assertTrue(pdf_resp.content.startswith(b"%PDF"))

        xlsx_resp = self.client.get(f"{reverse('reports:daily-export')}?export_format=excel")
        self.assertEqual(xlsx_resp.status_code, status.HTTP_200_OK)
        self.assertIn("spreadsheetml.sheet", xlsx_resp["Content-Type"])
        self.assertTrue(xlsx_resp.content.startswith(b"PK"))

        audit_resp = self.client.get(reverse("audit:activities"))
        self.assertEqual(audit_resp.status_code, status.HTTP_200_OK)
        self.assertGreaterEqual(audit_resp.data["count"], 2)

    def test_staff_task_assignment_and_own_completion(self):
        self._auth_as(self.admin)
        task_resp = self.client.post(
            reverse("staff:task-list"),
            {
                "title": "Prepare Ortho Ward",
                "description": "Sanitize and ready beds",
                "assigned_to": str(self.nurse.id),
                "department": str(self.dept.id),
                "priority": "HIGH",
            },
            format="json",
        )
        self.assertEqual(task_resp.status_code, status.HTTP_201_CREATED)
        task_id = task_resp.data["id"]

        self._auth_as(self.nurse.user)
        list_resp = self.client.get(reverse("staff:task-list"))
        self.assertEqual(list_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(list_resp.data["count"], 1)

        done_resp = self.client.post(
            reverse("staff:task-update-status", args=[task_id]),
            {"status": TaskStatus.COMPLETED},
            format="json",
        )
        self.assertEqual(done_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(done_resp.data["status"], TaskStatus.COMPLETED)
