"""Synchronize the code-defined permission catalogue and optionally seed default role assignments."""
from django.core.management.base import BaseCommand

from apps.rbac.services import RBACService


class Command(BaseCommand):
    help = "Sync developer-defined RBAC permissions to DB and optionally seed default assignments."

    def add_arguments(self, parser):
        parser.add_argument(
            "--seed-defaults",
            action="store_true",
            help="Idempotently assign default baseline permissions to primary roles and staff subtypes.",
        )

    def handle(self, *args, **options):
        summary = RBACService.sync_catalogue()
        self.stdout.write(
            self.style.SUCCESS(
                f"Catalogue synced (created={summary['created']}, updated={summary['updated']}, "
                f"deactivated={summary['deactivated']})."
            )
        )
        if options["seed_defaults"]:
            added = RBACService.seed_default_assignments()
            self.stdout.write(self.style.SUCCESS(f"Seeded {added} default role permission assignment(s)."))
