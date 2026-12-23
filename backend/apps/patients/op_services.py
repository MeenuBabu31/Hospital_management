"""Server side OP fee, validity, collection, and gateway verification rules."""
import base64
import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit.services import ActivityAuditService
from apps.patients.models import OPPayment, PatientProfile
from apps.rbac.services import RBACService
from apps.users.models import PrimaryRole, StaffSubtype, User

OP_FEE = Decimal("150.00")
OP_VALID_DAYS = 14
EXPIRING_WITHIN_DAYS = 3


class OPService:
    @staticmethod
    def _validity_dates(payment: OPPayment) -> tuple[object | None, object | None]:
        """Use the successful payment timestamp in Django's local timezone as source of truth."""
        if payment.paid_at:
            start = timezone.localdate(payment.paid_at)
            return start, start + timedelta(days=OP_VALID_DAYS - 1)
        return payment.valid_from, payment.valid_through

    @staticmethod
    def _require_active_patient(patient: PatientProfile) -> None:
        user = patient.user
        if not user.is_active or user.is_deleted:
            raise ValidationError("OP payments are unavailable for inactive or deleted patient accounts.")

    @staticmethod
    def ensure_initial_payment(patient: PatientProfile) -> OPPayment:
        try:
            with transaction.atomic():
                locked = PatientProfile.objects.select_for_update().get(pk=patient.pk)
                existing = OPPayment.objects.filter(patient=locked, cycle_number=1).order_by("-created_at").first()
                if existing:
                    return existing
                payment = OPPayment.objects.create(patient=locked, cycle_number=1, amount=OP_FEE)
                ActivityAuditService.log(
                    actor=locked.user, action="OP_INITIAL_FEE_CREATED", resource_type="OPPayment",
                    resource_id=str(payment.pk), summary=f"Created initial OP fee {payment.transaction_reference}",
                    metadata={"amount": str(payment.amount), "cycle_number": 1},
                )
                return payment
        except IntegrityError:
            return OPPayment.objects.filter(patient=patient, cycle_number=1).order_by("-created_at").first()

    @classmethod
    def due_payment(cls, patient: PatientProfile) -> OPPayment:
        """Return the one pending transaction for the current due cycle, creating it once."""
        cls._require_active_patient(patient)
        cls.ensure_initial_payment(patient)
        with transaction.atomic():
            locked = PatientProfile.objects.select_for_update().get(pk=patient.pk)
            last_paid = OPPayment.objects.filter(patient=locked, status=OPPayment.Status.PAID).order_by("-cycle_number").first()
            _, valid_through = cls._validity_dates(last_paid) if last_paid else (None, None)
            if last_paid and valid_through and timezone.localdate() <= valid_through:
                raise ValidationError("The patient's OP registration is already valid.")
            cycle = 1 if not last_paid else last_paid.cycle_number + 1
            pending = OPPayment.objects.filter(patient=locked, cycle_number=cycle, status=OPPayment.Status.PENDING).first()
            if pending:
                return pending
            payment = OPPayment.objects.create(patient=locked, cycle_number=cycle, amount=OP_FEE)
            ActivityAuditService.log(
                actor=locked.user, action="OP_RENEWAL_DUE", resource_type="OPPayment",
                resource_id=str(payment.pk), summary=f"Created OP renewal payment {payment.transaction_reference}",
                metadata={"amount": str(payment.amount), "cycle_number": cycle},
            )
            return payment

    @classmethod
    def status(cls, patient: PatientProfile, *, create_due: bool = False) -> dict:
        cls.ensure_initial_payment(patient)
        paid = OPPayment.objects.filter(patient=patient, status=OPPayment.Status.PAID).order_by("-cycle_number").first()
        today = timezone.localdate()
        valid_from, valid_through = cls._validity_dates(paid) if paid else (None, None)
        active = bool(paid and valid_through and today <= valid_through)
        pending = OPPayment.objects.filter(patient=patient, status=OPPayment.Status.PENDING).order_by("-cycle_number", "-created_at").first()
        if not active and create_due and pending is None:
            try:
                pending = cls.due_payment(patient)
            except ValidationError:
                pass
        if active:
            remaining = (valid_through - today).days
            state = "EXPIRING" if remaining <= EXPIRING_WITHIN_DAYS else "ACTIVE"
            next_renewal = valid_through + timedelta(days=1)
            current_payment = paid
        elif paid is None:
            state = "FIRST_TIME"
            next_renewal = None
            current_payment = pending or OPPayment.objects.filter(
                patient=patient, cycle_number=1,
            ).order_by("-created_at").first()
        elif pending and pending.cycle_number > paid.cycle_number:
            state = "RENEWAL_PENDING"
            next_renewal = valid_through + timedelta(days=1) if valid_through else None
            current_payment = pending
        else:
            state = "EXPIRED"
            next_renewal = valid_through + timedelta(days=1) if valid_through else None
            current_payment = OPPayment.objects.filter(patient=patient).order_by("-cycle_number", "-created_at").first()
        history = OPPayment.objects.filter(patient=patient).order_by("-created_at")
        return {
            "status": state,
            "status_label": {
                "FIRST_TIME": "First-time / Payment Pending",
                "RENEWAL_PENDING": "Renewal Pending",
                "EXPIRING": "Expiring",
                "ACTIVE": "Active",
                "EXPIRED": "Expired",
            }[state],
            "patient_type": "RETURNING" if paid else "FIRST_TIME",
            "patient_type_label": "Returning Patient" if paid else "First-time Patient",
            "is_valid": active,
            "valid_from": valid_from,
            "valid_through": valid_through,
            "next_renewal_date": next_renewal,
            "renewal_required": bool(paid and not active),
            "initial_payment_required": paid is None,
            "amount_due": OP_FEE if not active else Decimal("0.00"),
            "payment_status": current_payment.status if current_payment else "PENDING",
            "payment_method": current_payment.method if current_payment else None,
            "current_payment": current_payment,
            "payments": history,
        }

    @staticmethod
    def _require_receptionist(actor: User) -> None:
        if (actor.primary_role != PrimaryRole.STAFF or actor.staff_subtype != StaffSubtype.RECEPTIONIST
                or not actor.is_active or actor.is_deleted
                or not RBACService.has_permission(actor, "appointment.manage_all")):
            raise ValidationError("An authorized receptionist is required to record an OP cash payment.")

    @classmethod
    def record_cash(cls, *, actor: User, payment: OPPayment) -> OPPayment:
        return cls.update_reception_payment(
            actor=actor, payment=payment, status=OPPayment.Status.PAID,
            method=OPPayment.Method.CASH,
        )

    @classmethod
    def update_reception_payment(
        cls, *, actor: User, payment: OPPayment, status: str,
        method: str | None = None, payment_reference: str = "",
    ) -> OPPayment:
        cls._require_receptionist(actor)
        with transaction.atomic():
            locked_patient = PatientProfile.objects.select_for_update().get(pk=payment.patient_id)
            cls._require_active_patient(locked_patient)
            locked = OPPayment.objects.select_for_update().get(pk=payment.pk)
            if locked.status == status == OPPayment.Status.PENDING:
                return locked
            if (locked.status == status == OPPayment.Status.PAID
                    and method == locked.method == OPPayment.Method.CASH):
                return locked
            if locked.status != OPPayment.Status.PENDING and not (
                locked.status == OPPayment.Status.PAID and status == OPPayment.Status.PENDING
            ):
                raise ValidationError("Only pending payments can be marked paid, and paid payments can only be marked unpaid.")
            if locked.provider_order_id and status == OPPayment.Status.PAID:
                raise ValidationError("An online payment is in progress. Verify or cancel it before accepting cash.")
            if status == OPPayment.Status.PAID:
                if method != OPPayment.Method.CASH:
                    raise ValidationError("Reception can only confirm cash payments. Online payments must be verified by the gateway.")
                locked.method = method
                locked.payment_reference = (payment_reference or "").strip()[:80]
                locked.status = OPPayment.Status.PAID
                locked.recorded_by = actor
                cls._apply_payment(locked)
                fields = ["method", "payment_reference", "status", "recorded_by", "paid_at", "valid_from", "valid_through", "updated_at"]
                action = "OP_RECEPTION_PAYMENT_PAID"
                summary = f"Confirmed receptionist OP payment {locked.transaction_reference}"
            elif status == OPPayment.Status.PENDING:
                locked.status = OPPayment.Status.PENDING
                locked.method = None
                locked.payment_reference = ""
                locked.recorded_by = None
                locked.paid_at = None
                locked.valid_from = None
                locked.valid_through = None
                fields = ["status", "method", "payment_reference", "recorded_by", "paid_at", "valid_from", "valid_through", "updated_at"]
                action = "OP_RECEPTION_PAYMENT_UNPAID"
                summary = f"Marked receptionist OP payment unpaid {locked.transaction_reference}"
            else:
                raise ValidationError("Payment status must be PAID or PENDING.")
            locked.save(update_fields=fields)
            ActivityAuditService.log(
                actor=actor, action=action, resource_type="OPPayment",
                resource_id=str(locked.pk), summary=summary,
                metadata={"patient_id": str(locked_patient.pk), "cycle_number": locked.cycle_number, "amount": str(locked.amount), "payment_method": locked.method or "", "payment_reference": locked.payment_reference},
            )
            return locked

    @staticmethod
    def _apply_payment(payment: OPPayment) -> None:
        now = timezone.now()
        paid_date = timezone.localdate(now)
        payment.paid_at = now
        payment.valid_from = paid_date
        payment.valid_through = paid_date + timedelta(days=OP_VALID_DAYS - 1)

    @staticmethod
    def _gateway_credentials() -> tuple[str, str] | None:
        key_id = getattr(settings, "RAZORPAY_KEY_ID", "")
        key_secret = getattr(settings, "RAZORPAY_KEY_SECRET", "")
        return (key_id, key_secret) if key_id and key_secret else None

    @classmethod
    def create_online_order(cls, patient: PatientProfile) -> tuple[OPPayment, dict]:
        cls._require_active_patient(patient)
        try:
            payment = cls.due_payment(patient)
        except ValidationError as exc:
            raise ValidationError("Your OP registration is already active; no renewal payment is due.") from exc
        credentials = cls._gateway_credentials()
        with transaction.atomic():
            payment = OPPayment.objects.select_for_update().get(pk=payment.pk)
            if payment.status != OPPayment.Status.PENDING:
                raise ValidationError("This OP payment is no longer pending.")
            payment.method = OPPayment.Method.ONLINE
            payment.save(update_fields=["method", "updated_at"])
            if not credentials:
                return payment, {"gateway_configured": False, "message": "Online gateway is not configured. This payment remains pending; pay cash at reception."}
            if payment.provider_order_id:
                return payment, {"gateway_configured": True, "key_id": credentials[0], "order_id": payment.provider_order_id}
            order = cls._gateway_request(
                "POST", "orders", credentials,
                {"amount": int(payment.amount * 100), "currency": "INR", "receipt": payment.transaction_reference,
                 "notes": {"op_payment_id": str(payment.pk), "patient_id": str(patient.pk)}},
            )
            payment.provider_order_id = order["id"]
            payment.save(update_fields=["provider_order_id", "updated_at"])
            ActivityAuditService.log(
                actor=patient.user, action="OP_ONLINE_ORDER_CREATED", resource_type="OPPayment",
                resource_id=str(payment.pk), summary=f"Created online payment order {payment.transaction_reference}",
                metadata={"cycle_number": payment.cycle_number, "amount": str(payment.amount)},
            )
            return payment, {"gateway_configured": True, "key_id": credentials[0], "order_id": order["id"]}

    @staticmethod
    def _gateway_request(method: str, path: str, credentials: tuple[str, str], body: dict | None = None) -> dict:
        auth = base64.b64encode(f"{credentials[0]}:{credentials[1]}".encode()).decode()
        data = json.dumps(body).encode() if body is not None else None
        req = Request(
            f"https://api.razorpay.com/v1/{path}", data=data, method=method,
            headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"},
        )
        try:
            with urlopen(req, timeout=10) as response:
                return json.loads(response.read().decode())
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            raise ValidationError("The online payment provider is unavailable. The payment remains pending.") from exc

    @classmethod
    def verify_online_payment(cls, *, patient: PatientProfile, order_id: str, payment_id: str, signature: str) -> OPPayment:
        cls._require_active_patient(patient)
        credentials = cls._gateway_credentials()
        if not credentials:
            raise ValidationError("Online payment verification is unavailable until gateway credentials are configured.")
        expected = hmac.new(credentials[1].encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise ValidationError("Invalid online payment signature.")
        payment = OPPayment.objects.filter(patient=patient, provider_order_id=order_id).first()
        if not payment:
            raise ValidationError("Payment order was not found.")
        with transaction.atomic():
            locked_patient = PatientProfile.objects.select_for_update().get(pk=patient.pk)
            locked = OPPayment.objects.select_for_update().get(pk=payment.pk)
            if locked.status == OPPayment.Status.PAID:
                if locked.provider_payment_id == payment_id:
                    return locked
                raise ValidationError("This OP cycle has already been paid.")
            result = cls._gateway_request("GET", f"payments/{payment_id}", credentials)
            if (result.get("order_id") != order_id or result.get("status") != "captured"
                    or result.get("currency") != "INR" or result.get("amount") != int(locked.amount * 100)):
                raise ValidationError("The provider has not confirmed a successful payment.")
            locked.status = OPPayment.Status.PAID
            locked.method = OPPayment.Method.ONLINE
            locked.provider_payment_id = payment_id
            cls._apply_payment(locked)
            locked.save(update_fields=["status", "method", "provider_payment_id", "paid_at", "valid_from", "valid_through", "updated_at"])
            ActivityAuditService.log(
                actor=patient.user, action="OP_ONLINE_PAYMENT_VERIFIED", resource_type="OPPayment",
                resource_id=str(locked.pk), summary=f"Verified online OP payment {locked.transaction_reference}",
                metadata={"cycle_number": locked.cycle_number, "amount": str(locked.amount)},
            )
            return locked

    @classmethod
    def verify_webhook(cls, *, raw_body: bytes, signature: str) -> OPPayment:
        secret = getattr(settings, "RAZORPAY_WEBHOOK_SECRET", "")
        if not secret:
            raise ValidationError("Online payment webhook is not configured.")
        expected = hmac.new(secret.encode(), raw_body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise ValidationError("Invalid webhook signature.")
        try:
            payload = json.loads(raw_body)
            entity = payload["payload"]["payment"]["entity"]
        except (ValueError, KeyError, TypeError) as exc:
            raise ValidationError("Invalid payment webhook payload.") from exc
        if payload.get("event") not in ("payment.captured", "payment.failed"):
            raise ValidationError("Unsupported payment webhook event.")
        order_id = entity.get("order_id")
        payment_id = entity.get("id")
        payment = OPPayment.objects.select_related("patient").filter(provider_order_id=order_id).first()
        if (not payment or entity.get("currency") != "INR" or entity.get("amount") != int(payment.amount * 100)):
            raise ValidationError("Webhook payment does not match an OP transaction.")
        if payload.get("event") == "payment.failed":
            with transaction.atomic():
                locked = OPPayment.objects.select_for_update().get(pk=payment.pk)
                if locked.status == OPPayment.Status.PAID:
                    return locked
                if locked.status == OPPayment.Status.PENDING:
                    locked.status = OPPayment.Status.FAILED
                    locked.method = OPPayment.Method.ONLINE
                    locked.provider_payment_id = payment_id
                    locked.failure_reason = "Provider reported payment failed"
                    locked.save(update_fields=["status", "method", "provider_payment_id", "failure_reason", "updated_at"])
                    ActivityAuditService.log(
                        actor=locked.patient.user, action="OP_ONLINE_PAYMENT_FAILED", resource_type="OPPayment",
                        resource_id=str(locked.pk), summary=f"Online OP payment failed {locked.transaction_reference}",
                        metadata={"cycle_number": locked.cycle_number},
                    )
                return locked
        return cls.verify_online_payment(
            patient=payment.patient, order_id=order_id, payment_id=payment_id,
            signature=hmac.new(getattr(settings, "RAZORPAY_KEY_SECRET", "").encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest(),
        )
