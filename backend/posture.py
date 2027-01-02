"""Customer asset claims. Verification authorises a domain; it is not a security scan."""
import ipaddress
import json
import re
import secrets
from datetime import timedelta
from urllib.request import urlopen, Request
from urllib.parse import urlencode
from django.utils import timezone
from django.http import JsonResponse
from . import models, service, workspaces, lifecycle
from .accounts import account_api
from .evidence import Invalid, string
from .views import document
from .domain_results import describe


def member(request,write=False):
    from .delegation import current
    if current(): raise PermissionError("Use native workspace membership to manage assets")
    row=workspaces.member(request.user,request.principal["workspace"])
    if write:
        if row.role not in ("owner","admin"): raise PermissionError("Workspace owner or admin required")
        lifecycle.active(row.workspace)
    return row


def serialise(row,request=None):
    valid=row.revoked_at is None and row.verified_at is not None and row.verified_at > timezone.now()-timedelta(days=30)
    if row.kind=="aws_account":valid=row.connections.filter(status="connected",account_id=row.identifier,workspace_id=row.workspace_id).exists()
    history=models.ExternalPostureRun.objects.select_related("job").filter(asset=row)
    if request is not None:
        from .audit_cycles import observation_year
        history=observation_year(request,history)
    latest=history.order_by("-created_at").first()
    latest_probe=dict(id=str(latest.pk),status=latest.job.status if latest.job_id else "unknown",error_code=latest.job.error_code if latest.job_id else None,result=latest.result,review_summary=describe(latest.result) if latest.result else None,completed_at=latest.completed_at) if latest else None
    return dict(latest_probe=latest_probe,id=str(row.pk),kind=row.kind,identifier=row.identifier,purpose=row.purpose,business_impact=row.business_impact,
        data_sensitivity=row.data_sensitivity,owner_user_id=row.owner_id,verified_at=row.verified_at,
        authorization_status="revoked" if row.revoked_at else "verified" if valid else "unverified",revoked_at=row.revoked_at,connection_ids=[str(v) for v in row.connections.exclude(status="disconnected").values_list("pk",flat=True)] if row.kind=="aws_account" else [],technical_risk="not_assessed",
        revision=row.revision,monitoring_enabled=row.monitoring_enabled,monitoring_cadence=row.monitoring_cadence,monitoring_options=row.monitoring_options,next_run_at=row.next_run_at,
        dns_name="_compliaid-verify."+row.identifier if row.kind=="domain" else None,
        dns_value=row.challenge if row.kind=="domain" else None,created_at=row.created_at)


def domain(value):
    value=string(value,"domain",253).strip().rstrip(".").lower()
    try: value=value.encode("idna").decode("ascii")
    except UnicodeError: raise Invalid("Enter a valid public domain name")
    if len(value)>253 or "." not in value or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",part) for part in value.split(".")):
        raise Invalid("Enter a domain without a scheme, path, wildcard or port")
    try: ipaddress.ip_address(value)
    except ValueError: pass
    else: raise Invalid("Enter a public domain, not an IP address")
    if value.endswith((".localhost",".local",".internal",".test",".invalid")): raise Invalid("A public DNS domain is required")
    return value


def dns_proof(name,token):
    # Fixed HTTPS resolver; the supplied domain is only a query value, never a destination URL.
    url="https://dns.google/resolve?"+urlencode({"name":name,"type":"TXT"})
    with urlopen(Request(url,headers={"Accept":"application/dns-json"}),timeout=5) as response:
        raw=response.read(65537)
    if len(raw)>65536: return False
    data=json.loads(raw)
    return data.get("Status")==0 and any(a.get("type")==16 and a.get("name","").rstrip(".").lower()==name and a.get("data","").strip('"')==token for a in data.get("Answer",[]))


@account_api("GET","POST")
def assets(request):
    row=member(request,request.method=="POST")
    if request.method=="GET": return {"assets":[serialise(a,request) for a in models.PostureAsset.objects.filter(workspace=row.workspace).order_by("identifier")]}
    body=document(request);kind=body.get("kind")
    if kind not in ("domain","aws_account"): raise Invalid("Choose domain or aws_account")
    value=domain(body.get("identifier")) if kind=="domain" else string(body.get("identifier"),"AWS account ID",12)
    if kind=="aws_account" and not re.fullmatch(r"[0-9]{12}",value): raise Invalid("AWS account IDs contain 12 digits")
    context={}
    for key in ("business_impact","data_sensitivity"):
        context[key]=body.get(key,"unknown")
        if context[key] not in ("unknown","low","medium","high","critical"): raise Invalid("Choose a supported impact or sensitivity")
    if models.PostureAsset.objects.filter(workspace=row.workspace,kind=kind,identifier=value).exists(): raise service.Conflict("This asset is already registered")
    asset=models.PostureAsset.objects.create(workspace=row.workspace,kind=kind,identifier=value,owner=request.user,purpose=string(body["purpose"],"asset purpose",200) if body.get("purpose") else "",challenge="compliaid="+secrets.token_urlsafe(32),**context)
    models.AccessEvent.objects.create(workspace=str(row.workspace_id),actor="user:"+str(request.user.pk),resource="posture/assets/"+str(asset.pk),operation="asset_claimed")
    return serialise(asset)


@account_api("POST")
def verify(request,aid):
    row=member(request,True)
    asset=models.PostureAsset.objects.filter(pk=aid,workspace=row.workspace,kind="domain").first()
    if not asset: raise service.Missing("Domain asset unavailable")
    from .accounts import throttled
    if throttled("domain-proof:"+str(asset.pk),5): return JsonResponse({"error":"Too many verification attempts. Try again in 15 minutes."},status=429)
    try: valid=dns_proof("_compliaid-verify."+asset.identifier,asset.challenge)
    except Exception: return JsonResponse({"error":"DNS verification is unavailable. Try again later."},status=503)
    if not valid: return JsonResponse({"error":"The matching TXT record was not found. Check the record and allow time for DNS propagation."},status=400)
    asset.verified_at=timezone.now();asset.revoked_at=None;asset.revision+=1;asset.save(update_fields=["verified_at","revoked_at","revision"])
    models.AccessEvent.objects.create(workspace=str(row.workspace_id),actor="user:"+str(request.user.pk),resource="posture/assets/"+str(asset.pk),operation="domain_verified")
    return serialise(asset)


@account_api("POST")
def revoke(request,aid):
    membership=member(request,True)
    asset=models.PostureAsset.objects.select_for_update().filter(pk=aid,workspace=membership.workspace,kind="domain").first()
    if not asset:raise service.Missing("Domain asset unavailable")
    body=document(request)
    if body.get("base_revision")!=asset.revision:raise service.Conflict("Asset changed; refresh before revoking")
    reason=string(body.get("reason"),"revocation reason",1000)
    from . import jobs
    now=timezone.now()
    for job in models.BackgroundJob.objects.select_for_update().filter(externalposturerun__asset=asset,status__in=jobs.ACTIVE):
        job.attempt_history.filter(outcome="running").update(outcome="cancelled",error_code="domain_authority_revoked",finished_at=now)
        job.status="cancelled";job.error_code="domain_authority_revoked";job.finished_at=now;job.lease_token=None;job.lease_until=None;job.retryable=False;job.save()
        jobs.audit(job,"cancelled",request.principal["actor"])
    asset.revoked_at=now;asset.verified_at=None;asset.monitoring_options={};asset.monitoring_enabled=False;asset.next_run_at=None;asset.revision+=1
    asset.challenge="compliaid="+secrets.token_urlsafe(32)
    asset.save()
    models.AccessEvent.objects.create(workspace=str(membership.workspace_id),actor=request.principal["actor"],resource="posture/assets/"+str(asset.pk),operation="domain_authority_revoked")
    return {**serialise(asset),"reason":reason}


@account_api("GET")
def monitoring_schema(request):
    member(request)
    from .posture_scope import PORTS,MAX_ADDRESSES
    return dict(ports=[dict(port=number,common_use=use) for number,use in PORTS.items()],max_addresses=MAX_ADDRESSES,max_dkim_selectors=3,
        requires_port_authorization=True,port_probe="TCP connection only; no service login, banner read or exploitation")


@account_api("PATCH")
def monitoring_scope(request,aid):
    membership=member(request,True)
    asset=models.PostureAsset.objects.select_for_update().filter(pk=aid,workspace=membership.workspace,kind="domain").first()
    if not asset:raise service.Missing("Domain asset unavailable")
    body=document(request)
    if set(body)!={"base_revision","options"} or type(body["base_revision"]) is not int:raise Invalid("Send base_revision and monitoring options")
    if body["base_revision"]!=asset.revision:raise service.Conflict("Asset changed; refresh before updating scope")
    from .posture_jobs import verified
    if not verified(asset):raise service.Conflict("Verify the domain before changing its collection scope")
    from .posture_scope import options
    try:scope=options(body["options"])
    except ValueError as exc:raise Invalid(str(exc)) from None
    if scope==options(asset.monitoring_options):return serialise(asset)
    from . import jobs
    now=timezone.now()
    # Cancel runs authorised for the old scope; publication independently checks the saved scope.
    for job in models.BackgroundJob.objects.select_for_update().filter(externalposturerun__asset=asset,status__in=jobs.ACTIVE):
        job.attempt_history.filter(outcome="running").update(outcome="cancelled",error_code="monitoring_scope_changed",finished_at=now)
        job.status="cancelled";job.error_code="monitoring_scope_changed";job.finished_at=now;job.lease_token=None;job.lease_until=None;job.retryable=False;job.save()
        jobs.audit(job,"cancelled",request.principal["actor"])
    asset.monitoring_options=scope;asset.revision+=1;asset.save(update_fields=["monitoring_options","revision"])
    models.AccessEvent.objects.create(workspace=str(membership.workspace_id),actor=request.principal["actor"],resource="posture/assets/"+str(asset.pk),operation="domain_monitoring_scope_updated")
    return serialise(asset)
