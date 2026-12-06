"""Private, workspace-bound immutable objects; database references never expose paths."""
import hashlib
import os
from pathlib import Path
import re
import stat
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from . import models
from .scanning import ScanUnavailable

PENDING_WRITES=ContextVar("private_blob_write_batch",default=None)


@contextmanager
def write_batch():
    """Clean files whose blob rows were rolled back by a fenced publication."""
    from .service import Conflict
    blobs=[]; token=PENDING_WRITES.set(blobs)
    try: yield
    finally:
        PENDING_WRITES.reset(token)
        for blob in blobs:
            if not models.PrivateBlob.objects.filter(pk=blob.pk).exists():
                try:
                    path=path_for(blob)
                    if path.exists(): verified_bytes(blob,blob.workspace); path.unlink()
                except (OSError,ValueError,LookupError,Conflict):
                    from .operational_middleware import logger
                    logger.error('{"event":"private_blob_cleanup_failed","blob_id":"'+str(blob.pk)+'"}')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _path_for(blob):
    from .service import Conflict
    expected = digest(blob.workspace.encode())
    if blob.object_key != "objects/"+expected+"/"+blob.pk.hex:
        raise Conflict("Invalid private object reference")
    root = Path(settings.PRIVATE_DOCUMENT_ROOT).absolute()
    path = root / blob.object_key
    for component in [root, *list(path.relative_to(root).parents)[:-1]]:
        # Check the full ancestors below the configured root, including Windows junctions.
        candidate = component if component == root else root / component
        if candidate.exists() and (candidate.is_symlink() or getattr(candidate.stat(), "st_file_attributes", 0) & 0x400):
            raise Conflict("Private storage does not permit link traversal")
    if path.is_symlink() or (path.exists() and getattr(path.stat(), "st_file_attributes", 0) & 0x400):
        raise Conflict("Private storage does not permit link traversal")
    if not path.resolve().is_relative_to(root.resolve()):
        raise Conflict("Invalid private object reference")
    return path


def path_for(blob):
    from .service import Conflict
    try:
        return _path_for(blob)
    except OSError as exc:
        raise Conflict("Private storage path unavailable") from exc


def store(workspace, data, actor, purpose="evidence"):
    from .service import Conflict
    wid = str(workspace)
    blob = models.PrivateBlob(id=uuid4(), workspace=wid, sha256=digest(data), size=len(data),
        purpose=purpose, state="generated" if purpose in ("audit_pack", "workspace_export", "analyst_artifact") else "quarantined", created_by=actor)
    blob.object_key = "objects/"+digest(wid.encode())+"/"+blob.pk.hex
    pending=PENDING_WRITES.get()
    if pending is not None: pending.append(blob)
    path = path_for(blob)
    root = Path(settings.PRIVATE_DOCUMENT_ROOT).absolute()
    try:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        (root / "objects").mkdir(exist_ok=True, mode=0o700)
        path.parent.mkdir(exist_ok=True, mode=0o700)
        path = path_for(blob)  # Validate again after directory creation.
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags, 0o600), "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        raise Conflict("Private document storage unavailable") from exc
    blob.save(force_insert=True)
    return blob


def read(blob, workspace, allow_quarantine=False):
    from .service import Conflict, Missing, Gone
    if blob.workspace != str(workspace):
        raise Missing("Private document unavailable")
    if blob.state == "purged":
        raise Gone("Document content was purged under a retention request.")
    if blob.state == "purging":
        raise Conflict("Document content is being purged.")
    if not allow_quarantine and blob.state not in ("clean", "generated"):
        raise Conflict("Document is quarantined; a clean scanner result is required.")
    return verified_bytes(blob, workspace)


def verified_bytes(blob, workspace):
    """Internal byte-integrity read, including a journalled purge's final unlink check."""
    from .service import Conflict, Missing
    if blob.workspace != str(workspace):
        raise Missing("Private document unavailable")
    path = path_for(blob)
    try:
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags), "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise Conflict("Invalid private object type")
            data = handle.read(blob.size+1)
    except OSError as exc:
        raise Conflict("Private document unavailable") from exc
    if len(data) != blob.size or digest(data) != blob.sha256:
        raise Conflict("Private document integrity check failed")
    return data


def metadata(blob):
    if not blob:
        return dict(state="legacy_unscanned", scan_required=True)
    return dict(id=str(blob.pk), state=blob.state, sha256=blob.sha256, size=blob.size,
        scan_revision=blob.scan_revision, scanned_at=blob.scanned_at, scanner=blob.scanner or None,
        scan_required=blob.state not in ("clean", "generated", "purging", "purged"), purged_at=blob.purged_at)


def evidence_states(case_id, ids, workspace=None):
    from .shared_evidence import versions_for_case
    rows=versions_for_case(case_id,ids,historical=True)
    if workspace is not None:
        rows = rows.filter(case__workspace=str(workspace))
    mapped = {v.pk:v for v in rows}
    result = []
    for eid in ids:
        v = mapped.get(eid)
        result.append(dict(evidence_id=eid, processing_status=v.status if v else "unavailable",
            storage_state=(v.status if v.status in ("purging", "purged") else metadata(v.blob)["state"]) if v else "unavailable",
            purged_at=v.purged_at.isoformat() if v and v.purged_at else None))
    return result


def released(version):
    return basic_released(version) and collector_accessible(version)


def basic_released(version):
    return bool(version.status not in ("purging","purged") and version.blob_id and version.blob.purpose=="evidence"
        and version.blob.workspace==version.case.workspace and version.blob.state=="clean" and version.blob.sha256==version.digest)


def collector_accessible(version):
    member=models.CollectorMember.objects.select_related("bundle__archive__blob","bundle__archive__case","bundle__job").filter(evidence_id=version.pk).first()
    if member:
        return member.bundle.job.status=="succeeded" and basic_released(member.bundle.archive)
    bundle=models.CollectorBundle.objects.select_related("job").filter(archive_id=version.pk).first()
    if not bundle: return True
    if bundle.job.status!="succeeded" or not bundle.validated_at: return False
    members=list(bundle.members.select_related("evidence__blob","evidence__case"))
    return bool(members) and all(basic_released(m.evidence) for m in members)


def require_versions(case_id, ids=None):
    from .service import Conflict
    from .shared_evidence import versions_for_case
    versions=versions_for_case(case_id,ids,historical=True)
    if ids is not None:
        versions = versions.filter(pk__in=ids)
        if versions.count() != len(set(ids)):
            raise Conflict("An evidence reference is unavailable.")
    if any(not released(v) for v in versions):
        raise Conflict("Evidence is quarantined or unscanned; processing and downloads are blocked.")


def evidence_bytes(version, workspace, allow_quarantine=False):
    from .service import Conflict, Missing, Gone
    if version.case.workspace != str(workspace):
        raise Missing("Evidence unavailable")
    if version.status == "purged":
        raise Gone("Evidence content was purged; its metadata and citation ID are retained.")
    if version.status == "purging":
        raise Conflict("Evidence content is being purged.")
    if not version.blob_id:
        raise Conflict("Legacy evidence requires private-storage migration and scanning.")
    if version.blob.purpose != "evidence" or version.blob.sha256 != version.digest:
        raise Conflict("Evidence integrity check failed")
    if not allow_quarantine and not collector_accessible(version):
        raise Conflict("Collector archive or dependent content is not released")
    return read(version.blob, workspace, allow_quarantine)


def attach_evidence(version):
    from .service import Conflict, Gone
    if version.status == "purged":
        raise Gone("Purged evidence cannot be restored by migration or scanning.")
    if version.status == "purging":
        raise Conflict("Evidence content is being purged.")
    if version.blob_id:
        return version.blob
    data = bytes(version.original)
    if digest(data) != version.digest:
        raise Conflict("Legacy evidence integrity check failed")
    blob = store(version.case.workspace, data, version.actor)
    version.blob = blob
    version.save(update_fields=["blob"])
    return blob


def ensure_clean(version, actor):
    from .service import Conflict
    blob = attach_evidence(version)
    if blob.state == "clean":
        return
    if blob.state in ("infected", "held", "purging", "purged"):
        raise Conflict("Document quarantine blocks processing")
    scan(blob, actor)
    version.refresh_from_db()
    if not released(version):
        raise Conflict("Document quarantine blocks processing")


def scan(blob, actor):
    from .service import Conflict
    with transaction.atomic():
        blob = models.PrivateBlob.objects.get(pk=blob.pk)
        if blob.state == "clean":
            return
        if blob.state in ("held", "infected", "purging", "purged"):
            raise Conflict("Document quarantine blocks scanning until an explicit rescan.")
        if (blob.state == "scanning" and blob.scan_started_at
                and blob.scan_started_at+timedelta(seconds=settings.DOCUMENT_SCAN_TIMEOUT+5) > timezone.now()):
            raise ScanUnavailable("A scan is already in progress")
        token, revision = uuid4(), blob.scan_revision
        blob.state, blob.scan_token, blob.scan_started_at = "scanning", token, timezone.now()
        blob.save(update_fields=["state", "scan_token", "scan_started_at"])
    read(blob, blob.workspace, allow_quarantine=True)  # Integrity before handing a path to the scanner.
    name = "unavailable"
    outcome = "scan_failed"
    try:
        scanner = import_string(settings.DOCUMENT_SCANNER)()
        name = str(scanner.name)[:100]
        verdict = scanner.scan(path_for(blob))
        if verdict not in ("clean", "infected"):
            raise ScanUnavailable("Invalid scanner verdict")
        read(blob, blob.workspace, allow_quarantine=True)  # Reject bytes changed during scanning.
        outcome = verdict
    except (ImportError, AttributeError, OSError, ScanUnavailable):
        outcome = "scan_failed"
    with transaction.atomic():
        current = models.PrivateBlob.objects.get(pk=blob.pk)
        if current.scan_revision != revision or current.sha256 != blob.sha256 or current.scan_token != token:
            raise Conflict("Quarantine state changed while scanning; retry the current scan.")
        current.state, current.scanner, current.scanned_at = outcome, name, timezone.now()
        current.scan_token = None
        current.save(update_fields=["state", "scanner", "scanned_at", "scan_token"])
        models.BlobScan.objects.create(blob=current, revision=revision, sha256=blob.sha256, outcome=outcome, scanner=name, actor=actor)
        models.AccessEvent.objects.create(workspace=blob.workspace, actor=actor, resource="documents/"+str(blob.pk), operation="scan_"+outcome)
    if outcome == "scan_failed":
        raise ScanUnavailable("Scanner unavailable; document remains quarantined")
    if outcome == "infected":
        raise Conflict("Scanner blocked the document")


def pack_bytes(pack):
    from .service import Conflict, Gone
    if pack.content_status == "purged":
        raise Gone("Audit-pack content was purged; the manifest is retained.")
    if pack.content_status == "purging":
        raise Conflict("Audit-pack content is being purged.")
    if not pack.blob_id:
        raise Conflict("Legacy audit pack requires private-storage migration.")
    if pack.blob.purpose != "audit_pack" or pack.blob.sha256 != pack.sha256:
        raise Conflict("Audit pack integrity check failed")
    return read(pack.blob, str(pack.report.workspace_id))
