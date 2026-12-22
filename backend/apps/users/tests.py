"""Tests for custom User, Registration Number, OTP verification, and minimal-claim JWT auth."""
import re
from datetime import date, time
from io import BytesIO
import shutil
import tempfile
from PIL import Image
from smtplib import SMTPException
from unittest.mock import patch

from django.core import mail
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken

from apps.audit.models import ActivityLog
from apps.departments.models import Department
from apps.doctors.models import DoctorProfile
from apps.patients.models import PatientProfile
from apps.appointments.models import Appointment
from apps.pharmacy.models import Medicine, MedicineBatch, MedicineCategory, MedicinePurchase
from apps.prescriptions.models import Prescription
from apps.rbac.services import RBACService
from apps.staff.models import StaffProfile, StaffTask
from apps.users.models import PrimaryRole, StaffSubtype, User
from apps.users.services import AuthService
from apps.users.admin_services import UserAdminService


class CurrentUserProfileTests(APITestCase):
    def setUp(self):
        RBACService.seed_default_assignments()

    def test_self_profile_edit_for_each_role_and_protected_fields(self):
        roles = [
            (PrimaryRole.ADMIN, StaffSubtype.NONE),
            (PrimaryRole.DOCTOR, StaffSubtype.NONE),
            (PrimaryRole.PATIENT, StaffSubtype.NONE),
            (PrimaryRole.STAFF, StaffSubtype.NURSE),
            (PrimaryRole.STAFF, StaffSubtype.LAB_TECH),
            (PrimaryRole.STAFF, StaffSubtype.PHARMACIST),
            (PrimaryRole.STAFF, StaffSubtype.RECEPTIONIST),
            (PrimaryRole.STAFF, StaffSubtype.CLEANING),
            (PrimaryRole.STAFF, StaffSubtype.MAINTENANCE),
            (PrimaryRole.STAFF, StaffSubtype.SECURITY),
            (PrimaryRole.STAFF, StaffSubtype.OTHER),
        ]
        for index, (role, subtype) in enumerate(roles):
            user = User.objects.create_user(
                email=f"profile-{index}@medicare.local", password="StrongPassword123!",
                full_name="Before Name", primary_role=role, staff_subtype=subtype,
            )
            department, _ = Department.objects.get_or_create(code="PROFILE", defaults={"name": "Profile Department"})
            if role == PrimaryRole.PATIENT:
                PatientProfile.objects.get_or_create(user=user)
            elif role == PrimaryRole.DOCTOR:
                DoctorProfile.objects.create(user=user, department=department, specialization="General", license_number=f"PROFILE-{index}")
            elif role == PrimaryRole.STAFF:
                StaffProfile.objects.create(user=user, department=department, employee_code=f"STAFF-{index}")
            self.client.force_authenticate(user)
            profile_fields = (
                {"date_of_birth": "2000-01-01", "address": "12 Main Street", "emergency_contact_name": "Contact", "emergency_contact_phone": "5551234567", "blood_group": "O+", "allergies": "None"}
                if role == PrimaryRole.PATIENT else
                {"specialization": "Cardiology", "qualification": "MD", "consultation_duration_minutes": 30, "bio": "Care team", "is_available": False}
                if role == PrimaryRole.DOCTOR else
                {"shift": "NIGHT"} if role == PrimaryRole.STAFF else {}
            )
            response = self.client.patch(
                reverse("users:me"),
                {"full_name": "After Name", "phone": "1234567890", **profile_fields},
                format="json",
            )
            self.assertEqual(response.status_code, status.HTTP_200_OK)
            user.refresh_from_db()
            self.assertEqual(user.full_name, "After Name")
            self.assertEqual(user.phone, "1234567890")
            self.assertEqual(user.primary_role, role)
            self.assertEqual(user.staff_subtype, subtype)
            self.assertTrue(user.is_active)
            protected = self.client.patch(reverse("users:me"), {"primary_role": "ADMIN", "staff_subtype": "SECURITY", "is_active": False, "registration_number": "EVIL", "id": str(user.id)}, format="json")
            self.assertEqual(protected.status_code, status.HTTP_400_BAD_REQUEST)
            user.refresh_from_db()
            self.assertEqual(user.primary_role, role)
            self.assertEqual(user.staff_subtype, subtype)
            self.assertTrue(user.is_active)
            self.assertNotEqual(user.registration_number, "EVIL")
            if role == PrimaryRole.PATIENT:
                self.assertEqual(user.patient_profile.address, "12 Main Street")
            elif role == PrimaryRole.DOCTOR:
                self.assertEqual(user.doctor_profile.qualification, "MD")
                self.assertFalse(user.doctor_profile.is_available)
            elif role == PrimaryRole.STAFF:
                self.assertEqual(user.staff_profile.shift, "NIGHT")
        self.client.force_authenticate(None)

    def test_profile_endpoint_never_targets_another_user(self):
        owner = User.objects.create_user(email="owner@medicare.local", password="StrongPassword123!", full_name="Owner")
        other = User.objects.create_user(email="other@medicare.local", password="StrongPassword123!", full_name="Other")
        self.client.force_authenticate(owner)
        response = self.client.patch(reverse("users:me"), {"id": str(other.id), "full_name": "Owner Updated"}, format="json")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        other.refresh_from_db()
        self.assertEqual(other.full_name, "Other")

    def test_rejects_unsupported_and_oversized_profile_images(self):
        user = User.objects.create_user(email="picture@medicare.local", password="StrongPassword123!", full_name="Picture")
        self.client.force_authenticate(user)
        unsupported = SimpleUploadedFile("image.gif", b"GIF89a", content_type="image/gif")
        response = self.client.patch(reverse("users:me"), {"profile_picture": unsupported}, format="multipart")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        oversized = SimpleUploadedFile("large.png", b"x" * (2 * 1024 * 1024 + 1), content_type="image/png")
        response = self.client.patch(reverse("users:me"), {"profile_picture": oversized}, format="multipart")
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_profile_picture_upload_and_replacement(self):
        user = User.objects.create_user(email="replace-picture@medicare.local", password="StrongPassword123!", full_name="Picture")
        self.client.force_authenticate(user)
        with tempfile.TemporaryDirectory() as media_root, override_settings(MEDIA_ROOT=media_root):
            def image_upload(format_name, filename):
                content = BytesIO()
                Image.new("RGB", (4, 4), color="teal").save(content, format=format_name)
                return SimpleUploadedFile(filename, content.getvalue(), content_type=f"image/{format_name.lower()}")

            first = self.client.patch(reverse("users:me"), {"profile_picture": image_upload("PNG", "avatar.png")}, format="multipart")
            self.assertEqual(first.status_code, status.HTTP_200_OK)
            user.refresh_from_db()
            previous_name = user.profile_picture.name
            self.assertTrue(user.profile_picture.storage.exists(previous_name))
            second = self.client.patch(reverse("users:me"), {"profile_picture": image_upload("JPEG", "avatar.jpg")}, format="multipart")
            self.assertEqual(second.status_code, status.HTTP_200_OK)
            user.refresh_from_db()
            self.assertNotEqual(user.profile_picture.name, previous_name)
            self.assertFalse(user.profile_picture.storage.exists(previous_name))
            self.assertTrue(user.profile_picture.storage.exists(user.profile_picture.name))



class UserModelAndAuthTests(APITestCase):
    def setUp(self):
        RBACService.seed_default_assignments()

    def test_role_and_subtype_constraints(self):
        with self.assertRaises(ValueError):
            User.objects.create_user(
                email="badstaff@medicare.local",
                password="StrongPassword123!",
                full_name="Bad Staff",
                primary_role=PrimaryRole.STAFF,
                staff_subtype=StaffSubtype.NONE,
            )

        doctor = User.objects.create_user(
            email="doc@medicare.local",
            password="StrongPassword123!",
            full_name="Dr. Maya",
            primary_role=PrimaryRole.DOCTOR,
            staff_subtype=StaffSubtype.NURSE,  # coerced to NONE for non-STAFF
        )
        self.assertEqual(doctor.staff_subtype, StaffSubtype.NONE)
        self.assertIsNone(doctor.registration_number)

        with self.assertRaises(ValidationError):
            doctor.staff_subtype = StaffSubtype.NURSE
            doctor.full_clean()

    def test_login_works_for_admin_doctor_patient_and_staff(self):
        role_cases = [
            (PrimaryRole.ADMIN, StaffSubtype.NONE),
            (PrimaryRole.DOCTOR, StaffSubtype.NONE),
            (PrimaryRole.PATIENT, StaffSubtype.NONE),
            (PrimaryRole.STAFF, StaffSubtype.NURSE),
        ]
        for index, (role, subtype) in enumerate(role_cases):
            user = User.objects.create_user(
                email=f"login-role-{index}@medicare.local",
                password="StrongPassword123!",
                full_name=f"Login {role}",
                primary_role=role,
                staff_subtype=subtype,
                is_email_verified=True,
                is_active=True,
            )
            response = self.client.post(
                reverse("users:login"),
                {"identifier": user.email, "password": "StrongPassword123!"},
                format="json",
            )
            self.assertEqual(response.status_code, status.HTTP_200_OK, role)
            self.assertEqual(response.data["user"]["primary_role"], role)

    def test_password_reset_and_authenticated_password_change(self):
        user = User.objects.create_user(
            email="reset@medicare.local", password="StrongPassword123!",
            full_name="Reset User", is_email_verified=True,
        )
        reset_request = self.client.post(
            reverse("users:password-reset-request"), {"email": user.email}, format="json"
        )
        self.assertEqual(reset_request.status_code, status.HTTP_200_OK)
        otp = re.search(r"code is:\s*(\d{6})", mail.outbox[-1].body).group(1)
        reset = self.client.post(
            reverse("users:password-reset-confirm"),
            {"email": user.email, "otp": otp, "new_password": "AnotherStrong456!"},
            format="json",
        )
        self.assertEqual(reset.status_code, status.HTTP_200_OK)
        self.assertTrue(User.objects.get(pk=user.pk).check_password("AnotherStrong456!"))

        tokens = self.client.post(
            reverse("users:login"),
            {"identifier": user.email, "password": "AnotherStrong456!"}, format="json",
        ).data
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        requested = self.client.post(reverse("users:change-password"), {}, format="json")
        self.assertEqual(requested.status_code, status.HTTP_200_OK)
        change_otp = re.search(r"code is:\s*(\d{6})", mail.outbox[-1].body).group(1)
        verified = self.client.post(
            reverse("users:change-password-verify"), {"otp": change_otp}, format="json",
        )
        self.assertEqual(verified.status_code, status.HTTP_200_OK)
        changed = self.client.post(
            reverse("users:change-password-confirm"),
            {"reset_token": verified.data["reset_token"], "new_password": "NewPassword789!", "confirm_password": "NewPassword789!"},
            format="json",
        )
        self.assertEqual(changed.status_code, status.HTTP_200_OK)
        self.assertTrue(User.objects.get(pk=user.pk).check_password("NewPassword789!"))
        self.assertEqual(self.client.get(reverse("users:me")).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_patient_registration_otp_and_dual_login(self):
        register_url = reverse("users:register")
        response = self.client.post(
            register_url,
            {
                "email": "patient1@medicare.local",
                "full_name": "Asha Nair",
                "phone": "9876543210",
                "password": "StrongPassword123!",
                "primary_role": "ADMIN",  # must be ignored
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        reg_no = response.data["user"]["registration_number"]
        self.assertTrue(reg_no.startswith("PAT-"))
        self.assertEqual(response.data["user"]["primary_role"], PrimaryRole.PATIENT)
        self.assertFalse(response.data["user"]["is_email_verified"])

        # Login blocked before OTP verification
        login_url = reverse("users:login")
        blocked = self.client.post(
            login_url,
            {"identifier": "patient1@medicare.local", "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(blocked.status_code, status.HTTP_401_UNAUTHORIZED)

        # Extract 6-digit OTP from email
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["patient1@medicare.local"])
        match = re.search(r"code is:\s*(\d{6})", mail.outbox[0].body)
        self.assertIsNotNone(match)
        otp_code = match.group(1)

        verify_url = reverse("users:verify-email")
        bad_verify = self.client.post(
            verify_url,
            {"email": "patient1@medicare.local", "otp": "000000"},
            format="json",
        )
        self.assertEqual(bad_verify.status_code, status.HTTP_400_BAD_REQUEST)

        ok_verify = self.client.post(
            verify_url,
            {"email": "patient1@medicare.local", "otp": otp_code},
            format="json",
        )
        self.assertEqual(ok_verify.status_code, status.HTTP_200_OK)

        # Login with Patient Registration Number
        login_resp = self.client.post(
            login_url,
            {"identifier": reg_no, "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(login_resp.status_code, status.HTTP_200_OK)
        access_str = login_resp.data["access"]

        # Verify JWT contains no permission list claims
        token = AccessToken(access_str)
        self.assertNotIn("permissions", token.payload)
        self.assertNotIn("primary_role", token.payload)
        self.assertEqual(token.payload["token_version"], 1)

        # Profile read & safe update
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access_str}")
        me_url = reverse("users:me")
        patch_resp = self.client.patch(
            me_url,
            {"full_name": "Asha K Nair"},
            format="json",
        )
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_resp.data["full_name"], "Asha K Nair")
        self.assertEqual(patch_resp.data["primary_role"], PrimaryRole.PATIENT)
        protected_resp = self.client.patch(
            me_url,
            {"primary_role": "ADMIN"},
            format="json",
        )
        self.assertEqual(protected_resp.status_code, status.HTTP_400_BAD_REQUEST)

        # Token version bump immediately invalidates existing token
        patient = User.objects.get(registration_number=reg_no)
        patient.bump_token_version()
        rejected = self.client.get(me_url)
        self.assertEqual(rejected.status_code, status.HTTP_401_UNAUTHORIZED)

    @override_settings(OTP_SMS_ENABLED=False, SMS_PROVIDER="", SMS_WEBHOOK_URL="", SMS_API_KEY="")
    @patch("apps.users.services.SMSService.send_sms")
    def test_patient_registration_uses_email_only_without_sms_configuration(self, sms_mock):
        response = self.client.post(reverse("users:register"), {
            "email": "email-only@medicare.local",
            "full_name": "Email Only Patient",
            "phone": "9876500000",
            "password": "StrongPassword123!",
        }, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(mail.outbox[-1].to, ["email-only@medicare.local"])
        sms_mock.assert_not_called()

    @patch("apps.users.services.OTPService._generate_code", return_value="482951")
    @patch("apps.notifications.services.send_mail", side_effect=SMTPException())
    def test_registration_smtp_failure_is_logged_safely_and_not_reported_successfully(
        self, send_mail_mock, _code_mock
    ):
        self.client.raise_request_exception = False
        with self.assertLogs("apps.users.services", level="ERROR") as captured:
            response = self.client.post(
                reverse("users:register"),
                {
                    "email": "mail-failure@medicare.local",
                    "full_name": "Mail Failure",
                    "password": "StrongPassword123!",
                },
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        self.assertFalse(User.objects.filter(email="mail-failure@medicare.local").exists())
        send_mail_mock.assert_called_once()
        kwargs = send_mail_mock.call_args.kwargs
        self.assertEqual(kwargs["recipient_list"], ["mail-failure@medicare.local"])
        self.assertFalse(kwargs["fail_silently"])
        log_text = " ".join(captured.output)
        self.assertIn("SMTPException", log_text)
        self.assertNotIn("482951", log_text)
        self.assertNotIn("mail-failure@medicare.local", log_text)


class AdminUserManagementTests(APITestCase):
    def setUp(self):
        RBACService.seed_default_assignments()
        self.admin = User.objects.create_user(
            email="admin@medicare.local",
            password="StrongPassword123!",
            full_name="Hospital Admin",
            primary_role=PrimaryRole.ADMIN,
            is_email_verified=True,
        )
        self.patient = User.objects.create_user(
            email="patient@medicare.local",
            password="StrongPassword123!",
            full_name="Patient One",
            primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )
        self.doctor = User.objects.create_user(
            email="doctor@medicare.local",
            password="StrongPassword123!",
            full_name="Doctor One",
            primary_role=PrimaryRole.DOCTOR,
            is_email_verified=True,
        )
        self.staff = User.objects.create_user(
            email="staff@medicare.local",
            password="StrongPassword123!",
            full_name="Staff One",
            primary_role=PrimaryRole.STAFF,
            staff_subtype=StaffSubtype.NURSE,
            is_email_verified=True,
        )
        self.list_url = reverse("admin_users:user-list")

    def _detail_url(self, user, action_name=None):
        if action_name:
            return reverse(f"admin_users:user-{action_name}", args=[user.id])
        return reverse("admin_users:user-detail", args=[user.id])

    def _authenticate_as(self, user):
        self.client.force_authenticate(user=user)
        self.client.credentials()

    def _authenticate_with_token(self, user):
        tokens = AuthService.issue_tokens(user)
        self.client.force_authenticate(user=None)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        return tokens

    def test_admin_can_list_search_filter_and_paginate_users(self):
        self._authenticate_as(self.admin)
        response = self.client.get(self.list_url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("results", response.data)
        self.assertIn("count", response.data)
        self.assertNotIn("password", response.data["results"][0])

        searched = self.client.get(self.list_url, {"search": "Patient One"})
        self.assertEqual(searched.status_code, status.HTTP_200_OK)
        self.assertEqual([item["email"] for item in searched.data["results"]], ["patient@medicare.local"])

        by_reg = self.client.get(self.list_url, {"search": self.patient.registration_number})
        self.assertEqual(by_reg.status_code, status.HTTP_200_OK)
        self.assertEqual(by_reg.data["results"][0]["id"], str(self.patient.id))

        filtered = self.client.get(self.list_url, {"primary_role": "STAFF"})
        self.assertEqual(filtered.status_code, status.HTTP_200_OK)
        self.assertTrue(all(item["primary_role"] == "STAFF" for item in filtered.data["results"]))
        self.assertEqual(filtered.data["count"], 1)

        for index in range(22):
            User.objects.create_user(
                email=f"extra{index}@medicare.local",
                password="StrongPassword123!",
                full_name=f"Extra {index}",
                primary_role=PrimaryRole.PATIENT,
                is_email_verified=True,
            )
        paged = self.client.get(self.list_url)
        self.assertEqual(paged.status_code, status.HTTP_200_OK)
        self.assertEqual(len(paged.data["results"]), 20)
        self.assertIsNotNone(paged.data["next"])

    def test_non_admin_access_is_rejected(self):
        payload = {
            "email": "blocked@medicare.local",
            "full_name": "Blocked User",
            "password": "StrongPassword123!",
            "primary_role": "PATIENT",
        }
        for actor in (self.patient, self.doctor, self.staff):
            self._authenticate_as(actor)
            self.assertEqual(self.client.get(self.list_url).status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(self.client.post(self.list_url, payload, format="json").status_code, status.HTTP_403_FORBIDDEN)
            self.assertEqual(
                self.client.patch(self._detail_url(self.patient), {"full_name": "Nope"}, format="json").status_code,
                status.HTTP_403_FORBIDDEN,
            )
            self.assertEqual(
                self.client.post(self._detail_url(self.patient, "deactivate")).status_code,
                status.HTTP_403_FORBIDDEN,
            )
            self.assertEqual(
                self.client.delete(self._detail_url(self.patient)).status_code,
                status.HTTP_403_FORBIDDEN,
            )
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get(self.list_url).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_admin_can_create_users_and_patient_registration_number_is_generated(self):
        self._authenticate_as(self.admin)
        response = self.client.post(
            self.list_url,
            {
                "email": "New.Patient@MediCare.Local",
                "full_name": "New Patient",
                "phone": "9876543210",
                "password": "StrongPassword123!",
                "primary_role": "PATIENT",
                "is_superuser": True,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data["email"], "new.patient@medicare.local")
        self.assertEqual(response.data["primary_role"], "PATIENT")
        self.assertTrue(response.data["registration_number"].startswith("PAT-"))
        self.assertNotIn("password", response.data)
        created = User.objects.get(pk=response.data["id"])
        self.assertFalse(created.is_superuser)
        self.assertTrue(created.check_password("StrongPassword123!"))
        self.assertTrue(ActivityLog.objects.filter(action="USER_CREATED", resource_id=str(created.id)).exists())

        staff_create = self.client.post(
            self.list_url,
            {
                "email": "new.nurse@medicare.local",
                "full_name": "New Nurse",
                "password": "StrongPassword123!",
                "primary_role": "STAFF",
                "staff_subtype": "NURSE",
            },
            format="json",
        )
        self.assertEqual(staff_create.status_code, status.HTTP_201_CREATED)
        self.assertEqual(staff_create.data["staff_subtype"], "NURSE")
        self.assertIsNone(staff_create.data["registration_number"])
        self.assertTrue(StaffProfile.objects.filter(user_id=staff_create.data["id"]).exists())

        missing_subtype = self.client.post(
            self.list_url,
            {
                "email": "badstaff@medicare.local",
                "full_name": "Bad Staff",
                "password": "StrongPassword123!",
                "primary_role": "STAFF",
            },
            format="json",
        )
        self.assertEqual(missing_subtype.status_code, status.HTTP_400_BAD_REQUEST)

        non_staff_subtype = self.client.post(
            self.list_url,
            {
                "email": "badrole@medicare.local",
                "full_name": "Bad Role",
                "password": "StrongPassword123!",
                "primary_role": "DOCTOR",
                "staff_subtype": "NURSE",
            },
            format="json",
        )
        self.assertEqual(non_staff_subtype.status_code, status.HTTP_400_BAD_REQUEST)

        duplicate = self.client.post(
            self.list_url,
            {
                "email": "PATIENT@medicare.local",
                "full_name": "Duplicate",
                "password": "StrongPassword123!",
                "primary_role": "PATIENT",
            },
            format="json",
        )
        self.assertEqual(duplicate.status_code, status.HTTP_400_BAD_REQUEST)

        invalid_role = self.client.post(
            self.list_url,
            {
                "email": "invalidrole@medicare.local",
                "full_name": "Invalid Role",
                "password": "StrongPassword123!",
                "primary_role": "SUPERADMIN",
            },
            format="json",
        )
        self.assertEqual(invalid_role.status_code, status.HTTP_400_BAD_REQUEST)

    def test_password_validation_on_create_and_reset(self):
        self._authenticate_as(self.admin)
        weak = self.client.post(
            self.list_url,
            {
                "email": "weak@medicare.local",
                "full_name": "Weak Password",
                "password": "123",
                "primary_role": "PATIENT",
            },
            format="json",
        )
        self.assertEqual(weak.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("password", weak.data)

        weak_reset = self.client.patch(
            self._detail_url(self.patient),
            {"password": "password"},
            format="json",
        )
        self.assertEqual(weak_reset.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(User.objects.get(pk=self.patient.pk).check_password("StrongPassword123!"))

        valid_reset = self.client.patch(
            self._detail_url(self.patient),
            {"password": "AnotherStrong456!"},
            format="json",
        )
        self.assertEqual(valid_reset.status_code, status.HTTP_200_OK)
        self.assertNotIn("password", valid_reset.data)
        self.assertTrue(User.objects.get(pk=self.patient.pk).check_password("AnotherStrong456!"))

    def test_admin_can_edit_user_and_validation_rules_apply(self):
        self._authenticate_as(self.admin)
        updated = self.client.patch(
            self._detail_url(self.patient),
            {"full_name": "Patient Updated", "phone": "5550001111", "email": "updated.patient@medicare.local"},
            format="json",
        )
        self.assertEqual(updated.status_code, status.HTTP_200_OK)
        self.assertEqual(updated.data["full_name"], "Patient Updated")
        self.assertEqual(updated.data["phone"], "5550001111")
        self.assertEqual(updated.data["email"], "updated.patient@medicare.local")

        duplicate_email = self.client.patch(
            self._detail_url(self.patient),
            {"email": self.doctor.email},
            format="json",
        )
        self.assertEqual(duplicate_email.status_code, status.HTTP_400_BAD_REQUEST)

        role_to_staff_missing_subtype = self.client.patch(
            self._detail_url(self.patient),
            {"primary_role": "STAFF"},
            format="json",
        )
        self.assertEqual(role_to_staff_missing_subtype.status_code, status.HTTP_400_BAD_REQUEST)

        role_to_staff = self.client.patch(
            self._detail_url(self.patient),
            {"primary_role": "STAFF", "staff_subtype": "PHARMACIST"},
            format="json",
        )
        self.assertEqual(role_to_staff.status_code, status.HTTP_200_OK)
        self.assertEqual(role_to_staff.data["staff_subtype"], "PHARMACIST")
        self.assertIsNone(role_to_staff.data["registration_number"])

        role_to_patient = self.client.patch(
            self._detail_url(self.patient),
            {"primary_role": "PATIENT"},
            format="json",
        )
        self.assertEqual(role_to_patient.status_code, status.HTTP_200_OK)
        self.assertEqual(role_to_patient.data["staff_subtype"], "NONE")
        self.assertTrue(role_to_patient.data["registration_number"].startswith("PAT-"))

        self_role_change = self.client.patch(
            self._detail_url(self.admin),
            {"primary_role": "PATIENT"},
            format="json",
        )
        self.assertEqual(self_role_change.status_code, status.HTTP_400_BAD_REQUEST)

    def test_deactivation_invalidates_jwt_and_reactivation_restores_login(self):
        self._authenticate_with_token(self.patient)
        self.assertEqual(self.client.get(reverse("users:me")).status_code, status.HTTP_200_OK)

        self._authenticate_as(self.admin)
        deactivated = self.client.post(self._detail_url(self.patient, "deactivate"))
        self.assertEqual(deactivated.status_code, status.HTTP_200_OK)
        self.assertFalse(User.objects.get(pk=self.patient.pk).is_active)
        self.assertTrue(ActivityLog.objects.filter(action="USER_DEACTIVATED", resource_id=str(self.patient.id)).exists())

        self._authenticate_with_token(self.patient)
        self.assertEqual(self.client.get(reverse("users:me")).status_code, status.HTTP_401_UNAUTHORIZED)
        self.client.force_authenticate(user=None)
        self.client.credentials()
        login = self.client.post(
            reverse("users:login"),
            {"identifier": self.patient.email, "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(login.status_code, status.HTTP_401_UNAUTHORIZED)

        self._authenticate_as(self.admin)
        activated = self.client.post(self._detail_url(self.patient, "activate"))
        self.assertEqual(activated.status_code, status.HTTP_200_OK)
        self.assertTrue(User.objects.get(pk=self.patient.pk).is_active)

        self.client.force_authenticate(user=None)
        self.client.credentials()
        relogin = self.client.post(
            reverse("users:login"),
            {"identifier": self.patient.email, "password": "StrongPassword123!"},
            format="json",
        )
        self.assertEqual(relogin.status_code, status.HTTP_200_OK)

    def test_password_reset_by_admin_invalidates_existing_jwt(self):
        self._authenticate_with_token(self.patient)
        self.assertEqual(self.client.get(reverse("users:me")).status_code, status.HTTP_200_OK)

        self._authenticate_as(self.admin)
        reset = self.client.patch(
            self._detail_url(self.patient),
            {"password": "BrandNewStrong789!"},
            format="json",
        )
        self.assertEqual(reset.status_code, status.HTTP_200_OK)

        self._authenticate_with_token(self.patient)
        self.assertEqual(self.client.get(reverse("users:me")).status_code, status.HTTP_401_UNAUTHORIZED)

    def test_self_deactivation_and_self_deletion_are_blocked(self):
        self._authenticate_as(self.admin)
        self_deactivate = self.client.post(self._detail_url(self.admin, "deactivate"))
        self.assertEqual(self_deactivate.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(User.objects.get(pk=self.admin.pk).is_active)

        self_patch_deactivate = self.client.patch(
            self._detail_url(self.admin),
            {"is_active": False},
            format="json",
        )
        self.assertEqual(self_patch_deactivate.status_code, status.HTTP_400_BAD_REQUEST)

        self_delete = self.client.delete(self._detail_url(self.admin))
        self.assertEqual(self_delete.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())

    def test_patient_with_appointment_is_removed_from_access_and_history_is_preserved(self):
        self._authenticate_as(self.admin)
        superuser = User.objects.create_superuser(
            email="root@medicare.local",
            password="StrongPassword123!",
        )
        super_delete = self.client.delete(self._detail_url(superuser))
        self.assertEqual(super_delete.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(User.objects.filter(pk=superuser.pk).exists())

        department = Department.objects.create(name="General Medicine", code="GEN")
        doctor_profile = DoctorProfile.objects.create(
            user=self.doctor,
            department=department,
            specialization="General Medicine",
            license_number="LIC-001",
        )
        patient_profile = PatientProfile.objects.get(user=self.patient)
        Appointment.objects.create(
            reference_number="APT-TEST-0001",
            patient=patient_profile,
            doctor=doctor_profile,
            department=department,
            appointment_date=date.today(),
            start_time=time(9, 0),
            end_time=time(9, 15),
            booking_number=42,
        )
        original_tokens = AuthService.issue_tokens(self.patient)
        with self.captureOnCommitCallbacks(execute=True):
            deleted = self.client.delete(self._detail_url(self.patient))
        self.assertEqual(deleted.status_code, status.HTTP_204_NO_CONTENT)
        self.patient.refresh_from_db()
        self.assertTrue(self.patient.is_deleted)
        self.assertFalse(self.patient.is_active)
        self.assertEqual(self.patient.email, f"deleted+{self.patient.pk}@accounts.invalid")
        self.assertEqual(self.patient.full_name, "Patient One")
        appointment = Appointment.objects.get(reference_number="APT-TEST-0001")
        self.assertEqual(appointment.patient_id, patient_profile.pk)
        self.assertEqual(appointment.booking_number, 42)
        self.assertEqual(appointment.patient.user.full_name, "Patient One")
        self.assertTrue(User.objects.filter(is_deleted=True, pk=self.patient.pk).exists())
        self.assertTrue(ActivityLog.objects.filter(action="USER_DELETED", resource_id=str(self.patient.id), actor=self.admin).exists())
        self.assertEqual(mail.outbox[-1].subject, "Your MediCare Account Has Been Deleted")
        self.assertEqual(mail.outbox[-1].to, ["patient@medicare.local"])
        self.assertNotIn("diagnosis", mail.outbox[-1].body.lower())

        self.client.force_authenticate(user=None)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {original_tokens['access']}")
        self.assertEqual(self.client.get(reverse("users:me")).status_code, status.HTTP_401_UNAUTHORIZED)
        self.client.credentials()
        refresh = self.client.post(reverse("users:token-refresh"), {"refresh": original_tokens["refresh"]}, format="json")
        self.assertNotEqual(refresh.status_code, status.HTTP_200_OK)
        self._authenticate_as(self.admin)
        listing = self.client.get(self.list_url).data
        listed_users = listing.get("results", listing) if isinstance(listing, dict) else listing
        self.assertNotIn(str(self.patient.pk), [row["id"] for row in listed_users])
        duplicate = self.client.delete(self._detail_url(self.patient))
        self.assertEqual(duplicate.status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(len(mail.outbox), 1)

    def test_doctor_with_appointments_and_prescriptions_keeps_history_after_deletion(self):
        self._authenticate_as(self.admin)
        department = Department.objects.create(name="Cardiology", code="CARD")
        doctor_profile = DoctorProfile.objects.create(
            user=self.doctor, department=department, specialization="Cardiology", license_number="LIC-HISTORY-1",
        )
        patient_profile = PatientProfile.objects.get(user=self.patient)
        appointment = Appointment.objects.create(
            reference_number="APT-DOCTOR-HISTORY", patient=patient_profile, doctor=doctor_profile,
            department=department, appointment_date=date.today(), start_time=time(10), end_time=time(10, 15),
            booking_number=7,
        )
        active_doctor = User.objects.create_user(
            email="active-unavailable-doctor@medicare.local", password="StrongPassword123!",
            full_name="Dr. Temporarily Unavailable", primary_role=PrimaryRole.DOCTOR, is_email_verified=True,
        )
        active_profile = DoctorProfile.objects.create(
            user=active_doctor, department=department, specialization="Cardiology", license_number="LIC-ACTIVE-1",
            is_available=False, onboarding_confirmed=False,
        )
        prescription = Prescription.objects.create(
            appointment=appointment, patient=patient_profile, doctor=doctor_profile,
            diagnosis_summary="Retained diagnosis record",
        )
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(self._detail_url(self.doctor))
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.doctor.refresh_from_db()
        doctor_profile.refresh_from_db()
        self.assertTrue(self.doctor.is_deleted)
        self.assertFalse(doctor_profile.is_available)
        self.assertEqual(Appointment.objects.get(pk=appointment.pk).doctor.user.full_name, "Doctor One")
        self.assertEqual(Prescription.objects.get(pk=prescription.pk).doctor_id, doctor_profile.pk)
        self.assertEqual(Prescription.objects.get(pk=prescription.pk).diagnosis_summary, "Retained diagnosis record")

        admin_doctors = self.client.get(reverse("doctors:doctor-list"))
        admin_ids = {row["id"] for row in admin_doctors.data["results"]}
        self.assertNotIn(str(doctor_profile.pk), admin_ids)
        self.assertIn(str(active_profile.pk), admin_ids)
        public_doctors = self.client.get(reverse("doctors:public-doctor-list"), {"department": str(department.pk)})
        public_ids = {row["id"] for row in public_doctors.data["results"]}
        self.assertNotIn(str(doctor_profile.pk), public_ids)
        self.assertIn(str(active_profile.pk), public_ids)
        self.assertEqual(public_doctors.data["count"], len(public_doctors.data["results"]))

        from apps.chatbot.tools import _active_doctor_queryset
        chatbot_doctor_ids = set(_active_doctor_queryset().values_list("pk", flat=True))
        self.assertNotIn(doctor_profile.pk, chatbot_doctor_ids)
        self.assertIn(active_profile.pk, chatbot_doctor_ids)

        self._authenticate_as(self.patient)
        appointment_count_before_booking = Appointment.objects.count()
        cannot_book_deleted = self.client.post(
            reverse("appointments:appointment-book"),
            {"doctor": str(doctor_profile.pk), "appointment_date": date.today().isoformat(), "start_time": "09:00"},
            format="json",
        )
        self.assertEqual(cannot_book_deleted.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Appointment.objects.count(), appointment_count_before_booking)

    def test_staff_with_operational_history_keeps_tasks_after_deletion(self):
        self._authenticate_as(self.admin)
        department = Department.objects.create(name="Operations", code="OPS")
        staff_profile, _ = StaffProfile.objects.get_or_create(
            user=self.staff, defaults={"employee_code": "EMP-HIST-1", "department": department},
        )
        task = StaffTask.objects.create(title="Retained task", assigned_to=staff_profile, department=department)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(self._detail_url(self.staff))
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.staff.refresh_from_db()
        staff_profile.refresh_from_db()
        self.assertTrue(self.staff.is_deleted)
        self.assertFalse(staff_profile.is_active)
        self.assertEqual(StaffTask.objects.get(pk=task.pk).assigned_to.user.full_name, "Staff One")

    def test_pharmacy_transactions_and_actor_audit_history_survive_deletion(self):
        self._authenticate_as(self.admin)
        category = MedicineCategory.objects.create(name="Deletion Test Category")
        medicine = Medicine.objects.create(name="Test medicine", category=category, sku="DEL-TEST")
        batch = MedicineBatch.objects.create(
            medicine=medicine, batch_number="DEL-BATCH", expiry_date=date(2030, 1, 1),
            quantity_received=10, quantity_remaining=10,
        )
        purchase_user = User.objects.create_user(
            email="purchase-user@medicare.local", password="StrongPassword123!",
            full_name="Purchase User", primary_role=PrimaryRole.STAFF,
            staff_subtype=StaffSubtype.PHARMACIST,
        )
        MedicinePurchase.objects.create(
            medicine=medicine, batch=batch, supplier_name="Test supplier", quantity=10,
            recorded_by=purchase_user,
        )
        with self.captureOnCommitCallbacks(execute=True):
            purchase_delete = self.client.delete(self._detail_url(purchase_user))
        self.assertEqual(purchase_delete.status_code, status.HTTP_204_NO_CONTENT)
        purchase_user.refresh_from_db()
        self.assertTrue(purchase_user.is_deleted)
        self.assertEqual(MedicinePurchase.objects.get(recorded_by=purchase_user).recorded_by.full_name, "Purchase User")

        audited_user = User.objects.create_user(
            email="audited-user@medicare.local", password="StrongPassword123!",
            full_name="Audited User", primary_role=PrimaryRole.PATIENT,
        )
        ActivityLog.objects.create(
            actor=audited_user, actor_email=audited_user.email, actor_role=audited_user.primary_role,
            action="TEST_ACTION", resource_type="Test", resource_id="1", summary="Test audit record",
        )
        with self.captureOnCommitCallbacks(execute=True):
            audit_delete = self.client.delete(self._detail_url(audited_user))
        self.assertEqual(audit_delete.status_code, status.HTTP_204_NO_CONTENT)
        audited_user.refresh_from_db()
        self.assertTrue(audited_user.is_deleted)
        self.assertTrue(ActivityLog.objects.filter(actor=audited_user).exists())

    def test_last_active_admin_is_protected_from_deletion(self):
        self.admin.is_active = False
        self.admin.save(update_fields=["is_active"])
        only_admin = User.objects.create_user(
            email="only-admin@medicare.local", password="StrongPassword123!",
            full_name="Only Admin", primary_role=PrimaryRole.ADMIN,
        )
        with self.assertRaises(ValidationError):
            UserAdminService._ensure_not_last_active_admin(only_admin)
        self.assertTrue(User.objects.filter(pk=only_admin.pk, is_active=True, is_deleted=False).exists())

    def test_failed_deletion_sends_no_email_and_email_failure_does_not_undo_deletion(self):
        self._authenticate_as(self.admin)
        superuser = User.objects.create_superuser(email="locked-root@medicare.local", password="StrongPassword123!")
        with self.captureOnCommitCallbacks(execute=True):
            failed = self.client.delete(self._detail_url(superuser))
        self.assertEqual(failed.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(mail.outbox, [])

        target = User.objects.create_user(
            email="mail-failure@medicare.local", password="StrongPassword123!", full_name="Mail Failure",
            primary_role=PrimaryRole.PATIENT,
        )
        with patch("apps.users.admin_services.send_mail", side_effect=SMTPException("mailbox detail")):
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.delete(self._detail_url(target))
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertTrue(User.objects.get(pk=target.pk).is_deleted)

    def test_non_admin_cannot_delete_even_if_directly_granted_user_manage(self):
        from apps.rbac.models import RolePermissionAssignment, Permission

        permission = Permission.objects.get(code="user.manage")
        RolePermissionAssignment.objects.get_or_create(
            primary_role=PrimaryRole.PATIENT, staff_subtype=StaffSubtype.NONE, permission=permission,
        )
        RBACService.invalidate_cache()
        self._authenticate_as(self.patient)
        response = self.client.delete(self._detail_url(self.staff))
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.staff.refresh_from_db()
        self.assertFalse(self.staff.is_deleted)

    def test_deleted_patient_excluded_from_listings_and_labeled_in_history(self):
        from apps.appointments.models import AppointmentStatus
        from apps.appointments.serializers import AppointmentBookSerializer
        from apps.prescriptions.models import Prescription
        from apps.reports.services import ReportService

        self._authenticate_as(self.admin)
        department = Department.objects.create(name="General", code="GEN-DEL-TST")
        doctor_profile = DoctorProfile.objects.create(
            user=self.doctor,
            department=department,
            specialization="General Medicine",
            license_number="LIC-DEL-001",
        )
        active_patient = User.objects.create_user(
            email="active-patient@medicare.local",
            password="StrongPassword123!",
            full_name="Active Patient",
            primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )
        deleted_profile = PatientProfile.objects.get(user=self.patient)
        active_profile = PatientProfile.objects.get(user=active_patient)
        appointment = Appointment.objects.create(
            reference_number="APT-DEL-HIST-1",
            patient=deleted_profile,
            doctor=doctor_profile,
            department=department,
            appointment_date=date.today(),
            start_time=time(10, 0),
            end_time=time(10, 30),
            booking_number=1,
            status=AppointmentStatus.COMPLETED,
        )
        open_appointment = Appointment.objects.create(
            reference_number="APT-DEL-OPEN-1", patient=deleted_profile, doctor=doctor_profile,
            department=department, appointment_date=date.today(), start_time=time(11, 0),
            end_time=time(11, 30), booking_number=2, status=AppointmentStatus.BOOKED,
        )
        prescription = Prescription.objects.create(
            appointment=appointment,
            patient=deleted_profile,
            doctor=doctor_profile,
            diagnosis_summary="Routine checkup",
        )

        # Before deletion, both patients appear in patient list and dashboard count
        before_count = ReportService.get_admin_dashboard_summary()["totals"]["patients"]
        self.assertEqual(before_count, 2)

        with self.captureOnCommitCallbacks(execute=True):
            deleted = self.client.delete(self._detail_url(self.patient))
        self.assertEqual(deleted.status_code, status.HTTP_204_NO_CONTENT)

        # Deleted patient excluded from patient management list, search, retrieve, and count
        patients_resp = self.client.get(reverse("patients:patient-list"))
        self.assertEqual(patients_resp.status_code, status.HTTP_200_OK)
        patient_rows = patients_resp.data.get("results", patients_resp.data)
        returned_ids = [str(row["id"]) for row in patient_rows]
        self.assertNotIn(str(deleted_profile.pk), returned_ids)
        self.assertIn(str(active_profile.pk), returned_ids)
        if "count" in patients_resp.data:
            self.assertEqual(patients_resp.data["count"], 1)

        search_resp = self.client.get(reverse("patients:patient-list"), {"search": "Patient One"})
        search_rows = search_resp.data.get("results", search_resp.data)
        self.assertEqual(len(search_rows), 0)

        retrieve_resp = self.client.get(reverse("patients:patient-detail", args=[deleted_profile.pk]))
        self.assertEqual(retrieve_resp.status_code, status.HTTP_404_NOT_FOUND)

        after_count = ReportService.get_admin_dashboard_summary()["totals"]["patients"]
        self.assertEqual(after_count, 1)

        appointments_resp = self.client.get(reverse("appointments:appointment-list"))
        appointment_rows = appointments_resp.data.get("results", appointments_resp.data)
        self.assertNotIn(str(open_appointment.pk), [str(row["id"]) for row in appointment_rows])
        # Completed historical data remains available and carries the safe deleted label.
        self.assertIn(str(appointment.pk), [str(row["id"]) for row in appointment_rows])

        # Cannot book new appointment for deleted patient
        book_serializer = AppointmentBookSerializer(data={
            "patient": str(deleted_profile.pk),
            "doctor": str(doctor_profile.pk),
            "appointment_date": date.today().isoformat(),
            "start_time": "11:00",
        })
        self.assertFalse(book_serializer.is_valid())
        self.assertIn("patient", book_serializer.errors)

        # Historical appointment and prescription remain accessible with Deleted Patient label
        appt_resp = self.client.get(reverse("appointments:appointment-detail", args=[appointment.pk]))
        self.assertEqual(appt_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(appt_resp.data["patient_name"], "Deleted Patient")
        self.assertTrue(appt_resp.data["patient_is_deleted"])

        history_resp = self.client.get(reverse("appointments:appointment-patient-history", args=[appointment.pk]))
        self.assertEqual(history_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(history_resp.data["patient"]["full_name"], "Deleted Patient")
        self.assertTrue(history_resp.data["patient"]["is_deleted"])
        self.assertEqual(history_resp.data["patient"]["email"], "")
        self.assertEqual(history_resp.data["completed_visit_count"], 1)

        self._authenticate_as(self.doctor)
        rx_resp = self.client.get(reverse("prescriptions:prescription-detail", args=[prescription.pk]))
        self.assertEqual(rx_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(rx_resp.data["patient_name"], "Deleted Patient")
        self.assertTrue(rx_resp.data["patient_is_deleted"])

    def test_deleted_doctor_and_staff_are_hidden_from_active_listings(self):
        self._authenticate_as(self.admin)
        department = Department.objects.create(name="Listing Dept", code="LIST-DEL-TST")
        doctor = User.objects.create_user(
            email="listing-doctor@medicare.local", password="StrongPassword123!", full_name="Listing Doctor",
            primary_role=PrimaryRole.DOCTOR, is_email_verified=True,
        )
        doctor_profile = DoctorProfile.objects.create(
            user=doctor, department=department, specialization="General", license_number="LIST-DEL-001",
        )
        nurse = User.objects.create_user(
            email="listing-nurse@medicare.local", password="StrongPassword123!", full_name="Listing Nurse",
            primary_role=PrimaryRole.STAFF, staff_subtype=StaffSubtype.NURSE, is_email_verified=True,
        )
        nurse_profile = StaffProfile.objects.create(user=nurse, employee_code="EMP-LIST-DEL")
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.delete(self._detail_url(doctor)).status_code, status.HTTP_204_NO_CONTENT)
            self.assertEqual(self.client.delete(self._detail_url(nurse)).status_code, status.HTTP_204_NO_CONTENT)

        public_doctors = self.client.get(reverse("doctors:public-doctor-list"))
        public_rows = public_doctors.data.get("results", public_doctors.data)
        self.assertNotIn(str(doctor_profile.pk), [str(row["id"]) for row in public_rows])
        doctor_list = self.client.get(reverse("doctors:doctor-list"))
        doctor_rows = doctor_list.data.get("results", doctor_list.data)
        self.assertNotIn(str(doctor_profile.pk), [str(row["id"]) for row in doctor_rows])
        staff_list = self.client.get(reverse("staff:staff-list"))
        staff_rows = staff_list.data.get("results", staff_list.data)
        self.assertNotIn(str(nurse_profile.pk), [str(row["id"]) for row in staff_rows])
        users = self.client.get(self.list_url, {"search": "listing-nurse@medicare.local"})
        self.assertEqual(users.data["count"], 0)


class ChangePasswordWorkflowTests(APITestCase):
    def setUp(self):
        RBACService.seed_default_assignments()

    def _request_and_verify(self, user):
        from apps.users.models import EmailOTP, OTPPurpose

        self.client.force_authenticate(user=user)
        requested = self.client.post(reverse("users:change-password"), {}, format="json")
        self.assertEqual(requested.status_code, status.HTTP_200_OK)
        self.assertEqual(requested.data["email"], user.email)
        throttled_resend = self.client.post(reverse("users:change-password"), {}, format="json")
        self.assertEqual(throttled_resend.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        otp = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        row = EmailOTP.objects.filter(user=user, purpose=OTPPurpose.CHANGE_PASSWORD).latest("created_at")
        self.assertNotEqual(row.otp_hash, otp)
        return otp

    def test_all_roles_change_own_password_and_can_sign_in_again(self):
        roles = [
            (PrimaryRole.ADMIN, StaffSubtype.NONE), (PrimaryRole.DOCTOR, StaffSubtype.NONE),
            (PrimaryRole.PATIENT, StaffSubtype.NONE),
            *[(PrimaryRole.STAFF, subtype) for subtype in StaffSubtype.values if subtype != StaffSubtype.NONE],
        ]
        for index, (role, subtype) in enumerate(roles):
            mail.outbox.clear()
            user = User.objects.create_user(
                email=f"change-{index}@medicare.local", password="OldPassword123!",
                full_name=f"Change User {index}", primary_role=role, staff_subtype=subtype,
                is_email_verified=True,
            )
            otp = self._request_and_verify(user)
            verified = self.client.post(reverse("users:change-password-verify"), {"otp": otp}, format="json")
            self.assertEqual(verified.status_code, status.HTTP_200_OK)
            token = verified.data["reset_token"]

            mismatch = self.client.post(reverse("users:change-password-confirm"), {
                "reset_token": token, "new_password": "NewPassword456!", "confirm_password": "Mismatch456!",
            }, format="json")
            self.assertEqual(mismatch.status_code, status.HTTP_400_BAD_REQUEST)
            changed = self.client.post(reverse("users:change-password-confirm"), {
                "reset_token": token, "new_password": "NewPassword456!", "confirm_password": "NewPassword456!",
            }, format="json")
            self.assertEqual(changed.status_code, status.HTTP_200_OK)
            user.refresh_from_db()
            self.assertTrue(user.check_password("NewPassword456!"))
            self.assertEqual(user.token_version, 2)
            reused = self.client.post(reverse("users:change-password-confirm"), {
                "reset_token": token, "new_password": "OtherPassword789!", "confirm_password": "OtherPassword789!",
            }, format="json")
            self.assertEqual(reused.status_code, status.HTTP_400_BAD_REQUEST)
            logged_in = self.client.post(reverse("users:login"), {
                "identifier": user.email, "password": "NewPassword456!",
            }, format="json")
            self.assertEqual(logged_in.status_code, status.HTTP_200_OK)

    def test_change_password_expired_invalid_foreign_and_inactive_accounts(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.users.models import EmailOTP

        first = User.objects.create_user(email="change-owner@medicare.local", password="OldPassword123!", full_name="Owner", is_email_verified=True)
        second = User.objects.create_user(email="change-other@medicare.local", password="OldPassword123!", full_name="Other", is_email_verified=True)
        otp = self._request_and_verify(first)
        invalid = self.client.post(reverse("users:change-password-verify"), {"otp": "000000"}, format="json")
        self.assertEqual(invalid.status_code, status.HTTP_400_BAD_REQUEST)
        row = EmailOTP.objects.filter(user=first).latest("created_at")
        row.expires_at = timezone.now() - timedelta(minutes=1)
        row.save(update_fields=["expires_at"])
        expired = self.client.post(reverse("users:change-password-verify"), {"otp": otp}, format="json")
        self.assertEqual(expired.status_code, status.HTTP_400_BAD_REQUEST)

        second_otp = self._request_and_verify(second)
        token = self.client.post(reverse("users:change-password-verify"), {"otp": second_otp}, format="json").data["reset_token"]
        self.client.force_authenticate(user=first)
        foreign = self.client.post(reverse("users:change-password-confirm"), {
            "reset_token": token, "new_password": "NewPassword456!", "confirm_password": "NewPassword456!",
        }, format="json")
        self.assertEqual(foreign.status_code, status.HTTP_400_BAD_REQUEST)

        second.is_active = False
        second.save(update_fields=["is_active"])
        self.client.force_authenticate(user=second)
        denied = self.client.post(reverse("users:change-password"), {}, format="json")
        self.assertEqual(denied.status_code, status.HTTP_403_FORBIDDEN)
        second.is_active = True
        second.is_deleted = True
        second.save(update_fields=["is_active", "is_deleted"])
        denied_deleted = self.client.post(reverse("users:change-password"), {}, format="json")
        self.assertEqual(denied_deleted.status_code, status.HTTP_403_FORBIDDEN)

    def test_change_password_requires_authentication(self):
        self.client.force_authenticate(user=None)
        response = self.client.post(reverse("users:change-password"), {}, format="json")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)


class ForgotPasswordAndWelcomeEmailTests(APITestCase):
    def setUp(self):
        RBACService.seed_default_assignments()
        self.admin = User.objects.create_user(
            email="welcome-admin@medicare.local",
            password="StrongPassword123!",
            full_name="Welcome Admin",
            primary_role=PrimaryRole.ADMIN,
            is_email_verified=True,
        )
        self.department = Department.objects.create(name="Neurology", code="NEURO-WEL")
        self.patient = User.objects.create_user(
            email="reset-user@medicare.local",
            password="OldPassword123!",
            full_name="Reset User",
            primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )

    def test_forgot_password_otp_flow_and_non_enumeration(self):
        mail.outbox.clear()
        request_url = reverse("users:password-reset-request")
        confirm_url = reverse("users:password-reset-confirm")

        unknown_resp = self.client.post(request_url, {"email": "nobody@medicare.local"}, format="json")
        self.assertEqual(unknown_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(mail.outbox, [])

        known_resp = self.client.post(request_url, {"email": self.patient.email}, format="json")
        self.assertEqual(known_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(known_resp.data["message"], unknown_resp.data["message"])
        self.assertEqual(len(mail.outbox), 1)

        # Cooldown must not reveal account existence
        cooldown_resp = self.client.post(request_url, {"email": self.patient.email}, format="json")
        self.assertEqual(cooldown_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(cooldown_resp.data["message"], unknown_resp.data["message"])
        self.assertEqual(len(mail.outbox), 1)

        otp_match = re.search(r"\b(\d{6})\b", mail.outbox[0].body)
        self.assertIsNotNone(otp_match)
        otp = otp_match.group(1)

        old_version = self.patient.token_version
        confirm_resp = self.client.post(
            confirm_url,
            {"email": self.patient.email, "otp": otp, "new_password": "NewStrongPassword456!"},
            format="json",
        )
        self.assertEqual(confirm_resp.status_code, status.HTTP_200_OK)
        self.patient.refresh_from_db()
        self.assertTrue(self.patient.check_password("NewStrongPassword456!"))
        self.assertEqual(self.patient.token_version, old_version + 1)

        # Reusing consumed OTP must fail
        reuse_resp = self.client.post(
            confirm_url,
            {"email": self.patient.email, "otp": otp, "new_password": "AnotherPassword789!"},
            format="json",
        )
        self.assertEqual(reuse_resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_three_step_forgot_password_flow_validation_and_login(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.users.models import EmailOTP, OTPPurpose

        mail.outbox.clear()
        request_url = reverse("users:password-reset-request")
        verify_url = reverse("users:password-reset-verify")
        confirm_url = reverse("users:password-reset-confirm")
        login_url = reverse("users:login")

        req_resp = self.client.post(request_url, {"email": self.patient.email}, format="json")
        self.assertEqual(req_resp.status_code, status.HTTP_200_OK)
        otp = re.search(r"\b(\d{6})\b", mail.outbox[0].body).group(1)

        # Invalid OTP rejected
        bad_otp = self.client.post(verify_url, {"email": self.patient.email, "otp": "000000"}, format="json")
        self.assertEqual(bad_otp.status_code, status.HTTP_400_BAD_REQUEST)

        # Expired OTP rejected
        otp_row = EmailOTP.objects.filter(user=self.patient, purpose=OTPPurpose.PASSWORD_RESET).latest("created_at")
        original_expiry = otp_row.expires_at
        otp_row.expires_at = timezone.now() - timedelta(minutes=1)
        otp_row.save(update_fields=["expires_at"])
        expired_resp = self.client.post(verify_url, {"email": self.patient.email, "otp": otp}, format="json")
        self.assertEqual(expired_resp.status_code, status.HTTP_400_BAD_REQUEST)

        # Restore expiry and verify OTP succeeds without logging user in
        otp_row.expires_at = original_expiry
        otp_row.save(update_fields=["expires_at"])
        verify_resp = self.client.post(verify_url, {"email": self.patient.email, "otp": otp}, format="json")
        self.assertEqual(verify_resp.status_code, status.HTTP_200_OK)
        self.assertIn("reset_token", verify_resp.data)
        self.assertNotIn("access", verify_resp.data)
        self.assertNotIn("refresh", verify_resp.data)
        reset_token = verify_resp.data["reset_token"]

        # Password mismatch rejected
        mismatch_resp = self.client.post(
            confirm_url,
            {"reset_token": reset_token, "new_password": "NewStrongPassword456!", "confirm_password": "DifferentPassword456!"},
            format="json",
        )
        self.assertEqual(mismatch_resp.status_code, status.HTTP_400_BAD_REQUEST)

        # Weak password rejected
        weak_resp = self.client.post(
            confirm_url,
            {"reset_token": reset_token, "new_password": "password", "confirm_password": "password"},
            format="json",
        )
        self.assertEqual(weak_resp.status_code, status.HTTP_400_BAD_REQUEST)

        # Matching valid password succeeds
        old_version = self.patient.token_version
        confirm_resp = self.client.post(
            confirm_url,
            {"reset_token": reset_token, "new_password": "NewStrongPassword456!", "confirm_password": "NewStrongPassword456!"},
            format="json",
        )
        self.assertEqual(confirm_resp.status_code, status.HTTP_200_OK)
        self.assertNotIn("access", confirm_resp.data)
        self.patient.refresh_from_db()
        self.assertEqual(self.patient.token_version, old_version + 1)

        # Reset token cannot be reused
        reuse_token = self.client.post(
            confirm_url,
            {"reset_token": reset_token, "new_password": "AnotherStrongPassword789!", "confirm_password": "AnotherStrongPassword789!"},
            format="json",
        )
        self.assertEqual(reuse_token.status_code, status.HTTP_400_BAD_REQUEST)

        # Old password fails login, new password succeeds
        old_login = self.client.post(login_url, {"identifier": self.patient.email, "password": "OldPassword123!"}, format="json")
        self.assertEqual(old_login.status_code, status.HTTP_401_UNAUTHORIZED)
        new_login = self.client.post(login_url, {"identifier": self.patient.email, "password": "NewStrongPassword456!"}, format="json")
        self.assertEqual(new_login.status_code, status.HTTP_200_OK)
        self.assertIn("access", new_login.data)

    def test_staff_welcome_email_success_and_failure_preserves_account(self):
        from apps.staff.services import StaffAccountService

        mail.outbox.clear()
        secret_pw = "StaffTempPass987!"
        with self.captureOnCommitCallbacks(execute=True):
            profile = StaffAccountService.create_staff_account(
                actor=self.admin,
                email="nurse-welcome@medicare.local",
                password=secret_pw,
                full_name="Nurse Welcome",
                staff_subtype=StaffSubtype.NURSE,
                employee_code="EMP-WEL-01",
                department=self.department,
            )
        self.assertEqual(len(mail.outbox), 1)
        body = mail.outbox[0].body
        self.assertIn("Nurse Welcome", body)
        self.assertIn("Nurse", body)
        self.assertIn("Neurology", body)
        self.assertNotIn(secret_pw, body)
        self.assertTrue(StaffProfile.objects.filter(pk=profile.pk).exists())

        with patch("apps.staff.services.send_mail", side_effect=SMTPException("smtp down")):
            with self.captureOnCommitCallbacks(execute=True):
                failed_mail_profile = StaffAccountService.create_staff_account(
                    actor=self.admin,
                    email="nurse-mailfail@medicare.local",
                    password=secret_pw,
                    full_name="Nurse Mail Fail",
                    staff_subtype=StaffSubtype.NURSE,
                    employee_code="EMP-WEL-02",
                    department=self.department,
                )
        self.assertTrue(StaffProfile.objects.filter(pk=failed_mail_profile.pk).exists())

    def test_doctor_welcome_email_success_and_failure_preserves_account(self):
        from apps.doctors.services import DoctorAccountService

        mail.outbox.clear()
        secret_pw = "DoctorTempPass987!"
        with self.captureOnCommitCallbacks(execute=True):
            doctor = DoctorAccountService.create_doctor_account(
                actor=self.admin,
                email="doctor-welcome@medicare.local",
                password=secret_pw,
                full_name="Dr. Welcome",
                department=self.department,
                specialization="Neurology",
                license_number="LIC-WEL-01",
            )
        self.assertEqual(len(mail.outbox), 1)
        body = mail.outbox[0].body
        self.assertIn("Dr. Welcome", body)
        self.assertIn("Neurology", body)
        self.assertNotIn(secret_pw, body)
        self.assertTrue(DoctorProfile.objects.filter(pk=doctor.pk).exists())

        with patch("apps.doctors.services.send_mail", side_effect=SMTPException("smtp down")):
            with self.captureOnCommitCallbacks(execute=True):
                failed_mail_doctor = DoctorAccountService.create_doctor_account(
                    actor=self.admin,
                    email="doctor-mailfail@medicare.local",
                    password=secret_pw,
                    full_name="Dr. Mail Fail",
                    department=self.department,
                    specialization="Neurology",
                    license_number="LIC-WEL-02",
                )
        self.assertTrue(DoctorProfile.objects.filter(pk=failed_mail_doctor.pk).exists())

    def test_user_admin_service_sends_welcome_email_for_new_staff(self):
        mail.outbox.clear()
        secret_pw = "AdminStaffPass123!"
        with self.captureOnCommitCallbacks(execute=True):
            user = UserAdminService.create_user(
                actor=self.admin,
                serializer_data={
                    "email": "admin-created-staff@medicare.local",
                    "password": secret_pw,
                    "full_name": "Created Receptionist",
                    "primary_role": PrimaryRole.STAFF,
                    "staff_subtype": StaffSubtype.RECEPTIONIST,
                    "is_active": True,
                    "is_email_verified": True,
                },
            )
        self.assertTrue(StaffProfile.objects.filter(user=user).exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("Created Receptionist", mail.outbox[0].body)
        self.assertIn("Receptionist", mail.outbox[0].body)
        self.assertNotIn(secret_pw, mail.outbox[0].body)
