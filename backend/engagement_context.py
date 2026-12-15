"""Grantee-owned navigation metadata; never an alternative document access path."""
from urllib.parse import urlsplit
from uuid import UUID

from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone

from . import accounts, access_grants, delegation, lifecycle, models, service, signatures
from .accounts import account_api


def review_path(grant_id):
    return "/dpco?engagement=" + str(UUID(str(grant_id)))


def invitation_url(grant_id):
    """Use configured application origin, never a request Host or a caller's redirect."""
    value = settings.COMPLIANCE_FRONTEND_ORIGIN
    try:
        if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 for c in value) or any(c in value for c in "\\?#"):
            raise ValueError()
        origin = urlsplit(value)
        origin.port  # Validate port syntax/range as well as the hostname.
        if (not origin.hostname or origin.username is not None or origin.password is not None
                or origin.path not in ("", "/") or origin.query or origin.fragment
                or not (origin.scheme == "https" or origin.scheme == "http" and not settings.SECURITY_PRODUCTION
                        and origin.hostname in ("localhost", "127.0.0.1", "::1"))):
            raise ValueError()
    except ValueError:
        raise service.Conflict("Configure a safe COMPLIANCE_FRONTEND_ORIGIN for engagement invitations") from None
    return value.rstrip("/") + review_path(grant_id)


def discovery(row):
    """Safe navigation pointers for an already authenticated account's own grant list."""
    result = access_grants.summary(row)
    if getattr(row, "signing_handoff", None) is not None:
        result["engagement_context_url"] = f"/v1/access-grants/{row.pk}/engagement"
        result["review_url"] = review_path(row.pk)
    return result


@account_api("GET")
def detail(request, gid):
    accounts.verified(request.user)
    # Resolve ownership before assurance: other accounts cannot probe a customer's dossier.
    grant = models.AccessGrant.objects.select_related("workspace", "grantee").filter(
        pk=gid, grantee=request.user, kind="partner").first()
    if grant is None:
        raise service.Missing("Signing engagement unavailable")
    signatures.assurance(request)
    if request.user.is_staff or request.user.is_superuser:
        raise PermissionError("Platform staff must use approved support access.")
    lifecycle.active(grant.workspace)
    now = timezone.now()
    if grant.status not in ("offered", "active") or grant.revoked_at or not grant.starts_at <= now < grant.expires_at:
        raise PermissionError("Signing engagement is inactive, expired or revoked.")
    handoff = signatures.validate_handoff(grant)
    if handoff is None:
        raise service.Missing("Signing engagement unavailable")
    if handoff.report.workspace_id != grant.workspace_id:
        raise service.Missing("Signing engagement unavailable")
    if not {"reports.read", "signatures.read"} <= set(grant.permissions):
        raise PermissionError("Signing engagement does not permit dossier review.")
    active = grant.status == "active"
    if active:
        # Reuse the actual report scope/annex checks, not merely an active flag.
        with delegation.using(delegation.live(grant.pk, request.user)):
            delegation.permitted("reports.read", "signatures.read")
            delegation.check_report(handoff.report)
    # Offered invitations expose just the invitation's identification and acceptance context.
    # No report snapshot, evidence, original bytes, another grantee's identity or signing challenge.
    report = handoff.report
    result = dict(
        grant=access_grants.summary(grant),
        workspace=dict(id=str(grant.workspace_id), name=grant.workspace.name),
        report=dict(id=str(report.pk), title=report.title),
        handoff_id=str(handoff.pk),
        internal_signature=dict(id=str(handoff.internal_signature_id), sha256=handoff.internal_signature.sha256),
        review_url=review_path(grant.pk),
        actions=dict(accept=not active, open_dossier=active),
        endpoints=dict(accept=f"/v1/access-grants/{grant.pk}/accept", report=f"/v1/reports/{report.pk}"),
        note="Navigation context only. Report, archive and signature endpoints recheck current access and prerequisites.")
    models.AccessEvent.objects.create(workspace=str(grant.workspace_id), actor="user:" + str(request.user.pk),
        resource="access-grants/" + str(grant.pk), operation="signing_engagement_context_read")
    response = JsonResponse(result)
    response["Cache-Control"] = "private, no-store"
    return response
