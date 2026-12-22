from datetime import timedelta
import hashlib
import hmac
import json
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.patients.models import OPPayment
from apps.patients.op_services import OP_FEE, OPService
from apps.rbac.services import RBACService
from apps.users.models import PrimaryRole, StaffSubtype, User


class OPPaymentWorkflowTests(TestCase):
    def setUp(self):
        RBACService.seed_default_assignments()
        self.patient = User.objects.create_user(
            email="op-patient@example.test", password="SafePassword123!",
            full_name="OP Patient", primary_role=PrimaryRole.PATIENT,
            is_email_verified=True,
        )
        self.profile = self.patient.patient_profile
        self.receptionist = User.objects.create_user(
            email="op-reception@example.test", password="SafePassword123!",
            full_name="OP Receptionist", primary_role=PrimaryRole.STAFF,
            staff_subtype=StaffSubtype.RECEPTIONIST, is_email_verified=True,
        )

    def test_initial_fee_is_created_once_and_has_fixed_amount(self):
        first = OPPayment.objects.get(patient=self.profile, cycle_number=1)
        again = OPService.ensure_initial_payment(self.profile)
        self.assertEqual(first.pk, again.pk)
        self.assertEqual(first.amount, OP_FEE)
        self.assertEqual(OPPayment.objects.filter(patient=self.profile, cycle_number=1).count(), 1)

    def test_cash_payment_starts_fourteen_calendar_day_validity(self):
        payment = OPService.record_cash(
            actor=self.receptionist,
            payment=OPPayment.objects.get(patient=self.profile, cycle_number=1),
        )
        self.assertEqual(payment.status, OPPayment.Status.PAID)
        self.assertEqual(payment.method, OPPayment.Method.CASH)
        self.assertEqual((payment.valid_through - payment.valid_from).days + 1, 14)
        self.assertEqual(payment.recorded_by, self.receptionist)
        self.assertEqual(OPService.record_cash(actor=self.receptionist, payment=payment).pk, payment.pk)
        self.assertTrue(OPService.status(self.profile)["is_valid"])

    def test_expiry_creates_separate_renewals_for_consecutive_cycles(self):
        initial = OPPayment.objects.get(patient=self.profile, cycle_number=1)
        initial.status = OPPayment.Status.PAID
        initial.method = OPPayment.Method.CASH
        initial.valid_from = timezone.localdate() - timedelta(days=15)
        initial.valid_through = initial.valid_from + timedelta(days=13)
        initial.paid_at = timezone.now() - timedelta(days=15)
        initial.save()

        renewal = OPService.due_payment(self.profile)
        self.assertEqual(renewal.cycle_number, 2)
        self.assertEqual(OPService.due_payment(self.profile).pk, renewal.pk)
        paid_renewal = OPService.record_cash(actor=self.receptionist, payment=renewal)
        self.assertTrue(OPService.status(self.profile)["is_valid"])
        paid_renewal.valid_through = timezone.localdate() - timedelta(days=1)
        paid_renewal.paid_at = timezone.now() - timedelta(days=15)
        paid_renewal.save(update_fields=["valid_through", "paid_at"])
        next_renewal = OPService.due_payment(self.profile)
        self.assertEqual(next_renewal.cycle_number, 3)

    @override_settings(RAZORPAY_KEY_ID="", RAZORPAY_KEY_SECRET="")
    def test_online_without_credentials_stays_pending_and_cannot_be_verified(self):
        payment, details = OPService.create_online_order(self.profile)
        self.assertFalse(details["gateway_configured"])
        self.assertEqual(payment.status, OPPayment.Status.PENDING)
        self.assertEqual(payment.method, OPPayment.Method.ONLINE)
        with self.assertRaises(ValidationError):
            OPService.verify_online_payment(
                patient=self.profile, order_id="order_missing", payment_id="pay_missing", signature="x",
            )

    def test_bad_webhook_signature_is_rejected(self):
        with override_settings(RAZORPAY_WEBHOOK_SECRET="configured-test-secret"):
            with self.assertRaises(ValidationError):
                OPService.verify_webhook(raw_body=b"{}", signature="wrong")

    def test_failed_online_webhook_keeps_payment_unpaid_and_is_idempotent(self):
        payment = OPPayment.objects.get(patient=self.profile, cycle_number=1)
        payment.method = OPPayment.Method.ONLINE
        payment.provider_order_id = "order_failed_1"
        payment.save(update_fields=["method", "provider_order_id"])
        body = json.dumps({
            "event": "payment.failed",
            "payload": {"payment": {"entity": {
                "id": "pay_failed_1", "order_id": "order_failed_1",
                "currency": "INR", "amount": 15000,
            }}},
        }).encode()
        signature = hmac.new(b"webhook-secret", body, hashlib.sha256).hexdigest()
        with override_settings(RAZORPAY_WEBHOOK_SECRET="webhook-secret"):
            failed = OPService.verify_webhook(raw_body=body, signature=signature)
            repeated = OPService.verify_webhook(raw_body=body, signature=signature)
        self.assertEqual(failed.status, OPPayment.Status.FAILED)
        self.assertEqual(repeated.pk, payment.pk)
        self.assertFalse(OPService.status(self.profile)["is_valid"])

    @override_settings(RAZORPAY_KEY_ID="test-key", RAZORPAY_KEY_SECRET="test-secret")
    def test_online_payment_requires_provider_capture_and_is_idempotent(self):
        captured = {
            "order_id": "order_test_123", "status": "captured",
            "currency": "INR", "amount": 15000,
        }
        with patch.object(OPService, "_gateway_request", side_effect=[{"id": "order_test_123"}, captured]) as request:
            payment, details = OPService.create_online_order(self.profile)
            self.assertTrue(details["gateway_configured"])
            self.assertEqual(details["order_id"], "order_test_123")
        signature = hmac.new(
            b"test-secret", b"order_test_123|pay_test_456", hashlib.sha256,
        ).hexdigest()
        with patch.object(OPService, "_gateway_request", return_value=captured) as verify_request:
            paid = OPService.verify_online_payment(
                patient=self.profile, order_id="order_test_123",
                payment_id="pay_test_456", signature=signature,
            )
            repeated = OPService.verify_online_payment(
                patient=self.profile, order_id="order_test_123",
                payment_id="pay_test_456", signature=signature,
            )
        self.assertEqual(paid.status, OPPayment.Status.PAID)
        self.assertEqual(paid.method, OPPayment.Method.ONLINE)
        self.assertEqual(paid.pk, repeated.pk)
        self.assertEqual(verify_request.call_count, 1)

    def test_new_patient_op_registration_starts_unpaid_and_expired(self):
        state = OPService.status(self.profile)
        self.assertFalse(state["is_valid"])
        self.assertEqual(state["status"], "FIRST_TIME")
        self.assertEqual(state["patient_type"], "FIRST_TIME")
        self.assertEqual(state["patient_type_label"], "First-time Patient")
        self.assertEqual(state["status_label"], "First-time / Payment Pending")
        pending = OPPayment.objects.get(patient=self.profile, cycle_number=1)
        self.assertEqual(pending.status, OPPayment.Status.PENDING)

    def test_active_and_expired_states_use_successful_timestamp_in_local_timezone(self):
        payment = OPPayment.objects.get(patient=self.profile, cycle_number=1)
        paid_at = timezone.now() - timedelta(days=5)
        payment.status = OPPayment.Status.PAID
        payment.method = OPPayment.Method.CASH
        payment.paid_at = paid_at
        # Deliberately stale stored dates: the successful timestamp is authoritative.
        payment.valid_from = timezone.localdate() - timedelta(days=40)
        payment.valid_through = timezone.localdate() - timedelta(days=27)
        payment.save()
        active = OPService.status(self.profile)
        expected_start = timezone.localdate(paid_at)
        self.assertEqual(active["status"], "ACTIVE")
        self.assertEqual(active["valid_from"], expected_start)
        self.assertEqual(active["valid_through"], expected_start + timedelta(days=13))

        payment.paid_at = timezone.now() - timedelta(days=14)
        payment.save(update_fields=["paid_at"])
        expired = OPService.status(self.profile)
        self.assertEqual(expired["status"], "EXPIRED")
        self.assertEqual(expired["patient_type"], "RETURNING")
        self.assertTrue(expired["renewal_required"])

    def test_pending_and_successful_renewal_states(self):
        initial = OPPayment.objects.get(patient=self.profile, cycle_number=1)
        paid_at = timezone.now() - timedelta(days=15)
        initial.status = OPPayment.Status.PAID
        initial.method = OPPayment.Method.CASH
        initial.paid_at = paid_at
        initial.valid_from = timezone.localdate(paid_at)
        initial.valid_through = timezone.localdate(paid_at) + timedelta(days=13)
        initial.save()
        renewal = OPService.due_payment(self.profile)
        pending_state = OPService.status(self.profile)
        self.assertEqual(pending_state["status"], "RENEWAL_PENDING")
        self.assertEqual(pending_state["payment_status"], OPPayment.Status.PENDING)
        self.assertEqual(pending_state["patient_type"], "RETURNING")

        paid_at = timezone.now()
        renewal.status = OPPayment.Status.PAID
        renewal.method = OPPayment.Method.CASH
        renewal.paid_at = paid_at
        renewal.valid_from = timezone.localdate(paid_at)
        renewal.valid_through = timezone.localdate(paid_at) + timedelta(days=13)
        renewal.save()
        renewed = OPService.status(self.profile)
        self.assertEqual(renewed["status"], "ACTIVE")
        self.assertEqual(renewed["valid_through"], timezone.localdate(paid_at) + timedelta(days=13))

    def test_inactive_patient_cannot_collect_cash(self):
        self.patient.is_active = False
        self.patient.save(update_fields=["is_active"])
        # Existing pending OP transactions cannot be used for a disabled account.
        with self.assertRaises(ValidationError):
            OPService.record_cash(
                actor=self.receptionist,
                payment=OPPayment.objects.get(patient=self.profile, cycle_number=1),
            )

    def test_patient_cannot_record_reception_cash_payment(self):
        with self.assertRaises(ValidationError):
            OPService.record_cash(
                actor=self.patient,
                payment=OPPayment.objects.get(patient=self.profile, cycle_number=1),
            )
