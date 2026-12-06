"""Deterministic document versions, independent human approval and ephemeral final ZIPs."""
import io
import json
import zipfile
from django.db import transaction
from django.db.models import F
from django.http import HttpResponse
from . import models, service, delegation, document_inputs as inputs, document_templates as templates, document_schemas as schemas
from .planning import uid, freeze
from .views import api, document
from .evidence import Invalid, string


def cases(row):
    result=set()
    for v in row.versions.select_related("inputs"): result.update(inputs.cases(v.inputs))
    return result


def get_document(user,did):
    row=models.WorkspaceDocument.objects.filter(pk=uid(did),workspace_id=uid(user["workspace"])).first()
    if not row: raise service.Missing("Workspace document unavailable")
    inputs.require_access(cases(row))
    return row


def get_version(row,revision):
    v=row.versions.select_related("document","template","inputs__record").filter(revision=revision).first()
    if not v: raise service.Missing("Document version unavailable")
    return v


def basis(version):
    templates.intact(version); templates.eligible(version.template); inputs.eligible(version.inputs)
    input_review=version.inputs.reviews.get(outcome="approved")
    template_review=version.template.reviews.get(outcome="approved")
    return dict(document_id=str(version.document_id),revision=version.document.revision,review_epoch=version.document.review_epoch,
        template_id=str(version.template_id),template_sha256=version.template.sha256,template_review_id=str(template_review.pk),
        input_id=str(version.inputs_id),input_sha256=version.inputs.sha256,input_review_id=str(input_review.pk),
        input_support=inputs.basis(version.inputs))


def status(version):
    recorded=templates.state(version)
    if recorded=="withdrawn": return recorded
    try: current=version.document.revision==version.revision and inputs.fingerprint(basis(version))==version.support_sha256
    except (service.Conflict,service.Missing,service.Gone,Invalid,PermissionError): current=False
    return recorded if current else "stale"


def serialise(v):
    templates.intact(v)
    return dict(id=str(v.pk),document_id=str(v.document_id),revision=v.revision,kind=v.document.kind,status=status(v),recorded_status=templates.state(v),
        sha256=v.sha256,support_sha256=v.support_sha256,template_id=str(v.template_id),input_version_id=str(v.inputs_id),
        payload=v.payload,created_by_user_id=v.created_by_id,created_at=v.created_at,
        history=list(v.reviews.order_by("created_at","pk").values("outcome","actor_id","reason","payload_sha256","created_at")))


def rendered(template,facts):
    data={**facts.payload["data"],"organisation_name":facts.payload["profile"]["legal_name"],"registered_address":facts.payload["profile"]["registered_address"]}
    def replacement(match):
        key=match[1]; value=data.get(key)
        if value in (None,"",[]): return "[MISSING: "+key+"]"
        if isinstance(value,list):
            return "\n\n".join("\n".join(k.replace("_"," ")+": "+(str(row[k]) if row[k] is not None else "[MISSING]") for k in sorted(row)) for row in value)
        return value
    return [dict(heading=s["heading"],text=schemas.TOKEN.sub(replacement,s["text"])) for s in template.payload["sections"]]


def new_version(request,row,body):
    if set(body)!={"base_revision","template_id","input_version_id","reason"}: raise Invalid("Send base_revision, template_id, input_version_id and reason")
    if type(body["base_revision"]) is not int or body["base_revision"]!=row.revision: raise service.Conflict("Document revision changed; refresh")
    template=templates.lookup(request,body["template_id"]); templates.eligible(template)
    facts=models.DocumentInputVersion.objects.select_related("record").filter(pk=uid(body["input_version_id"]),record__workspace_id=row.workspace_id,record__organisation_id=row.organisation_id).first()
    if not facts: raise service.Missing("Document inputs unavailable")
    inputs.require_access(inputs.record_cases(facts.record)); inputs.eligible(facts)
    if template.kind!=row.kind: raise Invalid("Template kind differs from this document")
    missing=schemas.missing(facts.payload["data"],template.payload["required_fields"])
    payload=dict(title=row.title,kind=row.kind,scope=facts.payload["scope"],sections=rendered(template,facts),missing_fields=missing,
        template=dict(id=str(template.pk),revision=template.revision,sha256=template.sha256),
        inputs=dict(id=str(facts.pk),revision=facts.revision,sha256=facts.sha256),reason=string(body["reason"],"draft reason",4000),
        meaning="A document draft from reviewed customer statements; not evidence that procedures operate or legal certification")
    if len(service.canonical(payload).encode())>4*1024*1024: raise Invalid("Rendered draft too large")
    if models.WorkspaceDocument.objects.filter(pk=row.pk,revision=row.revision).update(revision=F("revision")+1)!=1: raise service.Conflict("Document changed during generation")
    row.refresh_from_db()
    v=models.WorkspaceDocumentVersion.objects.create(document=row,revision=row.revision,template=template,inputs=facts,payload=payload,
        sha256=inputs.fingerprint(payload),support_sha256="",created_by=request.user)
    v.support_sha256=inputs.fingerprint(basis(v)); v.save(update_fields=["support_sha256"])
    inputs.audit(request,row.pk,"document_drafted")
    return v


@api("GET","POST")
@transaction.atomic
def collection(request):
    inputs.human(request,write=request.method!="GET")
    if request.method=="GET":
        rows=models.WorkspaceDocument.objects.filter(workspace_id=uid(request.principal["workspace"])).order_by("created_at","pk")
        return [dict(id=str(r.pk),title=r.title,kind=r.kind,organisation_id=str(r.organisation_id),revision=r.revision) for r in rows if inputs.can_access(cases(r))][:100]
    body=document(request)
    if set(body)!={"title","template_id","input_version_id","reason"}: raise Invalid("Send title, template_id, input_version_id and reason")
    facts=models.DocumentInputVersion.objects.select_related("record").filter(pk=uid(body["input_version_id"]),record__workspace_id=uid(request.principal["workspace"])).first()
    if not facts: raise service.Missing("Document inputs unavailable")
    template=templates.lookup(request,body["template_id"])
    row=models.WorkspaceDocument.objects.create(workspace_id=uid(request.principal["workspace"]),organisation_id=facts.record.organisation_id,
        kind=template.kind,title=string(body["title"],"document title",300),created_by=request.user)
    return serialise(new_version(request,row,dict(base_revision=0,template_id=body["template_id"],input_version_id=body["input_version_id"],reason=body["reason"])))


@api("GET")
@transaction.atomic
def detail(request,did):
    inputs.human(request,write=False)
    row=get_document(request.principal,did); inputs.audit(request,row.pk,"document_viewed")
    return dict(id=str(row.pk),title=row.title,kind=row.kind,organisation_id=str(row.organisation_id),revision=row.revision,
        versions=[serialise(v) for v in row.versions.select_related("document","template","inputs__record").order_by("revision")])


@api("POST")
@transaction.atomic
def revise(request,did):
    inputs.human(request)
    return serialise(new_version(request,get_document(request.principal,did),document(request)))


@api("POST")
@transaction.atomic
def decide(request,did,revision,action):
    inputs.human(request,review=True)
    row=get_document(request.principal,did); v=get_version(row,revision)
    support=""
    if action=="approved":
        support=inputs.fingerprint(basis(v))
        if row.revision!=revision or support!=v.support_sha256: raise service.Conflict("Draft support changed; generate and review a new version")
        if v.payload["missing_fields"]: raise service.Conflict("Complete missing required fields before final approval")
        actors={v.created_by_id,v.inputs.created_by_id}
        actors.update(int(actor[5:]) for actor in models.Evidence.objects.filter(pk__in=[r["version"] for r in v.inputs.payload["citations"]]).values_list("actor",flat=True) if actor.startswith("user:") and actor[5:].isdigit())
        if request.user.pk in actors: raise PermissionError("An independent named human must approve the final document")
    templates.review_record(v,request,action,support)
    if action=="approved" and inputs.fingerprint(basis(v))!=support: raise service.Conflict("Draft support changed during approval")
    inputs.audit(request,v.pk,"document_"+action)
    return serialise(v)


@api("GET")
@transaction.atomic
def export(request,did,revision):
    inputs.human(request,write=False)
    row=get_document(request.principal,did); v=get_version(row,revision)
    if status(v)!="approved": raise service.Conflict("Final export requires the current approved document and unchanged support")
    approval=v.reviews.get(outcome="approved")
    text=row.title+"\n\n"+"\n\n".join(s["heading"]+"\n"+s["text"] for s in v.payload["sections"])+"\n"
    provenance=freeze(dict(document_id=str(row.pk),revision=v.revision,sha256=v.sha256,support_sha256=v.support_sha256,
        approved_by_user_id=approval.actor_id,approved_at=approval.created_at,template=templates.serialise(v.template),
        input_version=inputs.serialise(v.inputs),meaning=v.payload["meaning"]))
    files={"document.txt":text.encode(),"document.json":service.canonical(v.payload).encode(),"provenance.json":service.canonical(provenance).encode()}
    manifest={name:dict(sha256=service.digest(data),size=len(data)) for name,data in files.items()}
    files["manifest.json"]=service.canonical(manifest).encode()
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",zipfile.ZIP_DEFLATED) as archive:
        for name,data in sorted(files.items()):
            info=zipfile.ZipInfo(name,date_time=(2000,1,1,0,0,0)); info.compress_type=zipfile.ZIP_DEFLATED; archive.writestr(info,data)
    if status(v)!="approved": raise service.Conflict("Document support changed during export")
    inputs.audit(request,v.pk,"document_final_exported")
    response=HttpResponse(out.getvalue(),content_type="application/zip")
    response["Content-Disposition"]=f'attachment; filename="document-{row.pk}-v{revision}.zip"'
    response["X-Content-SHA256"]=service.digest(out.getvalue())
    return response
