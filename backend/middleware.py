from django.conf import settings
from django.http import JsonResponse
from contextlib import nullcontext
from django.db import transaction

from .models import WorkspaceToken
from .service import digest
from . import service
from . import delegation, models
from django.views.decorators.csrf import csrf_protect
import re


class WorkspaceMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def scoped_response(self, request):
        # Include the older development routes in the same shutdown boundary.
        # Native APIs also recheck inside their transaction when invoked directly.
        try:
            with transaction.atomic() if request.method not in ("GET", "HEAD", "OPTIONS") else nullcontext():
                from .lifecycle import guard
                guard(request)
                return self.get_response(request)
        except (service.Conflict, service.Missing, PermissionError) as exc:
            return JsonResponse({"error":str(exc)}, status={service.Conflict:409,service.Missing:404,PermissionError:403}[type(exc)])

    def delegated_response(self,request):
        from uuid import UUID
        if not request.user.is_authenticated: return JsonResponse({"error":"Login required"},status=401)
        try:
            gid=UUID(request.headers["X-Access-Grant-ID"])
            wid=UUID(request.headers.get("X-Workspace-ID",""))
        except (ValueError,TypeError,AttributeError): return JsonResponse({"error":"Provide valid X-Access-Grant-ID and X-Workspace-ID UUIDs."},status=400)
        original=models.AccessGrant.objects.filter(pk=gid,grantee=request.user).first()
        try:
            grant=delegation.live(gid,request.user,wid)
            request.access_grant=grant
            with delegation.using(grant):
                row=delegation.member(request.user,wid)
                request.principal=dict(workspace=str(wid),actor="user:"+str(request.user.pk),role=row.role,
                    can_review_applicability=False,access_grant_id=str(grant.pk))
                response=csrf_protect(self.scoped_response)(request)
        except (service.Missing,PermissionError,ValueError) as exc:
            response=JsonResponse({"error":str(exc)},status=404 if isinstance(exc,service.Missing) else 403 if isinstance(exc,PermissionError) else 400)
        if original:
            from django.urls import resolve,Resolver404
            try:
                match=resolve(request.path_info); route=match.route; params=match.kwargs
            except Resolver404: route="unmatched"; params={}
            def identifier(value):
                value=str(value or "")
                return value if re.fullmatch(r"[0-9a-fA-F-]{16,64}",value) else ""
            resource_type,resource_id="",""
            for key,label in (("record_id","record_audit"),("aid","analyst"),("bid","collector"),("did","document"),("iid","document_input"),
                    ("eid","evidence"),("jid","job"),("rid","report_or_run"),("tid","task"),("pid","plan"),("oid","organisation"),("case_id","assessment"),("wid","workspace")):
                if key in params:
                    resource_type,resource_id=label,identifier(params[key]); break
            models.DelegatedAccessEvent.objects.create(grant=original,actor=request.user,
                request_id=getattr(request,"request_id",None),route=route[:240],method=request.method[:12],
                permission=getattr(request,"delegated_permission","denied"),status_code=response.status_code,
                assessment_id=identifier(params.get("case_id")),resource_type=resource_type,resource_id=resource_id)
        response["Cache-Control"]="private, no-store"
        response["X-Content-Type-Options"]="nosniff"
        return response

    def __call__(self, request):
        if request.path_info.startswith("/v1/"):
            request.path_info = request.path_info.rstrip("/")
        host = request.get_host().lower()
        personal_path=(request.path_info.startswith("/v1/auth/") or request.path_info.startswith("/v1/access-grants")
            or request.path_info.startswith("/v1/support-requests") or request.path_info in ("/health/live","/health/ready"))
        if request.headers.get("X-Access-Grant-ID") and not personal_path:
            return self.delegated_response(request)
        account_path = (request.path_info.startswith("/v1/auth/") or
                        request.path_info.startswith("/v1/library/publications") or
                        request.path_info.startswith("/v1/library/document-templates") or
                        request.path_info.startswith("/v1/access-grants") or request.path_info.startswith("/v1/support-requests") or
                        request.path_info.startswith("/v1/operations/") or request.path_info in ("/health/live","/health/ready") or
                        request.path_info.startswith("/v1/security/") or
                        request.path_info.startswith("/v1/recovery/") or
                        request.path_info == "/v1/workspaces" or request.path_info.startswith("/v1/workspaces/")
                        or request.path_info == "/v1/workspace-invitations/accept")
        if account_path:
            response = self.get_response(request)
        elif request.user.is_authenticated or request.headers.get("X-Workspace-ID"):
            if not request.user.is_authenticated:
                return JsonResponse({"error":"Login required"},status=401)
            try:
                from uuid import UUID
                from .workspaces import member
                workspace_id = UUID(request.headers.get("X-Workspace-ID",""))
                row = member(request.user,workspace_id)
            except (ValueError, TypeError, AttributeError):
                return JsonResponse({"error":"Provide a valid X-Workspace-ID header."},status=400)
            except service.Missing:
                return JsonResponse({"error":"Workspace unavailable"},status=404)
            except PermissionError as exc:
                return JsonResponse({"error":str(exc)},status=403)
            personal_notification_write = request.method == "PATCH" and (
                request.path_info == "/v1/notifications/preferences" or
                re.fullmatch(r"/v1/notifications/[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", request.path_info))
            if row.role=="viewer" and request.method not in ("GET","HEAD","OPTIONS") and not personal_notification_write:
                return JsonResponse({"error":"Read-only workspace access"},status=403)
            request.principal = {"workspace":str(workspace_id),"actor":"user:"+str(request.user.pk),
                                 "role":"reviewer" if row.role in ("owner","admin","reviewer") else row.role,
                                 "can_review_applicability":row.can_review_applicability}
            response = csrf_protect(self.scoped_response)(request)
        elif settings.LOCAL_DEV and not request.COOKIES.get(settings.SESSION_COOKIE_NAME):
            port = request.get_port()
            hosts = {f"localhost:{port}", f"127.0.0.1:{port}"}
            if port == "80":
                hosts.update(("localhost", "127.0.0.1"))
            origin = request.headers.get("Origin")
            if (host not in hosts or request.META.get("REMOTE_ADDR") not in ("127.0.0.1", "::1")
                    or (origin and origin != "http://" + host)
                    or (request.method != "GET" and request.headers.get("Sec-Fetch-Site") == "cross-site")):
                return JsonResponse({"error": "Open the local development server directly on this computer"}, status=403)
            request.principal = {"workspace": "local-development", "actor": "local-developer", "role": "reviewer"}
            response = self.scoped_response(request)
        else:
            auth = request.headers.get("Authorization", "")
            principal = None
            if auth.startswith("Bearer "):
                principal = WorkspaceToken.objects.filter(digest=digest(auth[7:].encode())).values(
                    "workspace", "actor", "role").first()
            if not principal:
                return JsonResponse({"error": "Valid workspace token required"}, status=401)
            request.principal = principal
            response = self.scoped_response(request)
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
