"""Bounded one-shot processing or an explicitly started foreground worker."""
from collections import Counter
import json
import time
import sqlite3
from uuid import UUID, uuid4

from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError
from backend.jobs import perform_one
from backend import monitoring, integrations, posture_jobs


class Command(BaseCommand):
    help = "Process durable document, assessment and audit-pack jobs. Use --watch for a foreground worker."

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group()
        group.add_argument("--once", action="store_true")
        group.add_argument("--watch", action="store_true")
        parser.add_argument("--limit", type=int, default=20)
        parser.add_argument("--workspace", type=UUID)
        parser.add_argument("--lease-seconds", type=int, default=120)
        parser.add_argument("--poll-seconds", type=int, default=2)

    def handle(self, **options):
        if not 1 <= options["limit"] <= 100:
            raise CommandError("Use --limit between 1 and 100.")
        if not 30 <= options["lease_seconds"] <= 3600:
            raise CommandError("Use --lease-seconds between 30 and 3600.")
        if not 1 <= options["poll_seconds"] <= 30:
            raise CommandError("Use --poll-seconds between 1 and 30.")
        worker = "worker-"+uuid4().hex
        try:
            monitoring.worker_start(worker,options["workspace"],"watch" if options["watch"] else "once")
            scheduled_at=0
            while True:
                if time.monotonic()-scheduled_at>=30:
                    integrations.schedule_due(workspace=options["workspace"])
                    posture_jobs.schedule_due(workspace=options["workspace"])
                    scheduled_at=time.monotonic()
                counts = Counter()
                for _ in range(options["limit"]):
                    try:
                        monitoring.worker_tick(worker)
                        outcome = perform_one(worker, options["workspace"], options["lease_seconds"])
                    except (OperationalError, sqlite3.OperationalError) as exc:
                        if not options["watch"]:
                            raise CommandError("Database unavailable; queued work and running leases are retained.") from exc
                        self.stderr.write("Database temporarily unavailable; worker will retry polling.")
                        break
                    if outcome is None:
                        break
                    counts[outcome] += 1
                if counts or not options["watch"]:
                    self.stdout.write(json.dumps(dict(worker_id=worker, processed=sum(counts.values()), outcomes=dict(counts))))
                if not options["watch"]:
                    return
                time.sleep(options["poll_seconds"])
        except KeyboardInterrupt:
            self.stdout.write("Worker stopped; uncommitted work is recoverable after its lease expires.")
        except (OperationalError,sqlite3.OperationalError) as exc:
            raise CommandError("Worker heartbeat database unavailable.") from exc
        finally:
            try: monitoring.worker_tick(worker,stopped=True)
            except (OperationalError,sqlite3.OperationalError): pass
