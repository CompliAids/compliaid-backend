"""Requirement-specific evidence reviews and reconciled workspace summaries."""
from .catalogue_contracts import REQUIREMENTS as CATALOGUE_REQUIREMENTS, BOUNDARIES as CATALOGUE_BOUNDARIES
import json
from collections import Counter
from datetime import date
from uuid import UUID
from django.db import transaction, IntegrityError
from django.db.models import F, Q
from django.utils import timezone
from . import models, service, planning, shared_evidence, private_storage, delegation
from .views import api, document
from .evidence import Invalid, iso_day, string

OUTCOMES={"supported","insufficient_evidence","conflicting_evidence","not_assessed"}
STATUSES=OUTCOMES|{"unreviewed","review_stale"}
FILTERS={"q","control","regulation","owner_user_id","status","evidence_status","due_before","due_after","overdue","assessment_id","lifecycle_status","requirement_key","audit_cycle_id","audit_year"}


def identifier(raw):
    try: return UUID(str(raw))
    except (ValueError,TypeError,AttributeError) as exc: raise Invalid("Invalid requirement/link ID") from exc


def cases(row):
    return shared_evidence.dependencies(row.case_id)


def visible(query):
    return query.filter(pk__in=[r.pk for r in query if delegation.cases_allowed(cases(r))])


def requirement(user,rid):
    row=models.WorkspaceRequirement.objects.select_related("case","source__edition").filter(pk=identifier(rid),workspace_id=identifier(user["workspace"])).first()
    if not row: raise service.Missing("Requirement unavailable")
    delegation.require_cases(cases(row))
    return row


def revision(row,body):
    if type(body.get("base_revision")) is not int or body["base_revision"]!=row.revision:
        raise service.Conflict("Requirement changed; refresh its revision")


def advance(row,user,action,reason,data=None,initial=False,**changes):
    if not initial:
        count=models.WorkspaceRequirement.objects.filter(pk=row.pk,revision=row.revision).update(revision=F("revision")+1,**changes)
        if count!=1: raise service.Conflict("Requirement changed; refresh its revision")
        row.refresh_from_db()
    models.RequirementEvent.objects.create(requirement=row,revision=row.revision,action=action,actor=user["actor"],
        reason=reason,data=data or {})
    models.AccessEvent.objects.create(workspace=user["workspace"],actor=user["actor"],case_id=row.case_id,
        resource="requirements/"+str(row.pk),operation=action)


def source_basis(case):
    from .db import queries
    conf=service.latest_confirmation(queries,case["id"])
    return service.regulatory_basis(queries,case,json.loads(conf["facts"]) if conf else [])


def inputs(row):
    from .db import queries
    case=service.get_case(queries,{"workspace":str(row.workspace_id)},row.case_id)
    versions=service.versions(queries,row.case_id)
    evidence=[]
    for v in versions:
        stored=models.Evidence.objects.select_related("case","blob").get(pk=v["id"])
        evidence.append(dict(id=v["id"],sha256=v["digest"],status=v["status"],storage_state=v["storage_state"],
            scan_revision=stored.blob.scan_revision if stored.blob_id else None,source_assessment_id=stored.case_id,
            source_superseded=stored.case_id!=row.case_id and shared_evidence.superseded(stored)))
    try:
        basis=source_basis(case)
        source=next((p for p in basis.values() if p["id"]==row.source_id),None)
        keys=("id","text","edition_sha256","dated_revision","publication_id","publication_sha256")
        source_current=bool(source and all(source.get(k)==row.source_snapshot.get(k) for k in keys))
    except (ValueError,service.Conflict,service.Missing): source_current=False
    conf=service.latest_confirmation(queries,row.case_id)
    latest=models.Run.objects.filter(case_id=row.case_id).order_by("-created","-pk").first()
    run=None
    if latest:
        snap=service.read_run(queries,case,latest.pk)
        run=dict(id=latest.pk,fingerprint=latest.fingerprint,review_status=snap["review_status"],
            fact_revision=snap["fact_revision"],facts_current=bool(conf and conf["rev"]==snap["fact_revision"] and
                json.loads(conf["versions"])==[v["id"] for v in versions] and
                shared_evidence.confirmation_current(conf,row.case_id) and
                snap.get("evidence_links",[])==shared_evidence.link_snapshot(row.case_id)),
            findings=[dict(check=f["check"],status=f["status"]) for f in snap["findings"]])
    owner_active=bool(row.owner_id and models.Membership.objects.filter(workspace_id=row.workspace_id,user_id=row.owner_id,
        active=True,user__is_active=True,role__in=["owner","admin","reviewer","contributor"]).exists())
    return dict(case=case,source_id=row.source_id,source_snapshot=row.source_snapshot,source_current=source_current,
        review_epoch=row.review_epoch,
        title=row.title,owner_user_id=row.owner_id,owner_active=owner_active,due_date=row.due_date.isoformat() if row.due_date else None,
        links=[dict(id=str(l.pk),evidence_id=l.evidence_id,source_superseded=shared_evidence.superseded(l.evidence))
               for l in row.evidence_links.select_related("evidence").filter(revoked_at__isnull=True).order_by("pk")],
        evidence=evidence,fact_revision=conf["rev"] if conf else 0,assessment=run)


def serialise(row,detail=False,today=None):
    today=today or timezone.localdate()
    value=inputs(row)
    fingerprint=service.digest(service.canonical(value).encode())
    review=row.reviews.order_by("-revision").first()
    state="unreviewed" if review is None else review.outcome if review.input_sha256==fingerprint else "review_stale"
    evidence=value["evidence"]
    evidence_state="none" if not evidence else "source_superseded" if any(v["source_superseded"] for v in evidence+value["links"]) else "blocked" if any(
        v["storage_state"] not in ("available","clean") or v["status"] not in service.PROCESSED for v in evidence) else "released"
    from . import remediation
    tasks=delegation.task_query(models.RemediationTask.objects.filter(source_run__case_id=row.case_id))
    result=dict(id=str(row.pk),assessment_id=row.case_id,control_id=row.case.control,revision=row.revision,title=row.title,
        owner_user_id=row.owner_id,owner_active=value["owner_active"],due_date=value["due_date"],overdue=bool(row.due_date and row.due_date<today),
        source_passage_id=row.source_id,regulation_source_ids=row.source.edition.ids,source_current=value["source_current"],
        review_status=state,evidence_status=evidence_state,active_evidence_links=len(value["links"]),
        assessment=value["assessment"],legal_review="pending",applicability="requires separate human review",
        task_status_counts=dict(Counter(tasks.values_list("status",flat=True))),
        last_review=None if review is None else dict(id=str(review.pk),outcome=review.outcome,revision=review.revision,
            reviewed_by=review.reviewed_by,created_at=review.created_at,reason=review.reason,
            assertion=review.snapshot.get("assertion"),input_sha256=review.input_sha256))
    if detail:
        result.update(source_snapshot=row.source_snapshot,current_inputs=value,current_input_sha256=fingerprint)
    from .control_lifecycle import state as lifecycle_state
    result["lifecycle"]=lifecycle_state(row,value,today)
    if row.case.control in ("C02","C03","C04","C10","C11","C12","C26","C27")+tuple(CATALOGUE_REQUIREMENTS): result["requirement_key"]=row.case.requirement_key
    return result


def allowed_rows(user):
    return visible(models.WorkspaceRequirement.objects.select_related("case","source__edition").filter(workspace_id=identifier(user["workspace"])))


def filtered(request):
    if set(request.GET)-FILTERS-{"limit","offset"}: raise Invalid("Unknown compliance filter")
    query=allowed_rows(request.principal)
    if request.GET.get("q"):
        q=string(request.GET["q"],"search",200)
        query=query.filter(Q(title__icontains=q)|Q(case__control__icontains=q)|Q(case__application__icontains=q)|Q(owner__email__icontains=q)|Q(source__edition__ids__icontains=q))
    from .audit_cycles import filter_ids
    cycle_ids = filter_ids(request, "assessment")
    if cycle_ids is not None:
        query = query.filter(case_id__in=cycle_ids)
    today=timezone.localdate(); request.compliance_as_of=today
    params=request.GET
    if params.get("control"): query=query.filter(case__control=string(params["control"],"control",20))
    if params.get("assessment_id"): query=query.filter(case_id=string(params["assessment_id"],"assessment ID",64))
    if "requirement_key" in params:
        from .processing_register import REQUIREMENTS
        from .dpia_rules import REQUIREMENTS as DPIA_REQUIREMENTS
        from .processor_rules import REQUIREMENTS as PROCESSOR_REQUIREMENTS
        from .response_inputs import REQUIREMENTS as RESPONSE_REQUIREMENTS
        from .control_registry import MODULES
        supported=set(REQUIREMENTS)|set(DPIA_REQUIREMENTS)|set(PROCESSOR_REQUIREMENTS)|set(RESPONSE_REQUIREMENTS)
        for module in set(MODULES.values()):
            contract=getattr(module,'REQUIREMENTS',{})
            if isinstance(contract,dict): supported.update(key for keys in contract.values() for key in keys)
            else: supported.update(contract)
        if params["requirement_key"] not in supported: raise Invalid("Invalid requirement_key")
        query=query.filter(case__requirement_key=params["requirement_key"])
    if "regulation" in params:
        reg=params["regulation"]
        if reg not in ("NDPA","GAID","CBN"): raise Invalid("regulation must be NDPA, GAID or CBN")
        query=query.filter(source__edition__ids__regex=r"(^|,)\s*"+({"NDPA":"P01","GAID":"P02","CBN":r"B[0-9]{2}"}[reg])+r"\s*(,|$)")
    if "owner_user_id" in params:
        value=params["owner_user_id"]
        if value=="unassigned": query=query.filter(owner__isnull=True)
        elif value.isascii() and value.isdigit() and int(value)>0: query=query.filter(owner_id=int(value))
        else: raise Invalid("owner_user_id must be a positive integer or unassigned")
    for field,lookup in (("due_before","due_date__lte"),("due_after","due_date__gte")):
        if field in params: query=query.filter(**{lookup:iso_day(params[field])})
    if "overdue" in params:
        if params["overdue"] not in ("true","false"): raise Invalid("overdue must be true or false")
        pred=Q(due_date__lt=today)
        query=query.filter(pred) if params["overdue"]=="true" else query.filter(~pred|Q(due_date__isnull=True))
    if "status" in params and params["status"] not in STATUSES: raise Invalid("Invalid requirement review status")
    from .control_lifecycle import STATUSES as LIFECYCLE_STATUSES
    if "lifecycle_status" in params and params["lifecycle_status"] not in LIFECYCLE_STATUSES: raise Invalid("Invalid lifecycle_status")
    if "evidence_status" in params and params["evidence_status"] not in ("none","released","blocked","source_superseded"):
        raise Invalid("Invalid evidence_status")
    results=[]
    for row in query.order_by("created_at","pk"):
        item=serialise(row,today=today)
        if "status" in params and item["review_status"]!=params["status"]: continue
        if "evidence_status" in params and item["evidence_status"]!=params["evidence_status"]: continue
        if "lifecycle_status" in params and item["lifecycle"]["status"]!=params["lifecycle_status"]: continue
        results.append(item)
    return results


@api("GET","POST")
@transaction.atomic
def collection(request):
    user=request.principal
    if request.method=="GET":
        rows=filtered(request)
        try: limit,offset=int(request.GET.get("limit",50)),int(request.GET.get("offset",0))
        except ValueError as exc: raise Invalid("Invalid pagination") from exc
        if not 1<=limit<=100 or not 0<=offset<=1000000: raise Invalid("Use limit 1..100 and offset 0..1000000")
        return dict(count=len(rows),limit=limit,offset=offset,requirements=rows[offset:offset+limit],as_of_date=request.compliance_as_of,
            scope_note="Only explicitly registered requirements are counted. Evidence review, legal applicability and control lifecycle are separate.")
    service.require_reviewer(user)
    from .db import queries
    body=document(request)
    if set(body)!={"assessment_id","source_passage_id","title","owner_user_id","due_date","reason"}:
        raise Invalid("Send assessment_id, source_passage_id, title, owner_user_id, due_date and reason")
    case=service.get_case(queries,user,string(body["assessment_id"],"assessment ID",64))
    return serialise(create_requirement(user,case,body),True)


def requirement_values(user,case,body):
    shared_evidence.require_access(case["id"])
    source=next((p for p in source_basis(case).values() if p["id"]==body["source_passage_id"]),None)
    if source is None or not source["text"].strip(): raise Invalid("Select an exact source passage from this assessment's current rule basis")
    if case['control'] in CATALOGUE_REQUIREMENTS:
        from .catalogue_rules import requirement_sources
        from .db import queries
        conf=service.latest_confirmation(queries,case['id'])
        if source['id'] not in requirement_sources(case['control'],case['requirement_key'],json.loads(conf['facts']) if conf else None):
            raise Invalid('Bind the published source for the selected authority, actor and requirement')
    elif case["control"] in ("C02","C03","C04","C10","C11","C12","C26","C27") and source["id"]!=source_basis(case)[case["requirement_key"]]["id"]:
        raise Invalid("Privacy requirement must bind the source for its selected requirement_key")
    owner=planning.owner_for(user,body["owner_user_id"])
    due=iso_day(body["due_date"]) if body["due_date"] is not None else None
    if models.WorkspaceRequirement.objects.filter(case_id=case["id"]).exists():
        raise service.Conflict("This assessment already has a requirement; use a separate assessment for another requirement")
    return dict(workspace_id=identifier(user['workspace']),case_id=case['id'],source_id=source['id'],source_snapshot=source,
        title=string(body['title'],'title',300),owner=owner,due_date=date.fromisoformat(due) if due else None,created_by=user['actor'])


def create_requirement(user,case,body):
    values=requirement_values(user,case,body)
    try:
        with transaction.atomic():
            row=models.WorkspaceRequirement.objects.create(**values)
    except IntegrityError as exc: raise service.Conflict("Requirement was created concurrently; refresh") from exc
    advance(row,user,"created",string(body["reason"],"reason",4000),
        dict(title=row.title,owner_user_id=row.owner_id,due_date=values["due_date"].isoformat() if values["due_date"] else None,source_snapshot=values["source_snapshot"]),initial=True)
    return row


@api("GET","PATCH")
@transaction.atomic
def detail(request,rid):
    user=request.principal; row=requirement(user,rid)
    if request.method=="PATCH":
        service.require_reviewer(user); body=document(request); revision(row,body)
        if set(body)-{"base_revision","reason","title","owner_user_id","due_date"}: raise Invalid("Only requirement metadata can be updated")
        changes={}
        if "title" in body: changes["title"]=string(body["title"],"title",300)
        if "owner_user_id" in body: changes["owner_id"]=getattr(planning.owner_for(user,body["owner_user_id"]),"pk",None)
        if "due_date" in body: changes["due_date"]=iso_day(body["due_date"]) if body["due_date"] is not None else None
        if not changes: raise Invalid("Supply metadata to update")
        advance(row,user,"metadata_updated",string(body.get("reason"),"reason",4000),changes,**changes)
    return serialise(row,True)


@api("GET","POST")
@transaction.atomic
def links(request,rid):
    user=request.principal; row=requirement(user,rid)
    if request.method=="GET":
        return [dict(id=str(l.pk),evidence_id=l.evidence_id,source_assessment_id=l.evidence.case_id,
            filename=l.evidence.filename,seq=l.evidence.seq,sha256=l.evidence.digest,created_by=l.created_by,
            created_at=l.created_at,reason=l.reason,revoked_at=l.revoked_at,revoked_by=l.revoked_by)
            for l in row.evidence_links.select_related("evidence").order_by("created_at","pk")]
    service.require_reviewer(user); body=document(request); revision(row,body)
    if set(body)!={"base_revision","evidence_id","reason"}: raise Invalid("Send base_revision, evidence_id and reason")
    evidence=models.Evidence.objects.select_related("case","blob").filter(pk=string(body["evidence_id"],"evidence ID",64),case__workspace=str(row.workspace_id)).first()
    if not evidence: raise service.Missing("Evidence unavailable")
    link_evidence(user,row,evidence,body['reason'])
    return serialise(row,True)


def link_evidence(user,row,evidence,reason):
    delegation.require_cases({row.case_id,evidence.case_id})
    if evidence.status not in service.PROCESSED or not private_storage.released(evidence) or shared_evidence.superseded(evidence):
        raise service.Conflict("Link only a current, processed, released source version")
    private_storage.evidence_bytes(evidence,str(row.workspace_id))
    if row.evidence_links.filter(evidence=evidence,revoked_at__isnull=True).exists(): raise service.Conflict("This version is already linked")
    reason=string(reason,"link scope/relevance reason",4000)
    link=models.RequirementEvidenceLink.objects.create(requirement=row,evidence=evidence,created_by=user["actor"],reason=reason)
    advance(row,user,"evidence_linked",reason,dict(link_id=str(link.pk),evidence_id=evidence.pk,source_assessment_id=evidence.case_id,sha256=evidence.digest))
    # Preserve a held assessment's newly linked original even when restoring a backup
    # from before the relationship existed. This is protective intent, not a copied link.
    from . import recovery_journal
    for hold in models.LegalHold.objects.filter(workspace_id=row.workspace_id,scope="assessment",target_id=row.case_id,holdrelease__isnull=True):
        if evidence.pk not in hold.preserved_evidence_ids:
            hold.preserved_evidence_ids=sorted(set(hold.preserved_evidence_ids)|{evidence.pk})
            hold.save(update_fields=["preserved_evidence_ids"])
            recovery_journal.record("legal_hold",recovery_journal.hold_payload(hold))
    return link


@api("POST")
@transaction.atomic
def revoke_link(request,rid,lid):
    user=request.principal; row=requirement(user,rid); service.require_reviewer(user)
    body=document(request); revision(row,body)
    if set(body)!={"base_revision","reason"}: raise Invalid("Send base_revision and reason")
    link=row.evidence_links.filter(pk=identifier(lid),revoked_at__isnull=True).first()
    if not link: raise service.Missing("Active evidence link unavailable")
    link.revoked_at,link.revoked_by=timezone.now(),user["actor"]; link.save(update_fields=["revoked_at","revoked_by"])
    advance(row,user,"evidence_detached",string(body["reason"],"reason",4000),dict(link_id=str(link.pk),evidence_id=link.evidence_id))
    return serialise(row,True)


@api("GET","POST")
@transaction.atomic
def reviews(request,rid):
    user=request.principal; row=requirement(user,rid)
    if request.method=="GET":
        return list(row.reviews.order_by("revision").values("id","revision","outcome","reason","snapshot","input_sha256","reviewed_by","created_at"))
    service.require_reviewer(user); body=document(request); revision(row,body)
    if set(body)!={"base_revision","assertion","outcome","reason","citations","run_id"} or not isinstance(body["outcome"],str) or body["outcome"] not in OUTCOMES:
        raise Invalid("Send base_revision, assertion, outcome, reason, citations and run_id (or null)")
    assertion=string(body["assertion"],"the specific evidence assertion being reviewed",2000)
    value=inputs(row)
    raw=body["citations"]
    if not isinstance(raw,list) or len(raw)>1000: raise Invalid("Supply up to 1000 source citations")
    active={l.evidence_id for l in row.evidence_links.filter(revoked_at__isnull=True)}
    citations=[]; actors=set(); seen=set()
    for cite in raw:
        if not isinstance(cite,dict) or set(cite)!={"version","locator"}: raise Invalid("Each citation needs version and locator")
        eid,loc=string(cite["version"],"evidence version",64),string(cite["locator"],"locator",300)
        if eid not in active or (eid,loc) in seen: raise Invalid("Cite distinct locators on active linked versions")
        if eid not in {v["id"] for v in value["evidence"]}:
            raise service.Conflict("The linked version is no longer a current assessment input")
        version=shared_evidence.version(row.case_id,eid)
        private_storage.evidence_bytes(version,str(row.workspace_id))
        exhibit=models.Exhibit.objects.filter(version_id=eid,locator=loc).first()
        if not exhibit: raise Invalid("Citation locator unavailable")
        # Keep references, not another retained copy of the customer's extracted text.
        citations.append(dict(version=eid,locator=loc,sha256=version.digest,source_assessment_id=version.case_id))
        actors.add(version.actor); seen.add((eid,loc))
    bound=None
    if body["run_id"] is not None:
        run=models.Run.objects.filter(pk=string(body["run_id"],"run ID",64),case_id=row.case_id).first()
        if not run: raise service.Missing("Run unavailable for this requirement")
        from .db import queries
        bound=service.read_run(queries,value["case"],run.pk)
        if not any(p["id"]==row.source_id for p in bound["regulatory_basis"].values()): raise Invalid("Run does not assess this source passage")
        if (bound["fact_revision"]!=value["fact_revision"] or
                [v["id"] for v in bound["evidence"]]!=[v["id"] for v in value["evidence"]] or
                bound.get("evidence_links",[])!=shared_evidence.link_snapshot(row.case_id)):
            raise service.Conflict("Run inputs are stale")
        actors.add(bound["facts_confirmed_by"])
    if body["outcome"]=="supported":
        if value['case']['control'] in CATALOGUE_REQUIREMENTS:
            from .catalogue_rules import requirement_sources
            if not bound or row.source_id not in requirement_sources(value['case']['control'],value['case']['requirement_key'],bound['facts']):
                raise Invalid('Supported catalogue review requires a current run and the matching authority/actor source passage')
        if not citations or not value["source_current"] or any(v["source_superseded"] or v["storage_state"] not in ("available","clean") or v["status"] not in service.PROCESSED for v in value["evidence"]):
            raise service.Conflict("Supported review needs current released citations and a current source mapping")
        if user["actor"] in actors: raise PermissionError("A different reviewer must support evidence they did not upload/confirm")
    fingerprint=service.digest(service.canonical(value).encode())
    reason=string(body["reason"],"review reason",4000)
    run_reference=None if bound is None else dict(id=body["run_id"],fact_revision=bound["fact_revision"],review_status=bound["review_status"])
    snapshot=dict(inputs=value,assertion=assertion,citations=citations,run=run_reference,legal_review="pending",
        meaning="Support for the stated evidence assertion; not whole-control performance, legal applicability approval or Met")
    if len(service.canonical(snapshot).encode())>5*1024*1024: raise Invalid("Review snapshot too large")
    advance(row,user,"evidence_reviewed",reason,dict(outcome=body["outcome"],input_sha256=fingerprint))
    models.RequirementReview.objects.create(requirement=row,revision=row.revision,outcome=body["outcome"],reason=reason,
        snapshot=snapshot,input_sha256=fingerprint,reviewed_by=user["actor"])
    if service.digest(service.canonical(inputs(row)).encode())!=fingerprint: raise service.Conflict("Inputs changed during review")
    return serialise(row,True)


@api("GET")
@transaction.atomic
def history(request,rid):
    row=requirement(request.principal,rid)
    return list(row.events.order_by("revision").values("revision","action","actor","reason","data","created_at"))


@api("GET")
@transaction.atomic
def summary(request):
    if set(request.GET)-FILTERS: raise Invalid("Summary accepts filters, not pagination")
    rows=filtered(request)
    tasks=Counter()
    for row in rows: tasks.update(row["task_status_counts"])
    today=request.compliance_as_of.isoformat()
    return dict(requirements=len(rows),as_of_date=today,review_status_counts=dict(Counter(r["review_status"] for r in rows)),
        lifecycle_status_counts=dict(Counter(r["lifecycle"]["status"] for r in rows)),
        evidence_status_counts=dict(Counter(r["evidence_status"] for r in rows)),
        assessment_review_counts=dict(Counter(r["assessment"]["review_status"] if r["assessment"] else "not_run" for r in rows)),
        legal_review_counts=dict(Counter(r["legal_review"] for r in rows)),task_status_counts=dict(tasks),
        source_counts=dict(current=sum(r["source_current"] for r in rows),not_current=sum(not r["source_current"] for r in rows)),
        owner_counts=dict(Counter(str(r["owner_user_id"]) if r["owner_user_id"] is not None else "unassigned" for r in rows)),
        due=dict(overdue=sum(r["overdue"] for r in rows),due_today=sum(r["due_date"]==today for r in rows),
            upcoming=sum(bool(r["due_date"] and r["due_date"]>today) for r in rows),unscheduled=sum(r["due_date"] is None for r in rows)),
        active_evidence_links=sum(r["active_evidence_links"] for r in rows),
        distinct_linked_evidence_versions=models.RequirementEvidenceLink.objects.filter(
            requirement_id__in=[r["id"] for r in rows],revoked_at__isnull=True).values("evidence_id").distinct().count(),
        scope_note="Counts cover the same visible filtered requirements. Lifecycle decisions are scoped evidence decisions, not legal approval or an organisation-wide compliance score.")
