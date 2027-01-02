"""Private, workspace-bound immutable objects; database references never expose paths."""
import hashlib
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import uuid4

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from . import models
from .storage_backends import backend_for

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
                    remove(blob, blob.workspace)
                except (OSError,ValueError,LookupError,Conflict):
                    from .operational_middleware import logger
                    logger.error('{"event":"private_blob_cleanup_failed","blob_id":"'+str(blob.pk)+'"}')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _path_for(blob):
    return adapter(blob).local_path(blob)


def adapter(blob):
    from .service import Conflict
    if blob.object_key != "objects/" + digest(blob.workspace.encode()) + "/" + blob.pk.hex:
        raise Conflict("Invalid private object reference")
    return backend_for(blob.storage_backend)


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
        storage_backend=settings.PRIVATE_STORAGE_DEFAULT,
        purpose=purpose, state="generated" if purpose in ("audit_pack", "workspace_export", "analyst_artifact") else "available", created_by=actor)
    blob.object_key = "objects/"+digest(wid.encode())+"/"+blob.pk.hex
    backend = adapter(blob)
    try:
        backend.create(blob, data)
    except OSError as exc:
        raise Conflict("Private document storage unavailable") from exc
    pending=PENDING_WRITES.get()
    if pending is not None: pending.append(blob)
    try:
        blob.save(force_insert=True)
    except Exception:
        # The immutable object was created by this call but has no database owner.
        try:
            verified_bytes(blob, wid)
            backend.delete(blob)
        except (OSError, Conflict):
            from .operational_middleware import logger
            logger.error('{"event":"private_blob_cleanup_failed","blob_id":"'+str(blob.pk)+'"}')
        raise
    return blob


def read(blob, workspace, allow_quarantine=False):
    from .service import Conflict, Missing, Gone
    if blob.workspace != str(workspace):
        raise Missing("Private document unavailable")
    if blob.state == "purged":
        raise Gone("Document content was purged under a retention request.")
    if blob.state == "purging":
        raise Conflict("Document content is being purged.")
    if not allow_quarantine and blob.state not in ("available", "clean", "generated"):
        raise Conflict("Document is unavailable or on hold.")
    return verified_bytes(blob, workspace)


def verified_bytes(blob, workspace):
    """Internal byte-integrity read, including a journalled purge's final unlink check."""
    from .service import Conflict, Missing
    if blob.workspace != str(workspace):
        raise Missing("Private document unavailable")
    try:
        data = adapter(blob).read(blob)
    except OSError as exc:
        raise Conflict("Private document unavailable") from exc
    if len(data) != blob.size or digest(data) != blob.sha256:
        raise Conflict("Private document integrity check failed")
    return data


def remove(blob, workspace, before_delete=None):
    """Internal rollback/purge operation; never an API or a legal-hold decision."""
    from .service import Conflict, Missing
    if blob.workspace != str(workspace):
        raise Missing("Private document unavailable")
    if blob.state != "purging" and models.PrivateBlob.objects.filter(pk=blob.pk).exists():
        raise Conflict("Private object deletion requires a retention purge")
    backend = adapter(blob)
    if not backend.exists(blob):
        return False
    verified_bytes(blob, workspace)
    if before_delete:
        before_delete()  # Lease check and durable tombstone before irreversible removal.
    backend.delete(blob)
    return True


def metadata(blob):
    if not blob: return dict(state="legacy_storage", migration_required=True)
    return dict(id=str(blob.pk),state=blob.state,sha256=blob.sha256,size=blob.size,
        revision=blob.scan_revision,purged_at=blob.purged_at)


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
        and version.blob.workspace==version.case.workspace and version.blob.state in ("available","clean") and version.blob.sha256==version.digest)


def collector_accessible(version):
    member=models.CollectorMember.objects.select_related("bundle__archive__blob","bundle__archive__case","bundle__job").filter(evidence_id=version.pk).first()
    if member:
        return member.bundle.job.status=="succeeded" and basic_released(member.bundle.archive)
    bundle=models.CollectorBundle.objects.select_related("job").filter(archive_id=version.pk).first()
    if not bundle: return True
    if bundle.job.status!="succeeded" or not bundle.validated_at: return False
    members=list(bundle.members.select_related("evidence__blob","evidence__case"))
    from .service import PROCESSED
    return bool(members) and all(basic_released(m.evidence) and m.evidence.status in PROCESSED for m in members)


def require_versions(case_id, ids=None):
    from .service import Conflict
    from .shared_evidence import versions_for_case
    versions=versions_for_case(case_id,ids,historical=True)
    if ids is not None:
        versions = versions.filter(pk__in=ids)
        if versions.count() != len(set(ids)):
            raise Conflict("An evidence reference is unavailable.")
    if any(not released(v) for v in versions):
        raise Conflict("Evidence is unavailable or on hold; processing and downloads are blocked.")


def evidence_bytes(version, workspace, allow_quarantine=False):
    from .service import Conflict, Missing, Gone
    if version.case.workspace != str(workspace):
        raise Missing("Evidence unavailable")
    if version.status == "purged":
        raise Gone("Evidence content was purged; its metadata and citation ID are retained.")
    if version.status == "purging":
        raise Conflict("Evidence content is being purged.")
    if not version.blob_id:
        raise Conflict("Legacy evidence requires private-storage migration.")
    if version.blob.purpose != "evidence" or version.blob.sha256 != version.digest:
        raise Conflict("Evidence integrity check failed")
    if not allow_quarantine and not collector_accessible(version):
        raise Conflict("Collector archive or dependent content is not released")
    return read(version.blob, workspace, allow_quarantine)


def attach_evidence(version):
    from .service import Conflict, Gone
    if version.status == "purged":
        raise Gone("Purged evidence cannot be restored by migration.")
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


def ensure_available(version, actor):
    blob=attach_evidence(version)
    verify_available(blob,actor)
    version.refresh_from_db()
    if not released(version):
        from .service import Conflict
        raise Conflict("Document is unavailable or on hold")


def verify_available(blob, actor):
    """Verify immutable bytes and document availability; no antivirus verdict is made."""
    read(blob,blob.workspace)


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
