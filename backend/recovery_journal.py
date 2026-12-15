"""Independent write-ahead protection journal. It is never replaced by a database restore."""
import hashlib
import json
import os
from pathlib import Path
import stat
from uuid import UUID, uuid4

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from . import models, reporting, service


RecoveryError = service.Conflict


def fail(code):
    raise RecoveryError(code)


def safe_root(value):
    root = Path(value).absolute()
    for part in (root, *root.parents):
        if part.exists() and (part.is_symlink() or getattr(part.stat(), "st_file_attributes", 0) & 0x400):
            fail("recovery_link_path")
    return root


def child(root, relative):
    root = safe_root(root)
    if not isinstance(relative, str) or not relative or "\\" in relative or ":" in relative:
        fail("recovery_invalid_path")
    parts = relative.split("/")
    if any(p in ("", ".", "..") for p in parts):
        fail("recovery_invalid_path")
    path = root.joinpath(*parts)
    safe_root(path)
    if not path.resolve().is_relative_to(root.resolve()):
        fail("recovery_invalid_path")
    return path


def write_new(path, data):
    safe_root(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def file_hash(path):
    safe_root(path)
    result, size = hashlib.sha256(), 0
    with path.open("rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            fail("recovery_invalid_file")
        while chunk := handle.read(1024 * 1024):
            size += len(chunk)
            result.update(chunk)
    return result.hexdigest(), size


def target(kind, row, workspace):
    return dict(kind=kind, target_id=str(row.pk), workspace_id=str(workspace),
        blob_id=str(row.blob_id) if row.blob_id else None,
        sha256=row.digest if kind == "evidence" else row.sha256)


def workspace_payload(row):
    return reporting.freeze(dict(workspace_id=str(row.pk), state=row.state, revision=row.lifecycle_revision,
        closing_at=row.closing_at, closed_at=row.closed_at))


def hold_payload(row):
    return reporting.freeze(dict(id=str(row.pk), workspace_id=str(row.workspace_id), scope=row.scope,
        target_id=row.target_id, reason=row.reason, reference=row.reference,preserved_evidence_ids=row.preserved_evidence_ids,
        created_by=row.created_by, created_at=row.created_at))


def baseline():
    tombstones = []
    for kind, qs in (
        ("evidence", models.Evidence.objects.filter(status__in=("purging", "purged")).select_related("case").defer("original")),
        ("audit_pack", models.AuditPack.objects.filter(content_status__in=("purging", "purged")).select_related("report").defer("archive")),
        ("workspace_export", models.WorkspaceExport.objects.filter(content_status__in=("purging", "purged"))),
        ("analyst_artifact", models.AnalystArtifact.objects.filter(content_status__in=("purging", "purged")).select_related("run")),
        ("auditor_deliverable",models.AuditorDeliverable.objects.filter(content_status__in=("purging","purged")).select_related("engagement__handoff__report")),
    ):
        for row in qs:
            wid = row.case.workspace if kind == "evidence" else row.report.workspace_id if kind == "audit_pack" else row.run.workspace_id if kind == "analyst_artifact" else row.engagement.handoff.report.workspace_id if kind=="auditor_deliverable" else row.workspace_id
            tombstones.append(dict(**target(kind, row, wid), state=row.status if kind == "evidence" else row.content_status))
    return dict(controls=list(models.OperationalControl.objects.values("scope","service","revision","paused")),
        workspaces=[workspace_payload(w) for w in models.Workspace.objects.exclude(state="active")],
        holds=[hold_payload(h) for h in models.LegalHold.objects.filter(holdrelease__isnull=True)], tombstones=tombstones)


def read():
    root = safe_root(settings.RECOVERY_JOURNAL_ROOT)
    head_path = child(root, "head.json")
    if not head_path.exists():
        fail("recovery_journal_missing")
    head = json.loads(head_path.read_text(encoding="utf-8"))
    UUID(head["journal_id"])
    if type(head["sequence"]) is not int or not 1 <= head["sequence"] <= 1000000:
        fail("recovery_journal_corrupt")
    events, previous = [], "0"*64
    for number in range(1, head["sequence"]+1):
        path = child(root, f"events/{number:012d}.json")
        if not path.exists() or path.stat().st_size > 32*1024*1024:
            fail("recovery_journal_corrupt")
        event = json.loads(path.read_text(encoding="utf-8"))
        digest = event.pop("sha256")
        if (event["sequence"] != number or event["previous"] != previous or event["journal_id"] != head["journal_id"]
                or service.digest(reporting.encoded(event)) != digest):
            fail("recovery_journal_corrupt")
        event["sha256"] = digest
        events.append(event)
        previous = digest
    if previous != head["sha256"]:
        fail("recovery_journal_corrupt")
    # An interrupted head replacement leaves a complete extra event. Do not silently discard it.
    if child(root, f"events/{head['sequence']+1:012d}.json").exists():
        fail("recovery_journal_uncommitted_head")
    return head, events


def append_raw(head, kind, payload):
    root = safe_root(settings.RECOVERY_JOURNAL_ROOT)
    event = dict(journal_id=head["journal_id"], sequence=head["sequence"]+1, previous=head["sha256"],
        kind=kind, payload=payload, recorded_at=timezone.now().isoformat())
    digest = service.digest(reporting.encoded(event))
    event["sha256"] = digest
    encoded = reporting.encoded(event)
    if len(encoded) > 32*1024*1024:
        fail("recovery_journal_event_too_large")
    write_new(child(root, f"events/{event['sequence']:012d}.json"), encoded)
    new_head = dict(journal_id=head["journal_id"], sequence=event["sequence"], sha256=digest)
    temporary = child(root, "head-"+uuid4().hex+".tmp")
    write_new(temporary, reporting.encoded(new_head))
    os.replace(temporary, child(root, "head.json"))
    return new_head


def ensure():
    if not connection.in_atomic_block:
        raise RuntimeError("Recovery journal writes require the database writer transaction.")
    anchor = models.RecoveryAnchor.objects.filter(pk=1).first()
    root = safe_root(settings.RECOVERY_JOURNAL_ROOT)
    if not child(root, "head.json").exists():
        if anchor or child(root, "events").exists():
            fail("recovery_journal_missing")
        journal_id = str(uuid4())
        head = append_raw(dict(journal_id=journal_id, sequence=0, sha256="0"*64), "baseline", baseline())
    else:
        head, events = read()
        validate_anchor(head, events)
    if anchor and str(anchor.journal_id) != head["journal_id"]:
        fail("recovery_journal_identity_mismatch")
    if not anchor:
        models.RecoveryAnchor.objects.create(pk=1, journal_id=head["journal_id"],sequence=head["sequence"],sha256=head["sha256"])
    return head


def validate_anchor(head, events):
    anchor = models.RecoveryAnchor.objects.filter(pk=1).first()
    if anchor and (str(anchor.journal_id) != head["journal_id"] or anchor.sequence > len(events)
            or anchor.sequence and events[anchor.sequence-1]["sha256"] != anchor.sha256):
        fail("recovery_journal_rollback_or_identity_mismatch")


def record(kind, payload):
    """Fsync protection intent before committing the protected DB mutation/unlink."""
    try:
        head = ensure()
        head = append_raw(head, kind, reporting.freeze(payload))
        models.RecoveryAnchor.objects.filter(pk=1).update(sequence=head["sequence"],sha256=head["sha256"])
        return head
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RecoveryError("recovery_journal_unavailable") from exc


@transaction.atomic
def initialise():
    return ensure()
