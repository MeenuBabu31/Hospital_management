"""API tests for doctors managing their own weekly consultation schedules."""
from django.urls import reverse
from django.core import mail
from rest_framework import status
from rest_framework.test import APITestCase

from apps.departments.models import Department
from apps.doctors.models import DoctorDepartmentCorrectionRequest, DoctorSchedule
from apps.doctors.services import DoctorAccountService
from apps.rbac.services import RBACService
from apps.users.models import PrimaryRole, User
from apps.users.services import AuthService


class DoctorOwnScheduleApiTests(APITestCase):
    def setUp(self):
        RBACService.seed_default_assignments()
        self.admin = User.objects.create_user(
            email="schedule-admin@example.test",
            password="StrongPassword123!",
            full_name="Schedule Admin",
            primary_role=PrimaryRole.ADMIN,
            is_email_verified=True,
        )
        self.department = Department.objects.create(name="Cardiology", code="SCH-CARD")
        self.doctor = DoctorAccountService.create_doctor_account(
            actor=self.admin,
            email="schedule-doctor@example.test",
            password="StrongPassword123!",
            full_name="Schedule Doctor",
            department=self.department,
            specialization="Cardiology",
            license_number="SCHEDULE-LICENSE-1",
        )
        self.other_doctor = DoctorAccountService.create_doctor_account(
            actor=self.admin,
            email="other-schedule-doctor@example.test",
            password="StrongPassword123!",
            full_name="Other Schedule Doctor",
            department=self.department,
            specialization="Cardiology",
            license_number="SCHEDULE-LICENSE-2",
        )
        self.list_url = reverse("doctors:own-schedule-list")
        self._authenticate(self.doctor.user)

    def _authenticate(self, user):
        tokens = AuthService.issue_tokens(user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

    def _payload(self, **changes):
        return {
            "day_of_week": 0,
            "start_time": "09:00",
            "end_time": "17:00",
            "break_start_time": "12:00",
            "break_end_time": "12:30",
            "slot_duration_minutes": 30,
            **changes,
        }

    def test_doctor_can_create_weekly_schedule_for_own_profile(self):
        response = self.client.post(self.list_url, self._payload(), format="json")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        schedule = DoctorSchedule.objects.get(pk=response.data["id"])
        self.assertEqual(schedule.doctor_id, self.doctor.id)
        self.assertEqual(response.data["day_name"], "Monday")
        self.doctor.refresh_from_db()
        self.assertTrue(self.doctor.schedule_verified)

    def test_doctor_can_edit_own_schedule(self):
        schedule = DoctorSchedule.objects.create(
            doctor=self.doctor,
            day_of_week=0,
            start_time="09:00",
            end_time="17:00",
        )

        response = self.client.patch(
            reverse("doctors:own-schedule-detail", args=[schedule.id]),
            {"start_time": "10:00", "end_time": "16:00"},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        schedule.refresh_from_db()
        self.assertEqual(str(schedule.start_time), "10:00:00")
        self.assertEqual(str(schedule.end_time), "16:00:00")

    def test_doctor_can_deactivate_own_schedule(self):
        schedule = DoctorSchedule.objects.create(
            doctor=self.doctor,
            day_of_week=0,
            start_time="09:00",
            end_time="17:00",
        )

        response = self.client.patch(
            reverse("doctors:own-schedule-detail", args=[schedule.id]),
            {"is_active": False},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        schedule.refresh_from_db()
        self.assertFalse(schedule.is_active)
        self.doctor.refresh_from_db()
        self.assertFalse(self.doctor.schedule_verified)

    def test_first_login_onboarding_confirms_assigned_department_and_schedule(self):
        response = self.client.get(reverse("doctors:doctor-onboarding"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["department"], self.department.name)
        self.assertFalse(response.data["schedule_verified"])
        self.assertEqual(self.client.post(reverse("doctors:doctor-onboarding"), {}, format="json").status_code, 200)
        self.doctor.refresh_from_db()
        self.assertTrue(self.doctor.onboarding_confirmed)

    def test_doctor_can_request_department_correction_and_admin_reviews(self):
        other_department = Department.objects.create(name="Neurology", code="SCH-NEURO")
        response = self.client.post(
            reverse("doctors:doctor-department-correction"),
            {"requested_department": str(other_department.pk), "reason": "My specialty is neurology."},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        correction = DoctorDepartmentCorrectionRequest.objects.get(pk=response.data["id"])
        own_status = self.client.get(reverse("doctors:doctor-department-correction"))
        self.assertEqual(own_status.status_code, status.HTTP_200_OK)
        self.assertEqual(own_status.data[0]["status"], "PENDING")
        self.doctor.refresh_from_db()
        self.assertEqual(self.doctor.department, self.department)

        self._authenticate(self.admin)
        reviewed = self.client.post(
            reverse("doctors:department-correction-review", args=[correction.pk]),
            {"approve": True}, format="json",
        )
        self.assertEqual(reviewed.status_code, status.HTTP_200_OK)
        self.doctor.refresh_from_db()
        self.assertEqual(self.doctor.department, other_department)

    def test_doctor_account_creation_sends_welcome_email_without_credentials(self):
        before = len(mail.outbox)
        with self.captureOnCommitCallbacks(execute=True):
            DoctorAccountService.create_doctor_account(
                actor=self.admin,
                email="new-doctor@example.test",
                password="AnotherStrongPassword123!",
                full_name="New Doctor",
                department=self.department,
                specialization="Cardiology",
                license_number="SCHEDULE-LICENSE-EMAIL",
            )
        welcome = next(message for message in mail.outbox[before:] if message.to == ["new-doctor@example.test"])
        self.assertTrue(welcome.subject.startswith("Welcome to MediCare"))
        self.assertIn(self.department.name, welcome.body)
        self.assertIn("Cardiology", welcome.body)
        self.assertNotIn("AnotherStrongPassword123!", welcome.body)

    def test_invalid_time_range_is_rejected(self):
        response = self.client.post(
            self.list_url,
            self._payload(start_time="17:00", end_time="09:00", break_start_time=None, break_end_time=None),
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("end_time", response.data)

    def test_doctor_cannot_view_or_edit_another_doctors_schedule(self):
        other_schedule = DoctorSchedule.objects.create(
            doctor=self.other_doctor,
            day_of_week=0,
            start_time="09:00",
            end_time="17:00",
        )

        listed = self.client.get(self.list_url)
        edited = self.client.patch(
            reverse("doctors:own-schedule-detail", args=[other_schedule.id]),
            {"is_active": False},
            format="json",
        )

        self.assertEqual(listed.status_code, status.HTTP_200_OK)
        schedules = listed.data.get("results", listed.data) if isinstance(listed.data, dict) else listed.data
        self.assertEqual(len(schedules), 0)
        self.assertEqual(edited.status_code, status.HTTP_404_NOT_FOUND)
        other_schedule.refresh_from_db()
        self.assertTrue(other_schedule.is_active)

    def test_non_doctor_without_schedule_permission_is_denied(self):
        patient = User.objects.create_user(
            email="schedule-patient@example.test",
            password="StrongPassword123!",
            full_name="Schedule Patient",
            primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )
        self._authenticate(patient)

        response = self.client.post(self.list_url, self._payload(), format="json")

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)


class DoctorRoundsScheduleApiTests(APITestCase):
    def setUp(self):
        RBACService.seed_default_assignments()
        self.admin = User.objects.create_user(
            email="rounds-admin@example.test",
            password="StrongPassword123!",
            full_name="Rounds Admin",
            primary_role=PrimaryRole.ADMIN,
            is_email_verified=True,
        )
        self.department = Department.objects.create(name="General Medicine", code="RND-GEN")
        self.doctor = DoctorAccountService.create_doctor_account(
            actor=self.admin,
            email="rounds-doctor@example.test",
            password="StrongPassword123!",
            full_name="Rounds Doctor",
            department=self.department,
            specialization="General Medicine",
            license_number="ROUNDS-LIC-1",
        )
        self.other_doctor = DoctorAccountService.create_doctor_account(
            actor=self.admin,
            email="other-rounds-doctor@example.test",
            password="StrongPassword123!",
            full_name="Other Rounds Doctor",
            department=self.department,
            specialization="General Medicine",
            license_number="ROUNDS-LIC-2",
        )
        self.own_url = reverse("doctors:own-rounds-list")
        self.admin_url = reverse("doctors:admin-rounds-list")

    def _authenticate(self, user):
        tokens = AuthService.issue_tokens(user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

    def test_doctor_manages_own_rounds_and_cannot_block_appointments(self):
        from datetime import date, timedelta
        from apps.doctors.services import DoctorAvailabilityService

        DoctorSchedule.objects.create(
            doctor=self.doctor,
            day_of_week=0,
            start_time="09:00",
            end_time="12:00",
            slot_duration_minutes=30,
        )
        self._authenticate(self.doctor.user)
        resp = self.client.post(
            self.own_url,
            {"day_of_week": 0, "start_time": "10:00", "end_time": "11:00", "notes": "Ward A"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)

        # Overlap rejected
        overlap = self.client.post(
            self.own_url,
            {"day_of_week": 0, "start_time": "10:30", "end_time": "11:30"},
            format="json",
        )
        self.assertEqual(overlap.status_code, status.HTTP_400_BAD_REQUEST)

        # Invalid time range rejected
        invalid = self.client.post(
            self.own_url,
            {"day_of_week": 1, "start_time": "12:00", "end_time": "10:00"},
            format="json",
        )
        self.assertEqual(invalid.status_code, status.HTTP_400_BAD_REQUEST)

        # Rounds must NOT block appointment slots on Monday
        next_monday = date.today() + timedelta(days=(7 - date.today().weekday()) % 7 or 7)
        slots = DoctorAvailabilityService.get_available_slots(self.doctor, next_monday)
        starts = [item["start_time"].strftime("%H:%M") for item in slots]
        self.assertIn("10:00", starts)
        self.assertIn("10:30", starts)

        # Onboarding & dashboard include rounds_schedule
        onboarding = self.client.get(reverse("doctors:doctor-onboarding"))
        self.assertEqual(onboarding.status_code, status.HTTP_200_OK)
        self.assertEqual(len(onboarding.data["rounds_schedule"]), 1)

    def test_rounds_rbac_isolation_and_admin_management(self):
        from apps.doctors.models import DoctorRoundsSchedule

        other_round = DoctorRoundsSchedule.objects.create(
            doctor=self.other_doctor, day_of_week=2, start_time="08:00", end_time="09:00",
        )
        # Doctor cannot edit another doctor's rounds
        self._authenticate(self.doctor.user)
        denied_edit = self.client.patch(
            reverse("doctors:own-rounds-detail", args=[other_round.id]),
            {"notes": "Unauthorized"},
            format="json",
        )
        self.assertEqual(denied_edit.status_code, status.HTTP_404_NOT_FOUND)

        # Admin can create and view rounds for any doctor
        self._authenticate(self.admin)
        admin_create = self.client.post(
            self.admin_url,
            {"doctor": str(self.doctor.id), "day_of_week": 4, "start_time": "14:00", "end_time": "15:00"},
            format="json",
        )
        self.assertEqual(admin_create.status_code, status.HTTP_201_CREATED)

        # Patient is denied
        patient = User.objects.create_user(
            email="rounds-patient@example.test",
            password="StrongPassword123!",
            full_name="Rounds Patient",
            primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )
        self._authenticate(patient)
        self.assertEqual(self.client.get(self.own_url).status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get(self.admin_url).status_code, status.HTTP_403_FORBIDDEN)
