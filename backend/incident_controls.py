"""Atomic platform/workspace incident switches, shared by HTTP and workers."""
import re
from uuid import UUID

from django.db.models import Q, F
from django.utils import timezone

from . import models, service

SERVICES = {"uploads", "assessments", "jobs", "email"}


def categories(kind):
    return {"jobs"} | ({"uploads"} if kind in ("extract_evidence","collector_intake","auditor_deliverable") else {"assessments"} if kind in ("assessment","ai_analyst") else set())


def paused(service_name, workspace=None):
    scopes = ["global"] + ([str(workspace)] if workspace else [])
    return models.OperationalControl.objects.filter(scope__in=scopes,service=service_name,paused=True).exists()


def require(service_name, workspace=None):
    if paused(service_name,workspace):
        raise service.Conflict("Operation paused by incident control: "+service_name)


def require_job(job):
    for name in sorted(categories(job.kind)):
        require(name,job.workspace_id)


def ready_queryset(query):
    for control in models.OperationalControl.objects.filter(paused=True):
        kinds = None if control.service == "jobs" else ["extract_evidence","collector_intake","auditor_deliverable"] if control.service == "uploads" else ["assessment","ai_analyst"] if control.service == "assessments" else []
        if kinds == []: continue
        condition = Q() if control.scope == "global" else Q(workspace_id=control.scope)
        if kinds is not None: condition &= Q(kind__in=kinds)
        if not condition: return query.none()
        query = query.exclude(condition)
    return query


def guard(request):
    if request.method in ("GET","HEAD","OPTIONS"): return
    path = request.path_info.rstrip("/")
    if path.startswith(("/v1/operations/","/v1/recovery/","/v1/auth/")): return
    principal = getattr(request,"principal",None)
    if not principal and not request.user.is_authenticated: return
    workspace = principal["workspace"] if principal else None
    # Account-path offboarding queues select their workspace in the URL.
    match = re.fullmatch(r"/v1/workspaces/([0-9a-f-]+)/offboarding/exports",path)
    if match:
        workspace = str(UUID(match[1])); require("jobs",workspace)
    if not principal: return
    if path == "" or re.fullmatch(r"/v1/assessments/[^/]+/(?:evidence(?:/jobs)?|collector-bundles(?:/preview)?)",path) or re.fullmatch(r"/v1/reports/[^/]+/auditor/[^/]+/deliverables(?:/[^/]+/content)?",path):
        require("uploads",workspace)
    if (re.fullmatch(r"/v1/assessments/[^/]+/(?:evaluate|runs(?:/jobs)?|analyst/runs(?:/jobs)?)",path)
            or re.fullmatch(r"/v1/tasks/[^/]+/submissions/[^/]+/retest",path)
            or path.startswith("/workspace/")):
        require("assessments",workspace)
    if path.endswith("/jobs") or re.fullmatch(r"/v1/jobs/[^/]+/retry",path):
        require("jobs",workspace)


def fence_running(scope, service_name):
    now = timezone.now()
    query = models.BackgroundJob.objects.filter(status="running")
    if scope != "global": query = query.filter(workspace_id=scope)
    if service_name != "jobs":
        kinds = {"uploads":["extract_evidence","collector_intake","auditor_deliverable"],"assessments":["assessment","ai_analyst"]}.get(service_name)
        query = query.filter(kind__in=kinds) if kinds else query.none()
    rows = list(query)
    evidence_ids = {r.evidence_id or r.payload.get("evidence_id") for r in rows} - {None}
    for row in rows:
        row.attempt_history.filter(outcome="running").update(outcome="cancelled",error_code="incident_pause",finished_at=now)
        row.status,row.error_code,row.retryable,row.finished_at = "cancelled","incident_pause",True,now
        row.lease_token = row.lease_until = None
        row.save()
    models.Evidence.objects.filter(pk__in=evidence_ids).exclude(status__in=service.PROCESSED | {"purging","purged"}).update(
        status="processing_paused",issue="Processing paused by incident control")
    blobs = models.Evidence.objects.filter(pk__in=evidence_ids).values_list("blob_id",flat=True)
    scans = models.PrivateBlob.objects.filter(pk__in=blobs,state="scanning").update(
        state="quarantined",scan_token=None,scan_revision=F("scan_revision")+1)
    returned_blobs=models.AuditorDeliverable.objects.filter(job_id__in=[r.pk for r in rows if r.kind=='auditor_deliverable']).values_list('blob_id',flat=True)
    scans+=models.PrivateBlob.objects.filter(pk__in=returned_blobs,state='scanning').update(
        state='quarantined',scan_token=None,scan_revision=F('scan_revision')+1)
    return dict(running_jobs_fenced=len(rows),scans_fenced=scans,queued_jobs_preserved=True)
