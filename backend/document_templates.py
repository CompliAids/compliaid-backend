"""Independently reviewed, immutable declarative document template editions."""
import re
from django.utils import timezone
from . import models, service, security, delegation, document_schemas as schemas
from .accounts import account_api, verified
from .views import document
from .evidence import Invalid, string, iso_day
from .planning import uid


def state(row):
    outcomes=set(row.reviews.values_list("outcome",flat=True))
    return "withdrawn" if "withdrawn" in outcomes else "approved" if "approved" in outcomes else "returned" if "returned" in outcomes else "draft"


def intact(row):
    if service.digest(service.canonical(row.payload).encode())!=row.sha256: raise service.Conflict("Document payload integrity check failed")


def can_edit(user):
    return user.is_active and (user.is_staff or user.is_superuser) and (
        user.has_perm("backend.add_documenttemplate") or user.has_perm("backend.change_documenttemplate"))


def editor(request,permission):
    verified(request.user)
    if delegation.current() or not can_edit(request.user) or not request.user.has_perm("backend."+permission):
        raise PermissionError("Explicit platform document-template editorial authority required")
    device=security.device(request.user)
    if not device or not device.enabled or not security.recent(request): raise PermissionError("MFA and recent authentication required for template review")


def source_snapshot(pid):
    p=models.Passage.objects.select_related("edition").filter(pk=string(pid,"source passage ID",300)).first()
    if not p or not p.text or p.quality!="extracted" or p.edition.quality=="unverified": raise Invalid("Review a native-text indexed source passage")
    if service.digest(bytes(p.edition.original))!=p.edition_id: raise service.Conflict("Source edition integrity check failed")
    retrievals=list(models.Retrieval.objects.filter(hash=p.edition_id,issue__isnull=True).order_by("url","date").values("url","date","filename","resolved"))
    if not retrievals: raise Invalid("Template sources need provenance")
    for retrieval in retrievals:
        if not retrieval["url"].startswith("https://"): raise Invalid("Source URL must use HTTPS")
        iso_day(retrieval["date"][:10])
    return dict(id=p.pk,edition_sha256=p.edition_id,locator=p.locator,text=p.text,source_title=p.edition.title,retrievals=retrievals)


def eligible(row):
    intact(row)
    if state(row)!="approved": raise service.Conflict("Select an independently approved, non-withdrawn template")
    for p in row.payload["sources"]:
        current=source_snapshot(p["id"])
        if any(current[k]!=p[k] for k in ("id","edition_sha256","locator","text")): raise service.Conflict("Template source changed; review a new template edition")


def lookup(request,tid):
    row=models.DocumentTemplate.objects.filter(pk=uid(tid)).first()
    if not row or state(row) in ("draft","returned") and (delegation.current() or not can_edit(request.user)):
        raise service.Missing("Document template unavailable")
    return row


def serialise(row):
    intact(row)
    return dict(id=str(row.pk),key=row.key,revision=row.revision,kind=row.kind,status=state(row),sha256=row.sha256,
        payload=row.payload,created_by_user_id=row.created_by_id,created_at=row.created_at,
        history=list(row.reviews.order_by("created_at","pk").values("outcome","actor_id","reason","payload_sha256","created_at")))


@account_api("GET")
def schema(request):
    verified(request.user)
    return dict(kinds=schemas.KINDS,processing_activity_fields=sorted(schemas.ACTIVITY_FIELDS),
        blueprints={kind:[dict(heading="Organisation",text="{{ organisation_name }}")]+[
            dict(heading=field.replace("_"," ").title(),text="{{ "+field+" }}") for field in fields] for kind,fields in schemas.KINDS.items()},
        note="Neutral authoring blueprints only; source and independent human template approval are required before workspace drafting")


@account_api("GET","POST")
def collection(request):
    verified(request.user)
    if request.method=="GET":
        rows=models.DocumentTemplate.objects.order_by("key","-revision")
        if delegation.current() or not can_edit(request.user): rows=rows.filter(reviews__outcome="approved")
        return [serialise(r) for r in rows[:100]]
    editor(request,"add_documenttemplate")
    body=document(request)
    if set(body)!={"key","base_revision","kind","title","sections","source_passage_ids","review_basis"}: raise Invalid("Send key, base_revision, kind, title, sections, source_passage_ids and review_basis")
    key=string(body["key"],"template key",80)
    if not re.fullmatch(r"[a-z][a-z0-9_-]*",key): raise Invalid("Use an ASCII template key")
    latest=models.DocumentTemplate.objects.filter(key=key).order_by("revision").last()
    if type(body["base_revision"]) is not int or body["base_revision"]!=(latest.revision if latest else 0): raise service.Conflict("Template series changed; refresh base_revision")
    kind=string(body["kind"],"document kind",32)
    if latest and latest.kind!=kind: raise Invalid("Template series cannot change kind")
    sections=schemas.sections(body["sections"],kind)
    ids=body["source_passage_ids"]
    if not isinstance(ids,list) or not 1<=len(ids)<=20 or any(not isinstance(x,str) for x in ids) or len(set(ids))!=len(ids): raise Invalid("Supply 1..20 unique source passage IDs")
    payload=dict(title=string(body["title"],"template title",300),kind=kind,required_fields=list(schemas.KINDS[kind]),sections=sections,
        sources=[source_snapshot(pid) for pid in ids],review_basis=string(body["review_basis"],"template review basis",4000))
    if len(service.canonical(payload).encode())>4*1024*1024: raise Invalid("Template snapshot too large")
    row=models.DocumentTemplate.objects.create(key=key,revision=body["base_revision"]+1,kind=kind,payload=payload,
        sha256=service.digest(service.canonical(payload).encode()),created_by=request.user)
    return serialise(row)


@account_api("GET")
def detail(request,tid):
    verified(request.user)
    return serialise(lookup(request,tid))


def review_record(row,request,action,support=""):
    body=document(request)
    if set(body)!={"sha256","reason","acknowledge_review"} or body["sha256"]!=row.sha256 or body["acknowledge_review"] is not True:
        raise Invalid("Send the exact sha256, reason and acknowledge_review true")
    intact(row)
    if action=="withdrawn":
        if state(row)!="approved": raise service.Conflict("Only an approved record can be withdrawn")
    else:
        if state(row)!="draft": raise service.Conflict("Version was already reviewed; create a new immutable version")
        if row.created_by_id==request.user.pk: raise PermissionError("An independent named human must review this version")
    target="template" if isinstance(row,models.DocumentTemplate) else "inputs" if isinstance(row,models.DocumentInputVersion) else "draft"
    return models.DocumentReview.objects.create(**{target:row},outcome=action,reason=string(body["reason"],"review reason",4000),
        payload_sha256=row.sha256,support_sha256=support,actor=request.user)


@account_api("POST")
def decide(request,tid,action):
    editor(request,"change_documenttemplate")
    row=lookup(request,tid)
    if action=="approved":
        for p in row.payload["sources"]:
            current=source_snapshot(p["id"])
            if any(current[k]!=p[k] for k in ("id","edition_sha256","locator","text")): raise service.Conflict("Template source changed")
    review_record(row,request,action)
    return serialise(row)
