import json
from uuid import UUID
from django.core.management.base import BaseCommand, CommandError
from backend.notifications import dispatch_emails


class Command(BaseCommand):
    help = "Deliver eligible opt-in notification emails from the durable outbox (up to 5 attempts)."

    def add_arguments(self, parser):
        parser.add_argument("--workspace", type=UUID)
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, **options):
        if not 1 <= options["limit"] <= 1000:
            raise CommandError("Use --limit between 1 and 1000.")
        self.stdout.write(json.dumps(dispatch_emails(options["limit"], options["workspace"])))
