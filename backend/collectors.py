"""Native-customer-approved bundle intake; individual files reuse the evidence queue."""
from functools import wraps
import json
from pathlib import PurePosixPath
from uuid import uuid4
from django.http import JsonResponse
from django.utils import timezone
from . import collector_format as fmt, models as m, jobs, service, private_storage, shared_evidence, delegation
from .db import queries
from .evidence import Invalid, LIMIT
from .views import api, document


def writes(view):
    @wraps(view)
    def wrapped(*args,**kwargs):
        with private_storage.write_batch(): return view(*args,**kwargs)
    return wrapped


def native_uploader(request):
    row=jobs.member(request,write=True)
    if delegation.current(): raise PermissionError("Collector upload approval requires native customer membership")
    return row


def case_scope_sha(case): return service.digest(service.canonical(fmt.scope(case)).encode())


def get_bundle(case,bid):
    shared_evidence.require_access(case["id"])
    bundle=m.CollectorBundle.objects.select_related("archive__blob","job").filter(pk=bid,case_id=case["id"],workspace_id=case["workspace"]).first()
    if not bundle: raise service.Missing("Collector bundle unavailable")
    return bundle


def serialise(bundle):
    parent=bundle.archive
    members=[]
    for member in bundle.members.select_related("evidence__blob").order_by("file_id"):
        v=member.evidence
        members.append(dict(file_id=member.file_id,path=member.path,evidence_kind=member.evidence_kind,captured_at=member.captured_at,
            evidence_id=v.pk,sha256=v.digest,status=v.status,storage_state=v.blob.state if v.blob_id else "unavailable",
            superseded=shared_evidence.superseded(v),
            evidence_url=f"/v1/assessments/{bundle.case_id}/evidence/{v.pk}",
            job_id=str(v.processing_job.pk)))
    if parent.status in ("purging","purged"): state=parent.status
    elif not parent.blob_id or parent.blob.state not in ("available","clean"): state="quarantined"
    elif bundle.job.status!="succeeded": state=bundle.job.status
    elif any(v["status"] in ("purged","purging") for v in members): state="content_unavailable"
    elif any(v["superseded"] for v in members): state="source_superseded"
    elif any(v["storage_state"] in ("held","infected","scan_failed") or v["status"] in ("rejected","processing_failed") for v in members): state="attention_required"
    elif members and all(v["status"] in service.PROCESSED and v["storage_state"] in ("available","clean") for v in members): state="ready_for_review"
    else: state="processing"
    return dict(id=str(bundle.pk),bundle_id=str(bundle.external_id),protocol=bundle.protocol,status=state,
        archive_evidence_id=parent.pk,archive_sha256=parent.digest,archive_storage_state=parent.blob.state if parent.blob_id else "unavailable",
        manifest_sha256=bundle.manifest_sha256,preview_sha256=bundle.preview_sha256,
        approved_by_user_id=bundle.approved_by_id,approved_at=bundle.approved_at,validated_at=bundle.validated_at,
        job_id=str(bundle.job_id),job_status=bundle.job.status,job_status_url="/v1/jobs/"+str(bundle.job_id),
        members=members,requires_fact_review=True,source_claims_verified=False,read_only_claim_verified=False,
        status_url=f"/v1/assessments/{bundle.case_id}/collector-bundles/{bundle.pk}")


@api("GET")
def schema(request,case):
    jobs.member(request); shared_evidence.require_access(case["id"])
    return dict(schema_version=fmt.VERSION,archive="ZIP with manifest.json and files/<file_id>.<extension>",
        required_manifest_fields=["schema_version","bundle_id","workspace_id","collector","scope","capture","files","warnings"],
        collector_fields=["name","version","provider","mode","permissions"],scope_fields=["entity","application","environment","start","end"],
        capture_fields=["started_at","completed_at"],
        file_fields=["file_id","path","sha256","size","media_type","evidence_kind","captured_at"],
        evidence_kinds=sorted(fmt.KINDS),media_types=fmt.MEDIA,limits=dict(archive_bytes=LIMIT,uncompressed_evidence_bytes=LIMIT,manifest_bytes=fmt.MAX_MANIFEST,files=fmt.MAX_FILES),
        customer_approval="Upload acknowledgement is bound to the preview, manifest and archive hashes. It is not source authenticity verification.",
        provider_selection="deferred",credentials="Remain in the customer environment; do not include credentials or tokens.")


@api("POST",audit=True)
def preview(request,case):
    native_uploader(request); body=document(request)
    if set(body)!={"manifest","archive_sha256","archive_size"}: raise Invalid("Send manifest, archive_sha256 and archive_size")
    return fmt.preview(body["manifest"],case,body["archive_sha256"],body["archive_size"])


@writes
@api("GET","POST",audit=True)
def collection(request,case):
    row=jobs.member(request)
    shared_evidence.require_access(case["id"])
    if request.method=="GET":
        try: limit,offset=int(request.GET.get("limit",50)),int(request.GET.get("offset",0))
        except ValueError as exc: raise Invalid("Use integer limit and offset") from exc
        if not 1<=limit<=100 or not 0<=offset<=1000000: raise Invalid("Use limit 1..100 and offset 0..1000000")
        query=m.CollectorBundle.objects.select_related("archive__blob","job").filter(case_id=case["id"],workspace=row.workspace).order_by("-approved_at","pk")
        return dict(count=query.count(),limit=limit,offset=offset,bundles=[serialise(b) for b in query[offset:offset+limit]])
    row=native_uploader(request)
    if request.headers.get("X-Customer-Upload-Approved")!="true": raise Invalid("Explicit X-Customer-Upload-Approved: true is required")
    external=fmt.identity(request.headers.get("X-Collector-Bundle-ID"))
    declared=fmt.digest(request.headers.get("X-Bundle-SHA256"))
    manifest_sha=fmt.digest(request.headers.get("X-Manifest-SHA256"))
    preview_sha=fmt.digest(request.headers.get("X-Preview-SHA256"))
    data=request.body
    if not 0<len(data)<=LIMIT or service.digest(data)!=declared: raise Invalid("Archive size or SHA-256 differs from the approved upload")
    # Reconstruct the stateless preview receipt. Actual manifest/bytes are verified before extraction.
    snapshot=dict(protocol=fmt.VERSION,bundle_id=external,workspace_id=case["workspace"],assessment_id=case["id"],
        manifest_sha256=manifest_sha,archive_sha256=declared,archive_size=len(data),scope_sha256=case_scope_sha(case))
    if service.digest(service.canonical(snapshot).encode())!=preview_sha: raise service.Conflict("Preview no longer matches this archive and assessment")
    signature=service.digest(service.canonical(snapshot).encode())
    key,previous=jobs.replay(request,row,signature)
    if previous:
        bundle=m.CollectorBundle.objects.select_related("archive__blob","job").get(job=previous,workspace=row.workspace)
        if bundle.archive.status in ("purging","purged"): raise service.Gone("Bundle content was deleted; use a new collection ID")
        return JsonResponse(serialise(bundle),status=200)
    bundle=m.CollectorBundle.objects.select_related("archive__blob","job").filter(workspace=row.workspace,external_id=external).first()
    if bundle:
        if bundle.case_id!=case["id"] or bundle.archive.digest!=declared or bundle.manifest_sha256!=manifest_sha:
            raise service.Conflict("Collection ID already identifies different immutable evidence; reuse links or make a new collection")
        if bundle.archive.status in ("purging","purged"): raise service.Gone("Bundle content was deleted; use a new collection ID")
        if key: jobs.enqueue(request,row,"collector_intake",dict(bundle.job.payload),signature,key)
        return JsonResponse(serialise(bundle),status=200)
    blob=private_storage.store(case["workspace"],data,request.principal["actor"])
    archive=m.Evidence.objects.create(id=uuid4().hex,case_id=case["id"],filename="collector-"+external+".zip",seq=1,
        digest=declared,original=b"",blob=blob,status="queued",actor=request.principal["actor"])
    bundle=m.CollectorBundle.objects.create(workspace=row.workspace,case_id=case["id"],external_id=external,archive=archive,
        manifest_sha256=manifest_sha,preview_sha256=preview_sha,scope_sha256=case_scope_sha(case),approved_by=request.user)
    queued=jobs.enqueue(request,row,"collector_intake",dict(case_id=case["id"],evidence_id=archive.pk,bundle_id=str(bundle.pk),
        digest=declared,manifest_sha256=manifest_sha,format_version=fmt.VERSION),signature,key,archive)
    bundle.job_id=json.loads(queued.content)["id"]; bundle.save(update_fields=["job"])
    return JsonResponse(serialise(bundle),status=202)


@api("GET",audit=True)
def detail(request,case,bid):
    jobs.member(request)
    return serialise(get_bundle(case,bid))


def inputs(job):
    bundle=m.CollectorBundle.objects.select_related("archive__blob","job").filter(pk=job.payload["bundle_id"],job=job,workspace=job.workspace).first()
    if not bundle or bundle.archive_id!=job.evidence_id or job.access_grant_id: raise jobs.JobFailure("bundle_integrity")
    case=service.get_case(queries,dict(workspace=str(job.workspace_id)),bundle.case_id)
    if bundle.protocol!=fmt.VERSION or bundle.scope_sha256!=case_scope_sha(case): raise jobs.JobFailure("stale_bundle_scope")
    version=jobs.evidence_for(job)
    return bundle,case,version


def prepare(job):
    bundle,case,version=inputs(job)
    # Validate the outer object before members exist; public family release is
    # deliberately stricter and would deadlock this initial intake step.
    private_storage.verify_available(version.blob,"user:"+str(job.execution_user_id))
    version.refresh_from_db()
    if not private_storage.basic_released(version): raise jobs.JobFailure("document_unavailable")
    try:
        manifest,files=fmt.parse(private_storage.evidence_bytes(version,str(job.workspace_id),allow_quarantine=True),case)
        if manifest["bundle_id"]!=str(bundle.external_id) or service.digest(service.canonical(manifest).encode())!=bundle.manifest_sha256:
            raise jobs.JobFailure("bundle_manifest_mismatch")
        return manifest,files
    except fmt.BundleInvalid as exc: raise jobs.JobFailure(exc.code) from exc


def publish(job,prepared):
    bundle,case,version=inputs(job)
    if version.blob.state not in ("available","clean"): raise jobs.JobFailure("document_unavailable")
    if prepared is None: raise jobs.JobFailure("missing_prepared_result")
    # Revalidate the immutable archive, avoiding trust in any mutable prepared dictionary.
    checked=prepare(job)
    if checked!=prepared: raise jobs.JobFailure("bundle_integrity")
    manifest,files=checked
    if bundle.members.exists(): raise service.Conflict("Collector members already materialised")
    for item in manifest["files"]:
        content=files[item["file_id"]]
        blob=private_storage.store(case["workspace"],content,"user:"+str(job.execution_user_id))
        member=m.Evidence.objects.create(id=uuid4().hex,case_id=case["id"],
            filename="collector-"+str(bundle.external_id)+"-"+item["file_id"]+PurePosixPath(item["path"]).suffix,
            seq=1,digest=blob.sha256,original=b"",blob=blob,status="queued",actor="user:"+str(job.execution_user_id))
        m.CollectorMember.objects.create(bundle=bundle,file_id=item["file_id"],path=item["path"],evidence_kind=item["evidence_kind"],
            captured_at=fmt.instant(item["captured_at"]),evidence=member)
        payload=dict(case_id=case["id"],evidence_id=member.pk,digest=member.digest,extractor_version="intake/1",collector_bundle_id=str(bundle.pk))
        child=m.BackgroundJob.objects.create(workspace=job.workspace,requested_by=job.requested_by,execution_user=job.execution_user,
            kind="extract_evidence",fingerprint=service.digest(service.canonical(payload).encode()),payload=payload,evidence=member,
            request_id=job.request_id,security_revision=job.security_revision)
        jobs.audit(child,"enqueued")
    m.Exhibit.objects.create(version=version,locator="manifest",body=service.canonical(manifest))
    version.status="ready_for_review"; version.issue=None; version.save(update_fields=["status","issue"])
    from .content_risk import evidence_observation
    evidence_observation(version)
    for child in bundle.members.select_related("evidence__case"): evidence_observation(child.evidence)
    bundle.validated_at=timezone.now(); bundle.save(update_fields=["validated_at"])
    return dict(bundle_id=str(bundle.pk),files=len(files),requires_fact_review=True,
        status_url=f"/v1/assessments/{case['id']}/collector-bundles/{bundle.pk}")
