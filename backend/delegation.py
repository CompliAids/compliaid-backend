"""Explicit least-privilege access contexts; native membership remains a separate authority."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
import json
import re
from uuid import UUID

from django.db.models import Q
from django.utils import timezone

from . import accounts, models, security, service

CURRENT=ContextVar("workspace_access_grant",default=None)
PERMISSIONS={"audit.read","collectors.read","analyst.read","analyst.generate","analyst.review","documents.read","documents.create","documents.review","documents.download","compliance.lifecycle","compliance.approve","compliance.read","compliance.manage","compliance.review","workspace.read","organisation.read","planning.read","assessments.read","assessments.create",
    "evidence.read","evidence.download","evidence.upload","facts.review","assessments.run","assessments.review",
    "remediation.read","remediation.comment","remediation.submit","remediation.retest","remediation.review",
    "reports.read","reports.create","reports.review","reports.export","reports.download","jobs.read"}
READ_ONLY={p for p in PERMISSIONS if p.endswith((".read",".download"))}
PERMISSIONS.update({'signatures.read','signatures.countersign'})
READ_ONLY.add('signatures.read')
REVIEW={"analyst.read","analyst.generate","analyst.review","documents.review","compliance.lifecycle","compliance.approve","compliance.manage","compliance.review","facts.review","assessments.run","assessments.review","remediation.retest","remediation.review","reports.create","reports.review","reports.export"}
WRITE=PERMISSIONS-READ_ONLY
PERMISSIONS.update({"auditor.review","deliverables.upload"})
WRITE.update({"auditor.review","deliverables.upload"})


@dataclass
class MemberAccess:
    workspace: object
    user: object
    role: str
    can_review_applicability: bool=False
    active: bool=True
    @property
    def workspace_id(self): return self.workspace.pk
    @property
    def user_id(self): return self.user.pk


def current(): return CURRENT.get()


def live(grant_id,user,wid=None,revision=None):
    grant=models.AccessGrant.objects.select_related("workspace","grantee").filter(pk=grant_id,grantee=user).first()
    if not grant or wid is not None and str(grant.workspace_id)!=str(wid): raise service.Missing("Access grant unavailable")
    user=grant.grantee  # Recheck current account/staff state, not the caller's cached user object.
    accounts.verified(user)
    if (user.accountprofile.account_type=="external_dpco"
            and not models.DPCOHandoff.objects.filter(grant=grant).exists()):
        raise PermissionError("Standalone DPCO access requires a report engagement invitation.")
    now=timezone.now()
    if (not user.is_active or grant.status!="active" or grant.revoked_at or not grant.starts_at<=now<grant.expires_at
            or grant.workspace.state!="active" or revision is not None and grant.revision!=revision):
        raise PermissionError("Access grant is inactive, expired or revoked.")
    factor=security.device(user)
    if not factor or not factor.enabled: raise PermissionError("Delegated access requires MFA enrolment.")
    if grant.kind=="support" and not (user.is_staff or user.is_superuser):
        raise PermissionError("Support staff authority changed.")
    if grant.kind=="partner" and (user.is_staff or user.is_superuser):
        raise PermissionError("Platform staff must use approved support access.")
    from .signatures import validate_handoff
    try: validate_handoff(grant)
    except service.Conflict: raise PermissionError('The signing engagement or its internal signature is no longer usable') from None
    return grant


def revalidate():
    grant=current()
    return live(grant.pk,grant.grantee,grant.workspace_id,grant.revision) if grant else None


def member(user,wid):
    grant=current()
    if not grant: return None
    if user.pk!=grant.grantee_id or str(wid)!=str(grant.workspace_id): raise service.Missing("Workspace unavailable")
    grant=live(grant.pk,user,wid,grant.revision)
    permissions=set(grant.permissions)
    role="reviewer" if permissions&REVIEW else "contributor" if permissions&WRITE else "viewer"
    return MemberAccess(grant.workspace,user,role)


@contextmanager
def using(grant):
    token=CURRENT.set(grant)
    try: yield grant
    finally: CURRENT.reset(token)


def permitted(*permissions):
    grant=revalidate()
    if grant and not set(permissions)<=set(grant.permissions): raise PermissionError("This access grant does not permit that action.")


def cases_allowed(ids):
    grant=current()
    return not grant or grant.scope.get("workspace") is True or set(ids)<=set(grant.scope["assessment_ids"])


def require_cases(ids):
    if not cases_allowed(ids): raise service.Missing("Resource unavailable within this access grant")


def case_query(query,field="pk"):
    grant=current()
    return query.filter(**{field+"__in":grant.scope["assessment_ids"]}) if grant and not grant.scope.get("workspace") else query


def task_cases(task):
    ids={task.source_run.case_id}
    ids.update(task.submissions.values_list("case_id",flat=True))
    ids.update(models.RemediationRetest.objects.filter(submission__task=task).values_list("run__case_id",flat=True))
    from .shared_evidence import dependencies
    return set().union(*(dependencies(cid) for cid in ids))


def task_query(query):
    if not current() or current().scope.get("workspace"): return query
    return query.filter(pk__in=[t.pk for t in query.select_related("source_run") if cases_allowed(task_cases(t))])


def report_cases(snapshot):
    ids={r["assessment_id"] for r in snapshot.get("evidence",[])}
    ids.update(snapshot.get("record_coverage",{}).get("dependency_case_ids",[]))
    ids.update(r["snapshot"]["case"]["id"] for r in snapshot.get("assessment_runs",[]))
    for task in snapshot.get("remediation",[]):
        ids.add(task["assessment_id"])
        ids.update(s["assessment_id"] for s in task.get("submissions",[]))
    for row in snapshot.get("requirements",[]):
        ids.add(row["assessment_id"])
        ids.update(l["source_assessment_id"] for l in row.get("evidence_links",[]))
    return ids


def check_report(report):
    if not current(): return
    if report.snapshot.get('record_coverage',{}).get('auditor_records'): raise PermissionError('Auditor history annexes require a separate sharing scope')
    if report.snapshot.get('record_coverage',{}).get('operational_records'):
        raise PermissionError('Privacy operations require native workspace membership')
    from .signatures import validate_handoff
    validate_handoff(current(),report)
    if str(report.workspace_id)!=str(current().workspace_id): raise service.Missing("Report unavailable")
    permitted(*report.snapshot.get("record_coverage",{}).get("required_permissions",[]))
    if report.snapshot.get("plans") and not current().scope.get("workspace"):
        raise service.Missing("Report includes workspace-wide planning data")
    require_cases(report_cases(report.snapshot))


def report_query(query):
    if not current(): return query
    ids=[]
    for report in query:
        try: check_report(report)
        except (service.Missing,PermissionError): continue
        ids.append(report.pk)
    return query.filter(pk__in=ids)


def check_job(job,control=False):
    grant=current()
    if not grant: return
    if str(job.workspace_id)!=str(grant.workspace_id): raise service.Missing("Job unavailable")
    if job.kind=="ai_analyst": permitted("analyst.read","assessments.read","evidence.read")
    if job.kind=="collector_intake" or job.payload.get("collector_bundle_id"):
        permitted("collectors.read","assessments.read","evidence.read")
    if control and (job.access_grant_id!=grant.pk or job.execution_user_id!=grant.grantee_id):
        raise PermissionError("A grant cannot control jobs submitted under another authority.")
    if job.payload.get("case_id"):
        from .shared_evidence import dependencies
        require_cases(dependencies(job.payload["case_id"]))
    elif job.payload.get("report_id"):
        report=models.ComplianceReport.objects.filter(pk=job.payload["report_id"],workspace_id=grant.workspace_id).first()
        if not report: raise service.Missing("Report unavailable")
        check_report(report)
    elif not grant.scope.get("workspace"): raise service.Missing("Job scope unavailable")


def job_query(query):
    if not current(): return query
    ids=[]
    for job in query:
        try: check_job(job)
        except (service.Missing,PermissionError): continue
        ids.append(job.pk)
    return query.filter(pk__in=ids)


def job_permissions(kind):
    if kind=="auditor_deliverable": return {"deliverables.upload","reports.read"}
    return {"ai_analyst":{"analyst.generate","analyst.read","assessments.read","evidence.read"},"extract_evidence":{"evidence.upload"},"assessment":{"assessments.run"},"audit_pack":{"reports.export","reports.read"}}.get(kind)


def job_member(job):
    if not job.access_grant_id: return None
    grant=live(job.access_grant_id,job.execution_user,job.workspace_id,job.access_grant_revision)
    with using(grant):
        needed=job_permissions(job.kind)
        if needed is None: raise PermissionError("This job kind cannot use delegated access.")
        permitted(*needed); check_job(job,control=True)
        return member(job.execution_user,job.workspace_id)


@contextmanager
def job_context(job):
    if not job.access_grant_id:
        with using(None): yield
    else:
        grant=live(job.access_grant_id,job.execution_user,job.workspace_id,job.access_grant_revision)
        with using(grant):
            job_member(job)
            yield


def contextual_job(view):
    @wraps(view)
    def execute(job,*args,**kwargs):
        with job_context(job): return view(job,*args,**kwargs)
    return execute


def guard(request):
    grant=revalidate()
    if not grant: return
    if grant.kind=="support" or request.method not in ("GET","HEAD","OPTIONS"):
        if not security.recent(request): raise PermissionError("Recent authentication required for delegated access.")
    path=request.path_info.rstrip("/"); read=request.method=="GET"
    from .signatures import validate_handoff
    signing=validate_handoff(grant)
    if signing and path!='/v1/reports' and not path.startswith('/v1/reports/'+str(signing.report_id)):
        if path.startswith('/v1/reports/'): raise service.Missing('Report unavailable within this signing handoff')
        raise PermissionError('This DPCO engagement permits only the explicitly signed report')
    needed=None
    if re.fullmatch(r"/v1/records/[^/]+/[^/]+/audit",path) and read: needed={"audit.read"}
    elif path.startswith("/v1/library/") and read: needed=set()
    elif path in ("/v1/documents","/v1/document-inputs") or re.fullmatch(r"/v1/(?:documents|document-inputs)/[^/]+(?:/.*)?",path):
        needed={"documents.read","evidence.read","assessments.read"}
        if read:
            if path.endswith("/export"): needed.add("documents.download")
        elif request.method=="POST":
            needed.add("documents.review" if path.endswith(("/approve","/return","/withdraw")) else "documents.create")
        else: needed=None
    elif path in ("/v1/compliance/requirements","/v1/compliance/summary"):
        needed={"compliance.read"} if read else {"compliance.manage","compliance.read","evidence.read","assessments.read"} if path.endswith("/requirements") and request.method=="POST" else None
        if not read:
            from .views import document
            from .shared_evidence import dependencies
            require_cases(dependencies(document(request).get("assessment_id","")))
    elif match:=re.fullmatch(r"/v1/compliance/requirements/([^/]+)(?:/(.*))?",path):
        from .compliance import requirement,cases
        row=requirement(dict(workspace=str(grant.workspace_id)),match[1]); require_cases(cases(row)); tail=match[2] or ""
        if read:
            needed={"compliance.read","evidence.read","assessments.read"}
            if tail=="lifecycle/history": needed.add("remediation.read")
        elif request.method=="POST" and tail=="lifecycle":
            from .views import document
            needed={"compliance.lifecycle","compliance.read","evidence.read","assessments.read"}
            if document(request).get("status")=="met": needed.add("compliance.approve")
        elif request.method=="PATCH" and not tail: needed={"compliance.manage","compliance.read","evidence.read","assessments.read"}
        elif request.method=="POST" and tail=="reviews": needed={"compliance.review","compliance.read","evidence.read","assessments.read"}
        elif request.method=="POST" and (tail=="evidence-links" or re.fullmatch(r"evidence-links/[^/]+/revoke",tail)):
            needed={"compliance.manage","compliance.read","assessments.read","evidence.read","evidence.upload"}
            if tail=="evidence-links":
                from .views import document
                evidence=models.Evidence.objects.filter(pk=document(request).get("evidence_id"),case__workspace=str(grant.workspace_id)).first()
                if not evidence: raise service.Missing("Evidence unavailable")
                require_cases([evidence.case_id])
    elif path==f"/v1/workspaces/{grant.workspace_id}" and read: needed={"workspace.read"}
    elif path=="/v1/assessments":
        needed={"assessments.read"} if read else {"assessments.create"} if request.method=="POST" else None
        if not read and not grant.scope.get("workspace"): raise PermissionError("Creating assessments requires a workspace-wide grant.")
    elif match:=re.fullmatch(r"/v1/assessments/([^/]+)(?:/(.*))?",path):
        cid,tail=match[1],match[2] or ""
        require_cases([cid])
        from .shared_evidence import dependencies
        require_cases(dependencies(cid))
        if not models.Assessment.objects.filter(pk=cid,workspace=str(grant.workspace_id)).exists(): raise service.Missing("Assessment unavailable")
        if read:
            if tail.startswith("collector-bundles"): needed={"collectors.read","assessments.read","evidence.read"}
            elif tail.startswith("analyst/"): needed={"analyst.read","assessments.read","evidence.read"}
            elif tail=="audit": needed={"audit.read","assessments.read","evidence.read"}
            elif tail=="" or tail=="runs" or re.fullmatch(r"runs/[^/]+(?:/report)?",tail): needed={"assessments.read"}
            elif tail in ("evidence","evidence/history","facts","facts/candidates") or re.fullmatch(r"evidence/[^/]+(?:/(?:storage|original))?",tail):
                needed={"evidence.read"}|({"evidence.download"} if tail.endswith("/original") else set())
        elif request.method=="POST" and tail.startswith("analyst/"):
            needed={"analyst.review" if tail.endswith("/review") else "analyst.generate","analyst.read","assessments.read","evidence.read"}
        elif request.method=="POST" and tail in ("evidence","evidence/jobs"): needed={"evidence.upload"}
        elif request.method=="PUT" and tail=="facts": needed={"facts.review"}
        elif request.method=="POST" and tail=="evaluate": needed={"facts.review","assessments.run"}
        elif request.method=="POST" and tail in ("runs","runs/jobs"): needed={"assessments.run"}
        elif request.method=="POST" and re.fullmatch(r"runs/[^/]+/review",tail): needed={"assessments.review"}
    elif path.startswith("/v1/organisations") and read:
        if not grant.scope.get("workspace"): raise PermissionError("Organisation data requires a workspace-wide grant.")
        needed={"organisation.read"}
    elif path.startswith("/v1/plans") and read:
        if not grant.scope.get("workspace"): raise PermissionError("Plans require a workspace-wide grant.")
        needed={"planning.read"}
    elif path=="/v1/tasks" and read: needed={"remediation.read"}
    elif match:=re.fullmatch(r"/v1/tasks/([^/]+)(?:/(.*))?",path):
        try: task=models.RemediationTask.objects.select_related("source_run").filter(pk=UUID(match[1]),source_run__case__workspace=str(grant.workspace_id)).first()
        except ValueError: task=None
        if not task: raise service.Missing("Task unavailable")
        require_cases(task_cases(task)); tail=match[2] or ""
        if read and not tail: needed={"remediation.read"}
        elif request.method=="POST":
            if tail=="comments": needed={"remediation.read","remediation.comment"}
            elif tail=="submissions":
                needed={"remediation.read","remediation.submit"}
                from .views import document
                body=document(request); require_cases([body.get("assessment_id",task.source_run.case_id)])
            elif re.fullmatch(r"submissions/[^/]+/retest",tail): needed={"remediation.read","remediation.retest"}
            elif re.fullmatch(r"submissions/[^/]+/review",tail): needed={"remediation.read","remediation.review"}
    elif path=="/v1/reports": needed={"reports.read"} if read else {"reports.read","reports.create"} if request.method=="POST" else None
    elif match:=re.fullmatch(r"/v1/reports/([^/]+)(?:/(.*))?",path):
        try: report=models.ComplianceReport.objects.filter(pk=UUID(match[1]),workspace_id=grant.workspace_id).first()
        except ValueError: report=None
        if not report: raise service.Missing("Report unavailable")
        check_report(report); tail=match[2] or ""
        if tail.startswith('auditor/'):
            if not signing: raise PermissionError('A report-bound signing engagement is required')
            from .auditor import route_permissions
            needed=route_permissions(request,tail)
            permitted(*needed);request.delegated_permission=','.join(sorted(needed));return
        if tail.startswith('signatures'):
            if read and tail in ('signatures','signatures/export'): needed={'reports.read','signatures.read'}|({'reports.download'} if tail.endswith('/export') else set())
            elif request.method=='POST' and tail in ('signatures','signatures/challenges') and signing: needed={'reports.read','signatures.read','signatures.countersign'}
            if needed is None: raise PermissionError('Signing action unavailable through this grant')
            permitted(*needed);request.delegated_permission=','.join(sorted(needed));return
        if read:
            if not tail: needed={"reports.read"}
            elif tail=="export": needed={"reports.read","reports.export"}
            elif tail=="export/download": needed={"reports.read","reports.download"}
            elif tail in ("readable.pdf","attestation.pdf"): needed={"reports.read","reports.download","signatures.read"}
        elif request.method=="POST":
            if tail in ("export","export/jobs"): needed={"reports.read","reports.export"}
            elif tail=="review": needed={"reports.read","reports.review"}
    elif path in ("/v1/jobs","/v1/jobs/health") and read: needed={"jobs.read"}
    elif match:=re.fullmatch(r"/v1/jobs/([^/]+)(?:/(cancel|retry))?",path):
        try: job=models.BackgroundJob.objects.filter(pk=UUID(match[1]),workspace_id=grant.workspace_id).first()
        except ValueError: job=None
        if not job: raise service.Missing("Job unavailable")
        check_job(job,control=not read)
        needed={"jobs.read"} if read else job_permissions(job.kind) if request.method=="POST" and match[2] else None
    if needed is None: raise PermissionError("Endpoint is not available through delegated access.")
    permitted(*needed)
    request.delegated_permission=",".join(sorted(needed)) or "library.read"
