"""Dependency probes, worker observations, durable alerts and operator incident APIs."""
from datetime import timedelta
import json
import os
from pathlib import Path
import shutil
import tempfile
from uuid import UUID

from django.conf import settings
from django.db import connection, transaction
from django.db.models import F
from django.http import JsonResponse
from django.utils import timezone
from django.utils.module_loading import import_string

from . import incident_controls as controls, models, recovery, reporting, service
from . import recovery_journal as journal
from .accounts import account_api
from .evidence import Invalid, string
from .views import document


def probe_database():
    try:
        with connection.cursor() as cursor: cursor.execute("SELECT 1"); cursor.fetchone()
        models.OperationalControl.objects.exists()
        return dict(ok=True,code="database_available")
    except Exception: return dict(ok=False,code="database_unavailable")


def probe_storage():
    try:
        root = journal.safe_root(settings.PRIVATE_DOCUMENT_ROOT)
        root.mkdir(parents=True,exist_ok=True,mode=0o700)
        with tempfile.NamedTemporaryFile(dir=root,prefix=".health-",suffix=".probe") as handle:
            handle.write(b"storage-readiness-probe"); handle.flush(); os.fsync(handle.fileno())
            handle.seek(0)
            if handle.read() != b"storage-readiness-probe": raise OSError()
        free = shutil.disk_usage(root).free
        return dict(ok=free>=settings.MONITOR_MIN_FREE_BYTES,code="storage_available" if free>=settings.MONITOR_MIN_FREE_BYTES else "storage_low_space",free_bytes=free)
    except Exception: return dict(ok=False,code="storage_unavailable")


def probe_scanner():
    try:
        adapter = import_string(settings.DOCUMENT_SCANNER)()
        healthy = callable(getattr(adapter,"health",None)) and adapter.health() is True
        return dict(ok=healthy,code="scanner_available" if healthy else "scanner_probe_unavailable")
    except Exception: return dict(ok=False,code="scanner_unavailable")


def probe_journal():
    try:
        head,events = journal.read(); journal.validate_anchor(head,events)
        return dict(ok=True,code="journal_available",sequence=head["sequence"])
    except Exception: return dict(ok=False,code="journal_unavailable")


def worker_start(worker_id,workspace=None,mode="once"):
    models.WorkerHeartbeat.objects.create(worker_id=worker_id,workspace_id=workspace,mode=mode)


def worker_tick(worker_id,job=None,stopped=False):
    models.WorkerHeartbeat.objects.filter(pk=worker_id).update(state="stopped" if stopped else "busy" if job else "idle",
        current_job=job,last_seen=timezone.now(),stopped_at=timezone.now() if stopped else None)


def workers():
    now = timezone.now()
    result = []
    for row in models.WorkerHeartbeat.objects.select_related("current_job").order_by("-last_seen")[:1000]:
        lease_live = bool(row.state=="busy" and row.current_job and row.current_job.status=="running"
            and row.current_job.lease_until and row.current_job.lease_until>now)
        fresh = row.state!="stopped" and (row.last_seen>=now-timedelta(seconds=settings.MONITOR_WORKER_SECONDS) or lease_live)
        result.append(dict(worker_id=row.pk,workspace_id=str(row.workspace_id) if row.workspace_id else None,mode=row.mode,
            state=row.state,fresh=fresh,last_seen=row.last_seen,started_at=row.started_at,stopped_at=row.stopped_at,
            current_job_id=str(row.current_job_id) if row.current_job_id else None,live_job_lease=lease_live))
    return result


def snapshot():
    now = timezone.now()
    dependencies = dict(database=probe_database(),storage=probe_storage(),scanner=probe_scanner(),journal=probe_journal())
    if not dependencies["database"]["ok"]:
        return dict(status="degraded",observed_at=now,dependencies=dependencies,queue=None,workers=[],recovery=None,request_failures=None)
    ready = controls.ready_queryset(models.BackgroundJob.objects.filter(status__in=("queued","retry_wait"),available_at__lte=now))
    ready = ready.filter(attempts__lt=F("max_attempts"))
    waiting = list(ready.values("workspace_id","created_at"))
    pulses = workers()
    live = [w for w in pulses if w["fresh"] and w["mode"]=="watch"]
    uncovered = {str(j["workspace_id"]) for j in waiting if not any(w["workspace_id"] in (None,str(j["workspace_id"])) for w in live)}
    oldest = min((j["created_at"] for j in waiting),default=now)
    queue = dict(ready=len(waiting),oldest_ready_seconds=max(0,int((now-oldest).total_seconds())),
        workspaces_without_watch_worker=sorted(uncovered),expired_leases=models.BackgroundJob.objects.filter(status="running",lease_until__lte=now).count(),
        failures_last_24h=models.BackgroundJob.objects.filter(status="failed",finished_at__gte=now-timedelta(days=1)).count(),
        stalled_uploads=models.Evidence.objects.filter(status__in=("queued","processing","processing_failed","quarantined"),
            processing_job__status__in=("failed","running","retry_wait"),processing_job__updated_at__lt=now-timedelta(seconds=settings.MONITOR_QUEUE_SECONDS)).count())
    backup = models.RecoveryBackup.objects.filter(status="ready").order_by("-completed_at").first()
    check = models.RecoveryCheck.objects.filter(status__in=("verified","prepared")).order_by("-completed_at").first()
    latest = models.RecoveryCheck.objects.filter(status__in=("failed","verified","prepared")).order_by("-created_at").first()
    safety = dict(backup_overdue=not backup or not backup.completed_at or backup.completed_at<now-timedelta(hours=settings.MONITOR_BACKUP_HOURS),
        recovery_check_overdue=not check or not check.completed_at or check.completed_at<now-timedelta(days=settings.MONITOR_RECOVERY_DAYS),
        latest_check_failed=bool(latest and latest.status=="failed"),last_backup_at=backup.completed_at if backup else None,
        last_successful_check_at=check.completed_at if check else None)
    failures = models.RequestFailure.objects.filter(created_at__gte=now-timedelta(minutes=5)).count()
    healthy = all(d["ok"] for d in dependencies.values()) and not uncovered
    return dict(status="ready" if healthy else "degraded",observed_at=now,dependencies=dependencies,queue=queue,
        workers=pulses,recovery=safety,request_failures=dict(last_5_minutes=failures))


def conditions(data):
    result = []
    def add(code,severity="warning",details=None,scope="global"):
        result.append(dict(key=code+":"+scope,code=code,scope=scope,severity=severity,details=details or {}))
    for name, value in data["dependencies"].items():
        if not value["ok"]: add(name+"_unavailable","critical",dict(code=value["code"]))
    queue = data["queue"]
    if queue:
        if queue["oldest_ready_seconds"]>=settings.MONITOR_QUEUE_SECONDS: add("queue_stalled",details=dict(ready=queue["ready"],age_seconds=queue["oldest_ready_seconds"]))
        if queue["expired_leases"]: add("expired_worker_leases",details=dict(count=queue["expired_leases"]))
        if queue["failures_last_24h"]: add("processing_failures",details=dict(count=queue["failures_last_24h"]))
        if queue["stalled_uploads"]: add("stalled_uploads",details=dict(count=queue["stalled_uploads"]))
        for scope in queue["workspaces_without_watch_worker"]: add("worker_coverage_missing","critical",scope=scope)
    if data["recovery"]:
        for code in ("backup_overdue","recovery_check_overdue","latest_check_failed"):
            if data["recovery"][code]: add(code)
    if data["request_failures"] and data["request_failures"]["last_5_minutes"]>=settings.MONITOR_ERROR_THRESHOLD:
        add("request_error_spike","critical",dict(count=data["request_failures"]["last_5_minutes"]))
    return result


def refresh_alerts():
    observed = snapshot()
    if not observed["dependencies"]["database"]["ok"]: return dict(snapshot=observed,persisted=False)
    current = conditions(observed)
    with transaction.atomic():
        active_keys = []
        for value in current:
            active_keys.append(value["key"])
            alert,created = models.OperationalAlert.objects.get_or_create(key=value["key"],defaults=value)
            action = "opened" if created else None
            if not created and alert.status=="resolved":
                alert.status,alert.resolved_at,alert.episode = "open",None,alert.episode+1
                action = "reopened"
            alert.last_seen,alert.details,alert.severity = timezone.now(),value["details"],value["severity"]
            alert.save()
            if action: models.OperationalAlertEvent.objects.create(alert=alert,action=action,actor="monitor",episode=alert.episode)
        for alert in models.OperationalAlert.objects.exclude(status="resolved").exclude(key__in=active_keys):
            alert.status,alert.resolved_at = "resolved",timezone.now()
            alert.save(update_fields=["status","resolved_at"])
            models.OperationalAlertEvent.objects.create(alert=alert,action="resolved",actor="monitor",episode=alert.episode)
    return dict(snapshot=observed,persisted=True,active_conditions=len(current))


def live(request):
    if request.method!="GET": return JsonResponse(dict(error="Method not allowed"),status=405)
    return JsonResponse(dict(status="alive"))


def ready(request):
    if request.method!="GET": return JsonResponse(dict(error="Method not allowed"),status=405)
    try: data = snapshot()
    except Exception: return JsonResponse(dict(status="degraded"),status=503)
    return JsonResponse(dict(status=data["status"]),status=200 if data["status"]=="ready" else 503)


@account_api("GET")
def overview(request):
    recovery.operator(request)
    return snapshot()


@account_api("GET")
def worker_list(request):
    recovery.operator(request)
    return dict(workers=workers(),limit=1000)


def scope_value(value):
    if value=="global": return value
    try: value = str(UUID(value))
    except (ValueError,TypeError,AttributeError) as exc: raise Invalid("Use global or a workspace UUID for scope.") from exc
    if not models.Workspace.objects.filter(pk=value).exists(): raise service.Missing("Workspace unavailable")
    return value


@account_api("GET","PUT")
def control(request,name):
    recovery.operator(request)
    if name not in controls.SERVICES: raise service.Missing("Control unavailable")
    scope = scope_value(request.GET.get("scope","global"))
    row = models.OperationalControl.objects.filter(scope=scope,service=name).first()
    if request.method=="PUT":
        body = document(request)
        if set(body)!={"base_revision","paused","reason"} or type(body["paused"]) is not bool:
            raise Invalid("Send base_revision, paused boolean and reason.")
        if type(body["base_revision"]) is not int or body["base_revision"] != (row.revision if row else 0):
            raise service.Conflict("Incident control changed; refresh its revision.")
        reason = string(body["reason"],"incident reason",4000)
        if not row: row = models.OperationalControl(scope=scope,service=name)
        row.revision += 1; row.paused = body["paused"]; row.save()
        effects = controls.fence_running(scope,name) if row.paused else dict(automatically_retried_jobs=False)
        event = models.OperationalControlEvent.objects.create(scope=scope,service=name,revision=row.revision,paused=row.paused,
            actor="user:"+str(request.user.pk),reason=reason,request_id=getattr(request,"request_id",None),effects=effects)
        journal.record("operation_control",reporting.freeze(dict(scope=scope,service=name,revision=row.revision,paused=row.paused,
            actor=event.actor,reason=reason,effects=effects,created_at=event.created_at)))
    return dict(service=name,scope=scope,revision=row.revision if row else 0,paused=row.paused if row else False,
        effective_paused=controls.paused(name,None if scope=="global" else scope),
        history=list(models.OperationalControlEvent.objects.filter(scope=scope,service=name).order_by("-revision").values(
            "revision","paused","actor","reason","request_id","effects","created_at")[:100]))


def alert_data(alert):
    return dict(id=alert.pk,code=alert.code,scope=alert.scope,status=alert.status,severity=alert.severity,episode=alert.episode,
        details=alert.details,first_seen=alert.first_seen,last_seen=alert.last_seen,resolved_at=alert.resolved_at)


@account_api("GET")
def alerts(request):
    recovery.operator(request)
    status = request.GET.get("status")
    query = models.OperationalAlert.objects.all()
    if status:
        if status not in ("open","acknowledged","resolved"): raise Invalid("Invalid alert status.")
        query = query.filter(status=status)
    return dict(count=query.count(),alerts=[alert_data(a) for a in query.order_by("-last_seen")[:100]])


@account_api("GET","POST")
def alert_detail(request,aid):
    recovery.operator(request)
    alert = models.OperationalAlert.objects.filter(pk=aid).first()
    if not alert: raise service.Missing("Alert unavailable")
    if request.method=="POST":
        body = document(request)
        if set(body)!={"episode","reason"} or type(body["episode"]) is not int or body["episode"]!=alert.episode:
            raise service.Conflict("Acknowledge the current alert episode with a reason.")
        if alert.status=="resolved": raise service.Conflict("Alert already resolved.")
        reason = string(body["reason"],"acknowledgement reason",2000)
        if alert.status!="acknowledged":
            alert.status="acknowledged"; alert.save(update_fields=["status"])
            models.OperationalAlertEvent.objects.create(alert=alert,action="acknowledged",actor="user:"+str(request.user.pk),reason=reason,episode=alert.episode)
    return dict(**alert_data(alert),history=list(alert.history.order_by("created_at","pk").values("action","actor","reason","episode","created_at")))
