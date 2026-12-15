"""Versioned plans and source-specific applicability reviews."""
from .catalogue_contracts import REQUIREMENTS as CATALOGUE_REQUIREMENTS, BOUNDARIES as CATALOGUE_BOUNDARIES
import json
import re
from datetime import date
from uuid import UUID

from django.core.serializers.json import DjangoJSONEncoder
from django.forms.models import model_to_dict
from django.utils import timezone

from . import models, organisations, service, control_registry as registry
from .evidence import Invalid, iso_day, string
from .views import api, document

PLAN_FIELDS=("name","activity","application","environment","start","end")
CADENCES={"unknown","ad_hoc","monthly","quarterly","annually","custom"}
B02="057d6c205c03a37ab03ea761fb51ac2e7c4c6eff454cbae1d182cacd73031ade"


def suggested_sources(control):
    if control in ("C02","C03","C04","C06","C07","C10","C11","C12","C26","C27")+tuple(CATALOGUE_REQUIREMENTS):
        from .privacy_sources import SOURCES
        return list(dict.fromkeys(SOURCES[control].values()))
    return [B02+"/"+loc for loc in (*registry.PROVISIONS[control], "page:5")] if control in registry.SUPPORTED else []


def freeze(value):
    return json.loads(json.dumps(value,cls=DjangoJSONEncoder))


def uid(raw):
    try:
        return UUID(str(raw))
    except (ValueError,TypeError) as exc:
        raise Invalid("Provide a valid UUID.") from exc


def plan_for(user,pid):
    plan=models.CompliancePlan.objects.filter(pk=pid,organisation__workspace=user["workspace"]).first()
    if not plan:
        raise service.Missing("Compliance plan unavailable")
    return plan


def item_for(plan,iid):
    item=plan.items.select_related("control").filter(pk=iid).first()
    if not item:
        raise service.Missing("Planned control unavailable")
    return item


def latest(record):
    return record.revisions.order_by("-revision").first()


def revision_check(raw, version):
    if type(raw) is not int or raw != (version.revision if version else 0):
        raise service.Conflict("Revision changed. Refresh before continuing.")


def profile_snapshot(company):
    profile=organisations.current(company)
    if profile is None:
        raise Invalid("The organisation needs a company profile.")
    return {"id":profile.pk,**freeze(organisations.serialise(profile))}


def licence_snapshot(company, ids):
    if not isinstance(ids,list) or len(ids)>50 or any(type(i) is not int for i in ids) or len(set(ids))!=len(ids):
        raise Invalid("licence_version_ids must be a unique list of up to 50 integer version IDs.")
    records={v.pk:v for v in models.LicenceVersion.objects.filter(pk__in=ids,licence__organisation=company)}
    if len(records)!=len(ids):
        raise Invalid("All licence versions must belong to the plan's organisation.")
    return [{"id":i,"licence_id":str(records[i].licence_id),**freeze(organisations.serialise(records[i]))} for i in ids]


def plan_values(user,plan,body):
    values={name:string(body.get(name),name,2000 if name=="activity" else 300)
            for name in ("name","activity","application","environment")}
    if len(values["name"])>200:
        raise Invalid("Plan name must be at most 200 characters.")
    start,end=iso_day(body.get("start")),iso_day(body.get("end"))
    if start>end:
        raise Invalid("Plan end must follow its start date.")
    return dict(**values,start=start,end=end,
        company_snapshot=profile_snapshot(plan.organisation),
        licence_snapshots=licence_snapshot(plan.organisation,body.get("licence_version_ids",[])),
        created_by=user["actor"])


def save_plan(user,plan,body,base):
    revision_check(base,latest(plan))
    return models.PlanRevision.objects.create(plan=plan,revision=base+1,**plan_values(user,plan,body))


def source_snapshots(control, ids):
    if ids is None:
        ids=suggested_sources(control.pk)
    if not isinstance(ids,list) or len(ids)>30 or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):
        raise Invalid("source_passage_ids must be a unique list of up to 30 indexed passage IDs.")
    passages={p.pk:p for p in models.Passage.objects.select_related("edition").filter(pk__in=ids)}
    tags=set(re.findall(r"\b[BPFSLT]\d{2}\b",control.mapping or ""))
    result=[]
    for pid in ids:
        p=passages.get(pid)
        if p is None or not p.text or p.edition.quality=="unverified":
            raise Invalid("Source passages must have indexed text and an eligible source edition.")
        if tags and not tags.intersection(p.edition.ids.split(",")):
            raise Invalid("A source passage is outside this control's catalogue source references.")
        result.append(dict(id=pid,edition=p.edition_id,source_ids=p.edition.ids,page=p.page,
                           locator=p.locator,text=p.text,transcription_status=p.quality))
    return result


def owner_for(user, raw):
    if raw is None:
        return None
    if type(raw) is not int or raw<=0:
        raise Invalid("owner_user_id must be an active member's integer user ID or null.")
    workspace=uid(user["workspace"])
    row=models.Membership.objects.select_related("user").filter(
        workspace_id=workspace,user_id=raw,active=True,user__is_active=True,
        role__in=["owner","admin","reviewer","contributor"]).first()
    if not row:
        raise Invalid("The control owner must be an active member of this workspace.")
    return row.user


def item_values(user,item,body,scope=None):
    cadence=body.get("cadence","unknown")
    if not isinstance(cadence,str) or cadence not in CADENCES:
        raise Invalid("Use unknown, ad_hoc, monthly, quarterly, annually or custom cadence.")
    basis=body.get("cadence_basis","")
    if not isinstance(basis,str) or len(basis)>4000 or (cadence!="unknown" and not basis.strip()):
        raise Invalid("A known cadence needs its customer policy or other schedule basis.")
    due=body.get("due_date")
    if due is not None:
        due=iso_day(due)
        plan=scope or latest(item.plan)
        if not plan.start<=date.fromisoformat(due)<=plan.end:
            raise Invalid("The review due date must lie within the plan period.")
    requests=body.get("evidence_requests",[])
    if not isinstance(requests,list) or len(requests)>100:
        raise Invalid("Supply up to 100 evidence requests.")
    requests=[string(text,"evidence request",2000) for text in requests]
    control_snapshot=model_to_dict(item.control)
    return dict(
        control_snapshot=control_snapshot,source_snapshots=source_snapshots(item.control,body.get("source_passage_ids")),
        owner=owner_for(user,body.get("owner_user_id")),cadence=cadence,cadence_basis=basis.strip(),
        due_date=due,evidence_requests=requests,created_by=user["actor"])


def save_item(user,item,body,base):
    revision_check(base,latest(item))
    return models.PlannedControlRevision.objects.create(item=item,revision=base+1,**item_values(user,item,body))


def stale_reasons(plan,version):
    reasons=[]
    if version.company_snapshot!=profile_snapshot(plan.organisation):
        reasons.append("Company profile or its verification changed. Refresh the plan snapshot.")
    for snapshot in version.licence_snapshots:
        current=models.LicenceVersion.objects.filter(licence_id=snapshot["licence_id"]).order_by("-revision").first()
        now={"id":current.pk,"licence_id":str(current.licence_id),**freeze(organisations.serialise(current))}
        # Expiry is evaluated against the plan period rather than today's date.
        old={k:v for k,v in snapshot.items() if k!="expired_as_of_today"}
        now.pop("expired_as_of_today",None)
        if old!=now and current.valid_from<=version.end:
            reasons.append("A selected licence or its verification changed. Refresh the plan snapshot.")
    return sorted(set(reasons))


def item_data(plan,item):
    version,scope=latest(item),latest(plan)
    review=models.ApplicabilityDecision.objects.filter(plan_revision=scope,item_revision=version).first()
    owner_active=False
    if version.owner_id:
        owner_active=models.Membership.objects.filter(workspace_id=uid(plan.organisation.workspace),
            user_id=version.owner_id,active=True,user__is_active=True,
            role__in=["owner","admin","reviewer","contributor"]).exists()
    stale=stale_reasons(plan,scope)
    if version.control_snapshot!=model_to_dict(item.control):
        stale.append("The control catalogue changed. Refresh the planned control.")
    if version.due_date and not scope.start<=version.due_date<=scope.end:
        stale.append("The review date is outside the current plan period. Update the control.")
    outcome=review.outcome if review and not stale else "unresolved"
    ready=(outcome=="applies" and owner_active and version.cadence!="unknown"
           and version.due_date is not None and bool(version.evidence_requests))
    review_data=None if not review else dict(outcome=review.outcome,rationale=review.rationale,
        reviewer_qualification=review.reviewer_qualification,reviewed_by=review.reviewed_by,reviewed_at=review.created_at)
    return dict(id=str(item.pk),control_id=item.control_id,revision=version.revision,plan_revision=scope.revision,
        control_snapshot=version.control_snapshot,source_passages=version.source_snapshots,
        owner_user_id=version.owner_id,owner_active=owner_active,cadence=version.cadence,
        cadence_basis=version.cadence_basis,due_date=version.due_date,evidence_requests=version.evidence_requests,
        applicability=outcome,legal_review="reviewed" if review and not stale and outcome!="unresolved" else "pending",
        licence_mapping=registry.applicability(item.control_id),decision=review_data,stale_reasons=stale,
        ready_for_evidence=bool(ready),execution_supported=item.control_id in registry.SUPPORTED,
        overdue=bool(version.due_date and version.due_date<timezone.localdate() and outcome=="applies"))


def plan_data(plan):
    version=latest(plan)
    return dict(id=str(plan.pk),organisation_id=str(plan.organisation_id),revision=version.revision,
        **{name:getattr(version,name) for name in PLAN_FIELDS},
        company_snapshot=version.company_snapshot,licence_snapshots=version.licence_snapshots,
        stale_reasons=stale_reasons(plan,version))


def audit(user,resource,action):
    organisations.event(user,resource,action)


@api("GET","POST")
def collection(request):
    user=request.principal
    if request.method=="GET":
        from .audit_cycles import filter_ids
        rows = models.CompliancePlan.objects.filter(organisation__workspace=user["workspace"])
        cycle_ids = filter_ids(request, "plan")
        if cycle_ids is not None:
            rows = rows.filter(pk__in=cycle_ids)
        return [plan_data(plan) for plan in rows.order_by("created_at","id")]
    body=document(request)
    company=organisations.organisation(user,uid(body.get("organisation_id")))
    plan=models.CompliancePlan.objects.create(organisation=company,created_by=user["actor"])
    save_plan(user,plan,body,0)
    audit(user,plan.pk,"plan_created")
    return plan_data(plan)


@api("GET","PUT")
def detail(request,pid):
    plan=plan_for(request.principal,pid)
    if request.method=="PUT":
        body=document(request)
        save_plan(request.principal,plan,body,body.get("base_revision"))
        audit(request.principal,pid,"plan_revised")
    return plan_data(plan)


@api("GET","POST")
def items(request,pid):
    plan=plan_for(request.principal,pid)
    if request.method=="GET":
        return [item_data(plan,item) for item in plan.items.select_related("control").order_by("control_id")]
    body=document(request)
    control=models.Control.objects.filter(pk=string(body.get("control_id"),"control ID")).first()
    if control is None:
        raise Invalid("Choose an indexed control from the catalogue.")
    if plan.items.filter(control=control).exists():
        raise service.Conflict("This control is already in the plan.")
    item=models.PlannedControl.objects.create(plan=plan,control=control)
    save_item(request.principal,item,body,0)
    audit(request.principal,item.pk,"planned_control_added")
    return item_data(plan,item)


@api("GET","PUT")
def item_detail(request,pid,iid):
    plan=plan_for(request.principal,pid)
    item=item_for(plan,iid)
    if request.method=="PUT":
        body=document(request)
        save_item(request.principal,item,body,body.get("base_revision"))
        audit(request.principal,iid,"planned_control_revised")
    return item_data(plan,item)


@api("POST")
def review(request,pid,iid):
    user=request.principal
    service.require_reviewer(user)
    if not user.get("can_review_applicability"):
        raise PermissionError("An owner must explicitly authorise you to review applicability.")
    plan=plan_for(user,pid)
    item=item_for(plan,iid)
    scope,version=latest(plan),latest(item)
    body=document(request)
    revision_check(body.get("plan_revision"),scope)
    revision_check(body.get("item_revision"),version)
    if models.ApplicabilityDecision.objects.filter(plan_revision=scope,item_revision=version).exists():
        raise service.Conflict("This revision was reviewed. Create a new revision before reconsidering.")
    outcome=body.get("outcome")
    if outcome not in ("applies","excluded","unresolved"):
        raise Invalid("Choose applies, excluded or unresolved.")
    if item.control_id in registry.MODULES and outcome != "unresolved":
        raise Invalid("This batch retains regulatory applicability pending human legal review. Record an unresolved decision.")
    if item_data(plan,item)["stale_reasons"]:
        raise service.Conflict("Refresh the plan and control snapshots before review.")
    if outcome!="unresolved":
        if not version.source_snapshots:
            raise Invalid("A resolved applicability decision needs exact source passages.")
        if item.control_id=="C08":
            if not {B02+"/III.1.1.b",B02+"/page:5"}.issubset({s["id"] for s in version.source_snapshots}):
                raise Invalid("C08 decisions need the review provision and the bank-scope passage.")
            if outcome=="applies":
                editions=[]
                for day in (scope.start,scope.end):
                    editions.append(models.ProvisionHistory.objects.filter(series="B02.III.1.1.b",
                        start_date__lte=day.isoformat()).order_by("-start_date").first())
                if (any(e is None for e in editions) or
                        any(e.passage_id!=B02+"/III.1.1.b" for e in editions) or editions[0].pk!=editions[1].pk):
                    raise Invalid("The period needs a different or split C08 source edition. Keep applicability unresolved.")
        verification=scope.company_snapshot.get("verification")
        if not verification or verification["outcome"]!="verified":
            raise Invalid("Verify the company profile before resolving applicability.")
        cbn=any(re.search(r"\bB\d{2}\b",source["source_ids"]) for source in version.source_snapshots)
        if cbn:
            valid=[s for s in scope.licence_snapshots if s.get("status")=="verified"
                   and s["valid_from"]<=scope.start.isoformat()
                   and (s["valid_until"] is None or s["valid_until"]>=scope.end.isoformat())]
            if not valid:
                raise Invalid("Confirm a verified licence covering the full plan period, or leave applicability unresolved.")
            if outcome=="applies" and item.control_id=="C08" and not any(" ".join(s["licence_class"].casefold().split()) in (
                    "commercial bank","merchant bank","non-interest bank","payment service bank") for s in valid):
                raise Invalid("The selected licence is outside the C08 bank-class mapping. Record a supported exclusion or unresolved decision.")
    models.ApplicabilityDecision.objects.create(plan_revision=scope,item_revision=version,outcome=outcome,
        rationale=string(body.get("rationale"),"rationale",6000),
        reviewer_qualification=string(body.get("reviewer_qualification"),"reviewer qualification",2000),
        reviewed_by=user["actor"])
    audit(user,iid,"applicability_reviewed")
    return item_data(plan,item)


@api("GET")
def history(request,pid,iid=None):
    plan=plan_for(request.principal,pid)
    if iid:
        item=item_for(plan,iid)
        configs=[dict(revision=v.revision,control_snapshot=v.control_snapshot,source_passages=v.source_snapshots,
            owner_user_id=v.owner_id,cadence=v.cadence,cadence_basis=v.cadence_basis,due_date=v.due_date,
            evidence_requests=v.evidence_requests,created_by=v.created_by,created_at=v.created_at)
            for v in item.revisions.order_by("revision")]
        decisions=[dict(plan_revision=d.plan_revision.revision,item_revision=d.item_revision.revision,
            outcome=d.outcome,rationale=d.rationale,reviewer_qualification=d.reviewer_qualification,
            reviewed_by=d.reviewed_by,reviewed_at=d.created_at)
            for d in models.ApplicabilityDecision.objects.select_related("plan_revision","item_revision")
                .filter(item_revision__item=item).order_by("created_at","id")]
        return {"revisions":configs,"decisions":decisions}
    return [dict(revision=v.revision,**{name:getattr(v,name) for name in PLAN_FIELDS},
                 company_snapshot=v.company_snapshot,licence_snapshots=v.licence_snapshots,
                 created_by=v.created_by,created_at=v.created_at) for v in plan.revisions.order_by("revision")]


@api("GET")
def summary(request,pid):
    plan=plan_for(request.principal,pid)
    controls=[item_data(plan,item) for item in plan.items.select_related("control").order_by("control_id")]
    return {"plan":plan_data(plan),"counts":{key:sum(c["applicability"]==key for c in controls)
            for key in ("applies","excluded","unresolved")},
            "ready_for_evidence":sum(c["ready_for_evidence"] for c in controls),
            "overdue":sum(c["overdue"] for c in controls),"controls":controls}


@api("GET")
def candidates(request,pid):
    plan=plan_for(request.principal,pid)
    return {"plan_revision":latest(plan).revision,
            "selection_basis":"Catalogue suggestions require a source-specific applicability review.",
            "controls":[dict(id=c.pk,title=c.title,mapping=c.mapping,
                suggested_source_passage_ids=suggested_sources(c.pk),
                applicability="unresolved",execution_supported=c.pk in registry.SUPPORTED)
                for c in models.Control.objects.order_by("id")]}
