"""Versioned, cited customer statements approved by a named independent reviewer."""
from django.db import transaction
from django.db.models import F
from . import models, service, organisations, delegation, shared_evidence, private_storage
from . import document_templates as templates, document_schemas as schemas
from .planning import uid, freeze
from .accounts import verified
from .views import api, document
from .evidence import Invalid, string, iso_day


def fingerprint(value): return service.digest(service.canonical(value).encode())


def human(request,review=False,write=True):
    if not request.user.is_authenticated: raise PermissionError("A named authenticated user is required")
    verified(request.user)
    if not write: return
    if review: service.require_reviewer(request.principal)
    elif request.principal["role"] not in ("reviewer","contributor"): raise PermissionError("Document author permission required")


def audit(request,resource,action):
    models.AccessEvent.objects.create(workspace=request.principal["workspace"],actor=request.principal["actor"],resource=str(resource),operation=action)


def cases(version):
    ids=set()
    for ref in version.payload["citations"]: ids.update(shared_evidence.dependencies(ref["assessment_id"]))
    return ids


def record_cases(row):
    ids=set()
    for v in row.versions.all(): ids.update(cases(v))
    return ids


def can_access(ids):
    grant=delegation.current()
    return not grant or grant.scope.get("workspace") is True or bool(ids) and delegation.cases_allowed(ids)


def require_access(ids):
    if not can_access(ids): raise service.Missing("Document inputs unavailable within this grant")


def get_record(user,iid):
    row=models.DocumentInput.objects.filter(pk=uid(iid),workspace_id=uid(user["workspace"])).first()
    if not row: raise service.Missing("Document inputs unavailable")
    require_access(record_cases(row))
    return row


def get_version(row,revision):
    value=row.versions.select_related("profile","record").filter(revision=revision).first()
    if not value: raise service.Missing("Document input version unavailable")
    return value


def verified_profile(record):
    p=organisations.current(record.organisation)
    if not p or not organisations.decision(p) or organisations.decision(p).outcome!="verified":
        raise service.Conflict("The latest company profile needs human verification")
    return p


def reference(user,raw,scope,profile,cache=None):
    cache=cache if cache is not None else {}
    if not isinstance(raw,dict) or set(raw)!={"field","assessment_id","version","locator"}: raise Invalid("Citation needs field, assessment_id, version and locator")
    if not isinstance(raw["field"],str) or raw["field"] not in schemas.FIELDS: raise Invalid("Citation names an unknown input field")
    from .db import queries
    cid=string(raw["assessment_id"],"source assessment ID",64)
    if ("case",cid) not in cache:
        case=service.get_case(queries,user,cid); shared_evidence.require_access(cid)
        cache["case",cid]=(case,{v["id"] for v in service.versions(queries,cid)})
    case,current=cache["case",cid]
    if (case["entity"]!=profile.legal_name or case["application"]!=scope["application"] or case["environment"]!=scope["environment"]
            or case["start"]>scope["start"] or case["end"]<scope["end"]): raise Invalid("Citation entity, application, environment or period differs from the input scope")
    eid=string(raw["version"],"evidence version",64); loc=string(raw["locator"],"locator",300)
    if eid not in current: raise service.Conflict("Cite a current evidence input")
    if ("evidence",cid,eid) not in cache:
        version=shared_evidence.version(cid,eid)
        if version.status not in service.PROCESSED or shared_evidence.superseded(version): raise service.Conflict("Citation evidence is not current and processed")
        if not version.blob_id: raise service.Conflict("Citation needs scanned private storage")
        if ("verified",eid) not in cache:
            total=cache.get("total_bytes",0)+version.blob.size
            if total>50*1024*1024: raise Invalid("Input citation originals exceed the 50 MiB validation limit")
            private_storage.evidence_bytes(version,user["workspace"])
            cache["verified",eid]=True; cache["total_bytes"]=total
        cache["evidence",cid,eid]=(version,dict(models.Exhibit.objects.filter(version_id=eid).values_list("locator","body")))
    version,exhibits=cache["evidence",cid,eid]
    if loc not in exhibits: raise Invalid("Citation locator unavailable")
    return dict(field=raw["field"],assessment_id=case["id"],version=eid,locator=loc,sha256=version.digest,
        exhibit_sha256=service.digest(exhibits[loc].encode()),source_assessment_id=version.case_id,
        processing_status=version.status,scan_revision=version.blob.scan_revision)


def basis(version):
    templates.intact(version)
    record=version.record
    p=verified_profile(record)
    profile=freeze(organisations.serialise(p))
    refs=[]; cache={}
    for ref in version.payload["citations"]:
        current=reference(dict(workspace=str(record.workspace_id)),{k:ref[k] for k in ("field","assessment_id","version","locator")},version.payload["scope"],p,cache)
        if current!=ref: raise service.Conflict("Cited source changed")
        refs.append(current)
    return dict(record_id=str(record.pk),revision=record.revision,review_epoch=record.review_epoch,profile=profile,citations=refs)


def eligible(version):
    if templates.state(version)!="approved": raise service.Conflict("Select approved, non-withdrawn customer inputs")
    if version.record.revision!=version.revision or fingerprint(basis(version))!=version.support_sha256:
        raise service.Conflict("Input support changed; create and review a new input version")
    return version


def status(version):
    recorded=templates.state(version)
    try: current=version.record.revision==version.revision and fingerprint(basis(version))==version.support_sha256
    except (service.Conflict,service.Missing,service.Gone,Invalid,PermissionError): current=False
    return recorded if current or recorded=="withdrawn" else "stale"


def serialise(version):
    templates.intact(version)
    return dict(id=str(version.pk),input_id=str(version.record_id),revision=version.revision,status=status(version),recorded_status=templates.state(version),
        sha256=version.sha256,support_sha256=version.support_sha256,payload=version.payload,created_by_user_id=version.created_by_id,
        created_at=version.created_at,history=list(version.reviews.order_by("created_at","pk").values("outcome","actor_id","reason","created_at")))


def create_version(request,row,body):
    if set(body)!={"base_revision","scope","data","citations","reason"}: raise Invalid("Send base_revision, scope, data, citations and reason")
    if type(body["base_revision"]) is not int or body["base_revision"]!=row.revision: raise service.Conflict("Input revision changed; refresh")
    scope=body["scope"]
    if not isinstance(scope,dict) or set(scope)!={"application","environment","start","end"}: raise Invalid("Scope needs application, environment, start and end")
    scope=dict(application=string(scope["application"],"application",300),environment=string(scope["environment"],"environment",300),
        start=iso_day(scope["start"]),end=iso_day(scope["end"]))
    if scope["end"]<scope["start"]: raise Invalid("Invalid input period")
    data=schemas.values(body["data"]); profile=verified_profile(row)
    raw=body["citations"]
    if not isinstance(raw,list) or len(raw)>500: raise Invalid("Supply up to 500 citations")
    cache={}
    refs=[reference(request.principal,r,scope,profile,cache) for r in raw]
    identities=[(r["field"],r["assessment_id"],r["version"],r["locator"]) for r in refs]
    if len(set(identities))!=len(identities) or any(r["field"] not in data for r in refs): raise Invalid("Citations must be distinct and name supplied fields")
    profile_data=freeze(organisations.serialise(profile))
    payload=dict(scope=scope,data=data,citations=refs,profile={k:profile_data[k] for k in ("version_id","revision","legal_name","registered_address","status")},
        reason=string(body["reason"],"input revision reason",4000))
    require_access(set().union(*(shared_evidence.dependencies(r["assessment_id"]) for r in refs)) if refs else set())
    if len(service.canonical(payload).encode())>4*1024*1024: raise Invalid("Document input snapshot too large")
    if models.DocumentInput.objects.filter(pk=row.pk,revision=row.revision).update(revision=F("revision")+1)!=1: raise service.Conflict("Input revision changed")
    row.refresh_from_db()
    v=models.DocumentInputVersion.objects.create(record=row,revision=row.revision,profile=profile,payload=payload,sha256=fingerprint(payload),support_sha256="",created_by=request.user)
    v.support_sha256=fingerprint(basis(v)); v.save(update_fields=["support_sha256"])
    audit(request,row.pk,"document_inputs_versioned")
    return v


@api("GET","POST")
@transaction.atomic
def collection(request):
    human(request,write=request.method!="GET")
    if request.method=="GET":
        rows=models.DocumentInput.objects.filter(workspace_id=uid(request.principal["workspace"])).order_by("created_at","pk")
        return [dict(id=str(r.pk),title=r.title,organisation_id=str(r.organisation_id),revision=r.revision) for r in rows if can_access(record_cases(r))][:100]
    body=document(request)
    if set(body)!={"organisation_id","title","version"}: raise Invalid("Send organisation_id, title and version")
    org=organisations.organisation(request.principal,uid(body["organisation_id"]))
    row=models.DocumentInput.objects.create(workspace_id=uid(request.principal["workspace"]),organisation=org,
        title=string(body["title"],"input title",300),created_by=request.user)
    if not isinstance(body["version"],dict): raise Invalid("version must be an object")
    return serialise(create_version(request,row,body["version"]))


@api("GET")
@transaction.atomic
def detail(request,iid):
    human(request,write=False)
    row=get_record(request.principal,iid)
    audit(request,row.pk,"document_inputs_viewed")
    return dict(id=str(row.pk),title=row.title,organisation_id=str(row.organisation_id),revision=row.revision,
        versions=[serialise(v) for v in row.versions.order_by("revision")])


@api("POST")
@transaction.atomic
def revise(request,iid):
    human(request)
    return serialise(create_version(request,get_record(request.principal,iid),document(request)))


@api("POST")
@transaction.atomic
def decide(request,iid,revision,action):
    human(request,review=True)
    row=get_record(request.principal,iid); version=get_version(row,revision)
    support=""
    if action=="approved":
        current=basis(version); support=fingerprint(current)
        if row.revision!=revision or support!=version.support_sha256: raise service.Conflict("Input support changed; revise before approval")
        cited={r["field"] for r in version.payload["citations"]}
        if any(value not in (None,"",[]) and field not in cited for field,value in version.payload["data"].items()): raise Invalid("Every populated customer field needs a supporting citation")
        actors={"user:"+str(version.created_by_id)}
        actors.update(models.Evidence.objects.filter(pk__in=[r["version"] for r in version.payload["citations"]]).values_list("actor",flat=True))
        if request.principal["actor"] in actors: raise PermissionError("Input reviewer must be independent of author and cited uploaders")
    templates.review_record(version,request,action,support)
    if action=="approved" and fingerprint(basis(version))!=support: raise service.Conflict("Input support changed during review")
    audit(request,version.pk,"document_inputs_"+action)
    return serialise(version)
