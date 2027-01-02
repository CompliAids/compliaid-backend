"""Copy legacy originals into private storage without deleting legacy database bytes."""
import json
from uuid import UUID
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from backend import models, private_storage


class Command(BaseCommand):
    help = "Copy legacy evidence and audit ZIPs to private storage; originals remain in the database. Evidence is integrity-checked before processing."

    def add_arguments(self, parser):
        parser.add_argument("--workspace", type=UUID)
        parser.add_argument("--limit", type=int, default=100)

    def handle(self, **options):
        if not 1 <= options["limit"] <= 1000:
            raise CommandError("Use --limit 1..1000.")
        evidence = models.Evidence.objects.filter(blob=None).exclude(status__in=("purging", "purged"))
        packs = models.AuditPack.objects.filter(blob=None).exclude(content_status__in=("purging", "purged"))
        if options["workspace"]:
            evidence = evidence.filter(case__workspace=str(options["workspace"]))
            packs = packs.filter(report__workspace_id=options["workspace"])
        counts = dict(evidence=0, audit_packs=0)
        for eid in list(evidence.order_by("pk").values_list("pk", flat=True)[:options["limit"]]):
            with transaction.atomic():
                version = models.Evidence.objects.select_related("case").get(pk=eid)
                if not version.blob_id:
                    private_storage.attach_evidence(version)
                    counts["evidence"] += 1
        remaining = options["limit"]-counts["evidence"]
        for pid in list(packs.order_by("pk").values_list("pk", flat=True)[:remaining]):
            with transaction.atomic():
                pack = models.AuditPack.objects.select_related("report").get(pk=pid)
                if pack.blob_id:
                    continue
                data = bytes(pack.archive)
                if private_storage.digest(data) != pack.sha256 or len(data) != pack.size:
                    raise CommandError("Legacy audit pack integrity check failed")
                pack.blob = private_storage.store(str(pack.report.workspace_id), data, pack.created_by, purpose="audit_pack")
                pack.save(update_fields=["blob"])
                counts["audit_packs"] += 1
        self.stdout.write(json.dumps(counts))
