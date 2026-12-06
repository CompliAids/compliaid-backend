import json
from django.core.management.base import BaseCommand, CommandError
from backend import monitoring, reporting


class Command(BaseCommand):
    help = "Probe dependencies and reconcile durable operator alerts once; never send external messages."

    def handle(self,**options):
        try:
            result = monitoring.refresh_alerts()
            self.stdout.write(json.dumps(reporting.freeze(result)))
        except Exception:
            raise CommandError("Operational monitoring could not persist its observation.") from None
