"""Native-workspace AWS setup, scheduled collection and fenced snapshot publication."""
import json
import re
import secrets
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4
from django.db.models import F
from django.http import JsonResponse
from django.utils import timezone
from . import models as m, posture, service, jobs, aws_provider, provider_catalog, private_storage
from .accounts import account_api
from .evidence import Invalid,string
from .views import document
from .db import queries

CADENCES={"manual":None,"every_12_hours":timedelta(hours=12),"daily":timedelta(days=1),"weekly":timedelta(days=7),"monthly":timedelta(days=30)}
AUTHORIZATION_HELP={
    "aws_access_denied":("AWS denied access to the evidence role.",["Use the template and External ID from this exact connection and workspace.","Check the customer role's trust names the configured collector role, and that the collector may assume this exact customer role.","Review permission boundaries and organization policies with your AWS administrator; do not grant administrator access."]),
    "aws_collector_identity_mismatch":("The backend is using a different AWS identity.",["Ask the CompliAid operator to verify AWS_PROFILE and COMPLIAID_AWS_PRINCIPAL_ARN in both the API and worker."]),
    "aws_collector_principal_not_configured":("The CompliAid collector role is not configured.",["Ask the operator to configure the collector role and restart the API and worker before downloading a trust policy."]),
    "aws_collector_credentials_unavailable":("The backend's AWS credentials are unavailable.",["Ask the operator to refresh the collector profile's source login, then verify the API and worker identity."]),
    "aws_collector_credentials_expired":("The backend's AWS login has expired or is invalid.",["Ask the operator to refresh the source login for the collector profile, then retry authorization. No access keys are required."]),
    "aws_role_arn_required":("Enter the customer evidence role ARN.",["Use the RoleArn output from the customer's deployed stack, not the CompliAid collector role ARN."]),
    "aws_role_must_require_connection_external_id":("The role accepted an incorrect External ID.",["Ask your AWS administrator to require the External ID shown for this exact connection before retrying."]),
    "aws_customer_account_mismatch":("The assumed account does not match the customer role.",["Check the role ARN and account declaration; keep each customer's connection in its own workspace."]),
    "aws_authorization_failed":("AWS authorization could not be verified.",["Check the role ARN, this connection's External ID and the collector's current login, then retry."]),
}


def authorization_issue(code):
    message,steps=AUTHORIZATION_HELP.get(code,AUTHORIZATION_HELP["aws_authorization_failed"])
    return dict(code=code,message=message,next_steps=steps)


def audit(request,row,action):m.AccessEvent.objects.create(workspace=str(row.workspace_id),actor="user:"+str(request.user.pk),resource="integrations/"+str(row.pk),operation=action)


def serialise(row,request=None):
    history=m.ProviderCollectionRun.objects.filter(connection=row)
    if request is not None:
        from .audit_cycles import observation_year
        history=observation_year(request,history)
    latest=history.order_by("-created_at").first()
    failure=m.AccessEvent.objects.filter(workspace=str(row.workspace_id),resource="integrations/"+str(row.pk),operation__startswith="aws_authorization_failed:").order_by("-id").first() if row.status=="reauthorization_required" else None
    return dict(id=str(row.pk),provider=row.provider,label=row.label,account_id=row.account_id,asset_id=str(row.asset_id) if row.asset_id else None,config=row.config,external_id=row.external_id,status=row.status,revision=row.revision,assessment_id=row.assessment_id,cadence=row.cadence,schedule_enabled=row.schedule_enabled,notify_on_failure=row.notify_on_failure,next_run_at=row.next_run_at,last_run_at=row.last_run_at,disconnected_at=row.disconnected_at,latest_run=run_data(latest) if latest else None,authorization_issue=authorization_issue(failure.operation.partition(":")[2]) if failure else None,active_jobs=m.ProviderCollectionRun.objects.filter(connection=row,job__status__in=jobs.ACTIVE).count(),has_history=m.ProviderCollectionRun.objects.filter(connection=row).exists(),can_collect=row.status=="connected" and bool(row.assessment_id and row.config.get("resources")))


def run_data(row):
    return dict(id=str(row.pk),connection_id=str(row.connection_id),status=row.job.status if row.job_id and row.job.status!="succeeded" else row.status,job_id=str(row.job_id) if row.job_id else None,error_code=row.job.error_code if row.job_id else None,findings=row.findings,coverage=row.coverage,inventory=row.inventory,evidence_id=row.evidence_id,summary=row.summary,posture_evaluation=row.summary.get("posture_evaluation"),created_at=row.created_at,finished_at=row.finished_at,requires_human_review=True)


def connection(request,cid,write=False):
    membership=posture.member(request,write)
    row=m.ProviderConnection.objects.filter(pk=cid,workspace=membership.workspace).first()
    if not row:raise service.Missing("Connection unavailable")
    return membership,row


@account_api("GET","POST")
def collection(request):
    membership=posture.member(request,request.method=="POST")
    if request.method=="GET":return dict(providers=[provider_catalog.public(p) for p in provider_catalog.CATALOG],connections=[serialise(r,request) for r in m.ProviderConnection.objects.filter(workspace=membership.workspace).order_by("label")])
    body=document(request)
    if body.get("provider")!="aws":raise Invalid("Only AWS is available. Other integrations are coming soon")
    asset=None
    if body.get("asset_id"):
        from .planning import uid
        asset=m.PostureAsset.objects.filter(pk=uid(body["asset_id"]),workspace=membership.workspace,kind="aws_account",revoked_at=None).first()
        if not asset:raise service.Missing("AWS account declaration unavailable")
    row=m.ProviderConnection.objects.create(workspace=membership.workspace,provider="aws",asset=asset,label=string(body.get("label","AWS evidence"),"connection label",200),external_id="compliaid-"+secrets.token_urlsafe(24),authorized_by=request.user,config={"regions":["af-south-1"],"resources":[]})
    audit(request,row,"connection_created");return serialise(row)


@account_api("GET","PATCH")
def detail(request,cid):
    membership,row=connection(request,cid,request.method=="PATCH")
    if request.method=="GET":return serialise(row)
    if row.status in ("disconnected","archived"):raise service.Conflict("Restore or reconnect this connection before changing its settings")
    body=document(request)
    if body.get("base_revision")!=row.revision:raise service.Conflict("Connection changed; refresh before saving")
    if set(body)-{"base_revision","config","assessment_id","cadence","schedule_enabled","notify_on_failure","label"}:raise Invalid("Unsupported connection settings")
    changes={"revision":F("revision")+1}
    config=row.config
    if "config" in body:
        config=body["config"]
        if not isinstance(config,dict) or set(config)-{"role_arn","regions","resources"}:raise Invalid("Only role ARN, regions and selected read-only services are accepted")
        role=config.get("role_arn","")
        if role and not re.fullmatch(r"arn:aws:iam::[0-9]{12}:role/[A-Za-z0-9+=,.@_/-]{1,128}",role):raise Invalid("Enter an AWS IAM role ARN")
        regions=config.get("regions",[]);resources=config.get("resources",[])
        if not isinstance(regions,list) or not 1<=len(regions)<=5 or any(not isinstance(v,str) or not re.fullmatch(r"[a-z]{2}-[a-z]+-[0-9]",v) for v in regions):raise Invalid("Select one to five commercial AWS regions")
        if not isinstance(resources,list) or len(resources)>8 or any(not isinstance(v,str) or v not in aws_provider.SERVICES for v in resources):raise Invalid("Choose supported AWS evidence services")
        changes["config"]=config
        if config!=row.config:changes.update(status="draft",schedule_enabled=False,next_run_at=None,account_id="")
    assessment=row.assessment
    if "assessment_id" in body:
        assessment=m.Assessment.objects.filter(pk=body["assessment_id"],workspace=str(row.workspace_id)).first() if body["assessment_id"] else None
        if body["assessment_id"] and not assessment:raise service.Missing("Assessment unavailable")
        changes["assessment"]=assessment
    cadence=body.get("cadence",row.cadence)
    if cadence not in CADENCES:raise Invalid("Unsupported collection cadence")
    enabled=body.get("schedule_enabled",row.schedule_enabled)
    if type(enabled) is not bool or "notify_on_failure" in body and type(body["notify_on_failure"]) is not bool:raise Invalid("Use boolean schedule and notification settings")
    if enabled and (changes.get("status",row.status)!="connected" or not assessment or not config.get("resources") or cadence=="manual"):raise Invalid("Connect the account and select an assessment, services and cadence before enabling scheduling")
    changes.update(cadence=cadence,schedule_enabled=enabled,next_run_at=timezone.now()+CADENCES[cadence] if enabled else None,notify_on_failure=body.get("notify_on_failure",row.notify_on_failure),authorized_by=request.user)
    if "label" in body:changes["label"]=string(body["label"],"connection label",200)
    if not m.ProviderConnection.objects.filter(pk=row.pk,revision=row.revision).update(**changes):raise service.Conflict("Connection changed")
    row.refresh_from_db();cancel_collections(request,row,"integration_settings_changed")
    audit(request,row,"connection_updated");return serialise(row)


@account_api("GET")
def deployment(request,cid):
    _,row=connection(request,cid,True)
    if row.status=="archived":raise service.Conflict("Restore the archived connection before generating a deployment template")
    try:
        template=aws_provider.template(row.external_id,row.config.get("resources"))
        return dict(template=template,external_id=row.external_id,permissions=template["Resources"]["CompliAidEvidenceRole"]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"][0]["Action"],credentials_stored=False)
    except aws_provider.CollectionError: return JsonResponse(dict(error="Set COMPLIAID_AWS_PRINCIPAL_ARN to the CompliAid collector role before generating the customer trust policy."),status=503)


@account_api("POST")
def authorize(request,cid):
    _,row=connection(request,cid,True)
    if row.status in ("disconnected","archived"):raise service.Conflict("Restore or reconnect this connection before authorizing it")
    base=row.revision
    try:_,identity=aws_provider.session(row,validate_external_id=True)
    except aws_provider.CollectionError as exc:
        if not m.ProviderConnection.objects.filter(pk=row.pk,revision=base).update(status="reauthorization_required",schedule_enabled=False,next_run_at=None,revision=F("revision")+1):raise service.Conflict("Connection changed during authorization")
        cancel_collections(request,row,"integration_authorization_required")
        audit(request,row,"aws_authorization_failed:"+exc.code)
        row.refresh_from_db();issue=authorization_issue(exc.code)
        return JsonResponse(dict(error=issue["message"]+" "+" ".join(issue["next_steps"]),code=exc.code,next_steps=issue["next_steps"],connection=serialise(row)),status=503 if exc.retryable or "configured" in exc.code else 400)
    if row.asset_id and (row.asset.workspace_id!=row.workspace_id or row.asset.kind!="aws_account" or row.asset.identifier!=identity["account_id"]):
        raise service.Conflict("Verified AWS account does not match the declared account")
    asset=row.asset
    if asset is None:
        asset,_=m.PostureAsset.objects.get_or_create(workspace_id=row.workspace_id,kind="aws_account",identifier=identity["account_id"],defaults=dict(owner=request.user,purpose="Authorised AWS evidence collection",challenge=""))
    if not m.ProviderConnection.objects.filter(pk=row.pk,revision=base).exclude(status="disconnected").update(status="connected",account_id=identity["account_id"],asset=asset,revision=F("revision")+1):raise service.Conflict("Connection changed during authorisation")
    m.PostureAsset.objects.filter(pk=asset.pk).update(verified_at=timezone.now(),revoked_at=None)
    row.refresh_from_db();audit(request,row,"aws_identity_verified");return dict(connection=serialise(row),identity=identity)


@account_api("POST")
def disconnect(request,cid):
    _,row=connection(request,cid,True)
    transition_revision(request,row)
    if row.status=="archived":raise service.Conflict("The connection is archived")
    if not m.ProviderConnection.objects.filter(pk=row.pk,revision=row.revision).update(status="disconnected",schedule_enabled=False,next_run_at=None,disconnected_at=timezone.now(),revision=F("revision")+1):raise service.Conflict("Connection changed")
    cancelled=cancel_collections(request,row,"integration_disconnected")
    row.refresh_from_db();audit(request,row,"connection_disconnected")
    return dict(connection=serialise(row),cancelled_jobs=cancelled,history_preserved=True,customer_action="Remove the customer evidence role or its collector trust relationship in AWS. Existing AWS sessions may remain valid until expiry; use AWS session revocation if immediate cloud-side revocation is required.")


def transition_revision(request,row):
    body=document(request)
    if set(body)!={"base_revision"}:raise Invalid("Send only the current base_revision")
    if body["base_revision"]!=row.revision:raise service.Conflict("Connection changed; refresh before continuing")


def cancel_collections(request,row,code):
    """Fence active leases atomically. Existing published evidence/history is retained."""
    now=timezone.now();count=0
    for job in m.BackgroundJob.objects.select_for_update().filter(workspace_id=row.workspace_id,kind="provider_collection",providercollectionrun__connection=row,status__in=jobs.ACTIVE):
        job.attempt_history.filter(outcome="running").update(outcome="cancelled",error_code=code,finished_at=now)
        job.status="cancelled";job.error_code=code;job.finished_at=now;job.lease_token=None;job.lease_until=None;job.retryable=False;job.save()
        m.ProviderCollectionRun.objects.filter(connection=row,job=job).update(status="cancelled",finished_at=now)
        jobs.audit(job,"cancelled",request.principal["actor"]);count+=1
    return count


@account_api("POST")
def archive(request,cid):
    _,row=connection(request,cid,True);transition_revision(request,row)
    if row.status=="connected":raise service.Conflict("Disconnect the connection before archiving it")
    if row.status=="archived":return dict(connection=serialise(row),history_preserved=True)
    if not m.ProviderConnection.objects.filter(pk=row.pk,revision=row.revision).update(status="archived",schedule_enabled=False,next_run_at=None,revision=F("revision")+1):raise service.Conflict("Connection changed")
    cancelled=cancel_collections(request,row,"integration_archived")
    row.refresh_from_db();audit(request,row,"connection_archived")
    return dict(connection=serialise(row),cancelled_jobs=cancelled,history_preserved=True)


@account_api("POST")
def reconnect(request,cid):
    _,row=connection(request,cid,True);transition_revision(request,row)
    if row.status not in ("disconnected","archived","reauthorization_required"):raise service.Conflict("This connection is already active or awaiting authorization")
    previous=row.status
    if not m.ProviderConnection.objects.filter(pk=row.pk,revision=row.revision).update(status="draft",authorized_by=request.user,schedule_enabled=False,next_run_at=None,revision=F("revision")+1):raise service.Conflict("Connection changed")
    cancel_collections(request,row,"integration_reconnection_started")
    row.refresh_from_db();audit(request,row,"connection_restored" if previous=="archived" else "connection_reconnection_started")
    return dict(connection=serialise(row),requires_authorization=True,history_preserved=True)


def enqueue(request,membership,row):
    row=m.ProviderConnection.objects.select_for_update().get(pk=row.pk)
    if row.status!="connected" or not row.assessment_id or not row.config.get("resources"):raise service.Conflict("Connect the role and select an assessment and evidence services first")
    active=m.ProviderCollectionRun.objects.select_related("job").filter(connection=row,job__status__in=jobs.ACTIVE).first()
    if active:return JsonResponse(run_data(active),status=202)
    signature=service.digest(service.canonical(dict(connection_id=str(row.pk),revision=row.revision)).encode())
    key,previous=jobs.replay(request,membership,signature)
    if previous:return jobs.response(previous)
    run=m.ProviderCollectionRun.objects.create(connection=row,connection_revision=row.revision)
    result=jobs.enqueue(request,membership,"provider_collection",dict(connection_id=str(row.pk),connection_revision=row.revision,run_id=str(run.pk)),signature,key)
    run.job_id=json.loads(result.content)["id"];run.save(update_fields=["job"])
    m.ProviderConnection.objects.filter(pk=row.pk,revision=row.revision).update(last_run_at=timezone.now(),next_run_at=timezone.now()+CADENCES[row.cadence] if row.schedule_enabled and CADENCES[row.cadence] else None)
    return JsonResponse(run_data(run),status=202)


@account_api("GET","POST")
def runs(request,cid):
    membership,row=connection(request,cid,request.method=="POST")
    if request.method=="GET":
        from .audit_cycles import observation_year
        rows=observation_year(request,m.ProviderCollectionRun.objects.select_related("job").filter(connection=row))
        return dict(runs=[run_data(r) for r in rows.order_by("-created_at")[:50]])
    return enqueue(request,membership,row)


def job_record(job):
    row=m.ProviderCollectionRun.objects.select_related("connection","connection__assessment","connection__workspace","connection__authorized_by").filter(pk=job.payload["run_id"],job=job,connection__workspace_id=job.workspace_id).first()
    if not row or row.connection_revision!=job.payload["connection_revision"] or row.connection.revision!=row.connection_revision or row.connection.status!="connected":raise PermissionError("Provider authority changed")
    member=m.Membership.objects.filter(workspace_id=job.workspace_id,user_id=job.execution_user_id,active=True,role__in=("owner","admin")).first()
    authorizer=m.Membership.objects.filter(workspace_id=job.workspace_id,user_id=row.connection.authorized_by_id,active=True,role__in=("owner","admin")).exists()
    if not member or not authorizer:raise PermissionError("Provider collection requires a current native administrator and active authorisation")
    return row


def prepare(job):
    row=job_record(job)
    def check_authority():
        if not m.BackgroundJob.objects.filter(pk=job.pk,status="running",lease_token=job.lease_token,lease_until__gt=timezone.now()).exists():raise PermissionError("Collection lease is no longer active")
        job_record(job)
    try:return aws_provider.collect(row.connection,check_authority=check_authority)
    except aws_provider.CollectionError as exc:raise jobs.JobFailure(exc.code,retryable=exc.retryable) from None


def publish(job,prepared,principal):
    row=job_record(job);connection=row.connection
    from .live_posture import aws_evaluation
    prepared={**prepared,"posture_evaluation":aws_evaluation(prepared)}
    raw=json.dumps([prepared],sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
    if len(raw)>5*1024*1024:raise jobs.JobFailure("provider_snapshot_limit")
    # The existing evidence queue is reused; provider results still require extraction and fact review.
    request=SimpleNamespace(user=job.execution_user,principal=principal,headers={},request_id=job.request_id)
    case=service.get_case(queries,principal,connection.assessment_id)
    before=m.Evidence.objects.filter(case_id=case["id"])
    filename="AWS_"+str(connection.pk)[:8]+"_"+str(row.pk)[:8]+".json"
    response=jobs.submit_upload(request,case,filename,raw,use_request_key=False)
    child=json.loads(response.content);evidence_id=child["input"]["evidence_id"]
    row.evidence_id=evidence_id;row.findings=prepared["findings"];row.coverage=prepared["coverage"];row.inventory=prepared["inventory"]
    row.status="collected" if prepared["complete"] else "partial";row.finished_at=timezone.now();row.summary=dict(records=len(prepared["records"]),findings=len(prepared["findings"]),complete=prepared["complete"],identity=prepared["identity"],evidence_status="queued_for_processing",evidence_job_id=child["id"],posture_evaluation=prepared["posture_evaluation"]);row.save()
    if connection.notify_on_failure and not prepared["complete"]:notify(connection,row,"AWS collection needs coverage review")
    return dict(run_id=str(row.pk),evidence_id=evidence_id,evidence_job_id=child["id"],status=row.status,requires_human_review=True)


def notify(connection,run,title):
    from .notifications import members
    for membership in members(connection.workspace_id).filter(role__in=("owner","admin")):
        m.Notification.objects.get_or_create(workspace=connection.workspace,recipient_id=membership.user_id,dedupe_key=service.digest((str(run.pk)+title).encode()),defaults=dict(provider_run=run,kind="provider_collection",title=title,data=dict(connection_id=str(connection.pk),run_id=str(run.pk),url="/integrations")))


def failed(job,code):
    row=m.ProviderCollectionRun.objects.select_related("connection").filter(job=job).first()
    if row:
        row.status="failed";row.finished_at=timezone.now();row.summary={"error_code":code};row.save(update_fields=["status","finished_at","summary"])
        if code in AUTHORIZATION_HELP and m.ProviderConnection.objects.filter(pk=row.connection_id,revision=row.connection_revision,status="connected").update(status="reauthorization_required",schedule_enabled=False,next_run_at=None,revision=F("revision")+1):
            request=SimpleNamespace(user=job.execution_user,principal={"actor":"user:"+str(job.execution_user_id)})
            cancel_collections(request,row.connection,"integration_authorization_required")
            audit(request,row.connection,"aws_authorization_failed:"+code)
        if row.connection.notify_on_failure:notify(row.connection,row,"AWS collection failed; review the connection")


def schedule_due(limit=10,workspace=None):
    count=0
    for row in m.ProviderConnection.objects.select_related("authorized_by","workspace").filter(schedule_enabled=True,status="connected",next_run_at__lte=timezone.now(),workspace__state="active",**({"workspace_id":workspace} if workspace else {})).order_by("next_run_at")[:limit]:
        from django.db import transaction
        with transaction.atomic():
            row=m.ProviderConnection.objects.select_for_update().get(pk=row.pk)
            if not row.next_run_at or row.next_run_at>timezone.now():continue
            try:
                membership=__import__('backend.workspaces',fromlist=['member']).member(row.authorized_by,row.workspace_id)
                if membership.role not in ("owner","admin"):raise PermissionError()
                request=SimpleNamespace(user=row.authorized_by,principal=dict(workspace=str(row.workspace_id),actor="user:"+str(row.authorized_by_id),role="reviewer"),headers={},request_id=uuid4())
                enqueue(request,membership,row);count+=1
            except (PermissionError,service.Missing,service.Conflict):
                row.schedule_enabled=False;row.next_run_at=None;row.save(update_fields=["schedule_enabled","next_run_at"])
    return count
