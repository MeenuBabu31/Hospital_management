"""Tests for pharmacy inventory, stock purchases, expiry enforcement, dispensing, and alerts."""
from datetime import date, time, timedelta

from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.appointments.models import Appointment
from apps.departments.models import Department
from apps.doctors.models import DoctorSchedule
from apps.doctors.services import DoctorAccountService
from apps.patients.models import PatientProfile
from apps.pharmacy.models import Medicine, MedicineBatch, MedicineCategory
from apps.prescriptions.models import Prescription, PrescriptionItem
from apps.rbac.services import RBACService
from apps.staff.services import StaffAccountService
from apps.users.models import PrimaryRole, StaffSubtype, User
from apps.users.services import AuthService


class PharmacyWorkflowTests(APITestCase):
    def setUp(self):
        RBACService.seed_default_assignments()
        self.admin = User.objects.create_user(
            email="admin@medicare.local",
            password="StrongPassword123!",
            full_name="Admin",
            primary_role=PrimaryRole.ADMIN,
            is_email_verified=True,
        )
        self.pharmacist_profile = StaffAccountService.create_staff_account(
            actor=self.admin,
            email="pharma@medicare.local",
            password="StrongPassword123!",
            full_name="Pharm Priya",
            staff_subtype=StaffSubtype.PHARMACIST,
            employee_code="EMP-PH-01",
        )
        self.cleaner_profile = StaffAccountService.create_staff_account(
            actor=self.admin,
            email="clean@medicare.local",
            password="StrongPassword123!",
            full_name="Cleaner Raju",
            staff_subtype=StaffSubtype.CLEANING,
            employee_code="EMP-CL-01",
        )
        self.dept = Department.objects.create(name="General Medicine", code="GEN")
        self.doctor = DoctorAccountService.create_doctor_account(
            actor=self.admin,
            email="doc@medicare.local",
            password="StrongPassword123!",
            full_name="Dr. Meera",
            department=self.dept,
            specialization="Physician",
            license_number="LIC-2001",
        )
        self.patient_user = User.objects.create_user(
            email="pat@medicare.local",
            password="StrongPassword123!",
            full_name="Patient Kumar",
            primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )
        self.patient_profile = PatientProfile.objects.get(user=self.patient_user)
        appt = Appointment.objects.create(
            reference_number="APT-20261214-TEST01",
            patient=self.patient_profile,
            doctor=self.doctor,
            department=self.dept,
            appointment_date=date.today() + timedelta(days=1),
            start_time=time(10, 0),
            end_time=time(10, 15),
            booking_number=1,
        )
        self.rx = Prescription.objects.create(
            appointment=appt,
            patient=self.patient_profile,
            doctor=self.doctor,
            diagnosis_summary="Fever",
        )
        self.category = MedicineCategory.objects.create(name="Analgesic")
        self.medicine = Medicine.objects.create(
            name="Paracetamol 500mg",
            category=self.category,
            sku="PARA-500",
            reorder_level=15,
        )
        self.rx_item = PrescriptionItem.objects.create(
            prescription=self.rx,
            medicine=self.medicine,
            medicine_name="Paracetamol 500mg",
            dosage="500mg",
            frequency="TID",
            duration_days=3,
            quantity=10,
        )

    def _auth_as(self, user):
        tokens = AuthService.issue_tokens(user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

    def test_purchase_dispense_low_stock_alert_and_subtype_block(self):
        # Cleaning staff is blocked from pharmacy endpoints
        self._auth_as(self.cleaner_profile.user)
        self.assertEqual(
            self.client.get(reverse("pharmacy:dashboard")).status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Pharmacist records purchase
        self._auth_as(self.pharmacist_profile.user)
        purchase_resp = self.client.post(
            reverse("pharmacy:purchases"),
            {
                "medicine": str(self.medicine.id),
                "batch_number": "BATCH-01",
                "expiry_date": (date.today() + timedelta(days=15)).isoformat(),
                "quantity": 20,
                "unit_cost": "2.50",
                "supplier_name": "MedSupply Co",
            },
            format="json",
        )
        self.assertEqual(purchase_resp.status_code, status.HTTP_201_CREATED)
        batch_id = purchase_resp.data["batch"]

        # Dispense 10 units -> drops stock to 10 (<= reorder_level 15)
        dispense_resp = self.client.post(
            reverse("pharmacy:dispenses"),
            {
                "prescription": str(self.rx.id),
                "prescription_item": str(self.rx_item.id),
                "batch": batch_id,
                "quantity": 10,
                "mark_prescription_dispensed": True,
            },
            format="json",
        )
        self.assertEqual(dispense_resp.status_code, status.HTTP_201_CREATED)
        self.medicine.refresh_from_db()
        self.rx.refresh_from_db()
        self.assertEqual(self.medicine.total_quantity, 10)
        self.assertTrue(self.rx.is_dispensed)

        # Alerts endpoint shows low-stock & expiring-soon batch
        alerts_resp = self.client.get(reverse("pharmacy:alerts"))
        self.assertEqual(alerts_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(alerts_resp.data["low_stock"]), 1)
        self.assertEqual(len(alerts_resp.data["expiring_soon"]), 1)

        # Expired batch cannot be dispensed
        expired_batch = MedicineBatch.objects.create(
            medicine=self.medicine,
            batch_number="BATCH-EXP",
            expiry_date=date.today() - timedelta(days=1),
            quantity_received=5,
            quantity_remaining=5,
        )
        bad_dispense = self.client.post(
            reverse("pharmacy:dispenses"),
            {"prescription": str(self.rx.id), "prescription_item": str(self.rx_item.id), "batch": str(expired_batch.id), "quantity": 1},
            format="json",
        )
        self.assertEqual(bad_dispense.status_code, status.HTTP_400_BAD_REQUEST)

    def test_dispense_requires_matching_item_and_caps_quantity(self):
        self._auth_as(self.pharmacist_profile.user)
        batch = MedicineBatch.objects.create(
            medicine=self.medicine, batch_number="VALID-01",
            expiry_date=date.today() + timedelta(days=20),
            quantity_received=20, quantity_remaining=20,
        )
        url = reverse("pharmacy:dispenses")
        missing_item = self.client.post(
            url, {"prescription": str(self.rx.id), "batch": str(batch.id), "quantity": 1}, format="json"
        )
        self.assertEqual(missing_item.status_code, status.HTTP_400_BAD_REQUEST)
        too_much = self.client.post(
            url, {"prescription": str(self.rx.id), "prescription_item": str(self.rx_item.id),
                  "batch": str(batch.id), "quantity": 11}, format="json"
        )
        self.assertEqual(too_much.status_code, status.HTTP_400_BAD_REQUEST)
