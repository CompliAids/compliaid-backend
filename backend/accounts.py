"""JSON account APIs using Django password hashing, sessions and CSRF protection."""
from datetime import timedelta
from functools import wraps
import logging
import secrets

from django import forms
from django.conf import settings
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.password_validation import validate_password
from django.contrib.sessions.models import Session
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from django.views.decorators.csrf import csrf_protect

from . import models, service
from .evidence import Invalid, string
from .proxy import client_ip
from .views import api, document

User = get_user_model()
REGISTRATION_MESSAGE = "If registration can proceed, an email with next steps will be sent."


def csrf_failure(request, reason=""):
    return JsonResponse({"error":"CSRF check failed. GET /v1/auth/csrf and send the cookie and X-CSRFToken header."},status=403)


def account_api(*methods, public=False):
    def decorate(view):
        @wraps(view)
        def authorised(request, *args, **kwargs):
            if not public and not request.user.is_authenticated:
                return JsonResponse({"error":"Login required"},status=401)
            return view(request,*args,**kwargs)
        return csrf_protect(api(*methods)(authorised))
    return decorate


def email(value):
    try:
        return forms.EmailField(max_length=150).clean(value).casefold()
    except ValidationError as exc:
        raise Invalid("Enter a valid email address of at most 150 characters.") from exc


def password(value, user):
    secret(value)
    try:
        validate_password(value,user)
    except ValidationError as exc:
        raise Invalid(" ".join(exc.messages)) from exc
    return value


def secret(value, label="password"):
    string(value,label,128)
    return value


def user_data(user):
    profile,_ = models.AccountProfile.objects.get_or_create(user=user)
    return dict(id=user.pk,email=user.email,name=user.first_name,email_verified=profile.email_verified,account_type=profile.account_type)


def organisation_account(user, lock=False):
    profiles=models.AccountProfile.objects.filter(user=user)
    if lock:
        profiles=profiles.select_for_update()
    profile=profiles.first()
    if profile and profile.account_type=="external_dpco":
        raise PermissionError("Standalone DPCO accounts cannot join or administer company workspaces. Use an external engagement invitation.")


def verified(user):
    if not models.AccountProfile.objects.filter(user=user,email_verified=True).exists():
        raise PermissionError("Verify your email before managing workspaces.")


def throttled(key, limit=5):
    now=timezone.now()
    bucket,_=models.AuthThrottle.objects.get_or_create(key=service.digest(key.encode()),defaults={"started_at":now})
    if now-bucket.started_at >= timedelta(minutes=15):
        bucket.attempts,bucket.started_at=0,now
    if bucket.attempts>=limit:
        return True
    bucket.attempts+=1
    bucket.save()
    return False


def registration_email(subject, body, address):
    """Mail delivery must not turn a generic signup response into an existence oracle."""
    try:
        if send_mail(subject,body,None,[address]):
            return
    except Exception:
        pass
    # Do not log the address, body, code, password or SMTP exception text.
    logging.getLogger("compliance.operations").warning('{"event":"registration_email_delivery_failed"}')


def action_email(user, purpose, registration=False):
    secret=secrets.token_urlsafe(36)
    models.AccountAction.objects.filter(user=user,purpose=purpose,used_at=None).update(used_at=timezone.now())
    models.AccountAction.objects.create(digest=service.digest(secret.encode()),user=user,purpose=purpose,
        auth_hash=user.get_session_auth_hash(),expires_at=timezone.now()+timedelta(hours=1))
    subject="Verify your email" if purpose=="verify" else "Reset your password"
    body=f"Use this single-use code with the {purpose} API. It expires in one hour.\n\n{secret}"
    if registration:
        transaction.on_commit(lambda: registration_email(subject,body,user.email))
    else:
        transaction.on_commit(lambda: send_mail(subject,body,None,[user.email]))


def consume(raw, purpose):
    digest=service.digest(string(raw,"code",200).encode())
    action=models.AccountAction.objects.select_related("user").filter(digest=digest,purpose=purpose,used_at=None).first()
    if (not action or action.expires_at<=timezone.now() or not action.user.is_active
            or action.auth_hash!=action.user.get_session_auth_hash()):
        raise Invalid("Invalid or expired code.")
    action.used_at=timezone.now()
    action.save(update_fields=["used_at"])
    return action.user


@account_api("GET",public=True)
def csrf(request):
    return {"csrfToken":get_token(request)}


@account_api("POST",public=True)
def signup(request, account_type="organisation"):
    body=document(request)
    address=email(body.get("email"))
    if throttled("signup:"+client_ip(request),20):
        return JsonResponse({"error":"Too many attempts. Try again in 15 minutes."},status=429)
    # Validate and hash the same supplied data before checking for an existing user.
    # get_or_create also keeps concurrent duplicate registrations on the generic path.
    candidate=User(username=address,email=address,first_name=string(body.get("name"),"name",150))
    candidate.set_password(password(body.get("password"),candidate))
    user,created=User.objects.get_or_create(username=address,defaults=dict(email=address,
        first_name=candidate.first_name,password=candidate.password))
    if created:
        models.AccountProfile.objects.create(user=user,account_type=account_type)
    if not throttled("signup-email:"+address,3):
        if created:
            action_email(user,"verify",registration=True)
        else:
            # Do not rotate verification/reset codes, replace credentials or reactivate accounts.
            body=("An account registration was requested for this email address. If you already have an account, "
                  "sign in or use password reset. To request another verification code, sign in and use resend verification. "
                  "If you did not request this, you can ignore this message.")
            transaction.on_commit(lambda: registration_email("Account registration request",body,address))
    return {"message":REGISTRATION_MESSAGE}


@account_api("POST",public=True)
def signin(request):
    body=document(request)
    address=email(body.get("email"))
    key="login-pair:"+service.canonical([address,client_ip(request)])
    user=authenticate(request,username=address,password=secret(body.get("password")))
    if user is None:
        # No global email lock: remote attackers cannot deny the legitimate user's login.
        # Verify credentials first, so a saturated pair cannot reject a correct password.
        # Network request quotas and account-bound MFA proof quotas remain separate gates.
        if throttled(key):
            return JsonResponse({"error":"Too many attempts. Try again in 15 minutes."},status=429)
        from . import security
        security.queue_audit(request,"login_failed","denied",subject=User.objects.filter(username=address).values_list("pk",flat=True).first(),metadata=dict(reason_code="invalid_credentials"))
        return JsonResponse({"error":"Invalid email or password."},status=401)
    models.AuthThrottle.objects.filter(key=service.digest(key.encode())).delete()
    from . import security, mfa
    row=security.device(user)
    if row and row.enabled:
        if request.user.is_authenticated: logout(request)
        request.session.cycle_key()
        request.session["pending_mfa"]=dict(user_id=user.pk,revision=row.revision,auth_hash=user.get_session_auth_hash(),at=timezone.now().timestamp())
        security.queue_audit(request,"login_second_factor_required",subject=user.pk)
        return dict(mfa_required=True,challenge_expires_seconds=settings.SECURITY_MFA_WINDOW_SECONDS)
    mfa.establish(request,user)
    security.queue_audit(request,"login_succeeded",subject=user.pk,metadata=dict(factor="password"))
    return user_data(user)


@account_api("POST")
def enrol_dpco(request):
    """Explicitly classify an invited legacy identity; never convert a company member."""
    verified(request.user)
    from . import security
    if not security.recent(request):
        raise PermissionError("Recent authentication required.")
    body=document(request)
    if set(body)!={"accepted"} or body["accepted"] is not True:
        raise Invalid("Explicitly accept standalone DPCO registration.")
    profile=models.AccountProfile.objects.select_for_update().get(user=request.user)
    if request.user.is_staff or request.user.is_superuser or models.Membership.objects.filter(user=request.user).exists():
        raise PermissionError("Use a separate DPCO account. Company memberships cannot be converted.")
    invited=(models.DPCOEmailInvitation.objects.filter(email=request.user.email.casefold(),status="offered",expires_at__gt=timezone.now()).exists()
             or models.DPCOHandoff.objects.filter(grant__grantee=request.user).exists())
    if not invited:
        raise PermissionError("An external DPCO invitation is required to enrol an existing account.")
    profile.account_type="external_dpco";profile.save(update_fields=["account_type"])
    security.queue_audit(request,"standalone_dpco_enrolled")
    return user_data(request.user)


@account_api("GET")
def me(request):
    return user_data(request.user)


@account_api("POST")
def signout(request):
    from . import security
    security.queue_audit(request,"logged_out")
    models.AccountSession.objects.filter(user=request.user,session_key=request.session.session_key).delete()
    logout(request)
    return {"logged_out":True}


@account_api("POST",public=True)
def verify_email(request):
    user=consume(document(request).get("code"),"verify")
    models.AccountProfile.objects.filter(user=user).update(email_verified=True)
    return {"email_verified":True}


@account_api("POST")
def resend_verification(request):
    if not throttled("verify:"+str(request.user.pk),3):
        if not user_data(request.user)["email_verified"]:
            action_email(request.user,"verify")
    return {"message":"If verification is needed, an email will be sent."}


@account_api("POST",public=True)
def reset_request(request):
    address=email(document(request).get("email"))
    if not throttled("reset:"+address,3):
        user=User.objects.filter(username=address,is_active=True).first()
        if user:
            action_email(user,"reset")
    return {"message":"If that account exists, a reset email will be sent."}


@account_api("POST",public=True)
def reset_confirm(request):
    body=document(request)
    user=consume(body.get("code"),"reset")
    user.set_password(password(body.get("password"),user))
    user.save(update_fields=["password"])
    revoke_all(user)
    from . import security
    security.queue_audit(request,"password_reset",subject=user.pk)
    return {"password_changed":True,"message":"Login again with the new password."}


@account_api("POST")
def change_password(request):
    body=document(request)
    if not request.user.check_password(secret(body.get("current_password"),"current password")):
        raise Invalid("Current password is incorrect.")
    request.user.set_password(password(body.get("password"),request.user))
    request.user.save(update_fields=["password"])
    revoke_all(request.user)
    from . import security
    security.queue_audit(request,"password_changed")
    logout(request)
    return {"password_changed":True,"message":"Login again with the new password."}


def revoke_all(user):
    keys=models.AccountSession.objects.filter(user=user).values_list("session_key",flat=True)
    Session.objects.filter(session_key__in=keys).delete()
    models.AccountSession.objects.filter(user=user).delete()


@account_api("GET")
def sessions(request):
    rows=models.AccountSession.objects.filter(user=request.user,
        session_key__in=Session.objects.filter(expire_date__gt=timezone.now()).values("session_key")).order_by("created_at")
    return [dict(id=str(row.pk),created_at=row.created_at,current=row.session_key==request.session.session_key) for row in rows]


@account_api("DELETE")
def revoke_session(request,sid):
    row=models.AccountSession.objects.filter(user=request.user,pk=sid).first()
    if not row:
        raise service.Missing("Session unavailable")
    Session.objects.filter(session_key=row.session_key).delete()
    if row.session_key==request.session.session_key:
        logout(request)
    row.delete()
    return {"revoked":True}


@account_api("POST")
def signout_all(request):
    from . import security
    security.queue_audit(request,"all_sessions_revoked")
    revoke_all(request.user)
    logout(request)
    return {"logged_out":True}


@account_api("POST")
def deactivate(request):
    if not request.user.check_password(secret(document(request).get("password"))):
        raise Invalid("Current password is incorrect.")
    memberships=list(models.Membership.objects.filter(user=request.user,active=True))
    for row in memberships:
        if row.role=="owner" and models.Membership.objects.filter(
                workspace=row.workspace,role="owner",active=True,user__is_active=True).count()<=1:
            raise service.Conflict("Assign another active owner before deactivating this account.")
    for row in memberships:
        models.AccessEvent.objects.create(workspace=str(row.workspace_id),actor="user:"+str(request.user.pk),
                                          resource=str(row.workspace_id),operation="account_deactivated")
    models.Membership.objects.filter(user=request.user).update(active=False)
    request.user.is_active=False
    request.user.save(update_fields=["is_active"])
    from . import security
    security.queue_audit(request,"account_deactivated")
    revoke_all(request.user)
    logout(request)
    return {"deactivated":True}
