"""Case-scoped local analyst. All output is an independently reviewed suggestion."""
import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from datetime import timedelta
from uuid import uuid4

from django.db import transaction
from django.conf import settings
from django.db.models.functions import Substr
from django.http import JsonResponse
from django.utils import timezone

from . import models as m, service, rules, private_storage, shared_evidence, delegation
from . import analyst_provider as provider
from . import analyst_grounding as grounding
from .db import queries
from .evidence import Invalid, string
from .views import api, document

PROMPT_VERSION = grounding.PROMPT_VERSION
RETRIEVER_VERSION = grounding.RETRIEVER_VERSION
MODES = {"facts", "explain", "gaps"}
ARTIFACT_WRITES = ContextVar("analyst_artifact_writes",default=None)
SYSTEM = grounding.SYSTEM
SCHEMA = grounding.SCHEMA


def sha(value): return service.digest(service.canonical(value).encode())


@contextmanager
def artifact_writes():
    """Remove private files whose metadata was rolled back by a publication fence."""
    blobs=[]; token=ARTIFACT_WRITES.set(blobs)
    try: yield
    finally:
        ARTIFACT_WRITES.reset(token)
        for blob in blobs:
            if not m.PrivateBlob.objects.filter(pk=blob.pk).exists():
                try:
                    private_storage.remove(blob,blob.workspace)
                except (OSError,service.Conflict):
                    from .operational_middleware import logger
                    logger.error(json.dumps(dict(event="analyst_artifact_cleanup_failed",blob_id=str(blob.pk))))


def cleanup_artifacts(view):
    @wraps(view)
    def wrapped(*args,**kwargs):
        with artifact_writes(): return view(*args,**kwargs)
    return wrapped


def member(request, review=False):
    from . import reporting
    row=reporting.member(request)
    if review and row.role not in reporting.REVIEW_ROLES: raise PermissionError("Reviewer permission required")
    return row


def request_values(body):
    mode=body.get("mode","facts")
    if not isinstance(mode,str) or mode not in MODES: raise Invalid("Choose facts, explain or gaps mode")
    question=string(body.get("question"),"question",600)
    rid=body.get("source_run_id")
    if mode=="facts" and rid is not None: raise Invalid("Facts mode uses current evidence, without a source run")
    if mode!="facts" and (not isinstance(rid,str) or len(rid)!=32): raise Invalid("Select a current deterministic source_run_id")
    return dict(mode=mode,question=question,source_run_id=rid)


def retrieve(case, values):
    """Filter by tenant, case dependencies and available storage BEFORE ranking any text."""
    shared_evidence.require_access(case["id"])
    versions=service.versions(queries,case["id"])
    if not versions or any(v["status"] not in service.PROCESSED or v["storage_state"] not in ("available","clean") for v in versions):
        raise service.Conflict("Current extracted, available evidence is required")
    ids=[v["id"] for v in versions]
    private_storage.require_versions(case["id"],ids)
    shared_evidence.fresh(case["id"],ids)
    # Integrity-check the originals before trusting extracted text.
    evidence=list(m.Evidence.objects.select_related("blob").filter(pk__in=ids,case__workspace=case["workspace"]))
    if len(evidence)!=len(ids): raise service.Conflict("Evidence workspace mismatch")
    for v in evidence: private_storage.evidence_bytes(v,case["workspace"])
    conf=service.latest_confirmation(queries,case["id"])
    facts=json.loads(conf["facts"]) if conf else []
    basis=service.regulatory_basis(queries,case,facts)
    bound=m.Assessment.objects.select_related("processing_input").get(pk=case["id"])
    bound_ids={r["version"] for r in bound.processing_input.payload.get("citations",[])} if bound.processing_input_id else set()
    support_ids=sorted(set(ids)|bound_ids)
    support_evidence=list(m.Evidence.objects.select_related("blob","case").filter(pk__in=support_ids,case__workspace=case["workspace"]))
    if len(support_evidence)!=len(support_ids): raise service.Conflict("Bound input evidence unavailable")
    for v in support_evidence: private_storage.evidence_bytes(v,case["workspace"])
    source=None
    if values["mode"]!="facts":
        from . import jobs
        source=service.read_run(queries,case,values["source_run_id"])
        if source.get("review_status")=="returned": raise service.Conflict("Source assessment was returned")
        current=jobs.assessment_inputs(case,source["fact_revision"],[v["id"] for v in source["evidence"]])
        if (source["case"]!=case or source["rule_version"]!=rules.version(case["control"]) or current!=source["regulatory_basis"]
                or source.get("evidence_links",[])!=shared_evidence.link_snapshot(case["id"])):
            raise service.Conflict("Source assessment is stale; reassess first")
    candidates=[]
    def add(kind,text,reference):
        if not isinstance(text,str) or not text.strip(): return
        for offset,chunk in grounding.spans(text):
            ref=dict(reference,offset=offset,end_offset=offset+len(chunk),text_sha256=service.digest(chunk.encode()))
            candidates.append(dict(source_id=sha(dict(kind=kind,reference=ref))[:32],kind=kind,text=chunk,reference=ref,
                exclusion_reason=grounding.exclusion_reason(text) if kind=="evidence" else None))
    def passages(value):
        if isinstance(value,dict):
            if isinstance(value.get("text"),str): add("regulation",value["text"],{k:v for k,v in value.items() if k in ("id","page","locator","edition_sha256","title")})
            else:
                for v in value.values(): passages(v)
        elif isinstance(value,list):
            for v in value: passages(v)
    passages(basis)
    if source:
        for index,finding in enumerate(source["findings"]):
            add("finding",service.canonical(finding),dict(run_id=values["source_run_id"],finding_index=index))
    rows=list(m.Exhibit.objects.filter(version_id__in=ids).annotate(excerpt=Substr("body",1,2400)).order_by("version_id","locator").values("version_id","locator","excerpt")[:501])
    # Explicitly bounded retrieval: callers see limited coverage, never a claim to read the entire document.
    evidence_metadata={v["id"]:v for v in versions}
    for row in rows[:500]:
        meta=evidence_metadata[row["version_id"]]
        add("evidence",row["excerpt"],dict(version=row["version_id"],locator=row["locator"],filename=meta["filename"],transcription_status=meta["status"]))
    chosen=grounding.select(candidates,values["question"],values["mode"])
    manifest=dict(case_sha256=sha(case),rule_version=rules.version(case["control"]),basis_sha256=sha(basis),
        prompt_sha256=sha(SYSTEM),schema_sha256=sha(generation_schema(dict(values,sources=chosen))),
        source_run_sha256=sha(source) if source else None,fact_revision=conf["rev"] if conf else None,
        evidence_ids=support_ids,evidence_state=versions,evidence_link_state=shared_evidence.link_snapshot(case["id"]),
        dependency_case_ids=sorted(shared_evidence.dependencies(case["id"])),
        blob_revisions=sorted([dict(version=v.pk,blob=str(v.blob_id),scan_revision=v.blob.scan_revision) for v in support_evidence],key=lambda v:v["version"]),
        extracted_sha256=sha(rows),sources=[{k:v for k,v in c.items() if k!="text"} for c in chosen],
        retriever_version=RETRIEVER_VERSION,coverage=dict(max_rows=500,max_chars_per_row=2400,max_chunk_chars=420,max_sources=11,
            model_text_budget=2000 if values["mode"]=="facts" else 2400,selected_sources=len(chosen),
            rows_considered=min(500,len(rows)),row_limit_reached=len(rows)>500,partial_retrieval=True))
    return dict(support_sha256=sha(manifest),manifest=manifest,sources=chosen,
        assessment_scope={k:case[k] for k in ("entity","application","environment","start","end","control")},**values)


def messages(bundle):
    return grounding.messages(bundle,service.canonical)


def generation_schema(bundle): return grounding.generation_schema(bundle)


def resolve_output(output,bundle): return grounding.resolve(output,bundle)


def validate_output(output,bundle):
    return grounding.validate(output,bundle)


def artifact_bytes(artifact):
    if artifact.content_status=="purged": raise service.Gone("Analyst content was purged")
    if artifact.content_status!="available" or artifact.blob.purpose!="analyst_artifact": raise service.Conflict("Analyst content unavailable")
    raw=private_storage.read(artifact.blob,str(artifact.run.workspace_id))
    if service.digest(raw)!=artifact.sha256 or len(raw)!=artifact.size: raise service.Conflict("Analyst artifact integrity failed")
    return raw


def artifact(run,kind):
    row=run.artifacts.select_related("blob","run").filter(kind=kind).first()
    if not row: raise service.Conflict("Analyst artifact is not available")
    return json.loads(artifact_bytes(row))


def store_artifact(run,kind,value):
    raw=service.canonical(value).encode()
    blob=private_storage.store(str(run.workspace_id),raw,"user:"+str(run.created_by_id),purpose="analyst_artifact")
    pending=ARTIFACT_WRITES.get()
    if pending is not None: pending.append(blob)
    return m.AnalystArtifact.objects.create(run=run,kind=kind,blob=blob,sha256=service.digest(raw),size=len(raw))


def current_inputs(run):
    if run.prompt_version!=PROMPT_VERSION or run.retriever_version!=RETRIEVER_VERSION:
        raise service.Conflict("Analyst implementation changed; create a fresh request")
    case=service.get_case(queries,dict(workspace=str(run.workspace_id)),run.case_id)
    original=artifact(run,"input")
    fresh=retrieve(case,{k:original[k] for k in ("mode","question","source_run_id")})
    if fresh!=original or fresh["support_sha256"]!=run.support_sha256: raise service.Conflict("Analyst support changed; create a fresh request")
    return original


def prepare(job):
    from . import jobs
    run=m.AnalystRun.objects.get(pk=job.payload["analyst_id"],job=job,workspace=job.workspace,case_id=job.payload["case_id"])
    bundle=current_inputs(run)
    token=uuid4(); now=timezone.now()
    with transaction.atomic():
        lease,_=m.AnalystLease.objects.get_or_create(pk=1)
        if lease.expires_at and lease.expires_at>now: raise jobs.JobFailure("model_busy",retryable=True)
        lease.token,lease.expires_at=token,now+timedelta(seconds=settings.ANALYST_TIMEOUT_SECONDS+30)
        lease.save()
    try:
        output,metrics=provider.generate(messages(bundle),generation_schema(bundle),run.manifest["provider"])
        return dict(output=resolve_output(output,bundle),metrics=metrics)
    except provider.GenerationTimeout as exc: raise jobs.JobFailure("model_timeout",retryable=True,auto_retry=False) from exc
    except provider.Unavailable as exc: raise jobs.JobFailure("model_unavailable",retryable=True) from exc
    except provider.InvalidOutput as exc: raise jobs.JobFailure("invalid_model_output") from exc
    finally:
        m.AnalystLease.objects.filter(pk=1,token=token).update(token=None,expires_at=None)


def publish(job,prepared):
    from . import jobs
    run=m.AnalystRun.objects.get(pk=job.payload["analyst_id"],job=job,workspace=job.workspace)
    bundle=current_inputs(run)
    if not isinstance(prepared,dict): raise jobs.JobFailure("missing_prepared_result")
    try: validate_output(prepared["output"],bundle)
    except (provider.InvalidOutput,KeyError) as exc: raise jobs.JobFailure("invalid_model_output") from exc
    try:
        if provider.identity()!=run.manifest["provider"]: raise service.Conflict("Model identity changed")
    except (provider.Unavailable,provider.InvalidOutput) as exc: raise jobs.JobFailure("model_unavailable",retryable=True) from exc
    if run.artifacts.filter(kind="output").exists(): raise service.Conflict("Output already published")
    store_artifact(run,"output",prepared)
    return dict(analyst_id=str(run.pk),requires_human_review=True,status_url=url(run))


def url(run): return f"/v1/assessments/{run.case_id}/analyst/runs/{run.pk}"


def get_run(case,aid):
    row=m.AnalystRun.objects.select_related("job").filter(pk=aid,case_id=case["id"],workspace_id=case["workspace"]).first()
    if not row: raise service.Missing("Analyst run unavailable")
    delegation.require_cases(row.manifest["dependency_case_ids"])
    return row


def serialise(run,payload=False):
    reviews=list(run.reviews.order_by("created_at").values("id","outcome","reason","claim_decisions","actor_id","review_epoch","created_at"))
    effective=[r for r in reviews if r["review_epoch"]==run.review_epoch]
    status="withdrawn" if any(r["outcome"]=="withdrawn" for r in effective) else effective[-1]["outcome"] if effective else "awaiting_review"
    value=dict(id=str(run.pk),case_id=run.case_id,mode=run.mode,model=run.model,model_digest=run.model_digest,
        prompt_version=run.prompt_version,retriever_version=run.retriever_version,support_sha256=run.support_sha256,
        job_id=str(run.job_id),job_status=run.job.status,review_status=status,review_history=reviews,
        created_by_user_id=run.created_by_id,created_at=run.created_at,requires_human_review=True,
        suggestion_only=True,legal_review="pending",status_url=url(run))
    value["recorded_review_status"]=status
    if not payload and status=="approved": value["review_status"]="support_not_checked"
    if payload:
        bundle=current_inputs(run)
        value["retrieval"]=bundle
        output=run.artifacts.filter(kind="output").first()
        value["output_sha256"]=output.sha256 if output else None
        value["output"]=artifact(run,"output") if output else None
    return value


def provider_scope_supported(case):
    return settings.ANALYST_PROVIDER != "lfm3" or (case["control"] == "C08" and case["environment"] == "test")


@api("GET")
def runtime_status(request,case):
    member(request,review=True)
    value = dict(enabled=settings.ANALYST_ENABLED, provider=settings.ANALYST_PROVIDER,
                 scope_supported=provider_scope_supported(case), available=False,
                 suggestion_only=True, requires_human_review=True)
    if not value["enabled"]:
        return dict(value, status="disabled", reason="Local AI generation is disabled.")
    if not value["scope_supported"]:
        return dict(value, status="unsupported_scope", reason="Experimental LFM3 generation supports C08 test assessments only.")
    try:
        identity = provider.identity()
    except (provider.Unavailable, provider.InvalidOutput):
        return dict(value, status="unavailable", reason="Local model is loading or unavailable. Check again after it is ready.")
    return dict(value, available=True, status="ready", model=identity["model"], model_digest=identity["digest"])


@api("POST",audit=True)
def preview(request,case):
    member(request,review=True)
    return retrieve(case,request_values(document(request)))


@cleanup_artifacts
@api("GET","POST",audit=True)
def collection(request,case):
    from . import jobs, security
    row=member(request,review=True)
    if request.method=="GET":
        try: limit,offset=int(request.GET.get("limit",50)),int(request.GET.get("offset",0))
        except ValueError as exc: raise Invalid("Use integer limit and offset") from exc
        if not 1<=limit<=100 or not 0<=offset<=1000000: raise Invalid("Use limit 1..100 and offset 0..1000000")
        query=m.AnalystRun.objects.select_related("job").filter(case_id=case["id"],workspace=row.workspace).order_by("-created_at","pk")
        rows=list(query[offset:offset+limit])
        for run in rows: delegation.require_cases(run.manifest["dependency_case_ids"])
        return dict(count=query.count(),limit=limit,offset=offset,runs=[serialise(r) for r in rows])
    body=document(request); values=request_values(body); bundle=retrieve(case,values)
    if body.get("support_sha256")!=bundle["support_sha256"]: raise service.Conflict("Preview current retrieval and supply its support_sha256")
    if not provider_scope_supported(case) or (settings.ANALYST_PROVIDER == "lfm3" and len(bundle["sources"]) > 11):
        raise Invalid("The experimental LFM3 provider requires a C08 test case with a supported evidence bundle")
    try: identity=provider.identity()
    except (provider.Unavailable,provider.InvalidOutput): return JsonResponse(dict(error="Local model unavailable; check the configured analyst provider"),status=503)
    grant=delegation.current(); factor=security.device(request.user)
    fingerprint=sha(dict(values=values,support=bundle["support_sha256"],provider=identity,prompt=PROMPT_VERSION,
        requester=request.user.pk,grant=str(grant.pk) if grant else None,grant_revision=grant.revision if grant else None,security_revision=factor.revision if factor else 0))
    key,previous=jobs.replay(request,row,fingerprint)
    if previous: return jobs.response(previous)
    run=m.AnalystRun.objects.filter(workspace=row.workspace,fingerprint=fingerprint).first()
    if run:
        current_inputs(run)
        return jobs.enqueue(request,row,"ai_analyst",run.job.payload,fingerprint,key)
    run=m.AnalystRun.objects.create(workspace=row.workspace,case_id=case["id"],source_run_id=values["source_run_id"],fingerprint=fingerprint,
        support_sha256=bundle["support_sha256"],question_sha256=sha(values["question"]),mode=values["mode"],model=identity["model"],model_digest=identity["digest"],
        prompt_version=PROMPT_VERSION,retriever_version=RETRIEVER_VERSION,created_by=request.user,
        manifest=dict(bundle["manifest"],provider=identity))
    store_artifact(run,"input",bundle)
    response=jobs.enqueue(request,row,"ai_analyst",dict(case_id=case["id"],analyst_id=str(run.pk),support_sha256=run.support_sha256,
        evidence_versions=bundle["manifest"]["evidence_ids"]),fingerprint,key)
    run.job_id=json.loads(response.content)["id"]; run.save(update_fields=["job"])
    return response


@api("GET",audit=True)
def detail(request,case,aid):
    member(request,review=True)
    run=get_run(case,aid)
    try:
        value=serialise(run,payload=True); value["support_current"]=True
    except (service.Conflict,service.Gone):
        value=serialise(run); value.update(support_current=False,retrieval=None,output=None)
        value["review_status"]="stale" if value["recorded_review_status"]=="approved" else value["review_status"]
    return value


@api("POST",audit=True)
def review(request,case,aid):
    member(request,review=True); run=get_run(case,aid); body=document(request)
    if request.user.pk==run.created_by_id: raise PermissionError("An independent reviewer must review AI claims")
    outcome=body.get("outcome")
    if outcome not in ("approved","returned","withdrawn"): raise Invalid("Choose approved, returned or withdrawn")
    value=serialise(run,payload=outcome!="withdrawn")
    output=run.artifacts.filter(kind="output").first()
    if run.job.status!="succeeded" or not output: raise service.Conflict("Completed output is required")
    if outcome=="withdrawn":
        if value["recorded_review_status"]!="approved": raise service.Conflict("Only approved suggestions may be withdrawn")
    elif value["review_status"]!="awaiting_review": raise service.Conflict("Suggestions were already reviewed")
    if body.get("output_sha256")!=output.sha256 or body.get("support_sha256")!=run.support_sha256:
        raise service.Conflict("Review the exact output and support hashes")
    reason=string(body.get("reason"),"review reason",2000)
    if body.get("acknowledge_citation_support") is not True or body.get("acknowledge_suggestion_only") is not True:
        raise Invalid("Explicit citation-support and suggestion-only acknowledgements are required")
    decisions=body.get("claim_decisions")
    claims=value["output"]["output"]["claims"] if outcome!="withdrawn" else []
    if not isinstance(decisions,list) or len(decisions)!=len(claims): raise Invalid("Review every claim")
    for index,item in enumerate(decisions):
        if not isinstance(item,dict) or set(item)!={"claim_index","supported","reason"} or type(item["claim_index"]) is not int or item["claim_index"]!=index or type(item["supported"]) is not bool:
            raise Invalid("Each claim needs its ordered index, support decision and reason")
        string(item["reason"],"claim review reason",1200)
        if outcome=="approved" and item["supported"] is not True: raise Invalid("Unsupported claims cannot be approved")
    m.AnalystReview.objects.create(run=run,outcome=outcome,reason=reason,claim_decisions=decisions,actor=request.user,
        output_sha256=output.sha256,support_sha256=run.support_sha256,review_epoch=run.review_epoch)
    return serialise(run,payload=outcome!="withdrawn")
