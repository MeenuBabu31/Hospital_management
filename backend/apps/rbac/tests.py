"""Tests for centralized Hybrid RBAC, staff subtypes, live enforcement, and anti-escalation."""
from django.core.exceptions import ValidationError
from django.urls import reverse
from rest_framework import status
from rest_framework.response import Response
from rest_framework.test import APITestCase
from rest_framework.views import APIView

from apps.audit.models import ActivityLog
from apps.rbac.models import AuditAction, CustomRole, Permission, PermissionAuditLog
from apps.rbac.permissions import IsOwnerOrHasPermission, require_permission
from apps.rbac.services import RBACService
from apps.users.models import PrimaryRole, StaffSubtype, User
from apps.users.services import AuthService


class _DummyRecord:
    def __init__(self, user):
        self.user = user


class _DummyProtectedView(APIView):
    permission_classes = [require_permission("doctor.leave.apply")]

    def get(self, request):
        return Response({"ok": True})


class HybridRBACTests(APITestCase):
    def setUp(self):
        RBACService.seed_default_assignments()
        self.superuser = User.objects.create_superuser(
            email="superadmin@medicare.local",
            password="StrongPassword123!",
            full_name="Root Admin",
        )
        self.admin = User.objects.create_user(
            email="admin@medicare.local",
            password="StrongPassword123!",
            full_name="Hospital Admin",
            primary_role=PrimaryRole.ADMIN,
            is_email_verified=True,
        )
        self.doctor = User.objects.create_user(
            email="doctor@medicare.local",
            password="StrongPassword123!",
            full_name="Dr. Arun",
            primary_role=PrimaryRole.DOCTOR,
            is_email_verified=True,
        )
        self.pharmacist = User.objects.create_user(
            email="pharma@medicare.local",
            password="StrongPassword123!",
            full_name="Pharm Priya",
            primary_role=PrimaryRole.STAFF,
            staff_subtype=StaffSubtype.PHARMACIST,
            is_email_verified=True,
        )
        self.cleaner = User.objects.create_user(
            email="cleaner@medicare.local",
            password="StrongPassword123!",
            full_name="Staff Ravi",
            primary_role=PrimaryRole.STAFF,
            staff_subtype=StaffSubtype.CLEANING,
            is_email_verified=True,
        )

    def test_staff_subtype_permission_isolation(self):
        self.assertTrue(RBACService.has_permission(self.pharmacist, "pharmacy.dispense"))
        self.assertTrue(RBACService.has_permission(self.pharmacist, "staff.task.view_own"))
        self.assertFalse(RBACService.has_permission(self.cleaner, "pharmacy.dispense"))
        self.assertTrue(RBACService.has_permission(self.cleaner, "staff.task.view_own"))

        with self.assertRaises(ValidationError):
            RBACService.assign_permission(
                actor=self.superuser,
                target_primary_role=PrimaryRole.STAFF,
                target_staff_subtype=StaffSubtype.CLEANING,
                permission_code="pharmacy.dispense",
            )

    def test_custom_role_creation_assignment_activation_and_protected_system_roles(self):
        tokens = AuthService.issue_tokens(self.superuser)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        role_response = self.client.post(reverse("rbac:roles"), {
            "name": "Front Desk Custom", "description": "Custom front desk access",
            "permissions": ["appointment.view_all"],
        }, format="json")
        self.assertEqual(role_response.status_code, status.HTTP_201_CREATED)
        role_id = role_response.data["id"]
        self.assertEqual(role_response.data["permissions"], ["appointment.view_all"])

        staff_response = self.client.patch(
            reverse("admin_users:user-detail", args=[self.pharmacist.pk]),
            {"custom_role": role_id}, format="json",
        )
        self.assertEqual(staff_response.status_code, status.HTTP_200_OK)
        self.pharmacist.refresh_from_db()
        self.assertEqual(str(self.pharmacist.custom_role_id), role_id)
        self.assertTrue(RBACService.has_permission(self.pharmacist, "appointment.view_all"))

        updated = self.client.patch(reverse("rbac:role-detail", args=[role_id]), {
            "description": "Updated role", "permissions": ["appointment.view_all", "pharmacy.medicine.manage"],
        }, format="json")
        self.assertEqual(updated.status_code, status.HTTP_200_OK)
        self.assertEqual(len(updated.data["permissions"]), 2)
        inactive = self.client.patch(reverse("rbac:role-detail", args=[role_id]), {"is_active": False}, format="json")
        self.assertFalse(inactive.data["is_active"])
        self.assertFalse(RBACService.has_permission(self.pharmacist, "appointment.view_all"))

        protected = self.client.patch(reverse("rbac:role-detail", args=["00000000-0000-0000-0000-000000000000"]), {"name": "Renamed"}, format="json")
        self.assertEqual(protected.status_code, status.HTTP_404_NOT_FOUND)
        system_roles = self.client.get(reverse("rbac:roles"))
        self.assertTrue(any(row["is_system"] and row["name"] == "Administrator" for row in system_roles.data["results"]))
        self.assertTrue(ActivityLog.objects.filter(action="RBAC_CUSTOM_ROLE_CREATED", resource_id=role_id).exists())

    def test_live_permission_update_without_stale_jwt_claims(self):
        tokens = AuthService.issue_tokens(self.doctor)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")

        me_url = reverse("users:me")
        before = self.client.get(me_url)
        self.assertIn("doctor.leave.apply", before.data["permissions"])

        # Superuser revokes doctor.leave.apply while doctor keeps the same JWT
        RBACService.revoke_permission(
            actor=self.superuser,
            target_primary_role=PrimaryRole.DOCTOR,
            target_staff_subtype=StaffSubtype.NONE,
            permission_code="doctor.leave.apply",
            reason="Temporary leave freeze",
        )

        after = self.client.get(me_url)
        self.assertNotIn("doctor.leave.apply", after.data["permissions"])
        self.assertFalse(RBACService.has_permission(self.doctor, "doctor.leave.apply"))

    def test_anti_escalation_and_audit_immutability(self):
        admin_tokens = AuthService.issue_tokens(self.admin)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {admin_tokens['access']}")

        grant_url = reverse("rbac:grant")
        # 1. Admin cannot modify own primary role (ADMIN)
        self_grant_resp = self.client.post(
            grant_url,
            {
                "primary_role": PrimaryRole.ADMIN,
                "staff_subtype": StaffSubtype.NONE,
                "permission_code": "department.manage",
            },
            format="json",
        )
        self.assertEqual(self_grant_resp.status_code, status.HTTP_403_FORBIDDEN)

        # 2. Admin lacking a permission cannot grant that permission to another role
        RBACService.revoke_permission(
            actor=self.superuser,
            target_primary_role=PrimaryRole.ADMIN,
            target_staff_subtype=StaffSubtype.NONE,
            permission_code="pharmacy.dispense",
            reason="Test subset rule",
        )
        escalation_resp = self.client.post(
            grant_url,
            {
                "primary_role": PrimaryRole.STAFF,
                "staff_subtype": StaffSubtype.PHARMACIST,
                "permission_code": "pharmacy.dispense",
            },
            format="json",
        )
        self.assertEqual(escalation_resp.status_code, status.HTTP_403_FORBIDDEN)

        # 3. Denied attempts are logged and audit logs are immutable
        denied_log = PermissionAuditLog.objects.filter(action=AuditAction.DENIED_ATTEMPT).first()
        self.assertIsNotNone(denied_log)
        with self.assertRaises(ValidationError):
            denied_log.reason = "Tampered"
            denied_log.save()
        with self.assertRaises(ValidationError):
            denied_log.delete()

    def test_object_level_permission_helper(self):
        class _TestView:
            owner_lookup_field = "user"
            override_permission = "patient.view_all"

        perm = IsOwnerOrHasPermission()
        patient_a = User.objects.create_user(
            email="pa@medicare.local",
            password="StrongPassword123!",
            full_name="Patient A",
            primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )
        patient_b = User.objects.create_user(
            email="pb@medicare.local",
            password="StrongPassword123!",
            full_name="Patient B",
            primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )
        record_a = _DummyRecord(patient_a)

        req_a = type("Req", (), {"user": patient_a})()
        req_b = type("Req", (), {"user": patient_b})()
        req_admin = type("Req", (), {"user": self.admin})()

        self.assertTrue(perm.has_object_permission(req_a, _TestView(), record_a))
        self.assertFalse(perm.has_object_permission(req_b, _TestView(), record_a))
        self.assertTrue(perm.has_object_permission(req_admin, _TestView(), record_a))
        self.assertGreater(Permission.objects.count(), 10)
