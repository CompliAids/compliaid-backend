"""Durable database queue with fenced leases and atomic publication of results."""
from datetime import timedelta
import json
from pathlib import Path
from uuid import uuid4

from django.db import transaction
from django.conf import settings
from django.db.models import Count, F
from django.http import JsonResponse
from django.utils import timezone

from . import lifecycle, models, private_storage, reporting, rules, service, workspaces
from . import incident_controls
from . import delegation
from .scanning import ScanUnavailable
from .db import queries
from .evidence import ExtractionUnavailable, Invalid, LIMIT, EXTENSIONS, extract, string, store_extraction
from .views import api, document

KINDS = {"extract_evidence", "scan_evidence", "assessment", "audit_pack", "purge_content", "workspace_export", "ai_analyst", "collector_intake"}
KINDS.add("auditor_deliverable")
STATES = {"queued", "running", "retry_wait", "succeeded", "failed", "cancelled"}
ACTIVE = {"queued", "running", "retry_wait"}


class JobFailure(Exception):
    def __init__(self, code, retryable=False, auto_retry=True):
        self.code, self.retryable, self.auto_retry = code, retryable, auto_retry


class LostLease(Exception):
    pass


def principal(job):
    user = job.execution_user
    if not user.is_active:
        raise PermissionError("Account inactive")
    try:
        row = delegation.job_member(job) or workspaces.member(user, job.workspace_id)
    except (service.Missing, PermissionError) as exc:
        raise PermissionError("Workspace authorization changed") from exc
    if row.role == "viewer" or job.kind not in ("extract_evidence","collector_intake","auditor_deliverable") and row.role not in ("owner", "admin", "reviewer"):
        raise PermissionError("Current role cannot execute this operation")
    if job.kind == "purge_content" and row.role not in ("owner", "admin"):
        raise PermissionError("Purge execution requires an owner or administrator")
    if job.kind == "workspace_export" and row.role != "owner":
        raise PermissionError("Workspace export requires an owner")
    lifecycle.worker_allowed(row.workspace, job.kind, row.role)
    from . import security
    from django.conf import settings
    factor=security.device(user)
    if (job.security_revision or 0)!=(factor.revision if factor else 0):
        raise PermissionError("Account security changed; explicitly authorise a retry.")
    if settings.SECURITY_REQUIRE_PRIVILEGED_MFA and (row.role in ("owner","admin","reviewer") or user.is_superuser or user.is_staff) and not (factor and factor.enabled):
        raise PermissionError("Privileged job execution requires MFA enrolment.")
    incident_controls.require_job(job)
    return dict(workspace=str(row.workspace_id), actor="user:"+str(user.pk),
        role="reviewer" if row.role in ("owner", "admin", "reviewer") else "contributor")


def member(request, write=False, review=False):
    row = reporting.member(request)
    if write and row.role == "viewer" or review and row.role not in reporting.REVIEW_ROLES:
        raise PermissionError("Insufficient workspace permission")
    return row


def audit(job, action, actor=None):
    models.AccessEvent.objects.create(workspace=str(job.workspace_id), actor=actor or "user:"+str(job.execution_user_id),
        case_id=job.payload.get("case_id"), resource="jobs/"+str(job.pk), operation=action)
    from .operational_middleware import logger
    logger.info(json.dumps(dict(event="background_job",at=timezone.now().isoformat(),job_id=str(job.pk),kind=job.kind,
        workspace_id=str(job.workspace_id),action=action,request_id=str(job.request_id) if job.request_id else None,error_code=job.error_code or None)))
    if job.access_grant_id:
        models.DelegatedAccessEvent.objects.create(grant_id=job.access_grant_id,actor_id=job.execution_user_id,job=job,
            request_id=job.request_id,route="background:"+job.kind,method="JOB",permission=",".join(sorted(delegation.job_permissions(job.kind) or [])),
            status_code=200 if action=="succeeded" else 403 if action in ("failed","cancelled") else 202,
            assessment_id=job.payload.get("case_id", ""),resource_type="job",resource_id=str(job.pk))


def serialise(job, history=False):
    result = dict(id=str(job.pk), kind=job.kind, status=job.status, attempts=job.attempts,
        request_id=str(job.request_id) if job.request_id else None,
        max_attempts=job.max_attempts, retryable=job.retryable, available_at=job.available_at,
        lease_until=job.lease_until, requested_by_user_id=job.requested_by_id, execution_user_id=job.execution_user_id,
        input=job.payload, result=job.result, error_code=job.error_code or None,
        created_at=job.created_at, updated_at=job.updated_at, finished_at=job.finished_at,
        status_url="/v1/jobs/"+str(job.pk))
    if history:
        result["attempt_history"] = list(job.attempt_history.order_by("number").values(
            "number", "worker_id", "execution_user_id", "outcome", "error_code", "started_at", "finished_at"))
    return result


def response(job):
    return JsonResponse(serialise(job, history=True), status=202 if job.status in ACTIVE else 200)


def replay(request, row, request_hash):
    key = request.headers.get("Idempotency-Key")
    if key is None:
        return None, None
    key = string(key, "Idempotency-Key", 100)
    previous = models.JobRequest.objects.select_related("job").filter(workspace=row.workspace, key=key).first()
    if previous:
        grant=delegation.current()
        if previous.job.access_grant_id!=(grant.pk if grant else None):
            raise service.Conflict("Idempotency-Key belongs to a different access authority.")
        if previous.request_hash != request_hash:
            raise service.Conflict("Idempotency-Key was used for a different job request.")
        return key, previous.job
    return key, None


def enqueue(request, row, kind, payload, request_hash, key=None, evidence=None):
    from . import security
    factor=security.device(request.user)
    grant=delegation.revalidate()
    if grant:
        needed=delegation.job_permissions(kind)
        if needed is None: raise PermissionError("This job kind cannot use delegated access.")
        delegation.permitted(*needed)
        payload["_access_grant"]=dict(id=str(grant.pk),revision=grant.revision)
    if evidence is not None:
        previous=models.BackgroundJob.objects.filter(evidence=evidence).first()
        if previous and previous.access_grant_id!=(grant.pk if grant else None):
            raise service.Conflict("This evidence processing job belongs to another authority; upload a separately versioned document.")
    for category in incident_controls.categories(kind):
        incident_controls.require(category,row.workspace_id)
    fingerprint = service.digest(service.canonical(payload).encode())
    job, created = models.BackgroundJob.objects.get_or_create(workspace=row.workspace, kind=kind, fingerprint=fingerprint,
        defaults=dict(requested_by=request.user, execution_user=request.user, payload=payload, evidence=evidence,request_id=getattr(request,"request_id",None),security_revision=factor.revision if factor else 0,
            access_grant=grant,access_grant_revision=grant.revision if grant else None))
    if key:
        models.JobRequest.objects.create(workspace=row.workspace, key=key, request_hash=request_hash, job=job)
    if created:
        audit(job, "enqueued")
    return response(job)


@api("POST")
def upload(request, case):
    return submit_upload(request, case, request.GET.get("filename"), request.body)


def submit_upload(request, case, filename, data, *, use_request_key=True):
    """Shared quarantine/queue path for single uploads and durable multi-file sessions."""
    row = member(request, write=True)
    name = string(filename, "filename", 200)
    if any(c in name for c in '/\\:\r\n') or not 0 < len(data) <= LIMIT:
        raise Invalid("Supply a plain filename and 1 byte to 5 MiB of original data.")
    if Path(name).suffix.lower() not in EXTENSIONS:
        raise Invalid("Accepted file types: PDF, TXT, CSV, JSON, DOCX, XLSX, PNG and JPEG.")
    digest = service.digest(data)
    signature = service.digest(service.canonical(dict(kind="extract_evidence", case_id=case["id"], filename=name, digest=digest)).encode())
    key, previous = replay(request, row, signature) if use_request_key else (None, None)
    if previous:
        return response(previous)
    version = models.Evidence.objects.filter(case_id=case["id"], filename=name).order_by("-seq").first()
    if not version or version.digest != digest or version.status in ("purging", "purged"):
        blob = private_storage.store(request.principal["workspace"], data, request.principal["actor"])
        version = models.Evidence.objects.create(id=uuid4().hex, case_id=case["id"], filename=name,
            seq=version.seq+1 if version else 1, digest=digest, original=b"", blob=blob, status="queued", actor=request.principal["actor"])
    else:
        private_storage.attach_evidence(version)
    payload = dict(case_id=case["id"], evidence_id=version.pk, digest=digest, extractor_version="intake/1")
    existing = models.BackgroundJob.objects.filter(evidence=version, kind="extract_evidence").first()
    if existing:
        if (existing.workspace_id != row.workspace_id or existing.payload.get("case_id") != case["id"]
                or existing.payload.get("evidence_id") != version.pk or existing.payload.get("digest") != digest):
            raise service.Conflict("Existing document processing provenance is inconsistent.")
        # Collector children carry parent-bundle fences in their immutable payload.
        # Reusing those bytes must retain that job, authority and provenance.
        payload = dict(existing.payload)
    return enqueue(request, row, "extract_evidence", payload, signature, key, version)


def assessment_inputs(case, revision, version_ids):
    from . import shared_evidence
    current = service.versions(queries, case["id"])
    conf = service.latest_confirmation(queries, case["id"])
    if (not conf or conf["rev"] != revision or json.loads(conf["versions"]) != version_ids
            or [v["id"] for v in current] != version_ids or not current
            or any(v["status"] not in service.PROCESSED or v["storage_state"] != "clean" for v in current)):
        raise service.Conflict("Confirm the exact current evidence and fact revision before queuing or running.")
    if not shared_evidence.confirmation_current(conf,case["id"]): raise service.Conflict("Evidence links changed; confirm again")
    shared_evidence.fresh(case["id"],version_ids)
    return service.regulatory_basis(queries, case, json.loads(conf["facts"]))


@api("POST")
def assessment(request, case):
    row = member(request, review=True)
    body = document(request)
    if set(body) != {"fact_revision", "evidence_versions"} or type(body["fact_revision"]) is not int:
        raise Invalid("Send the reviewed fact_revision and evidence_versions list.")
    if not isinstance(body["evidence_versions"], list) or any(not isinstance(v, str) for v in body["evidence_versions"]):
        raise Invalid("evidence_versions must be a list of evidence IDs.")
    signature = service.digest(service.canonical(dict(kind="assessment", case_id=case["id"], **body)).encode())
    key, previous = replay(request, row, signature)
    if previous:
        return response(previous)
    basis = assessment_inputs(case, body["fact_revision"], body["evidence_versions"])
    payload = dict(case_id=case["id"], **body, rule_version=rules.version(case["control"]), regulatory_basis=basis)
    from .shared_evidence import link_snapshot
    payload["evidence_link_state"]=link_snapshot(case["id"])
    return enqueue(request, row, "assessment", payload, signature, key)


@api("POST")
def export(request, rid):
    row = member(request, review=True)
    report = reporting.report_for(request, rid, review_only=True)
    if document(request):
        raise Invalid("Send an empty object; the approved report defines export inputs.")
    signature = service.digest(service.canonical(dict(kind="audit_pack", report_id=str(rid))).encode())
    key, previous = replay(request, row, signature)
    if previous:
        return response(previous)
    reporting.approved(report)
    return enqueue(request, row, "audit_pack", dict(report_id=str(rid), snapshot_sha256=report.snapshot_sha256), signature, key)


def job_for(request, jid, write=False):
    row = member(request, write=write)
    job = models.BackgroundJob.objects.select_related("execution_user").filter(pk=jid, workspace=row.workspace).first()
    if not job:
        raise service.Missing("Job unavailable")
    delegation.check_job(job,control=write)
    if write and not request.path_info.rstrip("/").endswith("/cancel") and job.access_grant_id and (not delegation.current() or job.access_grant_id!=delegation.current().pk):
        raise PermissionError("Use the job's original access authority; revoked jobs cannot be adopted.")
    if write and row.role not in reporting.REVIEW_ROLES and (job.requested_by_id != request.user.pk or job.kind != "extract_evidence"):
        raise PermissionError("Only this upload's requester or a reviewer can control the job.")
    if write and job.kind == "purge_content" and row.role not in ("owner", "admin"):
        raise PermissionError("Only an owner or administrator can control purge jobs.")
    if write and job.kind == "workspace_export" and row.role != "owner":
        raise PermissionError("Only an owner can control workspace export jobs.")
    return job


@api("GET")
def collection(request):
    row = member(request)
    jobs = delegation.job_query(models.BackgroundJob.objects.filter(workspace=row.workspace))
    for key, allowed in (("status", STATES), ("kind", KINDS)):
        if key in request.GET:
            if request.GET[key] not in allowed:
                raise Invalid("Unrecognised job "+key)
            jobs = jobs.filter(**{key:request.GET[key]})
    try:
        limit, offset = int(request.GET.get("limit", 50)), int(request.GET.get("offset", 0))
    except ValueError as exc:
        raise Invalid("limit and offset must be integers.") from exc
    if not 1 <= limit <= 100 or not 0 <= offset <= 1000000:
        raise Invalid("Use limit 1..100 and offset 0..1000000.")
    return dict(count=jobs.count(), limit=limit, offset=offset,
        jobs=[serialise(j) for j in jobs.order_by("-created_at", "-pk")[offset:offset+limit]])


@api("GET")
def detail(request, jid):
    return serialise(job_for(request, jid), history=True)


@api("GET")
def health(request):
    row = member(request, review=delegation.current() is None)
    jobs = delegation.job_query(models.BackgroundJob.objects.filter(workspace=row.workspace))
    now = timezone.now()
    oldest = jobs.filter(status__in=("queued", "retry_wait"), available_at__lte=now).order_by("created_at").first()
    return dict(counts=dict(jobs.values("status").annotate(total=Count("pk")).values_list("status", "total")),
        ready=jobs.filter(status__in=("queued", "retry_wait"), available_at__lte=now).count(),
        expired_leases=jobs.filter(status="running", lease_until__lte=now).count(),
        oldest_ready_age_seconds=max(0, int((now-oldest.created_at).total_seconds())) if oldest else None,
        note="Queue state only; no worker liveness or external uptime is inferred.")


@api("POST")
def cancel(request, jid):
    job = job_for(request, jid, write=True)
    if document(request):
        raise Invalid("Send an empty JSON object.")
    if job.status == "cancelled":
        return serialise(job, history=True)
    if job.status not in ACTIVE:
        raise service.Conflict("Only queued, running or retry-wait jobs can be cancelled.")
    now = timezone.now()
    job.attempt_history.filter(outcome="running").update(outcome="cancelled", error_code="cancelled", finished_at=now)
    job.status, job.error_code, job.finished_at = "cancelled", "cancelled", now
    job.lease_token = job.lease_until = None
    job.save()
    if job.evidence_id:
        models.Evidence.objects.filter(pk=job.evidence_id).exclude(status__in=service.PROCESSED | {"purging", "purged"}).update(status="processing_cancelled", issue="Processing cancelled")
    audit(job, "cancelled", request.principal["actor"])
    return serialise(job, history=True)


@api("POST")
def retry(request, jid):
    job = job_for(request, jid, write=True)
    if document(request):
        raise Invalid("Send an empty JSON object.")
    if job.status not in ("failed", "cancelled") or not job.retryable or job.attempts >= 5:
        raise service.Conflict("This job cannot be retried; inspect its inputs and attempt history.")
    job.execution_user = request.user
    from . import security
    factor=security.device(request.user)
    job.security_revision=factor.revision if factor else 0
    principal(job)
    job.status, job.error_code, job.finished_at = "queued", "", None
    job.available_at, job.max_attempts = timezone.now(), max(job.max_attempts, job.attempts+1)
    job.save()
    if job.evidence_id:
        models.Evidence.objects.filter(pk=job.evidence_id).exclude(status__in=service.PROCESSED | {"purging", "purged"}).update(status="queued", issue=None)
    audit(job, "manual_retry", request.principal["actor"])
    return response(job)


@transaction.atomic
def recover_expired(workspace=None):
    now, recovered = timezone.now(), 0
    expired = models.BackgroundJob.objects.filter(status="running", lease_until__lte=now)
    if workspace:
        expired = expired.filter(workspace_id=workspace)
    for job in expired.order_by("lease_until")[:100]:
        job.attempt_history.filter(lease_token=job.lease_token, outcome="running").update(
            outcome="lease_expired", error_code="lease_expired", finished_at=now)
        job.status = "retry_wait" if job.attempts < job.max_attempts else "failed"
        job.error_code, job.retryable = "lease_expired", True
        job.available_at = now
        job.lease_token = job.lease_until = None
        job.finished_at = now if job.status == "failed" else None
        job.save()
        if job.evidence_id:
            models.Evidence.objects.filter(pk=job.evidence_id).exclude(status__in=service.PROCESSED | {"purging", "purged"}).update(
                status="queued" if job.status == "retry_wait" else "processing_failed", issue="Worker lease expired")
        audit(job, "lease_expired")
        recovered += 1
    return recovered


@transaction.atomic
def claim(worker_id, workspace=None, lease_seconds=120):
    recover_expired(workspace)
    ready = models.BackgroundJob.objects.filter(status__in=("queued", "retry_wait"),
        available_at__lte=timezone.now(), attempts__lt=F("max_attempts"))
    ready = incident_controls.ready_queryset(ready)
    if workspace:
        ready = ready.filter(workspace_id=workspace)
    job = ready.order_by("available_at", "created_at", "pk").first()
    if not job:
        return None
    # Uploads and collector members scan before extraction; keep the lease longer
    # than the configured scanner deadline plus parsing/publication overhead.
    if job.kind in ("extract_evidence","scan_evidence","collector_intake","auditor_deliverable"):
        lease_seconds=max(lease_seconds,settings.DOCUMENT_SCAN_TIMEOUT+90)
    job.status, job.attempts = "running", job.attempts+1
    job.lease_token, job.lease_until = uuid4(), timezone.now()+timedelta(seconds=lease_seconds)
    job.save()
    models.JobAttempt.objects.create(job=job, number=job.attempts, lease_token=job.lease_token,
        worker_id=worker_id, execution_user_id=job.execution_user_id)
    if job.evidence_id:
        models.Evidence.objects.filter(pk=job.evidence_id).exclude(status__in=service.PROCESSED | {"purging", "purged"}).update(status="processing", issue=None)
    audit(job, "claimed")
    return job


def evidence_for(job):
    version = models.Evidence.objects.select_related("blob", "case").filter(pk=job.evidence_id or job.payload.get("evidence_id"), case_id=job.payload["case_id"],
        case__workspace=str(job.workspace_id)).first()
    if not version or version.digest != job.payload["digest"]:
        raise JobFailure("evidence_integrity")
    private_storage.attach_evidence(version)
    try:
        private_storage.evidence_bytes(version, str(job.workspace_id), allow_quarantine=True)
    except service.Conflict as exc:
        raise JobFailure("evidence_integrity") from exc
    return version


def report_for(job):
    report = models.ComplianceReport.objects.filter(pk=job.payload["report_id"], workspace_id=job.workspace_id).first()
    if not report or report.snapshot_sha256 != job.payload["snapshot_sha256"]:
        raise JobFailure("stale_inputs")
    reporting.approved(report)
    return report


@delegation.contextual_job
def prepare(job):
    user = principal(job)
    if job.kind == "auditor_deliverable":
        from . import auditor
        return auditor.prepare_job(job,user["actor"])
    if job.kind == "collector_intake":
        from . import collectors
        return collectors.prepare(job)
    if job.kind == "ai_analyst":
        from . import analyst
        return analyst.prepare(job)
    if job.kind == "workspace_export":
        from . import offboarding
        return offboarding.archive_for(job)
    if job.kind == "purge_content":
        from . import retention
        # This handler commits durable deletion intent before irreversible filesystem work.
        return retention.execute(job)
    if job.kind in ("extract_evidence", "scan_evidence"):
        version = evidence_for(job)
        try:
            private_storage.ensure_clean(version, user["actor"])
        except service.Conflict as exc:
            raise JobFailure("quarantine_blocked") from exc
        if job.kind == "scan_evidence":
            return None
        if version.status in service.PROCESSED:
            return None
        case = service.get_case(queries, user, job.payload["case_id"])
        return extract(version.filename, private_storage.evidence_bytes(version, user["workspace"]), case)
    if job.kind == "audit_pack":
        report = report_for(job)
        pack = models.AuditPack.objects.filter(report=report).first()
        if pack:
            if pack.content_status == "purged":
                raise service.Gone("This audit-pack payload was purged.")
            if pack.content_status == "purging":
                raise service.Conflict("Audit pack is being purged.")
            return None
        return reporting.archive_for(report)
    if job.kind != "assessment":
        raise JobFailure("unsupported_job")
    return None


def complete(jid, token, prepared):
    from .analyst import artifact_writes
    with private_storage.write_batch(), artifact_writes():
        return complete_atomic(jid,token,prepared)


@transaction.atomic
def complete_atomic(jid, token, prepared):
    job = models.BackgroundJob.objects.select_related("execution_user").get(pk=jid)
    with delegation.job_context(job):
        return complete_in_context(job,token,prepared)


def complete_in_context(job,token,prepared):
    if job.status != "running" or job.lease_token != token or job.lease_until <= timezone.now():
        return False
    user = principal(job)
    if job.kind == "auditor_deliverable":
        from . import auditor
        row=auditor.job_record(job)
        if row.blob.state!="clean" or prepared is None: raise JobFailure("quarantine_blocked")
        row.processing=prepared;row.save(update_fields=["processing"])
        result=dict(deliverable_id=str(row.pk),requires_customer_review=True)
    elif job.kind == "collector_intake":
        from . import collectors
        result = collectors.publish(job,prepared)
    elif job.kind == "extract_evidence":
        version = evidence_for(job)
        if not private_storage.released(version):
            raise JobFailure("quarantine_blocked")
        if version.status not in service.PROCESSED:
            if prepared is None:
                raise JobFailure("missing_prepared_result", retryable=True)
            status, rows = prepared
            models.Exhibit.objects.filter(version_id=version.pk).delete()
            queries.executemany("INSERT INTO exhibit(version,locator,body) VALUES(?,?,?)", [(version.pk,loc,body) for loc,body in rows])
            store_extraction(version, rows)
            version.status, version.issue = status, None
            version.save(update_fields=["status", "issue"])
        result = dict(evidence_id=version.pk, status=version.status, seq=version.seq,
            rows=models.Exhibit.objects.filter(version_id=version.pk).count(), requires_fact_review=True,
            evidence_url=f"/v1/assessments/{version.case_id}/evidence/{version.pk}")
    elif job.kind == "scan_evidence":
        version = evidence_for(job)
        if not private_storage.released(version) or version.blob.scan_revision != job.payload["scan_revision"]:
            raise JobFailure("quarantine_blocked")
        result = dict(evidence_id=version.pk, storage=private_storage.metadata(version.blob))
    elif job.kind == "assessment":
        payload = job.payload
        case = service.get_case(queries, user, payload["case_id"])
        basis = assessment_inputs(case, payload["fact_revision"], payload["evidence_versions"])
        from .shared_evidence import link_snapshot
        if payload.get("evidence_link_state",[])!=link_snapshot(case["id"]): raise JobFailure("stale_inputs")
        if payload["rule_version"] != rules.version(case["control"]) or basis != payload["regulatory_basis"]:
            raise JobFailure("stale_rule")
        rid = service.assess(queries, user, case)["id"]
        result = dict(run_id=rid, report_url=f"/v1/assessments/{case['id']}/runs/{rid}/report")
    elif job.kind == "audit_pack":
        report = report_for(job)
        for ref in report.snapshot["evidence"]:
            private_storage.require_versions(ref["assessment_id"], [ref["id"]])
        pack = models.AuditPack.objects.defer("archive").filter(report=report).first()
        if pack and pack.content_status != "available":
            raise service.Gone("Audit-pack content is no longer available.")
        if not pack:
            if prepared is None:
                raise JobFailure("missing_prepared_result", retryable=True)
            manifest, data = prepared
            blob = private_storage.store(user["workspace"], data, user["actor"], purpose="audit_pack")
            pack = models.AuditPack.objects.create(report=report, manifest=manifest, archive=b"", blob=blob,
                sha256=service.digest(data), size=len(data), created_by=user["actor"])
            models.AccessEvent.objects.create(workspace=user["workspace"], actor=user["actor"], resource="reports/"+str(report.pk), operation="export_created")
        result = dict(export_id=str(pack.pk), sha256=pack.sha256, size=pack.size,
            download_url=f"/v1/reports/{report.pk}/export/download")
    elif job.kind == "ai_analyst":
        from . import analyst
        result = analyst.publish(job,prepared)
    elif job.kind == "workspace_export":
        from . import offboarding
        result = offboarding.publish(job, prepared, user["actor"])
    elif job.kind == "purge_content":
        execution = models.PurgeExecution.objects.get(job=job)
        if not execution.completed_at or execution.items.exclude(status="complete").exists():
            raise JobFailure("purge_incomplete", retryable=True)
        result = prepared
    else:
        raise JobFailure("unsupported_job")
    if job.lease_until <= timezone.now():
        raise LostLease()  # Roll back publication if the lease expired during the transaction.
    principal(job)  # Expiry can occur during archive/storage work, even with the writer lock held.
    now = timezone.now()
    job.result, job.status, job.error_code = reporting.freeze(result), "succeeded", ""
    job.finished_at, job.lease_token, job.lease_until = now, None, None
    job.save()
    job.attempt_history.filter(lease_token=token).update(outcome="succeeded", finished_at=now)
    audit(job, "succeeded")
    return True


@transaction.atomic
def fail(jid, token, code, retryable, issue=None, auto_retry=True):
    job = models.BackgroundJob.objects.get(pk=jid)
    if job.status != "running" or job.lease_token != token or job.lease_until <= timezone.now():
        return False
    now = timezone.now()
    job.status = "retry_wait" if auto_retry and retryable and job.attempts < job.max_attempts else "failed"
    job.retryable, job.error_code = retryable, code
    job.available_at = now+timedelta(seconds=min(300, 10*2**(job.attempts-1)))
    job.finished_at = now if job.status == "failed" else None
    job.lease_token = job.lease_until = None
    job.save()
    job.attempt_history.filter(lease_token=token).update(outcome=job.status, error_code=code, finished_at=now)
    if job.evidence_id:
        status = ("queued" if job.status == "retry_wait" else "rejected" if code == "invalid_document"
                  else "quarantined" if code in ("quarantine_blocked", "scanner_unavailable") else "processing_failed")
        models.Evidence.objects.filter(pk=job.evidence_id).exclude(status__in=service.PROCESSED | {"purging", "purged"}).update(status=status, issue=issue or code)
    audit(job, job.status)
    return True


def perform_one(worker_id, workspace=None, lease_seconds=120):
    job = claim(worker_id, workspace, lease_seconds)
    if not job:
        return None
    from .monitoring import worker_tick
    worker_tick(worker_id,job=job)
    try:
        return perform_claimed(job)
    finally:
        worker_tick(worker_id)


def perform_claimed(job):
    auto_retry = True
    try:
        prepared = prepare(job)
        return "succeeded" if complete(job.pk, job.lease_token, prepared) else "discarded"
    except LostLease:
        return "discarded"
    except JobFailure as exc:
        code, retryable, issue = exc.code, exc.retryable, None
        auto_retry = exc.auto_retry
    except ScanUnavailable:
        code, retryable, issue = "scanner_unavailable", True, None
    except ExtractionUnavailable:
        code, retryable, issue = "extractor_unavailable", True, None
    except Invalid as exc:
        code, retryable, issue = ("invalid_document", False, str(exc)[:1000]) if job.kind == "extract_evidence" else ("invalid_inputs", False, None)
    except PermissionError:
        # Access changes require explicit human retry rather than automatic attempts.
        changed = fail(job.pk, job.lease_token, "authorization_changed", True, auto_retry=False)
        return "failed" if changed else "discarded"
    except service.Missing:
        code, retryable, issue = "resource_unavailable", False, None
    except service.Gone:
        code, retryable, issue = "content_purged", False, None
    except service.Conflict:
        code, retryable, issue = "stale_inputs", False, None
    except Exception:
        code, retryable, issue = "processing_error", True, None
    changed = fail(job.pk, job.lease_token, code, retryable, issue, auto_retry=auto_retry)
    if not changed:
        return "discarded"
    return models.BackgroundJob.objects.get(pk=job.pk).status
