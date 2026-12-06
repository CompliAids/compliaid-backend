"""Workspace state fences shared by HTTP requests and background workers."""
import re
from uuid import UUID
from . import models, service


def workspace_state(wid):
    try:
        wid = UUID(str(wid))
    except (ValueError, TypeError):
        return None  # Older non-account development namespaces have no lifecycle record.
    return models.Workspace.objects.filter(pk=wid).first()


def active(workspace):
    if workspace.state != "active":
        raise service.Conflict("Workspace is closing or closed; normal operations are stopped.")


def worker_allowed(workspace, kind, role):
    if workspace.state == "active":
        return
    if kind == "workspace_export" and role == "owner":
        return
    if kind in ("purge_content", "scan_evidence") and role in ("owner", "admin"):
        return
    raise PermissionError("Workspace is closing or closed; this job cannot execute.")


def guard(request):
    """Run inside each mutating API transaction, after middleware's preliminary check."""
    from .delegation import guard as delegation_guard
    delegation_guard(request)
    from .security import guard as security_guard
    security_guard(request)
    from .incident_controls import guard as incident_guard
    incident_guard(request)
    principal = getattr(request, "principal", None)
    if not principal:
        return
    workspace = workspace_state(principal["workspace"])
    if workspace is None:
        return
    role = None
    if request.user.is_authenticated:
        from .workspaces import member
        row = member(request.user, workspace.pk)
        role = row.role
        principal["role"] = "reviewer" if role in ("owner", "admin", "reviewer") else role
        principal["can_review_applicability"] = row.can_review_applicability
    if workspace.state == "active":
        return
    if workspace.state == "closed" and role != "owner":
        raise service.Missing("Workspace unavailable")
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    path = request.path_info.rstrip("/")
    maintenance = (path.startswith("/v1/retention/") or
        re.fullmatch(r"/v1/jobs/[0-9a-f-]+/(?:cancel|retry)", path) or
        re.fullmatch(r"/v1/assessments/[^/]+/evidence/[^/]+/(?:scan|quarantine)", path))
    if role in ("owner", "admin") and maintenance:
        return
    raise service.Conflict("Workspace is closing or closed; business changes are disabled.")
