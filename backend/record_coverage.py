"""Explicit report annexes and reference-only audit visibility for newer records."""
import json
from django.db.models import Q
from . import models as m, service, delegation, shared_evidence, reporting
from . import document_inputs as inputs, document_templates as templates, drafting
from .evidence import Invalid
from .planning import uid
from .views import api

TYPES={"input","document","analyst","collector","report","operation"}


def access(cases,permissions,workspace_only=False):
    delegation.permitted(*permissions)
    grant=delegation.current()
    if grant and (workspace_only or not cases) and not grant.scope.get("workspace"):
        raise service.Missing("Record requires workspace-wide access")
    delegation.require_cases(cases)


def resolve(wid,kind,identifier):
    """Resolve source authority, not an untrusted resource prefix supplied by clients."""
    if kind=='operation':
        if delegation.current(): raise PermissionError('Privacy operations require native workspace membership')
        row=m.OperationalRecord.objects.filter(pk=identifier,workspace_id=wid).first()
        if not row: raise service.Missing('Record unavailable')
        cases=set();permissions=set();resources={'operational-records/'+str(row.pk)}
    elif kind=="input":
        row=m.DocumentInput.objects.filter(pk=identifier,workspace_id=wid).first()
        if not row: raise service.Missing("Record unavailable")
        cases=inputs.record_cases(row); permissions={"documents.read","assessments.read","evidence.read"}
        resources={str(row.pk),*(str(i) for i in row.versions.values_list("pk",flat=True))}
    elif kind=="document":
        row=m.WorkspaceDocument.objects.filter(pk=identifier,workspace_id=wid).first()
        if not row: raise service.Missing("Record unavailable")
        cases=drafting.cases(row); permissions={"documents.read","assessments.read","evidence.read"}
        resources={str(row.pk),*(str(i) for i in row.versions.values_list("pk",flat=True))}
    elif kind=="analyst":
        row=m.AnalystRun.objects.filter(pk=identifier,workspace_id=wid).first()
        if not row: raise service.Missing("Record unavailable")
        cases=set(row.manifest["dependency_case_ids"])|shared_evidence.dependencies(row.case_id)
        permissions={"analyst.read","assessments.read","evidence.read"}
        resources={"jobs/"+str(row.job_id)}
    elif kind=="collector":
        row=m.CollectorBundle.objects.filter(pk=identifier,workspace_id=wid).first()
        if not row: raise service.Missing("Record unavailable")
        cases=shared_evidence.dependencies(row.case_id); permissions={"collectors.read","assessments.read","evidence.read"}
        resources={"collector-bundles/"+str(row.pk),"jobs/"+str(row.job_id)}
        resources.update("jobs/"+str(i) for i in m.BackgroundJob.objects.filter(evidence__collector_member__bundle=row).values_list("pk",flat=True))
    elif kind=="report":
        row=m.ComplianceReport.objects.filter(pk=identifier,workspace_id=wid).first()
        if not row: raise service.Missing("Record unavailable")
        delegation.check_report(row)
        grant=delegation.current()
        if grant and delegation.member(grant.grantee,wid).role not in reporting.REVIEW_ROLES and reporting.state(row)!="approved":
            raise service.Missing("Report unavailable")
        cases=delegation.report_cases(row.snapshot); permissions={"reports.read"}
        resources={"reports/"+str(row.pk)}
        resources.update("jobs/"+str(i) for i in m.BackgroundJob.objects.filter(workspace_id=wid,payload__report_id=str(row.pk)).values_list("pk",flat=True))
    else: raise service.Missing("Record type unavailable")
    access(cases,permissions,row.snapshot.get("plans") if kind=="report" else False)
    resources.add("record-audit/"+kind+"/"+str(row.pk))
    query=Q(resource__in=resources)
    if kind in ("analyst","collector"):
        prefix=("analyst/runs/" if kind=="analyst" else "collector-bundles/")+str(row.pk)
        query |= Q(case_id=row.case_id,resource=prefix)|Q(case_id=row.case_id,resource__startswith=prefix+"/")
    return row,cases,permissions,m.AccessEvent.objects.filter(query,workspace=str(wid))


def events(query):
    return query.values("id","actor","operation","created")


@api("GET")
def audit(request,record_type,record_id):
    row=reporting.member(request)
    if not delegation.current() and row.role not in reporting.REVIEW_ROLES: raise PermissionError("Reviewer permission required")
    delegation.permitted("audit.read")
    row,cases,permissions,query=resolve(request.principal["workspace"],record_type,record_id)
    if set(request.GET)-{"limit","offset"}: raise Invalid("Use limit and offset")
    try: limit,offset=int(request.GET.get("limit",50)),int(request.GET.get("offset",0))
    except ValueError as exc: raise Invalid("Use integer pagination") from exc
    if not 1<=limit<=200 or not 0<=offset<=1000000: raise Invalid("Use limit 1..200 and offset 0..1000000")
    result=dict(record_type=record_type,record_id=str(row.pk),dependency_case_ids=sorted(cases),count=query.count(),
        limit=limit,offset=offset,events=list(events(query.order_by("-id"))[offset:offset+limit]),
        note="Reference-only recorded actions. Reasons, document text, credentials and AI prompts/outputs are excluded.")
    m.AccessEvent.objects.create(workspace=request.principal["workspace"],actor=request.principal["actor"],
        resource="record-audit/"+record_type+"/"+str(row.pk),operation="record_audit_viewed")
    return result


def build(wid,entries,document_ids,analyst_ids,evidence_ids,operational_ids=()):
    """Freeze explicit versions; every copied original becomes a report dependency."""
    result=dict(schema="record-coverage/1",input_versions=[],document_versions=[],analyst_records=[],collector_records=[],audit_history=[])
    dependencies=set(); permissions=set(); actors=set(); evidence=set(); sources=set(); records=set()

    def include(kind,identifier):
        row,cases,needed,query=resolve(wid,kind,identifier)
        dependencies.update(cases); permissions.update(needed|{"audit.read"})
        if (kind,str(row.pk)) not in records:
            records.add((kind,str(row.pk)))
            if query.count()>2000: raise Invalid("Record audit history exceeds 2000 events; select a smaller scope")
            result["audit_history"].append(dict(record_type=kind,record_id=str(row.pk),events=list(events(query.order_by("id")))))
        return row

    input_ids=set(); expected_inputs={}
    if operational_ids: result['operational_records']=[]
    for identifier in operational_ids:
        from . import operational_records as operations
        row=include('operation',uid(identifier))
        value=operations.serialise(row,history=True)
        if value['status']!='closed': raise service.Conflict('Only independently closed, supported operations may enter a final report')
        result['operational_records'].append(value)
        evidence.update(r['version'] for r in value['payload']['citations'])
        dependencies.update(m.Evidence.objects.filter(pk__in=evidence).values_list('case_id',flat=True))
        actors.update('user:'+str(x) for x in row.versions.values_list('actor_id',flat=True))
        actors.update({'user:'+str(row.created_by_id),'user:'+str(row.owner_id)})
    for entry in entries:
        for key in ("processing_register","response_plan"):
            if entry["snapshot"].get(key):
                ref=entry["snapshot"][key]; identifier=ref["input_version_id"]
                if identifier in expected_inputs and expected_inputs[identifier]!=ref["input_sha256"]:
                    raise service.Conflict("Historical input hashes disagree")
                input_ids.add(identifier); expected_inputs[identifier]=ref["input_sha256"]
    documents=list(m.WorkspaceDocumentVersion.objects.select_related("document","template","inputs__record").filter(
        pk__in=[uid(i) for i in document_ids],document__workspace_id=wid).order_by("pk"))
    if len(documents)!=len(document_ids): raise service.Missing("Document version unavailable")
    for version in documents:
        include("document",version.document_id)
        if drafting.status(version)!="approved": raise service.Conflict("Only current human-approved document versions may enter a final report")
        result["document_versions"].append(drafting.serialise(version))
        actors.add("user:"+str(version.created_by_id)); input_ids.add(str(version.inputs_id))
        for ref in version.template.payload["sources"]: sources.add(ref["edition_sha256"])
        result["document_versions"][-1]["template"]=templates.serialise(version.template)
    for identifier in sorted(input_ids):
        version=m.DocumentInputVersion.objects.select_related("record").filter(pk=uid(identifier),record__workspace_id=wid).first()
        if not version: raise service.Missing("Bound input version unavailable")
        if identifier in expected_inputs and version.sha256!=expected_inputs[identifier]:
            raise service.Conflict("Historical bound input hash changed")
        include("input",version.record_id)
        result["input_versions"].append(inputs.serialise(version))
        evidence.update(ref["version"] for ref in version.payload["citations"])
        actors.add("user:"+str(version.created_by_id))
    for identifier in sorted(analyst_ids):
        run=include("analyst",uid(identifier))
        from .analyst import serialise
        record=serialise(run,payload=False)
        record.update(artifacts=list(run.artifacts.order_by("kind").values("id","kind","sha256","size","content_status")),
            output_included=False,meaning="AI provenance and recorded human review only; no model output or confirmed facts included")
        result["analyst_records"].append(record)
        evidence.update(run.manifest["evidence_ids"])
        actors.add("user:"+str(run.created_by_id))
    members=m.CollectorMember.objects.select_related("bundle").filter(evidence_id__in=evidence_ids|evidence,bundle__workspace_id=wid).order_by("pk")
    for member in members:
        bundle=include("collector",member.bundle_id)
        original=m.Exhibit.objects.filter(version_id=bundle.archive_id,locator="manifest").first()
        manifest=None
        if original:
            try: manifest=json.loads(original.body)
            except (ValueError,TypeError) as exc: raise service.Conflict("Collector manifest integrity failed") from exc
            if service.digest(service.canonical(manifest).encode())!=bundle.manifest_sha256:
                raise service.Conflict("Collector manifest integrity failed")
        result["collector_records"].append(dict(bundle_record_id=str(bundle.pk),bundle_id=str(bundle.external_id),
            protocol=bundle.protocol,archive_sha256=bundle.archive.digest,manifest_sha256=bundle.manifest_sha256,
            approved_by_user_id=bundle.approved_by_id,approved_at=bundle.approved_at,validated_at=bundle.validated_at,
            file_id=member.file_id,evidence_id=member.evidence_id,evidence_kind=member.evidence_kind,captured_at=member.captured_at,
            collector=manifest["collector"] if manifest else None,capture_window=manifest["capture"] if manifest else None,
            manifest_metadata_state="available" if manifest else "unavailable",
            source_claims_verified=False,archive_included=False))
        actors.add("user:"+str(bundle.approved_by_id))
    for extraction in m.EvidenceExtraction.objects.select_related("evidence").defer("evidence__original").filter(
            evidence_id__in=evidence_ids|evidence,evidence__case__workspace=wid):
        if extraction.sha256!=extraction.evidence.digest: raise service.Conflict("Extraction provenance digest is inconsistent.")
        result.setdefault("extraction_records",[]).append(dict(evidence_id=extraction.evidence_id,
            sha256=extraction.sha256,metadata=extraction.metadata))
    # Only selected evidence provenance is included, never other files in the same intake.
    intake_items=m.EvidenceIntakeItem.objects.filter(evidence_id__in=evidence_ids|evidence,
        intake__workspace_id=wid).select_related("intake","evidence").defer("evidence__original").order_by("pk")
    if intake_items.count()>200: raise Invalid("Select evidence with at most 200 intake references.")
    for item in intake_items:
        if item.sha256!=item.evidence.digest: raise service.Conflict("Included intake provenance digest is inconsistent.")
        review=item.reviews.order_by("-revision").first()
        from .bulk_intake import review_data
        result.setdefault("intake_records",[]).append(dict(intake_id=str(item.intake_id),item_id=str(item.pk),
            evidence_id=item.evidence_id,sha256=item.sha256,revision=item.revision,receipt=item.receipt,
            observation_hash=item.observation_hash,latest_review=review_data(review) if review else None,
            meaning="Intake and naming provenance only; no facts or compliance approval are inferred"))
        actors.add("user:"+str(item.intake.created_by_id))
        if item.uploaded_by_id: actors.add("user:"+str(item.uploaded_by_id))
        if review: actors.add("user:"+str(review.reviewer_id))
    if sum(len(group["events"]) for group in result["audit_history"])>5000: raise Invalid("Selected record audit history exceeds 5000 events")
    if records: access(dependencies,permissions)
    result.update(dependency_case_ids=sorted(dependencies),required_permissions=sorted(permissions),
        export_permissions=["documents.download"] if documents else [])
    return result,evidence,sources,actors


def validate_exports(report):
    """Approval of the report cannot override withdrawn or changed document support."""
    delegation.permitted(*report.snapshot.get("record_coverage",{}).get("export_permissions",[]))
    for record in report.snapshot.get('record_coverage',{}).get('auditor_records',[]):
        if delegation.current(): raise PermissionError('Auditor annexes require native customer authority')
        from .auditor import annex_file
        for ref in record['files']: annex_file(report.workspace_id,ref)
    for ref in report.snapshot.get('record_coverage',{}).get('operational_records',[]):
        from . import operational_records as operations
        if delegation.current(): raise PermissionError('Privacy operations require native workspace membership')
        row=m.OperationalRecord.objects.filter(pk=uid(ref['id']),workspace_id=report.workspace_id).first()
        if not row or row.revision!=ref['revision'] or operations.serialise(row)['status']!='closed': raise service.Conflict('Operational closure changed; create a new reviewed report')
        if row.versions.get(revision=row.revision).sha256!=ref['sha256']: raise service.Conflict('Operational snapshot changed')
    for ref in report.snapshot.get("record_coverage",{}).get("document_versions",[]):
        version=m.WorkspaceDocumentVersion.objects.select_related("document","template","inputs__record").filter(
            pk=uid(ref["id"]),document__workspace_id=report.workspace_id).first()
        if (not version or drafting.status(version)!="approved" or version.sha256!=ref["sha256"]
                or version.support_sha256!=ref["support_sha256"]):
            raise service.Conflict("Included document approval/support changed; create a new reviewed report")
