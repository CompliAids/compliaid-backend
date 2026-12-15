"""Immutable scoped reports, independent release decisions and reproducible audit ZIPs."""
from collections import Counter
from datetime import timedelta
import io
import json
from pathlib import PurePath
import zipfile

from django.core.serializers.json import DjangoJSONEncoder
from django.http import HttpResponse
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import models, planning, private_storage, remediation, reports, rules, service, workspaces
from .db import queries
from .evidence import Invalid, string
from .views import api, document

MAX_BYTES = 50 * 1024 * 1024
REVIEW_ROLES = ("owner", "admin", "reviewer")


def freeze(value):
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder))


def encoded(value):
    return service.canonical(freeze(value)).encode("utf-8")


def member(request):
    if not request.user.is_authenticated:
        raise PermissionError("Sign in with a workspace account to use reports.")
    return workspaces.member(request.user, planning.uid(request.principal["workspace"]))


def reviewer(request):
    row = member(request)
    if row.role not in REVIEW_ROLES:
        raise PermissionError("Reviewer permission required")
    return row


def audit(request, report, action):
    models.AccessEvent.objects.create(workspace=str(report.workspace_id), actor=request.principal["actor"],
        resource="reports/"+str(report.pk), operation=action)


def state(report):
    if models.ReportWithdrawal.objects.filter(report=report).exists():
        return "withdrawn"
    decision = models.ReportDecision.objects.filter(report=report).first()
    return decision.outcome if decision else "draft"


def report_for(request, rid, review_only=False):
    row = reviewer(request) if review_only else member(request)
    report = models.ComplianceReport.objects.filter(pk=rid, workspace=row.workspace).first()
    if not report or (row.role not in REVIEW_ROLES and state(report) != "approved"):
        raise service.Missing("Report unavailable")
    if row.role not in REVIEW_ROLES and report.snapshot.get('record_coverage',{}).get('operational_records'):
        raise service.Missing('Report unavailable')
    if row.role not in REVIEW_ROLES and report.snapshot.get('record_coverage',{}).get('auditor_records'): raise service.Missing('Report unavailable')
    from .delegation import check_report
    check_report(report)
    return report


def serialise(report, full=False):
    result = dict(id=str(report.pk), title=report.title, status=state(report),
        supersedes_id=str(report.supersedes_id) if report.supersedes_id else None,
        snapshot_sha256=report.snapshot_sha256, created_by=report.created_by, created_at=report.created_at,
        summary=report.snapshot["summary"])
    if full:
        states = []
        for ref in report.snapshot["evidence"]:
            states.extend(private_storage.evidence_states(ref["assessment_id"], [ref["id"]], report.workspace_id))
        result.update(snapshot=report.snapshot,
            current_evidence_states=states,
            decision=models.ReportDecision.objects.filter(report=report).values(
                "outcome", "reason", "snapshot_sha256", "acknowledged_limitations", "reviewed_by", "created_at").first(),
            withdrawal=models.ReportWithdrawal.objects.filter(report=report).values(
                "reason", "withdrawn_by", "created_at").first())
    return result


def identifiers(raw, field, maximum, required=False):
    if (not isinstance(raw, list) or len(raw) > maximum or (required and not raw)
            or any(not isinstance(i, str) or not i or len(i) > 100 for i in raw)
            or len(set(raw)) != len(raw)):
        raise Invalid(f"{field} must be a unique list of up to {maximum} string IDs.")
    return raw


def build_snapshot(request, title, run_ids, plan_ids, document_version_ids=(), analyst_run_ids=(), operational_record_ids=(), auditor_engagement_ids=()):
    user = request.principal
    selected = list(models.Run.objects.filter(pk__in=run_ids, case__workspace=user["workspace"]))
    from .delegation import require_cases,current
    require_cases(r.case_id for r in selected)
    if plan_ids and current() and not current().scope.get("workspace"):
        raise PermissionError("Including plans requires a workspace-wide grant.")
    if len(selected) != len(run_ids):
        raise service.Missing("One or more assessment runs are unavailable")
    task_rows = models.RemediationTask.objects.select_related("source_run__case", "owner").filter(
        source_run__case__workspace=user["workspace"]).filter(
        Q(source_run_id__in=run_ids) | Q(submissions__retest__run_id__in=run_ids)).distinct()
    if task_rows.count() > 200:
        raise Invalid("Select a scope with at most 200 remediation tasks.")
    if (models.FixSubmission.objects.filter(task__in=task_rows).count() > 500
            or models.RemediationEvent.objects.filter(task__in=task_rows).count() > 2000):
        raise Invalid("Select a scope with at most 500 submissions and 2000 task events.")
    from .delegation import task_cases
    tasks=[]
    for task in task_rows.order_by("pk"):
        require_cases(task_cases(task))
        tasks.append(remediation.task_json(task,history=True))
    baselines = {t["source_run_id"] for t in tasks}
    associated = {s["retest"]["run_id"] for task in tasks for s in task["submissions"] if s["retest"]}
    all_ids = set(run_ids) | associated | baselines
    if len(all_ids) > 100:
        raise Invalid("Select a scope with at most 100 selected and linked runs.")
    all_runs = {r.pk:r for r in models.Run.objects.filter(pk__in=all_ids, case__workspace=user["workspace"])}
    require_cases(r.case_id for r in all_runs.values())
    if set(all_runs) != all_ids:
        raise service.Conflict("A linked retest is outside the report workspace.")
    entries, evidence_ids, source_hashes, source_actors = [], set(), set(), {user["actor"]}
    for rid in sorted(all_runs):
        run = all_runs[rid]
        case = service.get_case(queries, user, run.case_id)
        snapshot = service.read_run(queries, case, rid)
        result = reports.report(queries, snapshot, rid)
        purpose = "selected" if rid in run_ids else "linked_baseline" if rid in baselines else "linked_retest"
        entries.append(dict(id=rid, purpose=purpose, snapshot=snapshot, report=result))
        source_actors.add(snapshot["facts_confirmed_by"])
        for version in snapshot["evidence"]:
            evidence_ids.add(version["id"])
            from .shared_evidence import version as shared_version
            stored=shared_version(run.case_id,version["id"],historical=True)
            if not stored or stored.digest != version["digest"]:
                raise service.Conflict("An assessment evidence reference is inconsistent.")
        source_hashes.update(c["edition_sha256"] for c in snapshot["regulatory_basis"].values())
    for task in tasks:
        for submission in task["submissions"]:
            evidence_ids.update(submission["evidence_versions"])
            source_actors.add(submission["submitted_by"])
    from . import record_coverage
    coverage,extra_evidence,extra_sources,extra_actors=record_coverage.build(user["workspace"],entries,
        document_version_ids,analyst_run_ids,evidence_ids,operational_record_ids)
    if auditor_engagement_ids:
        from .auditor import annex
        coverage['auditor_records'],auditor_actors=annex(user['workspace'],auditor_engagement_ids)
        extra_actors.update(auditor_actors)
    evidence_ids.update(extra_evidence); source_hashes.update(extra_sources); source_actors.update(extra_actors)
    if len(evidence_ids) > 200:
        raise Invalid("Select a scope with at most 200 evidence versions.")
    versions = list(models.Evidence.objects.defer("original").filter(pk__in=evidence_ids, case__workspace=user["workspace"]).order_by("pk"))
    if {v.pk for v in versions} != evidence_ids:
        raise service.Conflict("A submitted evidence version is outside the report workspace.")
    evidence = []
    for version in versions:
        source_actors.add(version.actor)
        evidence.append(dict(id=version.pk, assessment_id=version.case_id, filename=version.filename,
            seq=version.seq, sha256=version.digest, status=version.status, actor=version.actor, created=version.created))
        from .content_risk import evidence_provenance
        provenance,actors=evidence_provenance(version)
        if provenance: evidence[-1]['redacted_derivative']=provenance;source_actors.update(actors)
    plans = []
    for pid in plan_ids:
        plan = planning.plan_for(user, planning.uid(pid))
        controls = [planning.item_data(plan, item) for item in plan.items.order_by("pk")]
        source_hashes.update(p["edition"] for c in controls for p in c["source_passages"])
        plans.append(dict(scope=planning.plan_data(plan), controls=controls))
    sources = []
    for sha in sorted(source_hashes):
        edition = models.Edition.objects.defer("original").filter(pk=sha).first()
        if not edition:
            raise service.Conflict("A source edition is unavailable.")
        sources.append(dict(sha256=sha, title=edition.title, source_ids=edition.ids, format=edition.format,
            provenance_status=edition.quality,
            retrievals=list(models.Retrieval.objects.filter(hash=sha).order_by("url", "date").values())))
    selected_entries = [e for e in entries if e["purpose"] == "selected"]
    counts = Counter(f["status"] for e in selected_entries for f in e["report"]["findings"])
    summary = dict(selected_runs=len(selected_entries), assessments=len({e["report"]["assessment_id"] for e in selected_entries}),
        linked_retests=sum(e["purpose"] == "linked_retest" for e in entries),
        linked_baselines=sum(e["purpose"] == "linked_baseline" for e in entries), finding_status_counts=dict(sorted(counts.items())),
        missing_evidence=sum(len(e["report"]["missing_evidence"]) for e in selected_entries),
        exceptions=sum(len(e["report"]["exceptions"]) for e in selected_entries), tasks=len(tasks),
        open_tasks=sum(t["status"] != "closed" for t in tasks), overdue_tasks=sum(t["overdue"] for t in tasks),
        task_status_counts=dict(sorted(Counter(t["status"] for t in tasks).items())))
    limitations = ["This report describes selected saved runs and task states at snapshot time, not every workspace control.",
        "Evidence interpretation and legal applicability remain subject to human review; report approval is release approval.",
        "Only the executable controls represented by these runs were checked. No organisation-wide compliance score is calculated."]
    if any(e["report"]["legal_review"] == "pending" for e in entries):
        limitations.append("Legal applicability remains pending in one or more included assessment runs.")
    if any(e["report"].get("current_source_publication_state")=="withdrawn" for e in entries):
        limitations.append("A source publication used by a historical run is withdrawn. The run is retained as history and cannot support a new assessment without renewed source review.")
    if any(e["snapshot"]["case"]["control"]=="C11" and e["report"].get("current_response_plan_state")!="approved" for e in entries):
        limitations.append("A historical C11 run references response-plan input that is no longer approved/current; its findings remain historical.")
    if any(e["snapshot"]["case"]["control"] in ("C02","C03","C04") and e["report"].get("current_processing_register_state")!="approved" for e in entries):
        limitations.append("A historical C02/C03/C04 run references processing-register input that is no longer approved/current. Its original findings remain historical, not a fresh assessment.")
    if any(e["report"]["review_status"] != "accepted" for e in entries):
        limitations.append("One or more included assessment runs do not have an accepted assessment sign-off.")
    if summary["missing_evidence"] or summary["exceptions"] or summary["open_tasks"]:
        limitations.append("Outstanding findings, evidence requests or remediation work remain in the selected scope.")
    from .publications import serialise as publication_data
    publications=[publication_data(p,True) for p in models.LibraryPublication.objects.filter(
        pk__in={e["snapshot"]["case"]["publication_id"] for e in entries if e["snapshot"]["case"].get("publication_id")}).order_by("id")]
    from .compliance import serialise as requirement_data, cases as requirement_cases
    requirements=[]
    for row in models.WorkspaceRequirement.objects.filter(case_id__in=[r.case_id for r in all_runs.values()]).select_related("case","source__edition"):
        require_cases(requirement_cases(row))
        entry=requirement_data(row,True)
        entry["evidence_links"]=[dict(id=str(l.pk),evidence_id=l.evidence_id,source_assessment_id=l.evidence.case_id,
            revoked_at=l.revoked_at,created_at=l.created_at,reason=l.reason)
            for l in row.evidence_links.select_related("evidence").order_by("created_at","pk")]
        entry["review_history"]=list(row.reviews.order_by("revision").values("id","revision","outcome","reason","snapshot","input_sha256","reviewed_by","created_at"))
        entry["history"]=list(row.events.order_by("revision").values("revision","action","actor","reason","data","created_at"))
        entry["lifecycle_history"]=list(row.lifecycle_decisions.order_by("revision").values("id","revision","from_status","status","actor_id",
            "reason","run_id","evidence_review_id","input_sha256","snapshot","review_due_on","review_basis","created_at"))
        requirements.append(entry)
    if coverage["input_versions"] or coverage["document_versions"]:
        limitations.append("Attached input/document versions are customer statements and design records, not proof that procedures operate.")
    if coverage["analyst_records"]:
        limitations.append("AI annexes contain provenance and recorded review metadata only; model outputs are excluded and no compliance decision is inferred.")
    if coverage["collector_records"]:
        limitations.append("Collector provenance covers selected member evidence only; source authenticity/read-only claims remain unverified and outer bundle archives are not automatically attached.")
    return freeze(dict(schema="compliance-report/1", workspace_id=user["workspace"], title=title, snapshot_at=timezone.now(),
        selected_run_ids=sorted(run_ids), plan_ids=plan_ids, summary=summary, assessment_runs=entries,
        remediation=tasks, plans=plans, evidence=evidence, sources=sources, library_publications=publications,
        requirements=requirements,record_coverage=coverage,limitations=limitations,
        approval_excluded_actors=sorted(source_actors)))


@api("GET", "POST")
def collection(request):
    row = member(request)
    if request.method == "GET":
        rows = models.ComplianceReport.objects.filter(workspace=row.workspace)
        from .audit_cycles import filter_ids
        cycle_ids = filter_ids(request, "report")
        if cycle_ids is not None:
            rows = rows.filter(pk__in=cycle_ids)
        from .delegation import report_query
        rows=report_query(rows)
        if row.role not in REVIEW_ROLES:
            rows = rows.filter(decision__outcome="approved", reportwithdrawal__isnull=True)
            rows = rows.exclude(snapshot__record_coverage__has_key='operational_records')
            rows = rows.exclude(snapshot__record_coverage__has_key='auditor_records')
        status = request.GET.get("status")
        if status is not None:
            if status == "withdrawn":
                rows = rows.filter(reportwithdrawal__isnull=False)
            elif status == "draft":
                rows = rows.filter(decision__isnull=True, reportwithdrawal__isnull=True)
            elif status in ("approved", "returned"):
                rows = rows.filter(decision__outcome=status, reportwithdrawal__isnull=True)
            else:
                raise Invalid("Use draft, approved, returned or withdrawn status.")
        try:
            limit, offset = int(request.GET.get("limit", 50)), int(request.GET.get("offset", 0))
        except ValueError as exc:
            raise Invalid("limit and offset must be integers.") from exc
        if not 1 <= limit <= 100 or not 0 <= offset <= 1000000:
            raise Invalid("Use limit 1..100 and offset 0..1000000.")
        return dict(count=rows.count(), limit=limit, offset=offset,
            reports=[serialise(r) for r in rows.order_by("-created_at", "-pk")[offset:offset+limit]])
    reviewer(request)
    body = document(request)
    if set(body) - {"title", "run_ids", "plan_ids", "supersedes_id", "document_version_ids", "analyst_run_ids", "operational_record_ids", "audit_cycle_id", "auditor_engagement_ids"}:
        raise Invalid("Use title, run_ids, optional plan_ids, supersedes_id, document_version_ids, analyst_run_ids, operational_record_ids, auditor_engagement_ids and audit_cycle_id.")
    title = string(body.get("title"), "title", 200)
    run_ids = identifiers(body.get("run_ids"), "run_ids", 50, required=True)
    plan_ids = identifiers(body.get("plan_ids", []), "plan_ids", 20)
    document_ids=identifiers(body.get("document_version_ids",[]),"document_version_ids",20)
    analyst_ids=identifiers(body.get("analyst_run_ids",[]),"analyst_run_ids",20)
    operational_ids=identifiers(body.get('operational_record_ids',[]),'operational_record_ids',20)
    auditor_ids=identifiers(body.get('auditor_engagement_ids',[]),'auditor_engagement_ids',20)
    request_hash = service.digest(encoded(body))
    key = request.headers.get("Idempotency-Key")
    if key is not None:
        key = string(key, "Idempotency-Key", 100)
        previous = models.ComplianceReport.objects.filter(workspace=row.workspace, request_key=key).first()
        if previous:
            from .delegation import check_report
            check_report(previous)
            if previous.request_hash != request_hash:
                raise service.Conflict("Idempotency-Key was already used for a different report request.")
            return serialise(previous, full=True)
    supersedes = None
    if body.get("supersedes_id") is not None:
        if not isinstance(body["supersedes_id"], str):
            raise Invalid("supersedes_id must be a report UUID string or null.")
        supersedes = report_for(request, planning.uid(body["supersedes_id"]), review_only=True)
    snapshot = build_snapshot(request, title, run_ids, plan_ids, document_ids, analyst_ids, operational_ids,auditor_ids)
    cycle = None
    if "audit_cycle_id" in body:
        from .audit_cycles import report_context
        cycle, snapshot["audit_cycle"] = report_context(request, body["audit_cycle_id"], snapshot)
        for record in snapshot.get('record_coverage',{}).get('auditor_records',[]):
            original=models.ComplianceReport.objects.get(pk=record['engagement']['report_id'])
            if original.snapshot.get('audit_cycle',{}).get('id')!=str(cycle.pk):
                raise Invalid('Auditor return annexes must belong to the selected audit cycle')
    raw = encoded(snapshot)
    if len(raw) > MAX_BYTES:
        raise Invalid("Report snapshot exceeds 50 MiB; select fewer runs.")
    report = models.ComplianceReport.objects.create(workspace=row.workspace, title=title, supersedes=supersedes,
        request_key=key, request_hash=request_hash, snapshot=snapshot, snapshot_sha256=service.digest(raw),
        created_by=request.principal["actor"])
    if cycle is not None:
        from .audit_cycles import attach, target
        _, cycle_snapshot = target(request, cycle, "report", str(report.pk))
        attach(request, cycle, "report", report, cycle_snapshot, cycle.revision, "Report created with captured audit-cycle context.")
    audit(request, report, "snapshot_created")
    return serialise(report, full=True)


@api("GET")
def detail(request, rid):
    report=report_for(request,rid)
    result=serialise(report,full=True)
    audit(request,report,"report_viewed")
    return result


def intact(report):
    if (service.digest(encoded(report.snapshot)) != report.snapshot_sha256
            or report.snapshot["title"] != report.title or report.snapshot["workspace_id"] != str(report.workspace_id)):
        raise service.Conflict("Report snapshot integrity check failed.")


@api("POST")
def review(request, rid):
    report = report_for(request, rid, review_only=True)
    body = document(request)
    intact(report)
    if state(report) != "draft":
        raise service.Conflict("This report already has a decision or was withdrawn. Create a new snapshot.")
    if body.get("snapshot_sha256") != report.snapshot_sha256:
        raise service.Conflict("Review the exact snapshot_sha256 before deciding.")
    if request.principal["actor"] in report.snapshot["approval_excluded_actors"]:
        raise PermissionError("A reviewer independent of the report creator, fact confirmers, evidence uploaders and fix submitters is required.")
    outcome = body.get("outcome")
    if outcome not in ("approved", "returned"):
        raise Invalid("Use approved or returned.")
    acknowledge = body.get("acknowledge_limitations", False)
    if type(acknowledge) is not bool or outcome == "approved" and not acknowledge:
        raise Invalid("Approval requires acknowledge_limitations: true.")
    models.ReportDecision.objects.create(report=report, outcome=outcome,
        reason=string(body.get("reason"), "review reason", 4000), snapshot_sha256=report.snapshot_sha256,
        acknowledged_limitations=acknowledge, reviewed_by=request.principal["actor"])
    audit(request, report, "report_"+outcome)
    return serialise(report, full=True)


def pack_json(pack):
    return dict(id=str(pack.pk), report_id=str(pack.report_id), sha256=pack.sha256, size=pack.size,
        content_status=pack.content_status, purged_at=pack.purged_at,
        created_by=pack.created_by, created_at=pack.created_at, manifest=pack.manifest,
        download_url=f"/v1/reports/{pack.report_id}/export/download")


def approved(report):
    if state(report) != "approved":
        raise service.Conflict("Only an approved, non-withdrawn report can be exported or downloaded.")
    intact(report)
    from .record_coverage import validate_exports
    validate_exports(report)


def archive_for(report):
    """Paths are generated from hashes, never from customer-supplied filenames."""
    snapshot = report.snapshot
    approved(report)
    files = {}
    total = 0

    def add(path, data):
        nonlocal total
        if path in files:
            if files[path] != data:
                raise service.Conflict("An archive path has inconsistent content.")
            return
        total += len(data)
        if total > MAX_BYTES:
            raise Invalid("Audit pack exceeds the 50 MiB uncompressed limit; select fewer runs.")
        files[path] = data

    envelope = freeze(serialise(report, full=True))
    add("report.json", encoded(envelope))
    add("summary.txt", (report.title+"\nSnapshot: "+snapshot["snapshot_at"]+"\n\n"+
        json.dumps(snapshot["summary"], indent=2)+"\n\nLimitations:\n"+
        "\n".join("- "+v for v in snapshot["limitations"])+"\n").encode("utf-8"))
    add("remediation.json", encoded(snapshot["remediation"]))
    add("plans.json", encoded(snapshot["plans"]))
    if snapshot.get("requirements"):
        add("requirements.json",encoded(snapshot["requirements"]))
    if snapshot.get("record_coverage"):
        add("records/index.json",encoded(snapshot["record_coverage"]))
        if snapshot['record_coverage'].get('auditor_records'):
            from .auditor import annex_file
            for record in snapshot['record_coverage']['auditor_records']:
                for ref in record['files']: add('returned/'+ref['id']+'.bin',annex_file(report.workspace_id,ref))
        for key in ("input_versions","document_versions","analyst_records","collector_records","audit_history"):
            add("records/"+key+".json",encoded(snapshot["record_coverage"][key]))
        if snapshot['record_coverage'].get('operational_records'):
            add('records/operational_records.json',encoded(snapshot['record_coverage']['operational_records']))
    add("sources/index.json", encoded(snapshot["sources"]))
    if snapshot.get("library_publications"):
        add("sources/publications.json",encoded(snapshot["library_publications"]))
    evidence_index = []
    for ref in snapshot["evidence"]:
        version = models.Evidence.objects.filter(pk=ref["id"], case__workspace=str(report.workspace_id), case_id=ref["assessment_id"]).first()
        if not version:
            raise service.Conflict("An archived evidence version is unavailable.")
        data = private_storage.evidence_bytes(version, str(report.workspace_id))
        if service.digest(data) != ref["sha256"] or version.digest != ref["sha256"]:
            raise service.Conflict("Evidence integrity check failed.")
        suffix = PurePath(ref["filename"]).suffix.lower()
        suffix = suffix if suffix in (".pdf", ".json", ".csv", ".txt") else ".bin"
        path = "evidence/"+ref["sha256"]+suffix
        add(path, data)
        evidence_index.append({**ref, "archive_path":path})
    add("evidence/index.json", encoded(evidence_index))
    for ref in snapshot["sources"]:
        edition = models.Edition.objects.filter(pk=ref["sha256"]).first()
        if not edition:
            raise service.Conflict("An archived regulatory source is unavailable.")
        data = bytes(edition.original)
        if service.digest(data) != ref["sha256"]:
            raise service.Conflict("Regulatory source integrity check failed.")
        suffix = ref["format"] if ref["format"] in (".pdf", ".html") else ".bin"
        add("sources/"+ref["sha256"]+suffix, data)
    for entry in snapshot["assessment_runs"]:
        # Run IDs are represented by a hash-derived archive name; the JSON retains the real ID.
        add("assessments/"+service.digest(entry["id"].encode())+".json", encoded(entry))
    manifest = dict(schema="audit-pack/1", report_id=str(report.pk), snapshot_sha256=report.snapshot_sha256,
        approval=freeze(envelope["decision"]), snapshot_at=snapshot["snapshot_at"],
        files=[dict(path=path, sha256=service.digest(data), size=len(data)) for path,data in sorted(files.items())],
        note="SHA-256 verifies byte integrity. This manifest is not a digital signature or legal compliance certificate.")
    add("manifest.json", encoded(manifest))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path, data in sorted(files.items()):
            info = zipfile.ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            archive.writestr(info, data)
    return manifest, buffer.getvalue()


@api("GET", "POST")
def export(request, rid):
    report = report_for(request, rid, review_only=True)
    approved(report)
    pack = models.AuditPack.objects.filter(report=report).first()
    if request.method == "POST":
        if document(request):
            raise Invalid("Send an empty JSON object; the approved snapshot defines export contents.")
        if pack and pack.content_status == "purged":
            raise service.Gone("This audit pack was purged; its manifest remains available.")
        if pack and pack.content_status == "purging":
            raise service.Conflict("Audit pack is being purged.")
        if not pack:
            manifest, data = archive_for(report)
            blob = private_storage.store(str(report.workspace_id), data, request.principal["actor"], purpose="audit_pack")
            pack = models.AuditPack.objects.create(report=report, manifest=manifest, archive=b"", blob=blob,
                sha256=service.digest(data), size=len(data), created_by=request.principal["actor"])
            audit(request, report, "export_created")
    if not pack:
        raise service.Missing("Generate the audit pack first.")
    return pack_json(pack)


@api("GET")
@transaction.atomic
def download(request, rid):
    report = report_for(request, rid)
    approved(report)
    row = member(request)
    from .delegation import current,permitted
    if current(): permitted("reports.read","reports.download")
    if not current() and row.role not in REVIEW_ROLES and not report.download_grants.filter(user=request.user,
            revoked_at=None, expires_at__gt=timezone.now()).exists():
        raise PermissionError("An active report download grant is required.")
    pack = models.AuditPack.objects.filter(report=report).first()
    if not pack:
        raise service.Missing("Generate the audit pack first.")
    if pack.content_status == "purged":
        raise service.Gone("Audit-pack content was purged; its manifest is retained.")
    if pack.content_status == "purging":
        raise service.Conflict("Audit-pack content is being purged.")
    for ref in report.snapshot["evidence"]:
        private_storage.require_versions(ref["assessment_id"], [ref["id"]])
    data = private_storage.pack_bytes(pack)
    if len(data) != pack.size or service.digest(data) != pack.sha256:
        raise service.Conflict("Audit pack integrity check failed.")
    audit(request, report, "export_downloaded")
    if current():
        from .signatures import record_download
        record_download(request,report,pack.sha256)
    response = HttpResponse(data, content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="audit-pack-{report.pk}.zip"'
    response["Content-Length"] = str(len(data))
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    response["X-Content-SHA256"] = pack.sha256
    return response


@api("GET", "POST")
def grants(request, rid):
    report = report_for(request, rid, review_only=True)
    workspaces.manager(request.user, report.workspace_id)
    if request.method == "POST":
        approved(report)
        body = document(request)
        uid = body.get("user_id")
        if type(uid) is not int or not models.Membership.objects.filter(workspace=report.workspace, user_id=uid,
                active=True, user__is_active=True, user__accountprofile__email_verified=True).exists():
            raise Invalid("user_id must be an active verified workspace member.")
        if report.snapshot.get('record_coverage',{}).get('operational_records') and not models.Membership.objects.filter(workspace=report.workspace,user_id=uid,role__in=REVIEW_ROLES).exists():
            raise PermissionError('Privacy operational annexes require native reviewer access')
        expires = rules.instant(body.get("expires_at"))
        now = timezone.now()
        if not now < expires <= now+timedelta(days=30):
            raise Invalid("Grant expiry must be in the next 30 days.")
        grant = models.ReportDownloadGrant.objects.create(report=report, user_id=uid, expires_at=expires,
            reason=string(body.get("reason"), "grant reason", 2000), granted_by=request.principal["actor"])
        audit(request, report, "download_grant_created")
        return freeze(dict(id=str(grant.pk), user_id=uid, expires_at=expires))
    return {"grants":list(report.download_grants.order_by("created_at").values())}


@api("DELETE")
def revoke_grant(request, rid, gid):
    report = report_for(request, rid, review_only=True)
    workspaces.manager(request.user, report.workspace_id)
    grant = report.download_grants.filter(pk=gid).first()
    if not grant:
        raise service.Missing("Download grant unavailable")
    if not grant.revoked_at:
        grant.revoked_at = timezone.now()
        grant.save(update_fields=["revoked_at"])
        audit(request, report, "download_grant_revoked")
    return {"id":str(grant.pk), "revoked_at":grant.revoked_at}


@api("POST")
def withdraw(request, rid):
    report = report_for(request, rid, review_only=True)
    workspaces.manager(request.user, report.workspace_id)
    if state(report) != "approved":
        raise service.Conflict("Only an approved report can be withdrawn.")
    models.ReportWithdrawal.objects.create(report=report, reason=string(document(request).get("reason"), "withdrawal reason", 4000),
        withdrawn_by=request.principal["actor"])
    audit(request, report, "withdrawn")
    return serialise(report, full=True)
