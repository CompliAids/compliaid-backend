"""Report-bound external review, returned originals and customer-triaged advisory tasks."""
import io
import json
import re
import zipfile
from datetime import date, timedelta
from django.db import transaction
from django.db.models import F, OuterRef, Subquery
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from . import models as m, delegation, reporting, signatures, service, planning, private_storage, jobs, notifications
from .db import queries
from .evidence import Invalid, string, iso_day, LIMIT, EXTENSIONS, extract
from .views import api, document
from .bulk_intake import safe_filename, writes

KINDS = ("filing_receipt", "final_audit_report", "remediation_plan", "registration_certificate")
REVIEWERS = ("owner", "admin", "reviewer")


def route_permissions(request,tail):
    path=tail.split('/',2)[2] if len(tail.split('/',2))==3 else ''
    if request.method=='GET' and (not path or path=='history' or re.fullmatch(r'(?:artifacts|submissions|deliverables)/[^/]+/download|manifests/[^/]+',path)):
        return {'reports.read'}|({'reports.download'} if path.endswith('/download') else set())
    if request.method=='POST' and (path in ('transition','recommendations') or re.fullmatch(r'artifacts/[^/]+/review',path)):
        return {'reports.read','auditor.review'}
    if (request.method=='POST' and path=='deliverables') or (request.method=='PUT' and re.fullmatch(r'deliverables/[^/]+/content',path)):
        return {'reports.read','deliverables.upload'}
    raise PermissionError('This auditor action requires customer authority or an explicit engagement capability')


def native(request):
    if delegation.current(): raise PermissionError("Customer workspace authority required")
    return reporting.reviewer(request)


def context(request, rid, hid, permission=None):
    report=reporting.report_for(request,rid,review_only=not delegation.current())
    engagement=m.AuditorEngagement.objects.select_related("handoff__grant","handoff__internal_signature","handoff__report").filter(pk=hid,handoff__report=report).first()
    if not engagement: raise service.Missing("Auditor workflow unavailable")
    grant=delegation.current()
    if grant:
        if engagement.handoff.grant_id!=grant.pk: raise service.Missing("Auditor engagement unavailable")
        signatures.validate_handoff(grant,report)
        delegation.permitted("reports.read",*([] if permission is None else [permission]))
    elif permission in ("auditor.review","deliverables.upload"):
        raise PermissionError("The specifically authorised external auditor must perform this action")
    return engagement


def source(eng):
    return dict(report_id=str(eng.handoff.report_id),handoff_id=str(eng.pk),
        snapshot_sha256=eng.handoff.report.snapshot_sha256,archive_sha256=eng.handoff.internal_signature.payload["archive_sha256"])


def initialise(handoff, require_review):
    eng=m.AuditorEngagement.objects.create(handoff=handoff,require_review=require_review)
    pack,_=signatures.checked_pack(handoff.report)
    if not 1<=len(pack.manifest["files"])<=200: raise Invalid("Use a review dossier with 1 to 200 artifacts")
    for entry in pack.manifest["files"]:
        ref=dict(**source(eng),**entry)
        ref['display_filename']=next((v['filename'] for v in handoff.report.snapshot['evidence']
            if v.get('sha256')==entry['sha256'] and entry['path'].startswith('evidence/')),entry['path'].rsplit('/',1)[-1])
        key=service.digest(service.canonical(ref).encode())
        m.AuditorArtifact.objects.create(engagement=eng,key=key,snapshot=ref)
    return eng


def advance(request,eng,base,action,data,state=None):
    if type(base) is not int or base!=eng.revision: raise service.Conflict("Auditor workflow changed; refresh its revision")
    changes=dict(revision=F("revision")+1)
    if state: changes.update(state=state,completion={},completion_sha256="")
    if not m.AuditorEngagement.objects.filter(pk=eng.pk,revision=base).update(**changes): raise service.Conflict("Auditor workflow changed")
    eng.refresh_from_db()
    m.AuditorEvent.objects.create(engagement=eng,revision=eng.revision,action=action,actor=request.user,data=planning.freeze(data))
    m.AccessEvent.objects.create(workspace=str(eng.handoff.report.workspace_id),actor=request.principal["actor"],
        resource="auditor/"+str(eng.pk),operation=action)


def notify(eng,action,event_id,task=None):
    rows=notifications.members(eng.handoff.report.workspace_id)
    rows=rows.filter(user_id=task.owner_id) if task else rows.filter(role__in=REVIEWERS)
    for member in rows:
        notification,created=m.Notification.objects.get_or_create(workspace_id=member.workspace_id,recipient_id=member.user_id,
            dedupe_key=service.digest(f"auditor:{eng.pk}:{action}:{event_id}:{member.user_id}".encode()),
            defaults=dict(auditor_engagement=eng,kind="auditor_update",title=action.replace("_"," ").capitalize(),data=dict(
                auditor_engagement_id=str(eng.pk),report_id=str(eng.handoff.report_id),auditor_task_id=str(task.pk) if task else None,
                task_url='/v1/auditor-tasks/'+str(task.pk) if task else '/v1/reports/'+str(eng.handoff.report_id),due_date=task.due_date.isoformat() if task else None)))
        pref=notifications.preference(member.workspace_id,member.user_id)
        if created and pref and pref.email_enabled: m.NotificationEmail.objects.create(notification=notification)


def artifact(eng,aid):
    row=eng.artifacts.filter(pk=aid).first()
    if not row: raise service.Missing("Artifact unavailable")
    if service.digest(service.canonical(row.snapshot).encode())!=row.key or row.snapshot['archive_sha256']!=source(eng)['archive_sha256']:
        raise service.Conflict('Artifact binding integrity changed')
    return row


def artifact_data(row):
    return dict(id=str(row.pk),key=row.key,status=row.status,snapshot=row.snapshot,
        latest_submission_id=str(row.latest_submission_id) if row.latest_submission_id else None,
        submissions=[dict(id=str(s.pk),evidence_id=s.evidence_id,sha256=s.sha256,note=s.note,approved_by_user_id=s.approved_by_id,
            filename=s.evidence.filename,created_at=s.created_at)
            for s in row.submissions.select_related('evidence').order_by("created_at","pk")])


def outcome(row):
    if row.content_status=='recovery_review': return 'recovery_review_required'
    review=row.reviews.order_by("pk").last()
    return review.outcome if review else "pending_review"


def deliverable_data(row):
    risk=m.ContentRiskObservation.objects.filter(deliverable=row).order_by("-created_at","-pk").first()
    return dict(content_risk_id=str(risk.pk) if risk else None,id=str(row.pk),kind=row.kind,version=row.version,filename=row.filename,sha256=row.sha256,size=row.size,
        metadata=row.metadata,processing=row.processing,content_status=row.content_status,storage_state=row.blob.state if row.blob_id else None,
        job_status=row.job.status if row.job_id else None,job_error_code=row.job.error_code if row.job_id else None,
        review_status=outcome(row),uploaded_by_user_id=row.uploaded_by_id,created_at=row.created_at,
        reviews=list(row.reviews.order_by("pk").values("outcome","sha256","reason","actor_id","created_at")),
        filing_assertions=list(row.filing_assertions.order_by("pk").values("status","sha256","reason","actor_id","created_at")))


def recommendation_data(row):
    return dict(id=str(row.pk),title=row.title,recommendation=row.recommendation,source=row.source_snapshot,status=row.status,
        task_id=str(row.task_id) if row.task_id else None,existing_task_id=str(row.existing_task_id) if row.existing_task_id else None)


def data(eng):
    return dict(**source(eng),revision=eng.revision,state=eng.state,require_review=eng.require_review,
        completion_sha256=eng.completion_sha256,capabilities=dict(artifact_review='auditor.review' in eng.handoff.grant.permissions,
            deliverables='deliverables.upload' in eng.handoff.grant.permissions),artifacts=[artifact_data(a) for a in eng.artifacts.order_by("key")],
        deliverables=[deliverable_data(d) for d in eng.deliverables.select_related("blob","job").order_by("kind","version")],
        recommendations=[recommendation_data(r) for r in eng.recommendations.order_by("created_at","pk")],
        return_manifests=list(eng.return_manifests.order_by("created_at").values("id","sha256","created_at")),
        legal_acceptance="pending_professional_review",note="Artifact decisions, filing assertions and advisory tasks are separate from compliance findings and legal approval.")


@api("GET")
def detail(request,rid,hid): return data(context(request,rid,hid))


@api("GET")
def history(request,rid,hid):
    eng=context(request,rid,hid)
    from .audit_cycles import page
    limit,offset=page(request);rows=eng.events.order_by("revision")
    if request.GET.get('artifact_id'):
        selected=artifact(eng,planning.uid(request.GET['artifact_id']))
        rows=rows.filter(data__artifact_id=str(selected.pk))
    return dict(count=rows.count(),events=list(rows.values("revision","action","actor_id","data","created_at")[offset:offset+limit]))


@api("GET")
def download_artifact(request,rid,hid,aid):
    eng=context(request,rid,hid,"reports.download");row=artifact(eng,aid)
    _,raw=signatures.checked_pack(eng.handoff.report)
    if service.digest(raw)!=row.snapshot["archive_sha256"]: raise service.Conflict("Signed archive changed")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive: content=archive.read(row.snapshot["path"])
    if service.digest(content)!=row.snapshot["sha256"] or len(content)!=row.snapshot["size"]: raise service.Conflict("Artifact integrity changed")
    response=HttpResponse(content,content_type="application/octet-stream")
    response["Content-Disposition"]='attachment; filename="artifact-'+row.key+'.bin"'
    response["X-Content-SHA256"]=row.snapshot["sha256"]
    return response


@api("POST")
def review_artifact(request,rid,hid,aid):
    eng=context(request,rid,hid,"auditor.review");row=artifact(eng,aid);body=document(request)
    if m.AuditSignature.objects.filter(handoff_id=eng.pk).exists(): raise service.Conflict("Countersigned artifact review is frozen; use a new handoff/report")
    if set(body)!={"base_revision","action","note","submission_id"}: raise Invalid("Send base_revision, action, note and submission_id (or null)")
    action=body["action"]
    if action not in ("comment","verified","flagged","clarification_requested"): raise Invalid("Invalid artifact review action")
    if body["submission_id"]!=(str(row.latest_submission_id) if row.latest_submission_id else None): raise service.Conflict("Review the current exact resubmission")
    signatures.checked_pack(eng.handoff.report)
    if row.latest_submission_id:
        sub=row.latest_submission
        if sub.evidence.digest!=sub.sha256: raise service.Conflict("Resubmission digest changed")
        private_storage.evidence_bytes(sub.evidence,str(eng.handoff.report.workspace_id))
    note=string(body["note"],"review note",2000)
    advance(request,eng,body.get("base_revision"),action,dict(artifact_id=str(row.pk),artifact=row.snapshot,
        submission_id=body["submission_id"],note=note),"in_review")
    if action!="comment": row.status=action;row.save(update_fields=["status"])
    if action in ("flagged","clarification_requested"): notify(eng,action,eng.revision)
    return data(eng)


@api("POST")
def resubmit(request,rid,hid,aid):
    native(request);eng=context(request,rid,hid);row=artifact(eng,aid);body=document(request)
    if m.AuditSignature.objects.filter(handoff_id=eng.pk).exists(): raise service.Conflict("Countersigned artifact review is frozen")
    if set(body)!={"base_revision","evidence_id","note","approve_external_share"} or body["approve_external_share"] is not True:
        raise Invalid("Send base_revision, evidence_id, note and approve_external_share: true")
    v=m.Evidence.objects.select_related("blob","case").defer("original").filter(pk=body["evidence_id"],case__workspace=str(eng.handoff.report.workspace_id)).first()
    if not v or v.status not in service.PROCESSED: raise service.Missing("Processed evidence unavailable")
    private_storage.evidence_bytes(v,str(eng.handoff.report.workspace_id))
    from .content_risk import check_evidence
    check_evidence(v)
    if row.status not in ("flagged","clarification_requested","pending"): raise service.Conflict("Return or flag the artifact before resubmitting")
    if row.submissions.count()>=20: raise service.Conflict("Resubmission limit reached; create a new reviewed dossier")
    note=string(body["note"],"resubmission note",2000)
    advance(request,eng,body["base_revision"],"resubmitted",dict(artifact_id=str(row.pk),evidence_id=v.pk,sha256=v.digest,note=note),"in_review")
    sub=m.AuditorResubmission.objects.create(artifact=row,evidence=v,sha256=v.digest,note=note,approved_by=request.user)
    row.latest_submission=sub;row.status="pending";row.save(update_fields=["latest_submission","status"])
    return data(eng)


@api("GET")
def download_submission(request,rid,hid,sid):
    eng=context(request,rid,hid,"reports.download")
    row=m.AuditorResubmission.objects.select_related("evidence__blob","evidence__case").filter(pk=sid,artifact__engagement=eng).first()
    if not row: raise service.Missing("Shared resubmission unavailable")
    from .content_risk import check_evidence
    check_evidence(row.evidence)
    content=private_storage.evidence_bytes(row.evidence,str(eng.handoff.report.workspace_id))
    if service.digest(content)!=row.sha256: raise service.Conflict("Shared resubmission integrity changed")
    response=HttpResponse(content,content_type="application/octet-stream");response["Content-SHA256"]=row.sha256
    response["Content-Disposition"]='attachment; filename="resubmission-'+str(row.pk)+'.bin"';return response


def completion_digest(eng):
    refs=[]
    for row in eng.artifacts.select_related("latest_submission__evidence__blob","latest_submission__evidence__case").order_by("key"):
        if service.digest(service.canonical(row.snapshot).encode())!=row.key: raise service.Conflict('Artifact binding integrity changed')
        if row.status!="verified": raise service.Conflict("Every exact artifact must be Verified before completing review")
        if row.latest_submission_id:
            sub=row.latest_submission
            if service.digest(private_storage.evidence_bytes(sub.evidence,str(eng.handoff.report.workspace_id)))!=sub.sha256:
                raise service.Conflict("Reviewed resubmission changed")
        refs.append(dict(key=row.key,snapshot=row.snapshot,submission_id=str(row.latest_submission_id) if row.latest_submission_id else None))
    events=list(eng.events.filter(action__in=("comment","verified","flagged","clarification_requested","resubmitted","request_changes","complete"))
        .order_by("revision").values("revision","action","actor_id","data","created_at"))
    payload=planning.freeze(dict(**source(eng),artifacts=refs,review_events=events))
    return payload,service.digest(service.canonical(payload).encode())


def countersign_receipt(handoff):
    eng=m.AuditorEngagement.objects.filter(pk=handoff.pk,require_review=True).first()
    if not eng: return None
    if eng.state!="completed": raise service.Conflict("Complete artifact review before countersigning")
    signatures.checked_pack(handoff.report)
    _,digest=completion_digest(eng)
    if digest!=eng.completion_sha256: raise service.Conflict("Artifact review changed after completion")
    return digest


@api("POST")
def transition(request,rid,hid):
    eng=context(request,rid,hid,"auditor.review");body=document(request)
    if m.AuditSignature.objects.filter(handoff_id=eng.pk).exists(): raise service.Conflict("Countersigned artifact review is frozen")
    if set(body)!={"base_revision","action","reason"} or body["action"] not in ("request_changes","complete"):
        raise Invalid("Send base_revision, action (request_changes/complete), reason")
    note=string(body["reason"],"reason",2000)
    if body["action"]=="complete": completion_digest(eng)
    advance(request,eng,body["base_revision"],body["action"],dict(reason=note),"changes_requested" if body["action"]=="request_changes" else "completed")
    if eng.state=="completed":
        eng.completion,eng.completion_sha256=completion_digest(eng);eng.save(update_fields=["completion","completion_sha256"])
    notify(eng,body["action"],eng.revision);return data(eng)


def deliverable(eng,did):
    row=eng.deliverables.select_related("blob","job").filter(pk=did).first()
    if not row: raise service.Missing("Returned deliverable unavailable")
    return row


def verified_deliverable_bytes(row):
    """Worker-internal read after integrity verification, before committing successful processing."""
    if (not row.blob_id or row.content_status!="available" or row.blob.state not in ("available","clean") or row.sha256!=row.blob.sha256
            or row.blob.purpose!='dpco_deliverable'):
        raise service.Conflict("Deliverable is on hold, unavailable or purged")
    raw=private_storage.read(row.blob,row.engagement.handoff.report.workspace_id)
    if service.digest(raw)!=row.sha256: raise service.Conflict("Deliverable integrity changed")
    return raw


def clean(row):
    if not row.job_id or row.job.status!='succeeded': raise service.Conflict('Wait for successful document processing')
    return verified_deliverable_bytes(row)


@api("POST")
def create_deliverable(request,rid,hid):
    eng=context(request,rid,hid,"deliverables.upload");body=document(request)
    if set(body)!={"base_revision","kind","filename","sha256","size","period_start","period_end","issuer_reference","absence_reason"}:
        raise Invalid("Send base_revision, kind, filename, sha256, size, period_start/end, issuer_reference, absence_reason")
    key=string(request.headers.get("Idempotency-Key"),"Idempotency-Key",100);digest=service.digest(service.canonical(body).encode())
    old=eng.deliverables.filter(request_key=key).first()
    if old:
        if old.request_hash!=digest or old.uploaded_by_id!=request.user.pk: raise service.Conflict("Deliverable idempotency key differs")
        return deliverable_data(old)
    if body["kind"] not in KINDS: raise Invalid("Unsupported returned deliverable kind")
    start,end=iso_day(body["period_start"]),iso_day(body["period_end"])
    if start>end: raise Invalid("Invalid deliverable period")
    absence=body["absence_reason"]
    if absence is not None: absence=string(absence,"absence reason",2000)
    if absence:
        if body["filename"]!="" or body["sha256"]!="" or type(body["size"]) is not int or body["size"]!=0: raise Invalid("An absence declaration requires empty filename/hash and integer size zero")
        filename,sha,size="","",0
    else:
        filename=safe_filename(body["filename"]);sha=body["sha256"];size=body["size"]
        from pathlib import Path
        if Path(filename).suffix.lower() not in EXTENSIONS or not isinstance(sha,str) or not re.fullmatch("[0-9a-f]{64}",sha) or type(size) is not int or not 1<=size<=LIMIT:
            raise Invalid("Provide an accepted format, SHA-256 and file size 1 byte to 5 MiB")
    reference=string(body["issuer_reference"],"issuer reference",300)
    advance(request,eng,body["base_revision"],"deliverable_declared",dict(kind=body["kind"],sha256=sha))
    last=eng.deliverables.filter(kind=body["kind"]).order_by("-version").first()
    if last and last.version>=25: raise service.Conflict("Returned-document version limit reached")
    row=m.AuditorDeliverable.objects.create(engagement=eng,kind=body["kind"],version=last.version+1 if last else 1,
        filename=filename,sha256=sha,size=size,metadata=dict(period_start=start,period_end=end,issuer_reference=reference,absence_reason=absence),
        request_key=key,request_hash=digest,uploaded_by=request.user,content_status="not_provided" if absence else "awaiting_upload")
    notify(eng,"deliverable_declared",row.pk);return deliverable_data(row)


@writes
@api("PUT")
def upload_deliverable(request,rid,hid,did):
    eng=context(request,rid,hid,"deliverables.upload");row=deliverable(eng,did)
    if row.uploaded_by_id!=request.user.pk: raise PermissionError("Only the declaring auditor may upload these exact bytes")
    if len(request.body)!=row.size or service.digest(request.body)!=row.sha256 or not row.size: raise Invalid("Returned bytes differ from declared size/hash")
    if row.blob_id: return deliverable_data(row)
    if row.content_status!="awaiting_upload": raise service.Conflict("This deliverable cannot accept bytes")
    blob=private_storage.store(eng.handoff.report.workspace_id,request.body,request.principal["actor"],purpose="dpco_deliverable")
    # Reserve this immutable version before enqueueing; concurrent uploads cannot replace it.
    if not m.AuditorDeliverable.objects.filter(pk=row.pk,blob__isnull=True,content_status="awaiting_upload").update(blob=blob,content_status="available"):
        raise service.Conflict("Deliverable upload already completed")
    payload=dict(report_id=str(rid),deliverable_id=str(row.pk),sha256=row.sha256,scan_revision=blob.scan_revision)
    result=jobs.enqueue(request,jobs.member(request,write=True),"auditor_deliverable",payload,service.digest(service.canonical(payload).encode()))
    row.job_id=json.loads(result.content)["id"];row.blob=blob;row.content_status="available";row.save(update_fields=["job","blob","content_status"])
    return JsonResponse(deliverable_data(row),status=202)


def job_record(job):
    row=m.AuditorDeliverable.objects.select_related("engagement__handoff__report","blob").filter(pk=job.payload["deliverable_id"],engagement__handoff__report__workspace_id=job.workspace_id).first()
    if not row or row.sha256!=job.payload["sha256"] or str(row.engagement.handoff.report_id)!=job.payload["report_id"]:
        raise service.Conflict("Returned-document job provenance changed")
    if row.content_status!="available" or row.blob.scan_revision!=job.payload["scan_revision"]:
        raise service.Conflict("Returned-document availability changed")
    return row


def prepare_job(job,actor):
    row=job_record(job);private_storage.verify_available(row.blob,actor)
    row.refresh_from_db();raw=verified_deliverable_bytes(row)
    if row.filename.lower().endswith('.json'):
        try:
            value=json.loads(raw.decode('utf-8-sig'))
            if not isinstance(value,(dict,list)): raise ValueError()
            service.canonical(value)
            from .content_risk import observe
            observe(row,[('line:1',service.canonical(value))])
        except (ValueError,UnicodeError,RecursionError): raise Invalid('Invalid returned JSON document') from None
        return dict(status='ready_for_review',requires_customer_review=True)
    state,rows=extract(row.filename,raw,{})
    from .content_risk import observe
    observe(row,list(rows),getattr(rows,'metadata',None))
    return dict(status=state,extraction=getattr(rows,"metadata",None),requires_customer_review=True)


@api("POST")
def review_deliverable(request,rid,hid,did):
    native(request);eng=context(request,rid,hid);row=deliverable(eng,did);body=document(request)
    if set(body)!={"base_revision","outcome","reason","sha256"} or body["outcome"] not in ("accepted","returned","withdrawn"):
        raise Invalid("Send base_revision, outcome, reason and exact sha256")
    if row.uploaded_by_id==request.user.pk: raise PermissionError("Independent customer review required")
    if body["sha256"]!=row.sha256: raise service.Conflict("Review the exact returned version")
    if body["outcome"]=="accepted" and row.size:
        clean(row)
        if not row.job_id or row.job.status!="succeeded": raise service.Conflict("Wait for processing and format checks")
    reason=string(body["reason"],"review reason",2000)
    if row.reviews.count()>=50: raise service.Conflict("Returned-document review limit reached")
    advance(request,eng,body["base_revision"],"deliverable_reviewed",dict(deliverable_id=str(row.pk),sha256=row.sha256,outcome=body["outcome"],reason=reason))
    m.AuditorDeliverableReview.objects.create(deliverable=row,outcome=body["outcome"],sha256=row.sha256,reason=reason,actor=request.user)
    return deliverable_data(row)


@api("GET")
def download_deliverable(request,rid,hid,did):
    eng=context(request,rid,hid,"reports.download");row=deliverable(eng,did);raw=clean(row)
    response=HttpResponse(raw,content_type="application/octet-stream");response["X-Content-SHA256"]=row.sha256
    response["Content-Disposition"]='attachment; filename="returned-'+str(row.pk)+'.bin"';return response


@api("POST")
def filing(request,rid,hid,did):
    native(request);eng=context(request,rid,hid);row=deliverable(eng,did);body=document(request)
    if set(body)!={"base_revision","sha256","status","reason"} or body["status"] not in ("filed","accepted_by_regulator","not_filed"):
        raise Invalid("Send base_revision, sha256, status and reason")
    if row.kind!="filing_receipt" or not row.size or outcome(row)!="accepted" or body["sha256"]!=row.sha256: raise service.Conflict("An accepted exact filing receipt is required")
    clean(row);reason=string(body["reason"],"filing assertion rationale",2000)
    advance(request,eng,body["base_revision"],"filing_asserted",dict(deliverable_id=str(row.pk),sha256=row.sha256,status=body["status"],reason=reason))
    m.AuditorFilingAssertion.objects.create(deliverable=row,status=body["status"],sha256=row.sha256,reason=reason,actor=request.user)
    return deliverable_data(row)


@api("POST")
def seal_returns(request,rid,hid):
    native(request);eng=context(request,rid,hid);body=document(request)
    if set(body)!={"base_revision","reason"}: raise Invalid("Send base_revision and reason")
    rows=[]
    for kind in KINDS:
        row=eng.deliverables.filter(kind=kind).order_by("-version").first()
        if not row or outcome(row)!="accepted": raise service.Conflict("Review a provided file or explicit absence declaration for all four deliverable types")
        if row.size: clean(row)
        rows.append(deliverable_data(row))
    reason=string(body["reason"],"manifest reason",2000)
    advance(request,eng,body["base_revision"],"returns_sealed",dict(reason=reason))
    payload=planning.freeze(dict(schema="dpco-return-manifest/1",**source(eng),cycle=eng.handoff.report.snapshot.get("audit_cycle"),
        revision=eng.revision,deliverables=rows,legal_note="Customer-reviewed returned artifacts and human filing assertions; not regulator verification or legal certification."))
    row=m.AuditorReturnManifest.objects.create(engagement=eng,payload=payload,sha256=service.digest(service.canonical(payload).encode()),created_by=request.user)
    return dict(id=str(row.pk),sha256=row.sha256,payload=payload)


@api("GET")
def manifest(request,rid,hid,mid):
    eng=context(request,rid,hid);row=eng.return_manifests.filter(pk=mid).first()
    if not row: raise service.Missing("Return manifest unavailable")
    raw=service.canonical(row.payload).encode()
    if service.digest(raw)!=row.sha256: raise service.Conflict("Return manifest integrity changed")
    response=HttpResponse(raw,content_type="application/json");response["Content-Disposition"]='attachment; filename="dpco-return-'+str(row.pk)+'.json"';response["X-Content-SHA256"]=row.sha256;return response


@api("POST")
def recommend(request,rid,hid):
    eng=context(request,rid,hid,"auditor.review");body=document(request)
    if eng.recommendations.count()>=200: raise service.Conflict("Recommendation limit reached")
    if set(body)!={"base_revision","artifact_id","deliverable_id","title","recommendation"}: raise Invalid("Send base_revision, one exact source ID and title/recommendation")
    a=d=None
    if bool(body["artifact_id"])==bool(body["deliverable_id"]): raise Invalid("Choose exactly one source artifact or returned deliverable")
    if body["artifact_id"]: a=artifact(eng,planning.uid(body["artifact_id"]));snapshot=artifact_data(a)
    else: d=deliverable(eng,planning.uid(body["deliverable_id"]));clean(d);snapshot=deliverable_data(d)
    title=string(body["title"],"title",200);advice=string(body["recommendation"],"recommendation",4000)
    advance(request,eng,body["base_revision"],"recommendation_proposed",dict(title=title,source=snapshot))
    row=m.AuditorRecommendation.objects.create(engagement=eng,artifact=a,deliverable=d,source_snapshot=planning.freeze(dict(**source(eng),record=snapshot)),title=title,recommendation=advice,created_by=request.user)
    notify(eng,"recommendation_proposed",row.pk);return recommendation_data(row)


@api("POST")
def triage(request,rid,hid,cid):
    native(request);eng=context(request,rid,hid);rec=eng.recommendations.filter(pk=cid).first();body=document(request)
    if not rec: raise service.Missing("Recommendation unavailable")
    if set(body)!={"base_revision","action","owner_user_id","due_date","existing_task_id","reason"}: raise Invalid("Send base_revision, action, owner_user_id, due_date, existing_task_id, reason")
    request_data={k:v for k,v in body.items() if k!="base_revision"}
    if rec.status!="proposed":
        if rec.triage_request==request_data: return recommendation_data(rec)
        raise service.Conflict("Recommendation already triaged with a different decision")
    if body["action"] not in ("accept","link","dismiss"): raise Invalid("Use accept, link or dismiss")
    if rec.deliverable_id and outcome(rec.deliverable)!="accepted": raise service.Conflict("Review the source deliverable before accepting its recommendation")
    reason=string(body["reason"],"triage reason",2000)
    assigned=due=existing=None
    if body["action"]=="accept":
        from .remediation import owner
        assigned=owner(request.principal,body["owner_user_id"]);due=date.fromisoformat(iso_day(body["due_date"]))
    if body["action"]=="link":
        from .remediation import task_for
        existing=task_for(request.principal,planning.uid(body["existing_task_id"]))
    advance(request,eng,body["base_revision"],"recommendation_triaged",dict(recommendation_id=str(rec.pk),action=body["action"],reason=reason))
    if assigned:
        task=m.AuditorTask.objects.create(workspace=eng.handoff.report.workspace,title=rec.title,source=dict(rec.source_snapshot,
            recommendation_id=str(rec.pk),recommendation=rec.recommendation),
            owner=assigned,due_date=due,created_by=request.user)
        rec.task=task;rec.status="accepted"
        m.AuditorTaskEvent.objects.create(task=task,revision=1,actor=request.user,action="created",data=dict(recommendation_id=str(rec.pk),reason=reason))
        notify(eng,"auditor_task_assigned",task.pk,task)
    else: rec.status="linked" if existing else "dismissed";rec.existing_task=existing
    rec.triage_request=request_data;rec.save(update_fields=["status","task","existing_task","triage_request"]);return recommendation_data(rec)


def task_data(row):
    return dict(id=str(row.pk),origin="auditor_recommendation",title=row.title,source=row.source,owner_user_id=row.owner_id,
        due_date=row.due_date,status=row.status,revision=row.revision,submission=row.submission,submitted_by_user_id=row.submitted_by_id,
        overdue=row.status!="closed" and row.due_date<timezone.localdate(),
        history=list(row.events.order_by("revision").values("revision","action","actor_id","data","created_at")),
        note="Advisory task closure is a human operational decision, not a deterministic retest or a Met/legal-applicability decision.")


@api("GET")
def tasks(request):
    if delegation.current(): raise PermissionError("Customer task access required")
    row=reporting.member(request)
    from .audit_cycles import page
    limit,offset=page(request);qs=m.AuditorTask.objects.filter(workspace=row.workspace).order_by("due_date","pk")
    return dict(count=qs.count(),tasks=[task_data(t) for t in qs[offset:offset+limit]])


@api("GET","PATCH","POST")
def task_detail(request,tid):
    if delegation.current(): raise PermissionError("Customer task access required")
    member=reporting.member(request);task=m.AuditorTask.objects.filter(pk=tid,workspace=member.workspace).first()
    if not task: raise service.Missing("Auditor task unavailable")
    if request.method=="GET": return task_data(task)
    body=document(request)
    if type(body.get("base_revision")) is not int or body["base_revision"]!=task.revision: raise service.Conflict("Task revision changed")
    action=body.get("action");reviewer=member.role in REVIEWERS
    allowed={'base_revision','action','reason'}|({'owner_user_id','due_date'} if action=='assign' else {'evidence_ids'} if action=='submit_fix' else set())
    if set(body)-allowed: raise Invalid('Unsupported advisory task fields')
    if not reviewer and (member.role!="contributor" or task.owner_id!=request.user.pk): raise PermissionError("Task owner or reviewer required")
    note=string(body.get("reason"),"reason",2000);changes={}
    if action=="assign":
        if not reviewer: raise PermissionError("Customer reviewer required")
        from .remediation import owner
        changes.update(owner=owner(request.principal,body.get("owner_user_id")),due_date=iso_day(body.get("due_date")))
    elif action=="submit_fix":
        if task.status=="closed": raise service.Conflict("Reopen the task before submitting")
        ids=body.get("evidence_ids")
        if not isinstance(ids,list) or not 1<=len(ids)<=50 or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids): raise Invalid("Provide 1..50 exact evidence IDs")
        refs=[]
        for eid in ids:
            v=m.Evidence.objects.select_related("blob","case").defer("original").filter(pk=eid,case__workspace=str(task.workspace_id)).first()
            if not v or v.status not in service.PROCESSED: raise service.Missing("Processed fix evidence unavailable")
            if m.Evidence.objects.filter(case=v.case,filename=v.filename,seq__gt=v.seq).exists(): raise service.Conflict("Use the current fix evidence version")
            private_storage.evidence_bytes(v,str(task.workspace_id));refs.append(dict(evidence_id=v.pk,sha256=v.digest))
        changes.update(status="awaiting_review",submission=dict(note=note,evidence=refs),submitted_by=request.user)
    elif action in ("close","return"):
        if not reviewer or request.user.pk in (task.owner_id,task.submitted_by_id): raise PermissionError("Independent customer reviewer required")
        if task.status!="awaiting_review": raise service.Conflict("Submit a fix before independent closure review")
        for ref in task.submission["evidence"]:
            v=m.Evidence.objects.select_related("blob","case").get(pk=ref["evidence_id"],case__workspace=str(task.workspace_id))
            if v.actor==request.principal['actor']: raise PermissionError('The fix evidence uploader cannot approve their own evidence')
            if m.Evidence.objects.filter(case=v.case,filename=v.filename,seq__gt=v.seq).exists(): raise service.Conflict("Fix evidence was superseded; submit the current version")
            if service.digest(private_storage.evidence_bytes(v,str(task.workspace_id)))!=ref["sha256"]: raise service.Conflict("Submitted fix evidence changed")
        changes["status"]="closed" if action=="close" else "in_progress"
    elif action=="reopen":
        if not reviewer or task.status!="closed": raise PermissionError("A reviewer may reopen a closed task")
        changes["status"]="open"
    else: raise Invalid("Use assign, submit_fix, close, return or reopen")
    if not m.AuditorTask.objects.filter(pk=task.pk,revision=task.revision).update(**changes,revision=F("revision")+1): raise service.Conflict("Task changed")
    task.refresh_from_db();m.AuditorTaskEvent.objects.create(task=task,revision=task.revision,action=action,actor=request.user,data=planning.freeze(dict(reason=note,status=task.status,
        owner_user_id=task.owner_id,due_date=task.due_date,submission=task.submission)))
    return task_data(task)


def notification_deliverable(notification):
    row=notifications.members(notification.workspace_id).filter(user_id=notification.recipient_id).first()
    pref=notifications.preference(notification.workspace_id,notification.recipient_id)
    if not row or not pref or not pref.email_enabled: return False
    eng=m.AuditorEngagement.objects.filter(pk=notification.data['auditor_engagement_id'],handoff__report__workspace_id=notification.workspace_id).first()
    if not eng: return False
    if notification.data.get('auditor_task_id'):
        task=m.AuditorTask.objects.filter(pk=notification.data['auditor_task_id'],workspace_id=notification.workspace_id).first()
        if not task or task.status=='closed': return False
        if notification.kind=='auditor_deadline':
            if not pref.deadline_reminders or notification.data.get('reminder_date')!=timezone.localdate().isoformat(): return False
            if notification.data.get('due_date')!=task.due_date.isoformat(): return False
        return row.user_id==task.owner_id or row.role in REVIEWERS
    return row.role in REVIEWERS


def generate_reminders(workspace=None,dry_run=False):
    today=timezone.localdate();counts=dict(eligible=0,created=0,existing=0)
    rows=m.AuditorTask.objects.filter(workspace__state='active',due_date__lte=today+timedelta(days=3)).exclude(status='closed')
    if workspace: rows=rows.filter(workspace_id=workspace)
    for task in rows:
        rec=m.AuditorRecommendation.objects.select_related('engagement__handoff__report').filter(task=task).first()
        if not rec: continue
        people=notifications.members(task.workspace_id)
        people=people.filter(role__in=REVIEWERS).exclude(user_id=task.owner_id) if task.status=='awaiting_review' else people.filter(user_id=task.owner_id)
        for person in people:
            pref=notifications.preference(task.workspace_id,person.user_id)
            if pref and not pref.deadline_reminders: continue
            key=service.digest(f'auditor-reminder:{task.pk}:{task.due_date}:{today}:{person.user_id}'.encode())
            exists=m.Notification.objects.filter(workspace_id=task.workspace_id,recipient=person.user,dedupe_key=key).exists()
            counts['eligible']+=1;counts['existing']+=int(exists)
            if not exists and not dry_run:
                note=m.Notification.objects.create(workspace_id=task.workspace_id,recipient=person.user,auditor_engagement=rec.engagement,dedupe_key=key,kind='auditor_deadline',
                    title='Auditor recommendation task deadline',data=dict(auditor_engagement_id=str(rec.engagement_id),auditor_task_id=str(task.pk),
                    report_id=str(rec.engagement.handoff.report_id),due_date=task.due_date.isoformat(),reminder_date=today.isoformat(),task_url='/v1/auditor-tasks/'+str(task.pk)))
                if pref and pref.email_enabled: m.NotificationEmail.objects.create(notification=note)
                counts['created']+=1
    return counts


@api('GET')
def register(request):
    if delegation.current(): raise PermissionError('Customer filing register access required')
    member=reporting.member(request)
    from .audit_cycles import page
    limit,offset=page(request)
    rows=m.AuditorDeliverable.objects.filter(engagement__handoff__report__workspace=member.workspace).select_related('blob','job')
    if request.GET.get('kind'):
        if request.GET['kind'] not in KINDS: raise Invalid('Unsupported deliverable kind')
        rows=rows.filter(kind=request.GET['kind'])
    if request.GET.get('q'): rows=rows.filter(metadata__issuer_reference__icontains=string(request.GET['q'],'reference query',200))
    if request.GET.get('period_start'): rows=rows.filter(metadata__period_end__gte=iso_day(request.GET['period_start']))
    if request.GET.get('period_end'): rows=rows.filter(metadata__period_start__lte=iso_day(request.GET['period_end']))
    if request.GET.get('audit_cycle_id'):
        from .audit_cycles import cycle_for
        cycle=cycle_for(request,planning.uid(request.GET['audit_cycle_id']))
        rows=rows.filter(engagement__handoff__report__snapshot__audit_cycle__id=str(cycle.pk))
    if member.role not in REVIEWERS:
        latest=m.AuditorDeliverableReview.objects.filter(deliverable_id=OuterRef('pk')).order_by('-pk').values('outcome')[:1]
        rows=rows.annotate(current_review=Subquery(latest)).filter(current_review='accepted').exclude(content_status='recovery_review')
    rows=rows.select_related('engagement__handoff__report').order_by('-created_at','pk')
    return dict(count=rows.count(),deliverables=[dict(deliverable_data(r),handoff_id=str(r.engagement_id),
        report_id=str(r.engagement.handoff.report_id)) for r in rows[offset:offset+limit]])


@api('GET')
def register_download(request,did):
    if delegation.current(): raise PermissionError('Customer filing register access required')
    member=reporting.member(request)
    row=m.AuditorDeliverable.objects.select_related('blob','engagement__handoff__report').filter(pk=did,engagement__handoff__report__workspace=member.workspace).first()
    if not row or member.role not in REVIEWERS and outcome(row)!='accepted': raise service.Missing('Returned document unavailable')
    response=HttpResponse(clean(row),content_type='application/octet-stream')
    response['X-Content-SHA256']=row.sha256;response['Content-Disposition']='attachment; filename="returned-'+str(row.pk)+'.bin"';return response


@api('POST')
def document_control(request,rid,hid,did):
    native(request);eng=context(request,rid,hid);row=deliverable(eng,did);body=document(request)
    if set(body)!={'base_revision','action','reason'} or body['action'] not in ('hold','release'): raise Invalid('Send base_revision, action hold/release, reason')
    if not row.blob_id or row.content_status not in ('available','recovery_review'): raise service.Conflict('Deliverable content unavailable')
    recovered=row.content_status=='recovery_review'
    if recovered and body['action']!='release': raise service.Conflict('Recovered content needs an explicit release and fresh customer review')
    reason=string(body['reason'],'hold reason',2000)
    advance(request,eng,body['base_revision'],'deliverable_availability',dict(deliverable_id=str(row.pk),action=body['action'],reason=reason))
    blob=row.blob;blob.scan_revision+=1;blob.scan_token=None;blob.state='held' if body['action']=='hold' else 'available';blob.save(update_fields=['scan_revision','scan_token','state'])
    if body['action']=='release':
        if recovered:
            row.content_status='available'
            m.AuditorDeliverableReview.objects.create(deliverable=row,outcome='returned',sha256=row.sha256,
                reason='Recovered content was reactivated for processing; a fresh customer review is required',actor=request.user)
        payload=dict(report_id=str(rid),deliverable_id=str(row.pk),sha256=row.sha256,scan_revision=blob.scan_revision)
        response=jobs.enqueue(request,jobs.member(request,review=True),'auditor_deliverable',payload,service.digest(service.canonical(payload).encode()))
        row.job_id=json.loads(response.content)['id'];row.save(update_fields=['job','content_status'])
    return deliverable_data(row)


def annex(workspace,identifiers):
    if delegation.current(): raise PermissionError('Auditor history annexes require native customer authority')
    records=[];actors=set()
    for hid in identifiers:
        eng=m.AuditorEngagement.objects.select_related('handoff__report','handoff__grant').filter(pk=planning.uid(hid),handoff__report__workspace_id=workspace).first()
        if not eng: raise service.Missing('Auditor engagement unavailable')
        seal=eng.return_manifests.order_by('-created_at','pk').first()
        if not seal or service.digest(service.canonical(seal.payload).encode())!=seal.sha256: raise service.Conflict('Seal and verify the returned-document manifest before including this engagement')
        refs=[]
        for kind in KINDS:
            row=eng.deliverables.filter(kind=kind).order_by('-version').first()
            if not row or outcome(row)!='accepted': raise service.Conflict('Review all current returned-document versions before exporting')
            if row.size: clean(row);refs.append(dict(id=str(row.pk),sha256=row.sha256,filename=row.filename))
            if not any(v['id']==str(row.pk) and v['sha256']==row.sha256 for v in seal.payload['deliverables']): raise service.Conflict('Returned-document versions changed; seal a new manifest')
            actors.add('user:'+str(row.uploaded_by_id))
        actors.update('user:'+str(actor) for actor in eng.events.values_list('actor_id',flat=True))
        actors.update('user:'+str(actor) for actor in m.AuditorTaskEvent.objects.filter(task__recommendation__engagement=eng).values_list('actor_id',flat=True))
        records.append(planning.freeze(dict(engagement=data(eng),return_manifest=dict(id=str(seal.pk),sha256=seal.sha256,payload=seal.payload),
            files=refs,tasks=[task_data(t) for t in m.AuditorTask.objects.filter(recommendation__engagement=eng).order_by('pk')])))
    return records,actors


def annex_file(workspace,ref):
    row=m.AuditorDeliverable.objects.select_related('blob','engagement__handoff__report').filter(pk=planning.uid(ref['id']),engagement__handoff__report__workspace_id=workspace).first()
    if not row or outcome(row)!='accepted' or row.sha256!=ref['sha256']: raise service.Conflict('Included returned document approval or integrity changed')
    return clean(row)
