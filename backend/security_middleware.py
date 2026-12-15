"""Session MFA assurance and persisted quotas run before workspace mutations begin."""
from django.conf import settings
from django.contrib.auth import logout
from django.db import transaction
from django.http import JsonResponse

from . import models, security
from .proxy import client_ip


class SecurityMiddleware:
    def __init__(self,get_response): self.get_response=get_response

    def __call__(self,request):
        health=request.path_info.rstrip("/") in ("/health/live","/health/ready")
        request.security_actor_id=request.user.pk if not health and request.user.is_authenticated else None
        response=self.preflight(request)
        if response is None: response=self.get_response(request)
        if response.status_code==429 and not getattr(request,"quota_audited",False):
            security.queue_audit(request,"rate_limit_exceeded","denied",metadata=dict(status=429))
        if response.status_code==429: response.setdefault("Retry-After","900")
        if getattr(request,"sensitive_action",None) and not getattr(request,"sensitive_audited",False):
            security.queue_audit(request,"sensitive_action","success" if response.status_code<400 else "denied",
                workspace=self.workspace(request),metadata=dict(action=request.sensitive_action,status=response.status_code))
        # Denials/exceptions survive the view's rollback. Successful mutations flush in api().
        if getattr(request,"security_events",None):
            with transaction.atomic(): security.flush_audit(request)
        response["X-Content-Type-Options"]="nosniff"
        response["X-Frame-Options"]="DENY"
        response["Referrer-Policy"]="same-origin"
        response.setdefault("Cache-Control","private, no-store")
        return response

    @staticmethod
    def workspace(request):
        value=getattr(request,"principal",{}).get("workspace")
        if value: return value
        match=getattr(request,"resolver_match",None)
        return match.kwargs.get("wid") if match else None

    def preflight(self,request):
        path=request.path_info.rstrip("/")
        if path in ("/health/live","/health/ready"): return None
        # Bearer credentials are retired in every environment, even alongside a session.
        auth_scheme=request.headers.get("Authorization","").split(None,1)
        if auth_scheme and auth_scheme[0].casefold()=="bearer":
            return JsonResponse(dict(error="Use an authenticated account session."),status=401)
        if request.user.is_authenticated:
            row=security.device(request.user)
            if row and row.revision and request.session.get("security_revision")!=row.revision:
                security.queue_audit(request,"session_security_invalidated","denied")
                logout(request)
                if path!="/v1/auth/csrf": return JsonResponse(dict(error="Sign in again to verify current security settings."),status=401)
            elif settings.SECURITY_REQUIRE_PRIVILEGED_MFA and not path.startswith("/v1/auth/"):
                privileged=(request.user.is_superuser or request.user.is_staff or models.Membership.objects.filter(user=request.user,active=True,role__in=("owner","admin","reviewer")).exists())
                if privileged and not (row and row.enabled):
                    security.queue_audit(request,"mfa_enrolment_required","denied")
                    return JsonResponse(dict(error="Enrol MFA before using privileged APIs.",mfa_enrolment_required=True),status=403)
        category=security.category(request)
        if category and (request.user.is_authenticated or category=="auth" or settings.LOCAL_DEV):
            identity="user:"+str(request.user.pk) if request.user.is_authenticated else "ip:"+client_ip(request)
            limit,seconds=settings.SECURITY_API_LIMITS[category]
            retry=security.consume_quota(category+":"+identity,limit,seconds)
            if retry: return security.quota_response(request,category,retry)
        factors=("/v1/auth/mfa/challenge","/v1/auth/mfa/confirm","/v1/auth/mfa/disable","/v1/auth/mfa/recovery-codes","/v1/auth/reauthenticate","/v1/auth/mfa/enrol")
        if request.method=="POST" and path in factors:
            uid=request.user.pk if request.user.is_authenticated else request.session.get("pending_mfa",{}).get("user_id")
            if uid:
                limit,seconds=settings.SECURITY_API_LIMITS["factor"]
                retry=security.consume_quota("factor:"+str(uid),limit,seconds)
                if retry: return security.quota_response(request,"factor",retry)
        return None
