"""Human decisions about scoped evidence progress; no legal applicability approval."""
import json
from datetime import date
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from . import models, compliance, service, delegation, private_storage, shared_evidence, rules
from .views import api, document
from .evidence import Invalid, iso_day, string

STATUSES={"not_assessed","evidence_submitted","gap_identified","remediation_in_progress","pending_retest","met","expired"}
TRANSITIONS={
    "not_assessed":{"evidence_submitted"},
    "evidence_submitted":{"not_assessed","gap_identified","met"},
    "gap_identified":{"not_assessed","evidence_submitted","remediation_in_progress","met"},
    "remediation_in_progress":{"evidence_submitted","gap_identified","pending_retest"},
    "pending_retest":{"evidence_submitted","gap_identified","remediation_in_progress","met"},
    "met":{"not_assessed","evidence_submitted","gap_identified"},
    "expired":{"not_assessed","evidence_submitted","gap_identified","met"},
}
GOOD={"evidenced","confirmed"}


def tasks_for(row):
    return models.RemediationTask.objects.filter(Q(source_run__case_id=row.case_id)|Q(submissions__case_id=row.case_id)).distinct().order_by("pk")


def retest_support(run):
    from .db import queries
    snap=json.loads(run.snapshot)
    case=service.get_case(queries,{"workspace":snap["case"]["workspace"]},run.case_id)
    versions=service.versions(queries,run.case_id)
    conf=service.latest_confirmation(queries,run.case_id)
    source_current=False
    try:
        basis=service.regulatory_basis(queries,case,json.loads(conf["facts"]) if conf else [])
        keys=("id","edition_sha256","dated_revision","publication_id","publication_sha256")
        source_current=set(basis)==set(snap["regulatory_basis"]) and all(
            all(p.get(k)==snap["regulatory_basis"][name].get(k) for k in keys) for name,p in basis.items())
    except (ValueError,service.Conflict,service.Missing): pass
    return dict(evidence=versions,fact_revision=conf["rev"] if conf else None,
        links=shared_evidence.link_snapshot(run.case_id),source_current=source_current,
        facts_current=bool(conf and conf["rev"]==snap["fact_revision"] and json.loads(conf["versions"])==[v["id"] for v in versions]
            and shared_evidence.confirmation_current(conf,run.case_id)))


def context(row,value=None):
    value=value if value is not None else compliance.inputs(row)
    tasks=[]; dependencies=set(shared_evidence.dependencies(row.case_id))
    for task in tasks_for(row).select_related("source_run"):
        dependencies.add(task.source_run.case_id)
        submissions=[]
        for sub in task.submissions.order_by("created_at","pk"):
            dependencies.add(sub.case_id)
            retest=models.RemediationRetest.objects.filter(submission=sub).select_related("run").first()
            review=models.FixReview.objects.filter(submission=sub).first()
            if retest: dependencies.add(retest.run.case_id)
            submissions.append(dict(id=str(sub.pk),case_id=sub.case_id,evidence_versions=sub.evidence_versions,
                retest=None if retest is None else dict(run_id=retest.run_id,case_id=retest.run.case_id,resolved=retest.resolved,support=retest_support(retest.run)),
                review=None if review is None else dict(outcome=review.outcome,reviewed_by=review.reviewed_by)))
        tasks.append(dict(id=str(task.pk),revision=task.revision,status=task.status,source_run_id=task.source_run_id,submissions=submissions))
    review=row.reviews.order_by("revision").last()
    return dict(inputs=value,tasks=tasks,dependency_case_ids=sorted(dependencies),rule_version=rules.version(value["case"]["control"]),
        evidence_review=None if review is None else dict(id=str(review.pk),input_sha256=review.input_sha256,outcome=review.outcome))


def fingerprint(value): return service.digest(service.canonical(value).encode())


def state(row,value=None,today=None):
    latest=row.lifecycle_decisions.order_by("revision").last()
    status=latest.status if latest else "not_assessed"
    reasons=[]
    if latest and status=="met":
        if latest.review_due_on is None or (today or timezone.localdate())>=latest.review_due_on: reasons.append("review_due")
        current=context(row,value)
        if fingerprint(current)!=latest.input_sha256: reasons.append("support_changed")
        if not current["inputs"]["source_current"]: reasons.append("source_not_current")
        # Metadata alone cannot prove the stored original still matches its hash.
        try:
            for ref in current["inputs"]["evidence"]:
                private_storage.evidence_bytes(shared_evidence.version(row.case_id,ref["id"]),str(row.workspace_id))
            for task in current["tasks"]:
                for sub in task["submissions"]:
                    if sub["retest"]:
                        for ref in sub["retest"]["support"]["evidence"]:
                            private_storage.evidence_bytes(shared_evidence.version(sub["retest"]["case_id"],ref["id"]),str(row.workspace_id))
        except (service.Missing,service.Gone,service.Conflict,PermissionError): reasons.append("evidence_unavailable")
        if reasons: status="expired"
    return dict(status=status,recorded_status=latest.status if latest else None,
        decision_id=str(latest.pk) if latest else None,decision_revision=latest.revision if latest else None,
        approved_by_user_id=latest.actor_id if latest and latest.status=="met" else None,
        review_due_on=latest.review_due_on if latest else None,invalidation_reasons=reasons,
        scope="scoped evidence assessment; legal applicability remains separate and pending")


def current_run(row,value,run_id):
    current=value["assessment"]
    if not current or run_id!=current["id"] or not current["facts_current"] or not value["source_current"]:
        raise service.Conflict("Select the latest current assessment and source mapping")
    if current["review_status"]=="returned": raise service.Conflict("Returned assessment cannot support a lifecycle decision")
    from .db import queries
    snap=service.read_run(queries,value["case"],run_id)
    if snap["rule_version"]!=rules.version(value["case"]["control"]): raise service.Conflict("Assessment rule version is stale")
    if not any(p["id"]==row.source_id for p in snap["regulatory_basis"].values()):
        raise service.Conflict("Assessment does not include this requirement source")
    return snap


def approve_met(request,row,ctx,snapshot,due,basis):
    value=ctx["inputs"]
    if value["assessment"]["review_status"]!="accepted": raise service.Conflict("Met requires an independently accepted current assessment")
    findings=[f for f in snapshot["findings"] if f["check"]!="licence"]
    if not findings or any(f["status"] not in GOOD for f in findings):
        raise service.Conflict("Met requires all implemented non-licence checks to have supported outcomes")
    evidence_review=row.reviews.order_by("revision").last()
    if (not evidence_review or evidence_review.outcome!="supported" or evidence_review.input_sha256!=fingerprint(value)
            or (evidence_review.snapshot.get("run") or {}).get("id")!=value["assessment"]["id"]):
        raise service.Conflict("Met requires a current supported evidence review tied to this accepted run")
    if not due or due<=timezone.localdate() or not basis: raise Invalid("Supply a future review_due_on and reviewed schedule basis")
    if not value["evidence"] or any(v["source_superseded"] for v in value["links"]): raise service.Conflict("Met requires current evidence links")
    actors={snapshot["facts_confirmed_by"]}
    for ref in value["evidence"]:
        version=shared_evidence.version(row.case_id,ref["id"])
        if version.status not in service.PROCESSED or not private_storage.released(version) or shared_evidence.superseded(version): raise service.Conflict("Evidence must be current and released")
        private_storage.evidence_bytes(version,str(row.workspace_id)); actors.add(version.actor)
    from .db import queries
    for task in ctx["tasks"]:
        if task["status"]!="closed" or not task["submissions"]: raise service.Conflict("Resolve and independently close all related remediation tasks")
        sub=task["submissions"][-1]; retest=sub["retest"]
        if not retest or not retest["resolved"] or not sub["review"] or sub["review"]["outcome"]!="accept":
            raise service.Conflict("Closed tasks need successful retests and accepted fixes")
        if not retest["support"]["source_current"] or not retest["support"]["facts_current"]:
            raise service.Conflict("Retest source or supporting facts are no longer current")
        conf=service.latest_confirmation(queries,sub["case_id"])
        run=models.Run.objects.get(pk=retest["run_id"])
        snap=json.loads(run.snapshot); versions=service.versions(queries,sub["case_id"])
        if (not conf or conf["rev"]!=snap["fact_revision"] or json.loads(conf["versions"])!=[v["id"] for v in versions]
                or not shared_evidence.confirmation_current(conf,sub["case_id"])):
            raise service.Conflict("A remediation retest is stale")
        shared_evidence.fresh(sub["case_id"],[v["id"] for v in versions])
        for v in versions:
            if v["status"] not in service.PROCESSED: raise service.Conflict("Retest evidence processing is incomplete")
            private_storage.evidence_bytes(shared_evidence.version(sub["case_id"],v["id"]),str(row.workspace_id))
        actors.add(models.FixSubmission.objects.get(pk=sub["id"]).submitted_by)
    if request.principal["actor"] in actors: raise PermissionError("Met needs a reviewer independent of uploaders, fact confirmers and fix submitters")
    old=row.lifecycle_decisions.filter(status="met").order_by("revision").last()
    if old and timezone.localdate()>=old.review_due_on and old.run_id==snapshot.get("id",value["assessment"]["id"]):
        raise service.Conflict("Renewal after the review date needs a fresh assessment run")
    return evidence_review


@api("GET","POST")
@transaction.atomic
def lifecycle(request,rid):
    row=compliance.requirement(request.principal,rid)
    if request.method=="GET": return dict(requirement_id=str(row.pk),revision=row.revision,**state(row))
    if not request.user.is_authenticated: raise PermissionError("A named authenticated human must make lifecycle decisions")
    service.require_reviewer(request.principal)
    body=document(request)
    if set(body)!={"base_revision","status","reason","run_id","review_due_on","review_basis","acknowledge_scope"}:
        raise Invalid("Send base_revision, status, reason, run_id, review_due_on, review_basis and acknowledge_scope")
    compliance.revision(row,body)
    target=body["status"]
    if not isinstance(target,str) or target not in STATUSES-{"expired"}: raise Invalid("Invalid requested status; expiry is derived")
    if body["acknowledge_scope"] is not True: raise Invalid("Acknowledge scoped evidence progress, not a legal compliance determination")
    before=state(row)
    if target not in TRANSITIONS[before["status"]]: raise service.Conflict("Transition not permitted from the effective lifecycle status")
    reason=string(body["reason"],"decision reason",4000)
    due=date.fromisoformat(iso_day(body["review_due_on"])) if body["review_due_on"] is not None else None
    basis=string(body["review_basis"],"review schedule basis",4000) if body["review_basis"] else ""
    if target!="met" and (due or basis): raise Invalid("Review cycle fields are only for Met approval")
    ctx=context(row); value=ctx["inputs"]; delegation.require_cases(ctx["dependency_case_ids"])
    snapshot=None; evidence_review=None
    if target in ("met","gap_identified"):
        snapshot=current_run(row,value,string(body["run_id"],"assessment run ID",64))
    elif body["run_id"] is not None: raise Invalid("Only Met/gap decisions bind an assessment run")
    if target=="not_assessed" and value["evidence"]: raise service.Conflict("Evidence is present; use evidence_submitted or a reviewed gap")
    if target=="evidence_submitted" and not value["evidence"]: raise service.Conflict("Upload or link evidence first")
    if target=="gap_identified" and not any(f["check"]!="licence" and f["status"] not in GOOD for f in snapshot["findings"]):
        raise service.Conflict("No implemented evidence gap is present in this run")
    if target=="remediation_in_progress" and not any(t["status"] in ("open","in_progress") for t in ctx["tasks"]):
        raise service.Conflict("An open related remediation task is required")
    if target=="pending_retest" and not any(t["status"]=="awaiting_review" and t["submissions"] for t in ctx["tasks"]):
        raise service.Conflict("Submit a related fix before pending retest")
    if target=="met": evidence_review=approve_met(request,row,ctx,snapshot,due,basis)
    digest=fingerprint(ctx)
    if len(service.canonical(ctx).encode())>5*1024*1024: raise Invalid("Lifecycle support snapshot too large")
    compliance.advance(row,request.principal,"lifecycle_decided",reason,dict(from_status=before["status"],status=target,input_sha256=digest))
    models.RequirementLifecycleDecision.objects.create(requirement=row,revision=row.revision,from_status=before["status"],status=target,
        actor=request.user,reason=reason,run_id=body["run_id"],evidence_review=evidence_review,input_sha256=digest,snapshot=ctx,
        review_due_on=due,review_basis=basis)
    if fingerprint(context(row))!=digest: raise service.Conflict("Supporting inputs changed during decision")
    return dict(requirement_id=str(row.pk),revision=row.revision,**state(row))


@api("GET")
@transaction.atomic
def history(request,rid):
    row=compliance.requirement(request.principal,rid)
    return list(row.lifecycle_decisions.order_by("revision").values("id","revision","from_status","status","actor_id","reason",
        "run_id","evidence_review_id","input_sha256","snapshot","review_due_on","review_basis","created_at"))
