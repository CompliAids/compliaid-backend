"""Private document metadata and explicit manual holds."""
from django.utils import timezone
from . import jobs, models, private_storage, service, workspaces
from .evidence import string
from .views import api, document


def version_for(case, eid):
    version = models.Evidence.objects.select_related("blob", "case").filter(pk=eid, case_id=case["id"]).first()
    if not version or version.blob_id and version.blob.workspace != case["workspace"]:
        raise service.Missing("Evidence unavailable")
    return version


@api("GET")
def detail(request, case, eid):
    from .shared_evidence import version as shared_version
    version=shared_version(case["id"],eid,historical=True)
    result = dict(evidence_id=eid, storage=private_storage.metadata(version.blob))
    if version.status in ("purging", "purged"):
        result["storage"].update(state=version.status, purged_at=version.purged_at)
    result["manual_hold_history"]=[] if not version.blob_id else list(version.blob.scans.filter(scanner__in=["manual-hold","manual-release"]).order_by("id").values("outcome","actor","reason","created_at"))
    return result


@api("POST")
def hold(request, case, eid):
    row = jobs.member(request, review=True)
    workspaces.manager(request.user, row.workspace_id)
    reason = string(document(request).get("reason"), "hold reason", 2000)
    version = version_for(case, eid)
    blob = private_storage.attach_evidence(version)
    blob.state, blob.scan_revision, blob.scan_token = "held", blob.scan_revision+1, None
    blob.save(update_fields=["state", "scan_revision", "scan_token"])
    models.BlobScan.objects.create(blob=blob,revision=blob.scan_revision,sha256=blob.sha256,outcome="held",scanner="manual-hold",actor=request.principal["actor"],reason=reason)
    models.AccessEvent.objects.create(workspace=case["workspace"], actor=request.principal["actor"], case_id=case["id"],
        resource="documents/"+str(blob.pk), operation="quarantined")
    return dict(evidence_id=eid, storage=private_storage.metadata(blob))


@api("POST")
def release(request,case,eid):
    row=jobs.member(request,review=True)
    workspaces.manager(request.user,row.workspace_id)
    reason=string(document(request).get("reason"),"release reason",2000)
    version=version_for(case,eid);blob=private_storage.attach_evidence(version)
    if blob.state!="held": raise service.Conflict("Document is not on a manual hold")
    private_storage.verified_bytes(blob,case["workspace"])
    blob.state="available";blob.scan_revision+=1;blob.save(update_fields=["state","scan_revision"])
    models.BlobScan.objects.create(blob=blob,revision=blob.scan_revision,sha256=blob.sha256,outcome="available",scanner="manual-release",actor=request.principal["actor"],reason=reason)
    models.AccessEvent.objects.create(workspace=case["workspace"],actor=request.principal["actor"],case_id=case["id"],resource="documents/"+str(blob.pk),operation="hold_released")
    return dict(evidence_id=eid,storage=private_storage.metadata(blob))
