"""Workspace memberships, explicit roles and email-bound invitations."""
from datetime import timedelta
import secrets

from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from . import accounts, models, service
from .accounts import account_api
from .views import document
from .evidence import Invalid, string
from . import lifecycle

ROLES = {r for r,_ in models.WORKSPACE_ROLES}


def member(user,wid):
    accounts.verified(user)
    from .delegation import member as delegated_member
    delegated=delegated_member(user,wid)
    if delegated is not None: return delegated
    accounts.organisation_account(user)
    row=models.Membership.objects.select_related("workspace","user").filter(
        workspace_id=wid,user=user,active=True).first()
    if row is None:
        raise service.Missing("Workspace unavailable")
    return row


def manager(user,wid):
    row=member(user,wid)
    if row.role not in ("owner","admin"):
        raise PermissionError("Workspace owner or administrator required.")
    return row


def audit(user,wid,action):
    models.AccessEvent.objects.create(workspace=str(wid),actor="user:"+str(user.pk),resource=str(wid),operation=action)


def member_data(row):
    return {"user_id":row.user_id,"email":row.user.email,"role":row.role,"active":row.active,
            "can_review_applicability":row.can_review_applicability}


@account_api("GET","POST")
def collection(request):
    accounts.verified(request.user)
    accounts.organisation_account(request.user,lock=request.method=="POST")
    if request.method=="GET":
        return [dict(id=str(m.workspace_id),name=m.workspace.name,role=m.role,state=m.workspace.state,lifecycle_revision=m.workspace.lifecycle_revision)
                for m in models.Membership.objects.select_related("workspace").filter(user=request.user,active=True).order_by("id")]
    name=string(document(request).get("name"),"workspace name",200)
    workspace=models.Workspace.objects.create(name=name,created_by=request.user)
    models.Membership.objects.create(workspace=workspace,user=request.user,role="owner")
    audit(request.user,workspace.pk,"workspace_created")
    return {"id":str(workspace.pk),"name":name,"role":"owner"}


@account_api("GET")
def detail(request,wid):
    row=member(request.user,wid)
    return {"id":str(wid),"name":row.workspace.name,"role":row.role,"state":row.workspace.state,
            "lifecycle_revision":row.workspace.lifecycle_revision}


@account_api("GET")
def members(request,wid):
    member(request.user,wid)
    return [member_data(m) for m in models.Membership.objects.select_related("user").filter(workspace_id=wid).order_by("id")]


@account_api("PATCH")
def update_member(request,wid,uid):
    actor=manager(request.user,wid)
    body=document(request)
    if actor.workspace.state != "active" and (set(body)!={"active"} or body.get("active") is not False):
        raise service.Conflict("Only access revocation is allowed while closing or closed.")
    if not body or set(body)-{"role","active","can_review_applicability"}:
        raise Invalid("Provide role, active and/or can_review_applicability.")
    target=models.Membership.objects.select_related("user").filter(workspace_id=wid,user_id=uid).first()
    if target is None:
        raise service.Missing("Member unavailable")
    role=body.get("role",target.role)
    active=body.get("active",target.active)
    if not isinstance(role,str) or role not in ROLES or type(active) is not bool:
        raise Invalid("Invalid role or active value.")
    permission=body.get("can_review_applicability",target.can_review_applicability)
    if type(permission) is not bool:
        raise Invalid("can_review_applicability must be true or false.")
    if "can_review_applicability" in body and actor.role!="owner":
        raise PermissionError("Only an owner can authorise applicability reviewers.")
    if permission and role not in ("owner","admin","reviewer"):
        if "can_review_applicability" in body:
            raise Invalid("Applicability reviewers need an owner, admin or reviewer role.")
        permission=False
    if (target.role=="owner" or role=="owner") and actor.role!="owner":
        raise PermissionError("Only an owner can change workspace ownership.")
    if target.role=="owner" and target.active and (role!="owner" or not active):
        if models.Membership.objects.filter(workspace_id=wid,role="owner",active=True,user__is_active=True).count()<=1:
            raise service.Conflict("Keep at least one active workspace owner.")
    if active and not target.user.is_active:
        raise Invalid("Cannot enable an inactive account.")
    if active:
        accounts.organisation_account(target.user,lock=True)
    target.role,target.active=role,active
    target.can_review_applicability=permission
    target.save(update_fields=["role","active","can_review_applicability"])
    if not active:
        from .access_grants import revoke_workspace
        revoke_workspace(actor.workspace,request.user,user=target.user,reason="Customer membership revoked")
    audit(request.user,wid,"membership_updated")
    return member_data(target)


def invitation_data(row):
    return dict(id=str(row.pk),email=row.email,role=row.role,expires_at=row.expires_at,
                accepted_at=row.accepted_at,revoked_at=row.revoked_at)


@account_api("GET","POST")
def invitations(request,wid):
    actor=manager(request.user,wid)
    if request.method=="GET":
        return [invitation_data(i) for i in models.WorkspaceInvitation.objects.filter(workspace_id=wid).order_by("expires_at")]
    lifecycle.active(actor.workspace)
    body=document(request)
    role=body.get("role","contributor")
    if not isinstance(role,str) or role not in ("admin","reviewer","contributor","viewer"):
        raise Invalid("Invite an admin, reviewer, contributor or viewer. Owners are assigned to existing members.")
    address=accounts.email(body.get("email"))
    if models.Membership.objects.filter(workspace_id=wid,user__username=address,active=True).exists():
        raise service.Conflict("This account is already an active member.")
    models.WorkspaceInvitation.objects.filter(workspace_id=wid,email=address,accepted_at=None,revoked_at=None).update(revoked_at=timezone.now())
    code=secrets.token_urlsafe(36)
    row=models.WorkspaceInvitation.objects.create(workspace_id=wid,email=address,role=role,
        invited_by=request.user,digest=service.digest(code.encode()),expires_at=timezone.now()+timedelta(days=7))
    transaction.on_commit(lambda: send_mail("Workspace invitation",
        f"You were invited to {actor.workspace.name} as {role}. Use this code with POST /v1/workspace-invitations/accept within 7 days.\n\n{code}",
        None,[address]))
    audit(request.user,wid,"invitation_created")
    return invitation_data(row)


@account_api("DELETE")
def revoke_invitation(request,wid,iid):
    manager(request.user,wid)
    row=models.WorkspaceInvitation.objects.filter(workspace_id=wid,pk=iid).first()
    if row is None:
        raise service.Missing("Invitation unavailable")
    if row.accepted_at:
        raise service.Conflict("Revoke the accepted member's access through membership settings.")
    if row.revoked_at is None:
        row.revoked_at=timezone.now()
        row.save(update_fields=["revoked_at"])
        audit(request.user,wid,"invitation_revoked")
    return invitation_data(row)


@account_api("POST")
def accept(request):
    accounts.verified(request.user)
    accounts.organisation_account(request.user,lock=True)
    code=string(document(request).get("code"),"invitation code",200)
    row=models.WorkspaceInvitation.objects.filter(digest=service.digest(code.encode())).first()
    if not row or row.accepted_at or row.revoked_at or row.expires_at<=timezone.now():
        raise Invalid("Invalid or expired invitation.")
    lifecycle.active(row.workspace)
    if row.email!=request.user.email.casefold():
        raise PermissionError("This invitation belongs to a different verified email.")
    inviter=models.Membership.objects.filter(workspace=row.workspace,user=row.invited_by,active=True,
        role__in=["owner","admin"],user__is_active=True).exists()
    if not inviter:
        raise service.Conflict("The inviter no longer has permission. Request a new invitation.")
    membership=models.Membership.objects.filter(workspace=row.workspace,user=request.user).first()
    if membership and membership.active:
        raise service.Conflict("You are already a member.")
    if membership:
        membership.role,membership.active=row.role,True
        membership.can_review_applicability=False
        membership.save(update_fields=["role","active","can_review_applicability"])
    else:
        membership=models.Membership.objects.create(workspace=row.workspace,user=request.user,role=row.role)
    row.accepted_at=timezone.now()
    row.save(update_fields=["accepted_at"])
    audit(request.user,row.workspace_id,"invitation_accepted")
    return {"workspace_id":str(row.workspace_id),**member_data(membership)}


@account_api("GET")
def history(request,wid):
    manager(request.user,wid)
    return list(models.AccessEvent.objects.filter(workspace=str(wid)).order_by("id").values(
        "actor","resource","operation","created"))
