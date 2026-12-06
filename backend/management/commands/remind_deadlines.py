"""Run from an external scheduler; no daemon or web page required."""
import json
from uuid import UUID
from django.core.management.base import BaseCommand
from backend.notifications import generate_reminders


class Command(BaseCommand):
    help = "Generate remediation deadline inbox notifications and opted-in email outbox records."

    def add_arguments(self, parser):
        parser.add_argument("--workspace", type=UUID)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, **options):
        result = generate_reminders(options["workspace"], options["dry_run"])
        self.stdout.write(json.dumps(result))
