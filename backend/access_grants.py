"""Customer-issued partner engagements and independently approved support requests."""
from datetime import datetime, timedelta
from uuid import UUID

from django.contrib.auth import get_user_model
from django.db.models import F
from django.utils import timezone

from . import accounts, delegation, lifecycle, models, reporting, security, service, workspaces
from . import recovery_journal as journal
from .accounts import account_api
from .evidence import Invalid, string
from .views import document


def assurance(request):
    accounts.verified(request.user)
    row=security.device(request.user)
    if not row or not row.enabled or not security.recent(request):
        raise PermissionError("MFA and recent authentication are required for delegated access.")


def customer(request,wid,owner_only=False):
    row=workspaces.manager(request.user,wid)
    if delegation.current(): raise PermissionError("Use native customer authority to manage access grants.")
    if owner_only and row.role!="owner": raise PermissionError("A customer workspace owner must approve support access.")
    return row


def scope(body,wid):
    raw=body.get("scope")
    if isinstance(raw,dict) and set(raw)=={"workspace"} and raw["workspace"] is True: return {"workspace":True}
    if not isinstance(raw,dict) or set(raw)!={"assessment_ids"}: raise Invalid("Use scope.workspace=true or scope.assessment_ids.")
    ids=raw["assessment_ids"]
    if (not isinstance(ids,list) or not 1<=len(ids)<=100 or any(not isinstance(i,str) or not i or len(i)>100 for i in ids)
            or len(set(ids))!=len(ids)): raise Invalid("Choose 1..100 unique assessment IDs.")
    if models.Assessment.objects.filter(workspace=str(wid),pk__in=ids).count()!=len(ids): raise service.Missing("Assessment unavailable")
    return dict(assessment_ids=sorted(ids))


def permission_list(body,kind):
    raw=body.get("permissions")
    allowed=delegation.READ_ONLY if kind=="support" else delegation.PERMISSIONS
    if not isinstance(raw,list) or not raw or any(not isinstance(p,str) or p not in allowed for p in raw) or len(set(raw))!=len(raw):
        raise Invalid("Choose unique supported permissions; support access is read-only.")
    return sorted(raw)


def stamp(raw):
    if not isinstance(raw,str) or len(raw)>100: raise Invalid("Use offset-aware ISO timestamps.")
    try: value=datetime.fromisoformat(raw.replace("Z","+00:00"))
    except ValueError as exc: raise Invalid("Use offset-aware ISO timestamps.") from exc
    if value.tzinfo is None or value.utcoffset() is None: raise Invalid("Timestamp must include an offset.")
    return value


def period(body,kind):
    now=timezone.now(); starts=stamp(body["starts_at"]) if "starts_at" in body else now
    expires=stamp(body.get("expires_at"))
    maximum=timedelta(hours=24) if kind=="support" else timedelta(days=90)
    if not starts<expires or expires<=now or expires>now+maximum or starts<now-timedelta(minutes=5):
        raise Invalid("Use a future expiry within 24 hours for support or 90 days for partners, and a current/future start.")
    return starts,expires


def summary(row):
    now=timezone.now()
    return dict(id=str(row.pk),workspace_id=str(row.workspace_id),kind=row.kind,grantee_user_id=row.grantee_id,
        status=row.status,revision=row.revision,permissions=row.permissions,scope=row.scope,starts_at=row.starts_at,
        expires_at=row.expires_at,reason=row.reason,reference=row.reference,created_by_user_id=row.created_by_id,
        approved_by_user_id=row.approved_by_id,accepted_at=row.accepted_at,revoked_at=row.revoked_at,created_at=row.created_at,
        currently_in_period=row.starts_at<=now<row.expires_at,
        active=row.status=="active" and not row.revoked_at and row.starts_at<=now<row.expires_at and row.workspace.state=="active")


def history_event(row,action,actor,reason,request=None):
    models.AccessGrantEvent.objects.create(grant=row,revision=row.revision,action=action,actor=actor,reason=reason,
        request_id=getattr(request,"request_id",None))
    models.AccessEvent.objects.create(workspace=str(row.workspace_id),actor="user:"+str(actor.pk) if actor else "system",
        resource="access-grants/"+str(row.pk),operation=action)
    if request:
        security.queue_audit(request,"access_grant_"+action,subject=row.grantee_id,workspace=row.workspace_id,metadata=dict(action=action))


def fence(row):
    from . import jobs
    now=timezone.now()
    pending=models.BackgroundJob.objects.filter(access_grant=row,status__in=jobs.ACTIVE)
    eids=list(pending.exclude(evidence=None).values_list("evidence_id",flat=True))
    models.JobAttempt.objects.filter(job__in=pending,outcome="running").update(outcome="cancelled",error_code="access_revoked",finished_at=now)
    count=pending.update(status="cancelled",retryable=False,error_code="access_revoked",lease_token=None,lease_until=None,finished_at=now,updated_at=now)
    models.Evidence.objects.filter(pk__in=eids).exclude(status__in=service.PROCESSED|{"purging","purged"}).update(status="processing_cancelled",issue="Delegated access revoked")
    models.PrivateBlob.objects.filter(pk__in=models.Evidence.objects.filter(pk__in=eids).values("blob_id"),state="scanning").update(
        state="quarantined",scan_token=None,scan_revision=F("scan_revision")+1)
    return count


def revoke(row,actor,reason,request=None):
    if row.status in ("revoked","rejected"): return
    row.status,row.revoked_at,row.revision="revoked",timezone.now(),row.revision+1
    row.save(update_fields=["status","revoked_at","revision"])
    fence(row)
    history_event(row,"revoked",actor,reason,request)
    journal.record("access_grant_revoked",dict(id=str(row.pk),workspace_id=str(row.workspace_id),revision=row.revision))


def revoke_workspace(workspace,actor=None,user=None,reason="Workspace shutdown"):
    rows=models.AccessGrant.objects.select_related("workspace").filter(workspace=workspace,status__in=("active","offered","requested"))
    if user is not None: rows=rows.filter(grantee=user)
    count=0
    for row in rows:
        revoke(row,actor,reason); count+=1
    return count


@account_api("GET","POST")
def partners(request,wid):
    member=customer(request,wid)
    if request.method=="GET":
        return dict(grants=[summary(r) for r in models.AccessGrant.objects.select_related("workspace").filter(workspace_id=wid).order_by("-created_at")[:100]])
    lifecycle.active(member.workspace)
    body=document(request)
    if set(body)-{"grantee_user_id","permissions","scope","starts_at","expires_at","reason","reference"}: raise Invalid("Unsupported grant field.")
    uid=body.get("grantee_user_id")
    if type(uid) is not int: raise Invalid("grantee_user_id must be an account ID.")
    target=get_user_model().objects.filter(pk=uid,is_active=True,accountprofile__email_verified=True).first()
    if not target: raise service.Missing("Verified partner account unavailable")
    if target.accountprofile.account_type=="external_dpco":
        raise Invalid("Invite standalone DPCO accounts through the report handoff workflow.")
    if target.is_staff or target.is_superuser: raise Invalid("Platform staff must use the customer-approved support request flow.")
    if target.pk==request.user.pk: raise Invalid("Create partner engagements for a different account.")
    starts,expires=period(body,"partner")
    row=models.AccessGrant.objects.create(workspace=member.workspace,grantee=target,kind="partner",status="offered",
        permissions=permission_list(body,"partner"),scope=scope(body,wid),starts_at=starts,expires_at=expires,
        reason=string(body.get("reason"),"engagement reason",4000),reference=string(body.get("reference","Engagement"),"reference",200),
        created_by=request.user,approved_by=request.user)
    history_event(row,"offered",request.user,row.reason,request)
    return summary(row)


@account_api("GET")
def mine(request):
    accounts.verified(request.user)
    from .engagement_context import discovery
    rows=models.AccessGrant.objects.select_related("workspace", "signing_handoff").filter(grantee=request.user)
    if request.user.accountprofile.account_type=='external_dpco': rows=rows.filter(signing_handoff__isnull=False)
    return dict(grants=[discovery(r) for r in rows.order_by("-created_at")[:100]])


@account_api("GET")
def own_detail(request,gid):
    accounts.verified(request.user)
    row=models.AccessGrant.objects.select_related("workspace", "signing_handoff").filter(pk=gid,grantee=request.user).first()
    if not row: raise service.Missing("Access grant unavailable")
    if request.user.accountprofile.account_type=='external_dpco' and not models.DPCOHandoff.objects.filter(grant=row).exists():
        raise service.Missing("Access grant unavailable")
    from .engagement_context import discovery
    return dict(**discovery(row),history=list(row.history.order_by("revision").values("revision","action","actor_id","reason","request_id","created_at")))


@account_api("GET","POST")
def support_requests(request):
    assurance(request)
    if not (request.user.is_staff or request.user.is_superuser): raise PermissionError("Support staff account required.")
    if request.method=="GET":
        return dict(requests=[summary(r) for r in models.AccessGrant.objects.select_related("workspace").filter(grantee=request.user,kind="support").order_by("-created_at")[:100]])
    body=document(request)
    if set(body)-{"workspace_id","permissions","scope","starts_at","expires_at","reason","reference"}: raise Invalid("Unsupported request field.")
    try: wid=UUID(body.get("workspace_id",""))
    except (ValueError,TypeError,AttributeError) as exc: raise Invalid("workspace_id must be a UUID.") from exc
    workspace=models.Workspace.objects.filter(pk=wid,state="active").first()
    if not workspace: raise service.Missing("Workspace unavailable")
    starts,expires=period(body,"support")
    row=models.AccessGrant.objects.create(workspace=workspace,grantee=request.user,kind="support",status="requested",
        permissions=permission_list(body,"support"),scope=scope(body,wid),starts_at=starts,expires_at=expires,
        reason=string(body.get("reason"),"support reason",4000),reference=string(body.get("reference"),"ticket reference",200),created_by=request.user)
    history_event(row,"requested",request.user,row.reason,request)
    return summary(row)


@account_api("GET")
def detail(request,wid,gid):
    customer(request,wid)
    row=models.AccessGrant.objects.select_related("workspace").filter(pk=gid,workspace_id=wid).first()
    if not row: raise service.Missing("Access grant unavailable")
    return dict(**summary(row),history=list(row.history.order_by("revision").values("revision","action","actor_id","reason","request_id","created_at")))


@account_api("POST")
def accept(request,gid):
    assurance(request)
    if request.user.is_staff or request.user.is_superuser: raise PermissionError("Platform staff must use approved support access.")
    row=models.AccessGrant.objects.select_related("workspace").filter(pk=gid,grantee=request.user,kind="partner").first()
    if not row: raise service.Missing("Partner engagement unavailable")
    if request.user.accountprofile.account_type=='external_dpco' and not models.DPCOHandoff.objects.filter(grant=row).exists():
        raise PermissionError("Standalone DPCO access requires a report engagement invitation.")
    body=document(request)
    if set(body)!={"base_revision"} or type(body["base_revision"]) is not int or body["base_revision"]!=row.revision:
        raise service.Conflict("Accept the current engagement revision.")
    lifecycle.active(row.workspace)
    if row.status!="offered" or row.expires_at<=timezone.now(): raise service.Conflict("Engagement is not available for acceptance.")
    # The customer approval remains valid only while its issuer retains customer authority.
    if not models.Membership.objects.filter(workspace=row.workspace,user=row.approved_by,active=True,role__in=("owner","admin"),user__is_active=True).exists():
        raise service.Conflict("The engagement issuer no longer has customer authority.")
    from .signatures import validate_handoff
    validate_handoff(row)
    row.status,row.accepted_at,row.revision="active",timezone.now(),row.revision+1; row.save()
    history_event(row,"accepted",request.user,"Partner accepted the offered scope",request)
    return summary(row)


@account_api("POST")
def decide(request,wid,gid,action):
    member=customer(request,wid,owner_only=action=="approve")
    row=models.AccessGrant.objects.select_related("workspace").filter(pk=gid,workspace_id=wid).first()
    if not row: raise service.Missing("Access grant unavailable")
    body=document(request)
    if set(body)!={"base_revision","reason"} or type(body["base_revision"]) is not int or body["base_revision"]!=row.revision:
        raise service.Conflict("Submit the current grant base_revision and a reason.")
    reason=string(body["reason"],"decision reason",4000)
    if action=="revoke": revoke(row,request.user,reason,request)
    elif action=="approve":
        assurance(request)
        lifecycle.active(member.workspace)
        if row.grantee_id==request.user.pk: raise PermissionError("Support staff cannot approve their own access.")
        if row.kind!="support" or row.status!="requested" or row.expires_at<=timezone.now(): raise service.Conflict("Support request is no longer approvable.")
        if not row.grantee.is_active or not (row.grantee.is_staff or row.grantee.is_superuser): raise service.Conflict("Requester is no longer active support staff.")
        row.status,row.approved_by,row.accepted_at,row.revision="active",request.user,timezone.now(),row.revision+1
        row.save(); history_event(row,"approved",request.user,reason,request)
    else:
        if row.status not in ("requested","offered"): raise service.Conflict("Only pending access can be rejected.")
        row.status,row.revision="rejected",row.revision+1; row.save()
        history_event(row,"rejected",request.user,reason,request)
    return summary(row)


@account_api("GET")
def audit(request,wid):
    customer(request,wid)
    rows=models.DelegatedAccessEvent.objects.filter(grant__workspace_id=wid).order_by("-created_at","-pk")
    try: limit,offset=int(request.GET.get("limit",100)),int(request.GET.get("offset",0))
    except ValueError as exc: raise Invalid("limit and offset must be integers.") from exc
    if not 1<=limit<=200 or not 0<=offset<=1000000: raise Invalid("Use limit 1..200 and offset 0..1000000.")
    return dict(count=rows.count(),limit=limit,offset=offset,events=list(rows.values("id","grant_id","actor_id","request_id","route","method","permission","status_code","job_id","assessment_id","resource_type","resource_id","created_at")[offset:offset+limit]))
