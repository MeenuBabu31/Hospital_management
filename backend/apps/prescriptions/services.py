"""Follow-up reminder delivery using the existing notification service."""
from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone

from apps.audit.services import ActivityAuditService
from apps.notifications.models import NotificationCategory
from apps.notifications.services import NotificationService
from apps.prescriptions.models import FollowUpReminder


def send_due_follow_up_reminders(*, today: date | None = None) -> int:
    target = today or timezone.localdate()
    due_ids = list(
        FollowUpReminder.objects.filter(sent_at__isnull=True, reminder_date__lte=target)
        .order_by("reminder_date")
        .values_list("id", flat=True)
    )
    sent_count = 0
    for reminder_id in due_ids:
        with transaction.atomic():
            reminder = (
                FollowUpReminder.objects.select_for_update()
                .select_related("prescription__patient__user", "prescription__appointment")
                .get(pk=reminder_id)
            )
            if reminder.sent_at:
                continue
            prescription = reminder.prescription
            expected_reminder_date = prescription.follow_up_date - timedelta(days=1) if prescription.follow_up_date else None
            if expected_reminder_date != reminder.reminder_date:
                reminder.sent_at = timezone.now()
                reminder.save(update_fields=["sent_at"])
                continue
            NotificationService.notify_user(
                recipient=prescription.patient.user,
                title="Follow-up appointment reminder",
                message=(
                    f"Your doctor recommended a follow-up on {prescription.follow_up_date}. "
                    "Please contact the hospital to arrange your appointment."
                ),
                category=NotificationCategory.APPOINTMENT,
                send_email=True,
            )
            reminder.sent_at = timezone.now()
            reminder.save(update_fields=["sent_at"])
            ActivityAuditService.log(
                actor=None,
                action="FOLLOW_UP_REMINDER_SENT",
                resource_type="Prescription",
                resource_id=str(prescription.id),
                summary="Sent a patient follow-up reminder",
            )
            sent_count += 1
    return sent_count
