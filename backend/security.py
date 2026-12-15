"""MFA cryptography, session assurance, bounded quotas and safe security audit records."""
import base64
import hashlib
import hmac
import re
import struct
from datetime import timedelta
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import transaction, connection
from django.http import JsonResponse
from django.utils import timezone

from . import models, service


def device(user):
    query=models.MFADevice.objects.filter(user=user)
    return (query.select_for_update() if connection.in_atomic_block else query).first()


def encrypt(secret):
    try: return Fernet(settings.MFA_ENCRYPTION_KEY.encode()).encrypt(secret.encode()).decode()
    except (ValueError,TypeError,AttributeError) as exc: raise service.Conflict("MFA encryption is not configured.") from exc


def decrypt(value):
    try: return Fernet(settings.MFA_ENCRYPTION_KEY.encode()).decrypt(value.encode()).decode()
    except (InvalidToken,ValueError,TypeError,AttributeError,UnicodeError) as exc:
        raise service.Conflict("MFA encryption key is unavailable or incorrect.") from exc


def totp(secret,counter,digits=6,algorithm="sha1"):
    raw = base64.b32decode(secret,casefold=True)
    digest = hmac.new(raw,struct.pack(">Q",counter),getattr(hashlib,algorithm)).digest()
    offset = digest[-1]&15
    value = struct.unpack(">I",digest[offset:offset+4])[0]&0x7fffffff
    return str(value%(10**digits)).zfill(digits)


def match_counter(secret,code,last_counter=-1):
    if not isinstance(code,str) or not re.fullmatch(r"[0-9]{6}",code): return None
    current = int(timezone.now().timestamp())//30
    for counter in (current,current-1,current+1):
        if counter>last_counter and hmac.compare_digest(totp(secret,counter),code): return counter
    return None


def queue_audit(request,event,outcome="success",subject=None,workspace=None,metadata=None):
    if not hasattr(request,"security_events"): request.security_events=[]
    values = metadata or {}
    if set(values)-{"reason_code","status","factor","category","action"}:
        raise ValueError("Unapproved security audit metadata")
    try: wid = UUID(str(workspace)) if workspace else None
    except (ValueError,TypeError,AttributeError): wid=None
    actor = getattr(request,"security_actor_id",None)
    if actor is None and request.user.is_authenticated: actor=request.user.pk
    request.security_events.append(dict(actor_id=actor,subject_id=subject if subject is not None else actor,
        workspace_id=wid,event=event,outcome=outcome,request_id=getattr(request,"request_id",None),metadata=values))


def flush_audit(request):
    pending = getattr(request,"security_events",[])
    if pending:
        models.SecurityAuditEvent.objects.bulk_create([models.SecurityAuditEvent(**row) for row in pending])
        request.security_events=[]


def mark_recent(request,user):
    row = device(user)
    revision = row.revision if row else 0
    request.session["security_revision"] = revision
    request.session["recent_auth"] = dict(at=timezone.now().timestamp(),auth_hash=user.get_session_auth_hash(),revision=revision)


def recent(request):
    if not request.user.is_authenticated: return False
    value = request.session.get("recent_auth",{})
    row = device(request.user)
    try:
        age = timezone.now().timestamp()-value["at"]
        return (0<=age<settings.SECURITY_REAUTH_SECONDS and value["auth_hash"]==request.user.get_session_auth_hash()
            and value["revision"]==(row.revision if row else 0))
    except (KeyError,TypeError): return False


def sensitive_action(request):
    path = request.path_info.rstrip("/")
    if path.startswith('/v1/auth/signing-keys') or re.fullmatch(r'/v1/reports/[^/]+/(?:signatures|dpco-handoffs)(?:/.*)?',path): return 'audit_pack_signing'
    if request.method=="GET" and re.fullmatch(r"/v1/documents/[^/]+/versions/[0-9]+/export",path): return "document_final_export"
    if request.method=="GET" and re.fullmatch(r"/v1/workspaces/[^/]+/offboarding/exports/[^/]+/download",path):
        return "workspace_export_download"
    if request.method in ("GET","HEAD","OPTIONS"): return None
    if "email-invitations" in path: return "dpco_email_invitation"
    if path.startswith(("/v1/content-risk/","/v1/redacted-derivatives/")): return "content_risk_decision"
    if re.fullmatch(r'/v1/reports/[^/]+/auditor/[^/]+(?:/.*)?',path): return 'auditor_engagement_action'
    if re.fullmatch(r'/v1/auditor-tasks/[^/]+',path): return 'auditor_task_action'
    if path.startswith('/v1/cycle-preparations/') or re.fullmatch(r'/v1/audit-cycles/[^/]+/(?:setup|carry-forward|owner-assignment)-proposals',path): return 'cycle_preparation_review'
    if path.startswith("/v1/library/publications"): return "library_publication"
    if path.startswith("/v1/library/document-templates"): return "document_template_review"
    if path.startswith(("/v1/documents/","/v1/document-inputs/")) and path.endswith(("/approve","/return","/withdraw")): return "document_review"
    if re.fullmatch(r"/v1/compliance/requirements/[^/]+/lifecycle",path): return "control_lifecycle_decision"
    if ("/access-grants" in path or path.startswith("/v1/support-requests")):
        return "manage_delegated_access"
    if (re.fullmatch(r"/v1/workspaces/[^/]+/members/[^/]+",path)
            or re.fullmatch(r"/v1/workspaces/[^/]+/invitations",path)):
        return "manage_access"
    if path.startswith("/v1/workspaces/") and "/offboarding" in path: return "offboarding"
    if path=="/v1/retention/policy" or path.endswith("/release") and path.startswith("/v1/retention/"): return "retention_change"
    if path.endswith("/purge/jobs"): return "purge_content"
    if re.fullmatch(r"/v1/jobs/[^/]+/retry",path): return "retry_processing"
    if path.startswith("/v1/operations/controls/"): return "incident_control"
    if path.startswith("/v1/reports/") and ("download-grants" in path or path.endswith("/withdraw")): return "report_access"
    if path in ("/v1/auth/password/change","/v1/auth/deactivate"): return "account_security"
    return None


def guard(request):
    action = sensitive_action(request)
    if action and request.user.is_authenticated and settings.SECURITY_ENFORCE_REAUTH:
        if not recent(request):
            queue_audit(request,"reauthentication_required","denied",metadata=dict(action=action))
            raise PermissionError("Recent authentication required. POST /v1/auth/reauthenticate.")
        request.sensitive_action = action


@transaction.atomic
def consume_quota(key,limit,seconds):
    now=timezone.now()
    bucket,_=models.SecurityRateBucket.objects.get_or_create(key=service.digest(key.encode()),defaults=dict(started_at=now))
    if now-bucket.started_at>=timedelta(seconds=seconds):
        bucket.started_at,bucket.attempts=now,0
    retry=max(1,int(seconds-(now-bucket.started_at).total_seconds())+1)
    if bucket.attempts>=limit: return retry
    bucket.attempts+=1
    bucket.save()
    return None


def category(request):
    path=request.path_info.rstrip("/")
    if request.method=="GET" and re.fullmatch(r"/v1/documents/[^/]+/versions/[0-9]+/export",path): return "downloads"
    if request.method=="POST" and path.startswith("/v1/auth/"): return "auth"
    if request.method=="GET" and (path.endswith("/original") or path.endswith("/download")): return "downloads"
    if request.method not in ("POST","PUT"): return None
    if re.fullmatch(r'/v1/reports/[^/]+/auditor/[^/]+/deliverables(?:/[^/]+/content)?',path): return 'uploads'
    if path=="/v1/evidence-intakes" or re.fullmatch(r"/v1/evidence-intakes/[^/]+/items/[^/]+/(?:content|refresh)",path): return "uploads"
    if path=="" or re.fullmatch(r"/v1/assessments/[^/]+/(?:evidence(?:/jobs)?|collector-bundles(?:/preview)?)",path): return "uploads"
    if re.fullmatch(r"/v1/assessments/[^/]+/(?:runs(?:/jobs)?|analyst/(?:retrieval|runs(?:/jobs)?)|evaluate)",path) or path.endswith("/retest"): return "assessments"
    if path.endswith(("/export","/export/jobs","/offboarding/exports")): return "exports"
    return None


def quota_response(request,category_name,retry):
    request.quota_audited=True
    queue_audit(request,"rate_limit_exceeded","denied",metadata=dict(category=category_name,status=429))
    response=JsonResponse(dict(error="Too many requests.",retry_after_seconds=retry),status=429)
    response["Retry-After"]=str(retry)
    return response
