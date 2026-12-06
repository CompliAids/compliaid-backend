"""Authenticator enrolment, session-bound challenges, recovery codes and step-up auth."""
from datetime import timedelta
import base64
import hashlib
import hmac
import secrets
from urllib.parse import quote, urlencode

from django.contrib.auth import login, get_user_model
from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone

from . import accounts, models, security, service
from .accounts import account_api
from .views import document


def failure(request,event="mfa_verification",subject=None):
    security.queue_audit(request,event,"denied",subject=subject,metadata=dict(reason_code="invalid_proof"))
    return JsonResponse(dict(error="Invalid, expired or already-used authentication proof."),status=400)


def password_valid(request,body):
    value=body.get("password")
    return isinstance(value,str) and len(value)<=128 and request.user.check_password(value)


def establish(request,user):
    login(request,user)
    models.AccountSession.objects.get_or_create(user=user,session_key=request.session.session_key)
    security.mark_recent(request,user)


def rotate_session(request):
    old=request.session.session_key
    request.session.cycle_key()
    models.AccountSession.objects.filter(user=request.user,session_key=old).update(session_key=request.session.session_key)
    models.AccountSession.objects.get_or_create(user=request.user,session_key=request.session.session_key)
    security.mark_recent(request,request.user)


def codes(user,revision):
    models.MFARecoveryCode.objects.filter(user=user,used_at=None).update(used_at=timezone.now())
    result=[]
    for _ in range(10):
        raw=secrets.token_hex(16)
        models.MFARecoveryCode.objects.create(user=user,revision=revision,digest=hashlib.sha256(raw.encode()).hexdigest())
        result.append("-".join(raw[i:i+8] for i in range(0,len(raw),8)))
    return result


def verify(user,row,body):
    if set(body)&{"code","recovery_code"}=={"code","recovery_code"}: return None
    if "code" in body:
        counter=security.match_counter(security.decrypt(row.encrypted_secret),body["code"],row.last_counter)
        if counter is None: return None
        row.last_counter=counter; row.save(update_fields=["last_counter"])
        return "totp"
    raw=body.get("recovery_code")
    if not isinstance(raw,str) or len(raw)>40: return None
    raw=raw.replace("-","").lower()
    if len(raw)!=32 or any(c not in "0123456789abcdef" for c in raw): return None
    record=models.MFARecoveryCode.objects.select_for_update().filter(user=user,revision=row.revision,
        digest=hashlib.sha256(raw.encode()).hexdigest(),used_at=None).first()
    if not record: return None
    record.used_at=timezone.now(); record.save(update_fields=["used_at"])
    return "recovery_code"


@account_api("GET")
def status(request):
    row=security.device(request.user)
    return dict(enabled=bool(row and row.enabled),revision=row.revision if row else 0,
        enrolment_pending=bool(row and row.pending_secret and row.pending_until and row.pending_until>timezone.now()),
        recovery_codes_remaining=models.MFARecoveryCode.objects.filter(user=request.user,revision=row.revision,used_at=None).count() if row and row.enabled else 0,
        recently_authenticated=security.recent(request),reauth_valid_seconds=settings.SECURITY_REAUTH_SECONDS)


@account_api("POST")
def enrol(request):
    accounts.verified(request.user)
    body=document(request)
    if not password_valid(request,body): return failure(request,"mfa_enrolment")
    row,_=models.MFADevice.objects.get_or_create(user=request.user)
    if row.enabled: raise service.Conflict("MFA is already enabled.")
    secret=base64.b32encode(secrets.token_bytes(20)).decode()
    row.pending_secret=security.encrypt(secret); row.pending_until=timezone.now()+timedelta(minutes=10)
    row.save(update_fields=["pending_secret","pending_until"])
    security.queue_audit(request,"mfa_enrolment_started")
    uri="otpauth://totp/"+quote("Compliance:"+request.user.email,safe="")+"?"+urlencode(dict(secret=secret,issuer="Compliance",algorithm="SHA1",digits=6,period=30))
    return dict(secret=secret,provisioning_uri=uri,expires_at=row.pending_until,requires_confirmation=True)


@account_api("POST")
def confirm(request):
    accounts.verified(request.user)
    row=security.device(request.user)
    body=document(request)
    if not row or row.enabled or not row.pending_secret or not row.pending_until or row.pending_until<=timezone.now():
        return failure(request,"mfa_enrolment")
    counter=security.match_counter(security.decrypt(row.pending_secret),body.get("code"))
    if counter is None: return failure(request,"mfa_enrolment")
    row.enabled=True; row.revision+=1; row.last_counter=counter; row.enabled_at=timezone.now()
    row.encrypted_secret=row.pending_secret; row.pending_secret=""; row.pending_until=None; row.save()
    recovery=codes(request.user,row.revision)
    accounts.revoke_all(request.user)
    rotate_session(request)
    security.queue_audit(request,"mfa_enabled")
    return dict(enabled=True,recovery_codes=recovery,display_once=True)


@account_api("POST",public=True)
def challenge(request):
    pending=request.session.get("pending_mfa",{})
    body=document(request)
    try: valid=0<=timezone.now().timestamp()-pending["at"]<settings.SECURITY_MFA_WINDOW_SECONDS
    except (KeyError,TypeError): valid=False
    if not valid: return failure(request,"mfa_login")
    user=get_user_model().objects.filter(pk=pending.get("user_id"),is_active=True).first()
    row=security.device(user) if user else None
    if (not user or not row or not row.enabled or row.revision!=pending.get("revision")
            or not hmac.compare_digest(user.get_session_auth_hash(),pending.get("auth_hash",""))):
        return failure(request,"mfa_login",subject=user.pk if user else None)
    factor=verify(user,row,body)
    if not factor: return failure(request,"mfa_login",subject=user.pk)
    request.session.pop("pending_mfa",None)
    establish(request,user)
    security.queue_audit(request,"login_succeeded",subject=user.pk,metadata=dict(factor=factor))
    return accounts.user_data(user)


@account_api("POST")
def reauthenticate(request):
    body=document(request)
    if not password_valid(request,body): return failure(request,"reauthentication")
    row=security.device(request.user)
    factor=verify(request.user,row,body) if row and row.enabled else "password"
    if not factor: return failure(request,"reauthentication")
    rotate_session(request)
    security.queue_audit(request,"reauthenticated",metadata=dict(factor=factor))
    return dict(reauthenticated=True,valid_for_seconds=settings.SECURITY_REAUTH_SECONDS)


@account_api("POST")
def regenerate(request):
    body=document(request); row=security.device(request.user)
    if not row or not row.enabled or not password_valid(request,body): return failure(request,"recovery_codes_rotated")
    factor=verify(request.user,row,body)
    if not factor: return failure(request,"recovery_codes_rotated")
    recovery=codes(request.user,row.revision)
    rotate_session(request)
    security.queue_audit(request,"recovery_codes_rotated",metadata=dict(factor=factor))
    return dict(recovery_codes=recovery,display_once=True)


@account_api("POST")
def disable(request):
    body=document(request); row=security.device(request.user)
    if not row or not row.enabled or not password_valid(request,body): return failure(request,"mfa_disabled")
    factor=verify(request.user,row,body)
    if not factor: return failure(request,"mfa_disabled")
    row.enabled=False; row.revision+=1; row.encrypted_secret=""; row.pending_secret=""; row.pending_until=None; row.save()
    models.MFARecoveryCode.objects.filter(user=request.user,used_at=None).update(used_at=timezone.now())
    accounts.revoke_all(request.user)
    rotate_session(request)
    security.queue_audit(request,"mfa_disabled",metadata=dict(factor=factor))
    return dict(enabled=False)
