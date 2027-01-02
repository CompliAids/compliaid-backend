"""Verified-domain monitoring jobs with publication-time scope fences."""
import json
import subprocess
import sys
from pathlib import Path
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4
from django.db.models import F
from django.http import JsonResponse
from django.utils import timezone
from . import models as m,posture,service,jobs
from .accounts import account_api
from .evidence import Invalid
from .views import document
from .db import queries
from .domain_results import describe
from .posture_scope import options

CADENCE={"daily":timedelta(days=1),"weekly":timedelta(days=7),"monthly":timedelta(days=30)}

def verified(asset):return asset.kind=="domain" and not asset.revoked_at and asset.verified_at and asset.verified_at>timezone.now()-timedelta(days=30)

def data(row):return dict(id=str(row.pk),asset_id=str(row.asset_id),job_id=str(row.job_id) if row.job_id else None,status=row.job.status if row.job_id else "unknown",error_code=row.job.error_code if row.job_id else None,result=row.result,review_summary=describe(row.result) if row.result else None,created_at=row.created_at,completed_at=row.completed_at)

def enqueue(request,member,asset):
    asset=m.PostureAsset.objects.select_for_update().get(pk=asset.pk)
    if not verified(asset):raise service.Conflict("Verify this exact domain before requesting monitoring")
    prior=m.ExternalPostureRun.objects.select_related("job").filter(asset=asset,job__status__in=jobs.ACTIVE).first()
    if prior:return JsonResponse(data(prior),status=202)
    scope=options(asset.monitoring_options)
    signature=service.digest(service.canonical(dict(asset_id=str(asset.pk),verified_at=asset.verified_at.isoformat(),monitoring_options=scope)).encode())
    key,previous=jobs.replay(request,member,signature)
    if previous:return jobs.response(previous)
    run=m.ExternalPostureRun.objects.create(asset=asset,requested_by=request.user)
    response=jobs.enqueue(request,member,"external_posture",dict(run_id=str(run.pk),asset_id=str(asset.pk),verified_at=asset.verified_at.isoformat(),monitoring_options=scope),signature,key)
    run.job_id=json.loads(response.content)["id"];run.save(update_fields=["job"])
    if asset.monitoring_enabled:m.PostureAsset.objects.filter(pk=asset.pk).update(next_run_at=timezone.now()+CADENCE[asset.monitoring_cadence])
    return JsonResponse(data(run),status=202)

@account_api("GET","POST")
def runs(request,aid):
    member=posture.member(request,request.method=="POST")
    asset=m.PostureAsset.objects.filter(pk=aid,workspace=member.workspace).first()
    if not asset:raise service.Missing("Asset unavailable")
    if request.method=="GET":
        from .audit_cycles import observation_year
        rows=observation_year(request,m.ExternalPostureRun.objects.select_related("job").filter(asset=asset))
        return dict(runs=[data(r) for r in rows.order_by("-created_at")[:50]])
    return enqueue(request,member,asset)

@account_api("PATCH")
def schedule(request,aid):
    member=posture.member(request,True);body=document(request)
    asset=m.PostureAsset.objects.filter(pk=aid,workspace=member.workspace).first()
    if not asset:raise service.Missing("Asset unavailable")
    if body.get("base_revision")!=asset.revision:raise service.Conflict("Asset changed")
    cadence=body.get("cadence",asset.monitoring_cadence);enabled=body.get("enabled",asset.monitoring_enabled)
    if cadence not in CADENCE or type(enabled) is not bool:raise Invalid("Choose daily, weekly or monthly monitoring")
    if enabled and not verified(asset):raise service.Conflict("Verify the domain before scheduling")
    m.PostureAsset.objects.filter(pk=asset.pk,revision=asset.revision).update(monitoring_cadence=cadence,monitoring_enabled=enabled,next_run_at=timezone.now()+CADENCE[cadence] if enabled else None,revision=F("revision")+1)
    asset.refresh_from_db();return posture.serialise(asset)

@account_api("POST")
def evidence(request,aid,rid):
    member=posture.member(request,True);row=m.ExternalPostureRun.objects.filter(pk=rid,asset_id=aid,asset__workspace=member.workspace,job__status="succeeded").first()
    if not row:raise service.Missing("Completed observation unavailable")
    body=document(request);case=service.get_case(queries,request.principal,body.get("assessment_id"))
    return jobs.submit_upload(request,case,"Domain_"+str(row.pk)[:8]+".json",json.dumps([row.result],sort_keys=True).encode())

def record(job):
    row=m.ExternalPostureRun.objects.select_related("asset").filter(pk=job.payload["run_id"],job=job,asset__workspace_id=job.workspace_id).first()
    if not row or not verified(row.asset) or row.asset.verified_at.isoformat()!=job.payload["verified_at"]:raise PermissionError("Domain authority changed")
    if options(job.payload.get("monitoring_options",{}))!=options(row.asset.monitoring_options):raise PermissionError("Monitoring scope changed")
    if not m.Membership.objects.filter(workspace_id=job.workspace_id,user_id=job.execution_user_id,active=True,role__in=("owner","admin")).exists():raise PermissionError("Current native administrator required")
    return row

def prepare(job):
    row=record(job)
    try:
        if not posture.dns_proof("_compliaid-verify."+row.asset.identifier,row.asset.challenge):
            raise jobs.JobFailure("domain_ownership_proof_missing")
        result=subprocess.run([sys.executable,"-I",str(Path(__file__).with_name("posture_fetch.py")),row.asset.identifier,json.dumps(options(job.payload.get("monitoring_options",{})))],capture_output=True,timeout=30,check=True)
        if len(result.stdout)>128*1024:raise ValueError()
        value=json.loads(result.stdout)
        if value.get("host")!=row.asset.identifier or "error" in value:raise ValueError()
        return value
    except (subprocess.SubprocessError,ValueError,OSError):raise jobs.JobFailure("domain_probe_unavailable",retryable=True) from None

def publish(job,value):
    row=record(job)
    from .live_posture import domain_evaluation
    value={**value,"posture_evaluation":domain_evaluation(value)}
    row.result=value;row.completed_at=timezone.now();row.save(update_fields=["result","completed_at"])
    return dict(run_id=str(row.pk),asset_id=str(row.asset_id),findings=len(value.get("findings",[])),requires_human_review=True)

def schedule_due(limit=10,workspace=None):
    count=0
    from django.db import transaction
    from . import workspaces
    for asset in m.PostureAsset.objects.select_related("owner","workspace").filter(monitoring_enabled=True,next_run_at__lte=timezone.now(),workspace__state="active",**({"workspace_id":workspace} if workspace else {}))[:limit]:
        with transaction.atomic():
            asset=m.PostureAsset.objects.select_for_update().select_related("owner","workspace").get(pk=asset.pk)
            if not asset.next_run_at or asset.next_run_at>timezone.now():continue
            try:
                member=workspaces.member(asset.owner,asset.workspace_id)
                if member.role not in ("owner","admin") or not verified(asset):raise PermissionError()
                request=SimpleNamespace(user=asset.owner,principal=dict(workspace=str(asset.workspace_id),actor="user:"+str(asset.owner_id),role="reviewer"),headers={},request_id=uuid4())
                enqueue(request,member,asset);count+=1
            except (PermissionError,service.Missing,service.Conflict):
                asset.monitoring_enabled=False;asset.next_run_at=None;asset.save(update_fields=["monitoring_enabled","next_run_at"])
    return count
