"""Tests for doctors, schedules, conflict-free appointments, isolation, prescriptions, and emergency leave."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, time, timedelta
from threading import Barrier

from django.core import mail
from django.db import IntegrityError, close_old_connections, transaction
from django.urls import reverse
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.appointments.models import Appointment, AppointmentStatus
from apps.appointments.services import AppointmentService
from apps.audit.models import ActivityLog
from apps.departments.models import Department
from apps.doctors.models import DoctorProfile, DoctorSchedule, LeaveType
from apps.doctors.services import DoctorAvailabilityService
from apps.doctors.services import DoctorAccountService
from apps.notifications.models import Notification
from apps.patients.models import OPPayment
from apps.patients.op_services import OPService
from apps.rbac.services import RBACService
from apps.staff.models import StaffTask, TaskStatus
from apps.staff.services import StaffAccountService
from apps.users.models import PrimaryRole, StaffSubtype, User
from apps.users.services import AuthService


class AppointmentAndLeaveWorkflowTests(APITestCase):
    def setUp(self):
        RBACService.seed_default_assignments()
        self.admin = User.objects.create_user(
            email="admin@medicare.local",
            password="StrongPassword123!",
            full_name="Hospital Admin",
            primary_role=PrimaryRole.ADMIN,
            is_email_verified=True,
        )
        self.dept = Department.objects.create(name="Cardiology", code="CARD", floor_location="2nd Floor")
        self.doc1 = DoctorAccountService.create_doctor_account(
            actor=self.admin,
            email="doc1@medicare.local",
            password="StrongPassword123!",
            full_name="Dr. Asha",
            department=self.dept,
            specialization="Cardiologist",
            license_number="LIC-1001",
            consultation_duration_minutes=30,
        )
        self.doc2 = DoctorAccountService.create_doctor_account(
            actor=self.admin,
            email="doc2@medicare.local",
            password="StrongPassword123!",
            full_name="Dr. Vikram",
            department=self.dept,
            specialization="Cardiologist",
            license_number="LIC-1002",
            consultation_duration_minutes=30,
        )
        self.patient1 = User.objects.create_user(
            email="p1@medicare.local",
            password="StrongPassword123!",
            full_name="Patient One",
            phone="9999900001",
            primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )
        self.patient2 = User.objects.create_user(
            email="p2@medicare.local",
            password="StrongPassword123!",
            full_name="Patient Two",
            phone="9999900002",
            primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )
        # Existing check-in workflow tests exercise appointment permissions. Keep their
        # patient OP registrations paid so they can reach those checks.
        for patient in (self.patient1, self.patient2):
            payment, _ = OPPayment.objects.get_or_create(
                patient=patient.patient_profile,
                cycle_number=1,
                defaults={"amount": "150.00"},
            )
            payment.status = OPPayment.Status.PAID
            payment.method = OPPayment.Method.CASH
            payment.valid_from = timezone.localdate()
            payment.valid_through = timezone.localdate() + timedelta(days=13)
            payment.paid_at = timezone.now()
            payment.save(update_fields=["status", "method", "valid_from", "valid_through", "paid_at"])

        self.target_date = date.today() + timedelta(days=2)
        for doc in (self.doc1, self.doc2):
            DoctorSchedule.objects.create(
                doctor=doc,
                day_of_week=self.target_date.weekday(),
                start_time=time(9, 0),
                end_time=time(11, 0),
            )

    def _auth_as(self, user):
        tokens = AuthService.issue_tokens(user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

    def test_conflict_prevention_and_cross_patient_doctor_isolation(self):
        self._auth_as(self.patient1)
        book_url = reverse("appointments:appointment-book")
        resp1 = self.client.post(
            book_url,
            {
                "doctor": str(self.doc1.id),
                "appointment_date": self.target_date.isoformat(),
                "start_time": "09:00",
                "reason": "Chest checkup",
            },
            format="json",
        )
        self.assertEqual(resp1.status_code, status.HTTP_201_CREATED)
        appt_id = resp1.data["id"]

        duplicate = self.client.post(
            book_url,
            {
                "doctor": str(self.doc1.id),
                "appointment_date": self.target_date.isoformat(),
                "start_time": "09:00",
                "reason": "Duplicate request",
            },
            format="json",
        )
        self.assertEqual(duplicate.status_code, status.HTTP_400_BAD_REQUEST)

        # Multiple patients may book the same available time.
        self._auth_as(self.patient2)
        second_booking = self.client.post(
            book_url,
            {
                "doctor": str(self.doc1.id),
                "appointment_date": self.target_date.isoformat(),
                "start_time": "09:00",
                "reason": "Overlap",
            },
            format="json",
        )
        self.assertEqual(second_booking.status_code, status.HTTP_201_CREATED)
        cancelled_appointment_id = second_booking.data["id"]

        # Patient 2 cannot view Patient 1's appointment
        detail_url = reverse("appointments:appointment-detail", args=[appt_id])
        self.assertEqual(self.client.get(detail_url).status_code, status.HTTP_404_NOT_FOUND)

        # Doctor 2 cannot view or prescribe for Doctor 1's appointment
        self._auth_as(self.doc2.user)
        self.assertEqual(self.client.get(detail_url).status_code, status.HTTP_404_NOT_FOUND)
        patient_detail = reverse("patients:patient-detail", args=[self.patient1.patient_profile.id])
        self.assertEqual(self.client.get(patient_detail).status_code, status.HTTP_404_NOT_FOUND)
        rx_url = reverse("prescriptions:prescription-list")
        bad_rx = self.client.post(
            rx_url,
            {
                "appointment": appt_id,
                "diagnosis_summary": "Unauthorized",
                "items": [{"medicine_name": "Aspirin", "dosage": "75mg", "frequency": "OD", "duration_days": 5, "quantity": 5}],
            },
            format="json",
        )
        self.assertEqual(bad_rx.status_code, status.HTTP_403_FORBIDDEN)

        # The assigned doctor still cannot prescribe before a consultation begins.
        self._auth_as(self.doc1.user)
        premature_rx = self.client.post(
            rx_url,
            {"appointment": appt_id, "diagnosis_summary": "Premature prescription"},
            format="json",
        )
        self.assertEqual(premature_rx.status_code, status.HTTP_400_BAD_REQUEST)
        Appointment.objects.filter(pk=cancelled_appointment_id).update(status=AppointmentStatus.CANCELLED)
        cancelled_rx = self.client.post(
            rx_url,
            {"appointment": cancelled_appointment_id, "diagnosis_summary": "Cancelled visit"},
            format="json",
        )
        self.assertEqual(cancelled_rx.status_code, status.HTTP_400_BAD_REQUEST)

        # Doctor 1 drafts the prescription during the active consultation.
        Appointment.objects.filter(pk=appt_id).update(
            status=AppointmentStatus.IN_CONSULTATION,
            consultation_started_at=timezone.now(),
        )
        self._auth_as(self.doc1.user)
        self.assertEqual(self.client.get(detail_url).status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get(patient_detail).status_code, status.HTTP_200_OK)
        ok_rx = self.client.post(
            rx_url,
            {
                "appointment": appt_id,
                "diagnosis_summary": "Routine cardiac follow-up",
                "reason_for_visit": "Intermittent chest discomfort",
                "clinical_observations": "Stable, reviewed ECG",
                "doctor_advice": "Continue activity as tolerated",
                "items": [
                    {"medicine_name": "Aspirin", "dosage": "75mg", "frequency": "OD", "duration_days": 5, "quantity": 5, "route": "Oral", "food_instruction": "After food"},
                    {"medicine_name": "Vitamin D", "dosage": "1000 IU", "frequency": "OD", "duration_days": 30, "quantity": 30},
                ],
                "lab_tests": [
                    {"name": "CBC", "reason": "Routine review", "instructions": "Fasting not required"},
                    {"name": "Lipid panel", "reason": "Cardiac risk review", "recommended_date": self.target_date.isoformat()},
                ],
            },
            format="json",
        )
        self.assertEqual(ok_rx.status_code, status.HTTP_201_CREATED)
        self.assertFalse(ok_rx.data["is_published"])
        self.assertEqual(len(ok_rx.data["items"]), 2)
        self.assertEqual(len(ok_rx.data["lab_tests"]), 2)

        # Patients cannot see a draft. Completion publishes it and then exposes it
        # only to the matching patient's account.
        self._auth_as(self.patient1)
        self.assertEqual(self.client.get(rx_url).data["count"], 0)
        self._auth_as(self.doc1.user)
        completed = self.client.post(
            reverse("appointments:appointment-update-status", args=[appt_id]),
            {"status": AppointmentStatus.COMPLETED}, format="json",
        )
        self.assertEqual(completed.status_code, status.HTTP_200_OK)
        self.assertEqual(completed.data["prescription_status"], "PUBLISHED")
        self.assertTrue(self.client.get(reverse("prescriptions:prescription-detail", args=[ok_rx.data["id"]])).data["is_published"])
        self._auth_as(self.patient1)
        patient_prescriptions = self.client.get(rx_url)
        self.assertEqual(patient_prescriptions.data["count"], 1)
        self.assertEqual(patient_prescriptions.data["results"][0]["id"], ok_rx.data["id"])
        self._auth_as(self.patient2)
        self.assertEqual(self.client.get(rx_url).data["count"], 0)
        self.assertEqual(
            self.client.get(reverse("prescriptions:prescription-detail", args=[ok_rx.data["id"]])).status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self._auth_as(self.patient1)
        pdf = self.client.get(reverse("prescriptions:prescription-pdf", args=[ok_rx.data["id"]]))
        self.assertEqual(pdf.status_code, status.HTTP_200_OK)
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        visit_pdf = self.client.get(reverse("appointments:appointment-visit-summary", args=[appt_id]))
        self.assertEqual(visit_pdf.status_code, status.HTTP_200_OK)
        self.assertTrue(visit_pdf.content.startswith(b"%PDF"))

        self._auth_as(self.doc1.user)
        revision = self.client.patch(
            reverse("prescriptions:prescription-detail", args=[ok_rx.data["id"]]),
            {"diagnosis_summary": "Updated cardiac assessment"},
            format="json",
        )
        self.assertEqual(revision.status_code, status.HTTP_200_OK)
        from apps.prescriptions.models import PrescriptionRevision
        saved_revision = PrescriptionRevision.objects.get(prescription_id=ok_rx.data["id"])
        self.assertEqual(saved_revision.snapshot["diagnosis_summary"], "Routine cardiac follow-up")

    def test_thirty_two_patients_can_book_same_session_with_sequential_numbers(self):
        patients = [self.patient1, self.patient2]
        for index in range(3, 33):
            patients.append(User.objects.create_user(
                email=f"session-patient-{index}@medicare.local",
                password="StrongPassword123!",
                full_name=f"Session Patient {index}",
                primary_role=PrimaryRole.PATIENT,
                is_email_verified=True,
            ))

        book_url = reverse("appointments:appointment-book")
        appointments = []
        booking_numbers = []
        for patient in patients:
            self._auth_as(patient)
            booked = self.client.post(book_url, {
                "doctor": str(self.doc1.id),
                "appointment_date": self.target_date.isoformat(),
                "start_time": "09:00",
            }, format="json")
            self.assertEqual(booked.status_code, status.HTTP_201_CREATED, booked.data)
            appointments.append(booked.data)
            booking_numbers.append(booked.data["booking_number"])
        self.assertEqual(booking_numbers, list(range(1, 33)))
        self.assertIn(time(9, 0), [slot["start_time"] for slot in DoctorAvailabilityService.get_available_slots(self.doc1, self.target_date)])

        self._auth_as(patients[0])
        cancelled = self.client.post(
            reverse("appointments:appointment-cancel", args=[appointments[0]["id"]]),
            {"reason": "No longer needed"}, format="json",
        )
        self.assertEqual(cancelled.status_code, status.HTTP_200_OK)
        next_patient = User.objects.create_user(
            email="after-cancel@medicare.local", password="StrongPassword123!",
            full_name="After Cancel", primary_role=PrimaryRole.PATIENT, is_email_verified=True,
        )
        self._auth_as(next_patient)
        next_booking = self.client.post(book_url, {
            "doctor": str(self.doc1.id), "appointment_date": self.target_date.isoformat(), "start_time": "09:00",
        }, format="json")
        self.assertEqual(next_booking.status_code, status.HTTP_201_CREATED)
        self.assertEqual(next_booking.data["booking_number"], 33)

    def test_booking_numbers_are_scoped_and_reschedules_preserve_or_advance_safely(self):
        book_url = reverse("appointments:appointment-book")
        self._auth_as(self.patient1)
        original = self.client.post(book_url, {
            "doctor": str(self.doc1.id), "appointment_date": self.target_date.isoformat(), "start_time": "09:00",
        }, format="json")
        self.assertEqual(original.status_code, status.HTTP_201_CREATED)
        self.assertEqual(original.data["booking_number"], 1)

        # A separate doctor starts an independent sequence for the same date and time.
        self._auth_as(self.patient2)
        other_doctor = self.client.post(book_url, {
            "doctor": str(self.doc2.id), "appointment_date": self.target_date.isoformat(), "start_time": "09:00",
        }, format="json")
        self.assertEqual(other_doctor.status_code, status.HTTP_201_CREATED)
        self.assertEqual(other_doctor.data["booking_number"], 1)

        # An open destination session preserves the previous booking number.
        self._auth_as(self.patient1)
        move_url = reverse("appointments:appointment-reschedule", args=[original.data["id"]])
        moved = self.client.post(move_url, {
            "new_doctor": str(self.doc1.id), "new_date": self.target_date.isoformat(), "new_start_time": "10:00",
            "reason": "Change of time",
        }, format="json")
        self.assertEqual(moved.status_code, status.HTTP_201_CREATED, moved.data)
        self.assertEqual(moved.data["booking_number"], 1)

        # If that number is already occupied in the destination session, allocate its next number.
        self._auth_as(self.patient2)
        occupied = self.client.post(book_url, {
            "doctor": str(self.doc1.id), "appointment_date": self.target_date.isoformat(), "start_time": "09:30",
        }, format="json")
        self.assertEqual(occupied.status_code, status.HTTP_201_CREATED)
        self._auth_as(self.patient1)
        moved_again = self.client.post(reverse("appointments:appointment-reschedule", args=[moved.data["id"]]), {
            "new_doctor": str(self.doc1.id), "new_date": self.target_date.isoformat(), "new_start_time": "09:30",
            "reason": "Move to busier session",
        }, format="json")
        self.assertEqual(moved_again.status_code, status.HTTP_201_CREATED, moved_again.data)
        self.assertEqual(moved_again.data["booking_number"], 2)

    def test_database_rejects_duplicate_booking_number_in_same_session(self):
        self._auth_as(self.patient1)
        booked = self.client.post(reverse("appointments:appointment-book"), {
            "doctor": str(self.doc1.id), "appointment_date": self.target_date.isoformat(), "start_time": "09:00",
        }, format="json")
        self.assertEqual(booked.status_code, status.HTTP_201_CREATED)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Appointment.objects.create(
                    reference_number="APT-DUPLICATE-BOOKING-NUMBER",
                    patient=self.patient2.patient_profile,
                    doctor=self.doc1,
                    department=self.dept,
                    appointment_date=self.target_date,
                    start_time=time(9, 0),
                    end_time=time(9, 30),
                    booking_number=booked.data["booking_number"],
                )

    def test_patient_and_doctor_appointment_dashboards_return_booking_number(self):
        self._auth_as(self.patient1)
        booked = self.client.post(reverse("appointments:appointment-book"), {
            "doctor": str(self.doc1.id), "appointment_date": self.target_date.isoformat(), "start_time": "09:00",
        }, format="json")
        self.assertEqual(booked.status_code, status.HTTP_201_CREATED)
        booking_number = booked.data["booking_number"]

        patient_appointments = self.client.get(reverse("appointments:appointment-list"))
        self.assertEqual(patient_appointments.status_code, status.HTTP_200_OK)
        patient_row = next(row for row in patient_appointments.data["results"] if row["id"] == booked.data["id"])
        self.assertEqual(patient_row["booking_number"], booking_number)

        self._auth_as(self.doc1.user)
        doctor_appointments = self.client.get(reverse("appointments:appointment-list"))
        self.assertEqual(doctor_appointments.status_code, status.HTTP_200_OK)
        doctor_row = next(row for row in doctor_appointments.data["results"] if row["id"] == booked.data["id"])
        self.assertEqual(doctor_row["booking_number"], booking_number)
        doctor_dashboard = self.client.get(reverse("doctors:doctor-dashboard"))
        self.assertEqual(doctor_dashboard.status_code, status.HTTP_200_OK)
        dashboard_row = next(row for row in doctor_dashboard.data["upcoming_appointments"]
                              if row["reference_number"] == booked.data["reference_number"])
        self.assertEqual(dashboard_row["booking_number"], booking_number)

    def test_reception_checkin_identity_queue_and_doctor_visit_transitions(self):
        self._auth_as(self.patient1)
        booked = self.client.post(
            reverse("appointments:appointment-book"),
            {
                "doctor": str(self.doc1.id),
                "appointment_date": self.target_date.isoformat(),
                "start_time": "09:00",
            },
            format="json",
        )
        self.assertEqual(booked.status_code, status.HTTP_201_CREATED)
        appointment_id = booked.data["id"]

        receptionist = User.objects.create_user(
            email="reception-check-in@medicare.local", password="StrongPassword123!",
            full_name="Reception Check In", primary_role=PrimaryRole.STAFF,
            staff_subtype=StaffSubtype.RECEPTIONIST, is_email_verified=True,
        )

        # A doctor may not begin the consultation until reception has checked in the patient.
        self._auth_as(self.doc1.user)
        not_checked_in = self.client.post(
            reverse("appointments:appointment-update-status", args=[appointment_id]),
            {"status": AppointmentStatus.IN_CONSULTATION}, format="json",
        )
        self.assertEqual(not_checked_in.status_code, status.HTTP_400_BAD_REQUEST)

        check_in_url = reverse("appointments:appointment-check-in", args=[appointment_id])
        self._auth_as(receptionist)
        by_appointment_id = self.client.get(
            reverse("appointments:appointment-list"), {"appointment_id": appointment_id}
        )
        self.assertTrue(any(row["id"] == appointment_id for row in by_appointment_id.data["results"]))
        by_registration_number = self.client.get(
            reverse("appointments:appointment-list"), {"search": self.patient1.registration_number}
        )
        self.assertTrue(any(row["id"] == appointment_id for row in by_registration_number.data["results"]))
        rejected = self.client.post(
            check_in_url,
            {"registration_number": self.patient1.registration_number, "contact_value": "0000000000"},
            format="json",
        )
        self.assertEqual(rejected.status_code, status.HTTP_400_BAD_REQUEST)

        checked_in = self.client.post(
            check_in_url,
            {
                "registration_number": self.patient1.registration_number,
                "contact_value": self.patient1.email,
            },
            format="json",
        )
        self.assertEqual(checked_in.status_code, status.HTTP_200_OK)
        self.assertEqual(checked_in.data["status"], AppointmentStatus.CHECKED_IN)
        self.assertEqual(checked_in.data["queue_number"], 1)
        self.assertIsNotNone(checked_in.data["checked_in_at"])

        duplicate_checkin = self.client.post(
            check_in_url,
            {"registration_number": self.patient1.registration_number, "contact_value": self.patient1.email},
            format="json",
        )
        self.assertEqual(duplicate_checkin.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(duplicate_checkin.data["detail"], "Only a booked appointment can be checked in.")
        checkin_log = ActivityLog.objects.get(action="APPOINTMENT_CHECKED_IN", resource_id=appointment_id)
        self.assertEqual(checkin_log.actor_id, receptionist.id)

        # The assigned doctor sees the same appointment move from BOOKED to CHECKED_IN.
        self._auth_as(self.doc1.user)
        booked_rows = self.client.get(reverse("appointments:appointment-list"), {"status": "BOOKED"})
        checked_rows = self.client.get(reverse("appointments:appointment-list"), {"status": "CHECKED_IN"})
        self.assertFalse(any(row["id"] == appointment_id for row in booked_rows.data["results"]))
        checked_row = next(row for row in checked_rows.data["results"] if row["id"] == appointment_id)
        self.assertEqual(checked_row["booking_number"], booked.data["booking_number"])
        self.assertEqual(checked_row["patient_registration_number"], self.patient1.registration_number)
        self.assertIsNotNone(checked_row["checked_in_at"])

        # Another doctor cannot see the checked-in appointment.
        self._auth_as(self.doc2.user)
        other_doctor_rows = self.client.get(reverse("appointments:appointment-list"), {"status": "CHECKED_IN"})
        self.assertFalse(any(row["id"] == appointment_id for row in other_doctor_rows.data["results"]))

        self._auth_as(self.doc1.user)
        start = self.client.post(
            reverse("appointments:appointment-update-status", args=[appointment_id]),
            {"status": AppointmentStatus.IN_CONSULTATION},
            format="json",
        )
        self.assertEqual(start.status_code, status.HTTP_200_OK)
        self.assertIsNotNone(start.data["consultation_started_at"])
        finish = self.client.post(
            reverse("appointments:appointment-update-status", args=[appointment_id]),
            {"status": AppointmentStatus.COMPLETED},
            format="json",
        )
        self.assertEqual(finish.status_code, status.HTTP_200_OK)
        self.assertIsNotNone(finish.data["visited_at"])

        self._auth_as(self.patient1)
        unauthorized = self.client.post(
            reverse("appointments:appointment-update-status", args=[appointment_id]),
            {"status": AppointmentStatus.COMPLETED},
            format="json",
        )
        self.assertEqual(unauthorized.status_code, status.HTTP_403_FORBIDDEN)

    def test_doctor_cannot_check_in_patient(self):
        self._auth_as(self.patient1)
        booked = self.client.post(reverse("appointments:appointment-book"), {
            "doctor": str(self.doc1.id), "appointment_date": self.target_date.isoformat(), "start_time": "09:00",
        }, format="json")
        self.assertEqual(booked.status_code, status.HTTP_201_CREATED)
        appointment_id = booked.data["id"]

        self._auth_as(self.doc1.user)
        checked_in = self.client.post(
            reverse("appointments:appointment-check-in", args=[appointment_id]),
            {"registration_number": self.patient1.registration_number, "contact_value": self.patient1.email},
            format="json",
        )
        self.assertEqual(checked_in.status_code, status.HTTP_403_FORBIDDEN)

        cannot_set_checkin_status = self.client.post(
            reverse("appointments:appointment-update-status", args=[appointment_id]),
            {"status": AppointmentStatus.CHECKED_IN}, format="json",
        )
        self.assertEqual(cannot_set_checkin_status.status_code, status.HTTP_400_BAD_REQUEST)

        self._auth_as(self.patient1)
        patient_checkin = self.client.post(
            reverse("appointments:appointment-check-in", args=[appointment_id]),
            {"registration_number": self.patient1.registration_number, "contact_value": self.patient1.email},
            format="json",
        )
        self.assertEqual(patient_checkin.status_code, status.HTTP_403_FORBIDDEN)

    def test_receptionist_cannot_check_in_with_unpaid_op_registration(self):
        self._auth_as(self.patient1)
        booked = self.client.post(reverse("appointments:appointment-book"), {
            "doctor": str(self.doc1.id), "appointment_date": self.target_date.isoformat(), "start_time": "09:00",
        }, format="json")
        self.assertEqual(booked.status_code, status.HTTP_201_CREATED)
        payment = OPPayment.objects.get(patient__user=self.patient1, cycle_number=1)
        payment.status = OPPayment.Status.PENDING
        payment.method = None
        payment.valid_from = None
        payment.valid_through = None
        payment.paid_at = None
        payment.save(update_fields=["status", "method", "valid_from", "valid_through", "paid_at"])
        receptionist = User.objects.create_user(
            email="reception-unpaid@medicare.local", password="StrongPassword123!",
            full_name="Reception Unpaid", primary_role=PrimaryRole.STAFF,
            staff_subtype=StaffSubtype.RECEPTIONIST, is_email_verified=True,
        )
        self._auth_as(receptionist)
        response = self.client.post(
            reverse("appointments:appointment-check-in", args=[booked.data["id"]]),
            {"registration_number": self.patient1.registration_number, "contact_value": self.patient1.email},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("OP registration is expired or unpaid", response.data["detail"])

    def test_receptionist_checkin_uses_verified_registered_email_only(self):
        self._auth_as(self.patient1)
        booked = self.client.post(reverse("appointments:appointment-book"), {
            "doctor": str(self.doc1.id), "appointment_date": self.target_date.isoformat(), "start_time": "09:00",
        }, format="json")
        receptionist = User.objects.create_user(
            email="reception-email@medicare.local", password="StrongPassword123!",
            full_name="Reception Email", primary_role=PrimaryRole.STAFF,
            staff_subtype=StaffSubtype.RECEPTIONIST, is_email_verified=True,
        )
        self._auth_as(receptionist)
        url = reverse("appointments:appointment-check-in", args=[booked.data["id"]])
        wrong_email = self.client.post(url, {
            "registration_number": self.patient1.registration_number, "contact_value": "new-address@example.test",
        }, format="json")
        self.assertEqual(wrong_email.status_code, status.HTTP_400_BAD_REQUEST)
        self.patient1.is_email_verified = False
        self.patient1.save(update_fields=["is_email_verified"])
        unverified = self.client.post(url, {
            "registration_number": self.patient1.registration_number, "contact_value": self.patient1.email,
        }, format="json")
        self.assertEqual(unverified.status_code, status.HTTP_400_BAD_REQUEST)
        self.patient1.is_email_verified = True
        self.patient1.save(update_fields=["is_email_verified"])
        accepted = self.client.post(url, {
            "registration_number": self.patient1.registration_number, "contact_value": self.patient1.email,
        }, format="json")
        self.assertEqual(accepted.status_code, status.HTTP_200_OK)

    def test_receptionist_payment_controls_start_validity_and_are_authorized(self):
        payment = OPPayment.objects.get(patient__user=self.patient1, cycle_number=1)
        payment.status = OPPayment.Status.PENDING
        payment.method = None
        payment.valid_from = None
        payment.valid_through = None
        payment.paid_at = None
        payment.recorded_by = None
        payment.save(update_fields=["status", "method", "valid_from", "valid_through", "paid_at", "recorded_by"])
        self._auth_as(self.patient1)
        booked = self.client.post(reverse("appointments:appointment-book"), {
            "doctor": str(self.doc1.id), "appointment_date": self.target_date.isoformat(), "start_time": "09:00",
        }, format="json")
        payment = OPPayment.objects.get(patient__user=self.patient1, cycle_number=1)
        self.assertEqual(payment.status, OPPayment.Status.PENDING)
        self._auth_as(self.patient1)
        url = reverse("patients:op-reception-payment-status", args=[booked.data["id"]])
        denied = self.client.post(url, {"status": "PAID", "method": "CASH"}, format="json")
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)
        receptionist = User.objects.create_user(
            email="reception-payment@medicare.local", password="StrongPassword123!",
            full_name="Reception Payment", primary_role=PrimaryRole.STAFF,
            staff_subtype=StaffSubtype.RECEPTIONIST, is_email_verified=True,
        )
        self._auth_as(receptionist)
        unverified_online = self.client.post(url, {
            "status": "PAID", "method": "ONLINE", "payment_reference": "NOT-VERIFIED",
        }, format="json")
        self.assertEqual(unverified_online.status_code, status.HTTP_400_BAD_REQUEST)
        paid = self.client.post(url, {
            "status": "PAID", "method": "CASH", "payment_reference": "CASH-RECEIPT-123",
        }, format="json")
        self.assertEqual(paid.status_code, status.HTTP_200_OK)
        self.assertEqual(paid.data["status"], OPPayment.Status.PAID)
        self.assertEqual(str(paid.data["recorded_by"]), str(receptionist.id))
        self.assertEqual(paid.data["payment_reference"], "CASH-RECEIPT-123")
        self.assertTrue(OPService.status(self.patient1.patient_profile)["is_valid"])
        repeated = self.client.post(url, {"status": "PAID", "method": "CASH"}, format="json")
        self.assertEqual(repeated.status_code, status.HTTP_200_OK)
        self.assertEqual(repeated.data["id"], paid.data["id"])
        unpaid = self.client.post(url, {"status": "PENDING"}, format="json")
        self.assertEqual(unpaid.status_code, status.HTTP_200_OK)
        self.assertEqual(unpaid.data["status"], OPPayment.Status.PENDING)
        self.assertFalse(OPService.status(self.patient1.patient_profile)["is_valid"])

    def test_receptionist_dashboard_and_search_hide_deleted_patients_but_keep_active_patients(self):
        deleted_history = Appointment.objects.create(
            reference_number="APT-RECEPTION-DELETED-HISTORY",
            patient=self.patient1.patient_profile,
            doctor=self.doc1,
            department=self.dept,
            appointment_date=self.target_date,
            start_time=time(11, 0),
            end_time=time(11, 30),
            booking_number=100,
            status=AppointmentStatus.COMPLETED,
        )
        deleted_open = Appointment.objects.create(
            reference_number="APT-RECEPTION-DELETED-OPEN",
            patient=self.patient1.patient_profile,
            doctor=self.doc2,
            department=self.dept,
            appointment_date=self.target_date,
            start_time=time(12, 0),
            end_time=time(12, 30),
            booking_number=102,
            status=AppointmentStatus.BOOKED,
        )
        active_appointment = Appointment.objects.create(
            reference_number="APT-RECEPTION-ACTIVE",
            patient=self.patient2.patient_profile,
            doctor=self.doc1,
            department=self.dept,
            appointment_date=self.target_date,
            start_time=time(11, 30),
            end_time=time(12, 0),
            booking_number=101,
            status=AppointmentStatus.BOOKED,
        )
        first_time_patient = User.objects.create_user(
            email="reception-first-time@medicare.local", password="StrongPassword123!",
            full_name="Reception First Time", primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )
        first_time_appointment = Appointment.objects.create(
            reference_number="APT-RECEPTION-FIRST-TIME",
            patient=first_time_patient.patient_profile,
            doctor=self.doc2,
            department=self.dept,
            appointment_date=self.target_date,
            start_time=time(13, 0),
            end_time=time(13, 30),
            booking_number=103,
            status=AppointmentStatus.BOOKED,
        )
        self.patient1.is_deleted = True
        self.patient1.is_active = False
        self.patient1.save(update_fields=["is_deleted", "is_active"])
        receptionist = User.objects.create_user(
            email="reception-list@medicare.local", password="StrongPassword123!",
            full_name="Reception List", primary_role=PrimaryRole.STAFF,
            staff_subtype=StaffSubtype.RECEPTIONIST, is_email_verified=True,
        )
        self._auth_as(receptionist)

        check_in = self.client.post(
            reverse("appointments:appointment-check-in", args=[deleted_open.pk]),
            {"registration_number": self.patient1.registration_number, "contact_value": self.patient1.email},
            format="json",
        )
        self.assertEqual(check_in.status_code, status.HTTP_404_NOT_FOUND)

        listed = self.client.get(reverse("appointments:appointment-list"))
        listed_ids = [row["id"] for row in listed.data["results"]]
        self.assertNotIn(str(deleted_history.pk), listed_ids)
        self.assertIn(str(active_appointment.pk), listed_ids)
        response_rows = {row["id"]: row for row in listed.data["results"]}
        returning_op = response_rows[str(active_appointment.pk)]["op_registration"]
        self.assertEqual(returning_op["patient_type_label"], "Returning Patient")
        self.assertEqual(returning_op["status"], "ACTIVE")
        first_time_op = response_rows[str(first_time_appointment.pk)]["op_registration"]
        self.assertEqual(first_time_op["patient_type_label"], "First-time Patient")
        self.assertEqual(first_time_op["status"], "FIRST_TIME")
        self.assertEqual(first_time_op["payment_status"], "PENDING")

        deleted_search = self.client.get(
            reverse("appointments:appointment-list"), {"search": "Patient One"},
        )
        self.assertEqual(deleted_search.data["count"], 0)
        active_search = self.client.get(
            reverse("appointments:appointment-list"), {"search": "Patient Two"},
        )
        self.assertTrue(any(row["id"] == str(active_appointment.pk) for row in active_search.data["results"]))

    def test_checkin_queryset_locks_only_the_appointment_row(self):
        queryset = Appointment.objects.select_for_update(of=("self",)).select_related(
            "patient__user", "doctor", "department"
        )
        self.assertEqual(queryset.query.select_for_update_of, ("self",))

    def test_assigned_doctor_can_view_completed_visit_history_only(self):
        from apps.patients.models import PatientProfile

        profile, _ = PatientProfile.objects.get_or_create(user=self.patient1)
        Appointment.objects.create(
            reference_number="APT-HISTORY-1",
            patient=profile,
            doctor=self.doc1,
            department=self.dept,
            appointment_date=self.target_date - timedelta(days=30),
            start_time=time(9, 0),
            end_time=time(9, 30),
            booking_number=1,
            status=AppointmentStatus.COMPLETED,
        )
        current = Appointment.objects.create(
            reference_number="APT-HISTORY-2",
            patient=profile,
            doctor=self.doc1,
            department=self.dept,
            appointment_date=self.target_date,
            start_time=time(9, 0),
            end_time=time(9, 30),
            booking_number=1,
            status=AppointmentStatus.BOOKED,
        )
        self._auth_as(self.doc1.user)
        response = self.client.get(
            reverse("appointments:appointment-patient-history", args=[current.id])
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["visit_type"], "RETURNING PATIENT")
        self.assertEqual(response.data["completed_visit_count"], 1)
        self.assertEqual(response.data["total_appointment_count"], 2)
        self.assertIsNotNone(response.data["most_recent_visit_date"])
        self.assertEqual(response.data["visits"][0]["status"], AppointmentStatus.COMPLETED)
        self.assertFalse(response.data["visits"][0]["has_prescription"])
        self.assertEqual(response.data["patient"]["registration_number"], self.patient1.registration_number)

        self._auth_as(self.patient1)
        denied = self.client.get(
            reverse("appointments:appointment-patient-history", args=[current.id])
        )
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_schedule_management_and_overlap_validation(self):
        self._auth_as(self.admin)
        schedules_url = reverse("doctors:admin-schedule-list")
        overlap = self.client.post(
            schedules_url,
            {"doctor": str(self.doc1.id), "day_of_week": self.target_date.weekday(),
             "start_time": "10:00", "end_time": "12:00", "is_active": True},
            format="json",
        )
        self.assertEqual(overlap.status_code, status.HTTP_400_BAD_REQUEST)

        overrides_url = reverse("doctors:admin-override-list")
        override = self.client.post(
            overrides_url,
            {"doctor": str(self.doc1.id), "date": self.target_date.isoformat(),
             "start_time": "11:00", "end_time": "12:00", "is_available": False,
             "reason": "Maintenance"},
            format="json",
        )
        self.assertEqual(override.status_code, status.HTTP_201_CREATED)

    def test_schedule_breaks_are_removed_from_available_slots(self):
        schedule = DoctorSchedule.objects.get(doctor=self.doc1, day_of_week=self.target_date.weekday())
        schedule.slot_duration_minutes = 30
        schedule.break_start_time = time(10, 0)
        schedule.break_end_time = time(10, 30)
        schedule.save()

        slots = DoctorAvailabilityService.get_available_slots(self.doc1, self.target_date)
        starts = [slot["start_time"] for slot in slots]
        self.assertEqual(starts, [time(9, 0), time(9, 30), time(10, 30)])

    def test_schedule_rejects_break_outside_consulting_hours(self):
        self._auth_as(self.doc1.user)
        response = self.client.post(
            reverse("doctors:own-schedule-list"),
            {
                "day_of_week": 0,
                "start_time": "09:00",
                "end_time": "11:00",
                "break_start_time": "10:30",
                "break_end_time": "11:30",
                "slot_duration_minutes": 30,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_past_dates_have_no_bookable_doctor_slots(self):
        slots = DoctorAvailabilityService.get_available_slots(self.doc1, date.today() - timedelta(days=1))
        self.assertEqual(slots, [])


    def test_next_available_slot_suggestion_uses_the_doctor_schedule(self):
        suggestion = DoctorAvailabilityService.next_available_slot(self.doc1, self.target_date)
        self.assertIsNotNone(suggestion)
        self.assertGreater(date.fromisoformat(suggestion["date"]), self.target_date)
        self.assertEqual(suggestion["start_time"], "09:00")

    def test_medicine_catalog_is_available_to_prescribing_doctors_only(self):
        from apps.pharmacy.models import Medicine, MedicineCategory

        category = MedicineCategory.objects.create(name="Appointment test medicines")
        medicine = Medicine.objects.create(name="Catalog medicine", category=category, sku="APPT-CATALOG-1")
        self._auth_as(self.doc1.user)
        response = self.client.get(reverse("prescriptions:prescription-medicine-catalog"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(str(response.data[0]["id"]), str(medicine.id))

        self._auth_as(self.patient1)
        denied = self.client.get(reverse("prescriptions:prescription-medicine-catalog"))
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)

    def test_doctor_schedule_and_override_apis_are_scoped_to_owner(self):
        self._auth_as(self.doc1.user)
        own_schedules = reverse("doctors:own-schedule-list")
        created = self.client.post(
            own_schedules,
            {"day_of_week": 0, "start_time": "13:00", "end_time": "15:00", "slot_duration_minutes": 30},
            format="json",
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        schedule_id = created.data["id"]
        self.assertEqual(str(DoctorSchedule.objects.get(pk=schedule_id).doctor_id), str(self.doc1.id))
        deactivated = self.client.patch(
            reverse("doctors:own-schedule-detail", args=[schedule_id]), {"is_active": False}, format="json"
        )
        self.assertEqual(deactivated.status_code, status.HTTP_200_OK)
        self.assertFalse(deactivated.data["is_active"])

        override_response = self.client.post(
            reverse("doctors:own-override-list"),
            {"date": self.target_date.isoformat(), "start_time": "13:00", "end_time": "14:00", "is_available": False, "reason": "Personal appointment"},
            format="json",
        )
        self.assertEqual(override_response.status_code, status.HTTP_201_CREATED)
        override_id = override_response.data["id"]

        self._auth_as(self.doc2.user)
        other_schedule = self.client.patch(
            reverse("doctors:own-schedule-detail", args=[schedule_id]), {"is_active": False}, format="json"
        )
        other_override = self.client.patch(
            reverse("doctors:own-override-detail", args=[override_id]), {"reason": "changed"}, format="json"
        )
        self.assertEqual(other_schedule.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(other_override.status_code, status.HTTP_404_NOT_FOUND)

    def test_deactivating_schedule_preserves_existing_appointments(self):
        self._auth_as(self.patient1)
        booked = self.client.post(
            reverse("appointments:appointment-book"),
            {"doctor": str(self.doc1.id), "appointment_date": self.target_date.isoformat(), "start_time": "09:00"},
            format="json",
        )
        self.assertEqual(booked.status_code, status.HTTP_201_CREATED)
        appointment_id = booked.data["id"]

        schedule = DoctorSchedule.objects.get(doctor=self.doc1, day_of_week=self.target_date.weekday())
        self._auth_as(self.doc1.user)
        updated = self.client.patch(
            reverse("doctors:own-schedule-detail", args=[schedule.id]), {"is_active": False}, format="json"
        )
        self.assertEqual(updated.status_code, status.HTTP_200_OK)

        self._auth_as(self.patient1)
        appointments = self.client.get(reverse("appointments:appointment-list"))
        self.assertTrue(any(item["id"] == appointment_id and item["status"] == "BOOKED" for item in appointments.data["results"]))

    def test_assigned_staff_can_update_only_task_status(self):
        nurse = StaffAccountService.create_staff_account(
            actor=self.admin, email="nurse@medicare.local", password="StrongPassword123!",
            full_name="Nurse One", staff_subtype=StaffSubtype.NURSE, employee_code="EMP-N-01",
        )
        task = StaffTask.objects.create(
            title="Prepare room", assigned_to=nurse, assigned_by=self.admin, status=TaskStatus.PENDING,
        )
        self._auth_as(nurse.user)
        status_url = reverse("staff:task-update-status", args=[task.id])
        rejected = self.client.post(
            status_url, {"status": TaskStatus.COMPLETED, "assigned_to": str(nurse.id)}, format="json"
        )
        self.assertEqual(rejected.status_code, status.HTTP_400_BAD_REQUEST)
        task.refresh_from_db()
        self.assertEqual(task.status, TaskStatus.PENDING)
        accepted = self.client.post(status_url, {"status": TaskStatus.IN_PROGRESS}, format="json")
        self.assertEqual(accepted.status_code, status.HTTP_200_OK)

    def test_emergency_leave_cascade_and_patient_rebooking_preserves_history(self):
        self._auth_as(self.patient1)
        book_url = reverse("appointments:appointment-book")
        booked = self.client.post(
            book_url,
            {
                "doctor": str(self.doc1.id),
                "appointment_date": self.target_date.isoformat(),
                "start_time": "09:30",
                "reason": "Followup",
            },
            format="json",
        )
        self.assertEqual(booked.status_code, status.HTTP_201_CREATED)
        old_appt_id = booked.data["id"]

        mail.outbox.clear()
        self._auth_as(self.doc1.user)
        leave_url = reverse("doctors:own-leaves")
        leave_resp = self.client.post(
            leave_url,
            {
                "leave_type": LeaveType.EMERGENCY,
                "start_date": self.target_date.isoformat(),
                "end_date": self.target_date.isoformat(),
                "reason": "Family medical emergency",
            },
            format="json",
        )
        self.assertEqual(leave_resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(leave_resp.data["affected_appointments_count"], 1)

        old_appt = Appointment.objects.get(id=old_appt_id)
        self.assertEqual(old_appt.status, AppointmentStatus.AFFECTED_BY_LEAVE)

        # Doctor 1 now has 0 slots on target_date
        slots_url = reverse("doctors:doctor-slots", args=[self.doc1.id])
        self._auth_as(self.patient1)
        slots_resp = self.client.get(f"{slots_url}?date={self.target_date.isoformat()}")
        self.assertEqual(slots_resp.data["slots"], [])

        # Patient & Admin received notifications + email
        self.assertTrue(
            Notification.objects.filter(recipient=self.patient1, category="EMERGENCY_LEAVE").exists()
        )
        self.assertTrue(
            Notification.objects.filter(recipient=self.admin, category="EMERGENCY_LEAVE").exists()
        )
        self.assertGreaterEqual(len(mail.outbox), 2)

        # Patient chooses another doctor in same department while preserving old appointment history
        reschedule_url = reverse("appointments:appointment-reschedule", args=[old_appt_id])
        rebook = self.client.post(
            reschedule_url,
            {
                "new_doctor": str(self.doc2.id),
                "new_date": self.target_date.isoformat(),
                "new_start_time": "10:00",
                "reason": "Doctor emergency leave rebooking",
            },
            format="json",
        )
        self.assertEqual(rebook.status_code, status.HTTP_201_CREATED)
        self.assertEqual(rebook.data["previous_appointment"], old_appt.id)
        old_appt.refresh_from_db()
        self.assertEqual(old_appt.status, AppointmentStatus.RESCHEDULED)


@skipUnlessDBFeature("has_select_for_update")
class ConcurrentBookingNumberTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        RBACService.seed_default_assignments()
        self.admin = User.objects.create_user(
            email="concurrency-admin@medicare.local", password="StrongPassword123!",
            full_name="Concurrency Admin", primary_role=PrimaryRole.ADMIN, is_email_verified=True,
        )
        self.department = Department.objects.create(name="Concurrency Cardiology", code="CONC-CARD")
        self.doctor = DoctorAccountService.create_doctor_account(
            actor=self.admin, email="concurrency-doctor@medicare.local", password="StrongPassword123!",
            full_name="Concurrency Doctor", department=self.department, specialization="Cardiology",
            license_number="CONC-LIC-1",
        )
        self.patients = [User.objects.create_user(
            email=f"concurrency-patient-{index}@medicare.local", password="StrongPassword123!",
            full_name=f"Concurrency Patient {index}", primary_role=PrimaryRole.PATIENT, is_email_verified=True,
        ) for index in (1, 2)]
        self.target_date = date.today() + timedelta(days=5)
        DoctorSchedule.objects.create(
            doctor=self.doctor, day_of_week=self.target_date.weekday(),
            start_time=time(9, 0), end_time=time(10, 0),
        )

    def test_simultaneous_bookings_receive_distinct_session_numbers(self):
        barrier = Barrier(2)

        def book(patient_id):
            close_old_connections()
            try:
                actor = User.objects.get(pk=patient_id)
                barrier.wait(timeout=10)
                appointment = AppointmentService.book_appointment(
                    actor=actor,
                    patient=actor.patient_profile,
                    doctor=DoctorProfile.objects.get(pk=self.doctor.pk),
                    appointment_date=self.target_date,
                    start_time=time(9, 0),
                )
                return appointment.booking_number
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            numbers = list(executor.map(book, [patient.pk for patient in self.patients]))
        self.assertEqual(sorted(numbers), [1, 2])
        self.assertEqual(
            list(Appointment.objects.filter(doctor=self.doctor, appointment_date=self.target_date)
                 .order_by("booking_number").values_list("booking_number", flat=True)),
            [1, 2],
        )
