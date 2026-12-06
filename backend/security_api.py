"""Read-only security history, scoped to self, workspace managers or platform operators."""
from . import accounts, models, recovery, service, workspaces
from .accounts import account_api


def events(query):
    return dict(count=query.count(),events=list(query.order_by("-created_at","-pk").values(
        "id","actor_id","subject_id","workspace_id","event","outcome","request_id","metadata","created_at")[:100]))


@account_api("GET")
def own(request):
    return events(models.SecurityAuditEvent.objects.filter(subject=request.user))


@account_api("GET")
def workspace(request,wid):
    workspaces.manager(request.user,wid)
    return events(models.SecurityAuditEvent.objects.filter(workspace_id=wid))


@account_api("GET")
def platform(request):
    recovery.operator(request)
    return events(models.SecurityAuditEvent.objects.all())
