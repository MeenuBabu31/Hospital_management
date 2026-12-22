from django.core.management.base import BaseCommand

from apps.prescriptions.services import send_due_follow_up_reminders


class Command(BaseCommand):
    help = "Send due, non-duplicate prescription follow-up reminders."

    def handle(self, *args, **options):
        count = send_due_follow_up_reminders()
        self.stdout.write(self.style.SUCCESS(f"Sent {count} follow-up reminder(s)."))
