"""Company workflow configuration, business risk and human-reviewed action work."""
from datetime import date
from django.db.models import F
from django.utils import timezone
from . import models as m, posture, service, workspaces
from .accounts import account_api
from .evidence import Invalid, string, iso_day
from .views import document
from .planning import uid
from .operational_records import owner as active_owner

FRAMEWORKS={"NDPA","GAID","CBN","ISO 27001","PCI DSS","SOC 2","ISO 22301","ISO 9001","CMMC","ISO 42001"}
PROVIDERS={"aws","github","google_workspace","entra","jira","azure_gcp","slack","payment"}


def audit(request,resource,action):
    m.AccessEvent.objects.create(workspace=request.principal["workspace"],actor="user:"+str(request.user.pk),resource=resource,operation=action)


def config_data(row): return dict(data=row.data,revision=row.revision,completed_at=row.completed_at)


@account_api("GET","PUT")
def setup(request):
    membership=posture.member(request,request.method=="PUT")
    row=m.CompanyWorkflowSetup.objects.filter(workspace=membership.workspace).first()
    if request.method=="GET": return config_data(row) if row else dict(data={},revision=0,completed_at=None)
    body=document(request)
    if type(body.get("complete",False)) is not bool:raise Invalid("complete must be a boolean")
    if set(body)-{"data","base_revision","complete"}: raise Invalid("Unexpected setup fields")
    data=body.get("data")
    if not isinstance(data,dict) or set(data)-{"company","website","industry","size","role","country","frameworks","integrations","invite_email","cycle_name","cycle_start","cycle_end"}: raise Invalid("Unexpected setup details")
    for key,value in data.items():
        if key in ("frameworks","integrations"):
            allowed=FRAMEWORKS if key=="frameworks" else PROVIDERS
            if not isinstance(value,list) or len(value)>20 or any(not isinstance(v,str) or v not in allowed for v in value): raise Invalid("Choose supported "+key)
        elif not isinstance(value,str) or len(value)>300: raise Invalid("Invalid setup "+key)
    if body.get("complete") and not data.get("company","").strip(): raise Invalid("Enter the organisation name")
    if row:
        if body.get("base_revision")!=row.revision: raise service.Conflict("Setup changed. Refresh before saving")
        changed=m.CompanyWorkflowSetup.objects.filter(pk=row.pk,revision=row.revision).update(data=data,revision=F("revision")+1,completed_at=timezone.now() if body.get("complete") else row.completed_at,updated_at=timezone.now())
        if not changed: raise service.Conflict("Setup changed")
        row.refresh_from_db()
    else:
        if body.get("base_revision")!=0: raise service.Conflict("Refresh before saving")
        row=m.CompanyWorkflowSetup.objects.create(workspace=membership.workspace,data=data,completed_at=timezone.now() if body.get("complete") else None)
    audit(request,"workflow/setup","setup_completed" if body.get("complete") else "setup_saved")
    return config_data(row)


def risk_data(row):
    score=row.likelihood*row.impact
    return dict(id=str(row.pk),requirement_id=str(row.requirement_id),control_id=row.requirement.case.control,likelihood=row.likelihood,impact=row.impact,score=score,tier="critical" if score>=20 else "high" if score>=12 else "medium" if score>=6 else "low",rationale=row.rationale,created_at=row.created_at,created_by=row.created_by_id,method="likelihood_times_impact",technical_severity_unchanged=True,compliance_decision_unchanged=True)


@account_api("GET","POST")
def risks(request):
    row=posture.member(request)
    if request.method=="GET": return dict(risks=[risk_data(v) for v in m.BusinessRiskRecord.objects.select_related("requirement__case").filter(workspace=row.workspace).order_by("-created_at")[:200]])
    if row.role not in ("owner","admin","reviewer"): raise PermissionError("Reviewer permission required")
    from .lifecycle import active
    active(row.workspace);body=document(request)
    requirement=m.WorkspaceRequirement.objects.select_related("case").filter(pk=uid(body.get("requirement_id")),workspace=row.workspace).first()
    if not requirement: raise service.Missing("Control requirement unavailable")
    for key in ("likelihood","impact"):
        if type(body.get(key)) is not int or not 1<=body[key]<=5: raise Invalid("Likelihood and impact must be integers from 1 to 5")
    value=m.BusinessRiskRecord.objects.create(workspace=row.workspace,requirement=requirement,likelihood=body["likelihood"],impact=body["impact"],rationale=string(body.get("rationale"),"risk rationale",4000),created_by=request.user)
    audit(request,"business-risk/"+str(value.pk),"business_risk_recorded")
    return risk_data(value)


def task_data(row):
    return dict(id=str(row.pk),title=row.title,description=row.description,control_id=row.control_id,source_watch_id=str(row.source_watch_id) if row.source_watch_id else None,provider_run_id=str(row.provider_run_id) if row.provider_run_id else None,external_run_id=str(row.external_run_id) if row.external_run_id else None,source_finding_id=row.source_finding_id,owner_user_id=row.owner_id,due_date=row.due_date,priority=row.priority,status=row.status,revision=row.revision,history=row.history,kind="action",overdue=row.status!="closed" and row.due_date<date.today(),created_at=row.created_at)


@account_api("GET","POST")
def tasks(request):
    member=posture.member(request)
    rows=m.WorkflowActionTask.objects.filter(workspace=member.workspace)
    if request.method=="GET":
        from .audit_cycles import audit_year_period
        period = audit_year_period(request)
        if period:
            rows = rows.filter(due_date__gte=period[0], due_date__lte=period[1])
        return dict(tasks=[task_data(t) for t in rows.order_by("due_date","pk")[:500]])
    if member.role=="viewer": raise PermissionError("A contributor role is required")
    from .lifecycle import active
    active(member.workspace);body=document(request)
    target=active_owner(member.workspace_id,body.get("owner_user_id"))
    control=body.get("control_id","")
    if not isinstance(control,str) or len(control)>40:raise Invalid("Select an assessed control")
    if control and not m.Assessment.objects.filter(workspace=str(member.workspace_id),control=control).exists(): raise Invalid("Select a control assessed in this workspace")
    watch=None
    if body.get("source_watch_id"):
        watch=m.RegulatoryWatch.objects.filter(pk=uid(body["source_watch_id"]),workspace=member.workspace).first()
        if not watch: raise service.Missing("Regulatory source unavailable")
    priority=body.get("priority","medium")
    if priority not in ("low","medium","high","critical"): raise Invalid("Unsupported priority")
    source={}
    for key,model,query in [("provider_run_id",m.ProviderCollectionRun,{"connection__workspace":member.workspace,"job__status":"succeeded"}),("external_run_id",m.ExternalPostureRun,{"asset__workspace":member.workspace,"job__status":"succeeded"})]:
        if body.get(key):
            run=model.objects.filter(pk=uid(body[key]),**query).first()
            findings=run.findings if run and key=="provider_run_id" else run.result.get("findings",[]) if run else []
            if not run or not any(str(f.get("id"))==str(body.get("source_finding_id")) for f in findings):raise service.Missing("Source finding unavailable")
            source[key]=run.pk;source["source_finding_id"]=str(body["source_finding_id"])
    task=m.WorkflowActionTask.objects.create(**source,workspace=member.workspace,title=string(body.get("title"),"task title",300),description=string(body.get("description",""),"description",4000) if body.get("description") else "",control_id=control,source_watch=watch,owner=target,created_by=request.user,due_date=iso_day(body.get("due_date")),priority=priority)
    task.refresh_from_db()
    audit(request,"workflow/tasks/"+str(task.pk),"action_task_created")
    return task_data(task)


@account_api("PATCH")
def task_detail(request,tid):
    member=posture.member(request)
    from .lifecycle import active
    active(member.workspace)
    task=m.WorkflowActionTask.objects.filter(pk=tid,workspace=member.workspace).first()
    if not task: raise service.Missing("Task unavailable")
    if member.role=="viewer" or member.role=="contributor" and task.owner_id!=request.user.pk: raise PermissionError("Task owner or reviewer required")
    body=document(request)
    if body.get("base_revision")!=task.revision: raise service.Conflict("Task changed. Refresh before updating")
    status=body.get("status",task.status)
    if not isinstance(status,str): raise Invalid("Unsupported task status")
    transitions={"open":{"in_progress","awaiting_review"},"in_progress":{"open","awaiting_review"},"awaiting_review":{"in_progress","closed"},"closed":{"open"}}
    if status!=task.status and status not in transitions[task.status]: raise Invalid("Unsupported task transition")
    if status=="closed" and (member.role not in ("owner","admin","reviewer") or task.owner_id==request.user.pk): raise PermissionError("An independent reviewer must close the task")
    reason=string(body.get("reason"),"change reason",2000)
    history=task.history+[dict(actor=request.user.pk,previous=task.status,status=status,reason=reason,at=timezone.now().isoformat())]
    updates=dict(status=status,history=history,revision=F("revision")+1,updated_at=timezone.now())
    if "due_date" in body: updates["due_date"]=iso_day(body["due_date"])
    if "owner_user_id" in body:
        if member.role not in ("owner","admin","reviewer"): raise PermissionError("Reviewer required to reassign work")
        target=active_owner(member.workspace_id,body["owner_user_id"])
        if status=="closed" and target.pk==request.user.pk: raise PermissionError("An independent reviewer must close the task")
        updates["owner_id"]=target.pk
    if not m.WorkflowActionTask.objects.filter(pk=task.pk,revision=task.revision).update(**updates): raise service.Conflict("Task changed")
    task.refresh_from_db();audit(request,"workflow/tasks/"+str(task.pk),"action_task_updated")
    return task_data(task)
