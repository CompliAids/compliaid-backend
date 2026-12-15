"""Versioned retention, conservative hold propagation and journalled content purges."""
from datetime import datetime, timedelta, timezone as dt_timezone
import json

from django.db import transaction
from django.utils import timezone

from . import jobs, models, private_storage, reporting, service, workspaces
from .evidence import Invalid, string
from .views import api, document


def manager(request):
    row = reporting.member(request)
    return workspaces.manager(request.user, row.workspace_id)


def latest_policy(wid):
    return models.RetentionPolicyRevision.objects.filter(workspace_id=wid).order_by("-revision").first()


def policy_data(policy):
    if not policy:
        return dict(revision=0, enabled=False, evidence_days=None, export_days=None, rationale="No retention policy configured")
    return reporting.freeze(dict(revision=policy.revision, enabled=policy.enabled,
        evidence_days=policy.evidence_days, export_days=policy.export_days, rationale=policy.rationale,
        created_by=policy.created_by, created_at=policy.created_at))


def audit(wid, actor, action, resource):
    models.AccessEvent.objects.create(workspace=str(wid), actor=actor, resource=resource, operation=action)


@api("GET", "PUT")
def policy(request):
    row = manager(request)
    current = latest_policy(row.workspace_id)
    if request.method == "PUT":
        body = document(request)
        if set(body) != {"base_revision", "enabled", "evidence_days", "export_days", "rationale"}:
            raise Invalid("Send base_revision, enabled, evidence_days, export_days and rationale.")
        if type(body["base_revision"]) is not int or body["base_revision"] != (current.revision if current else 0):
            raise service.Conflict("Retention policy changed. Refresh its revision.")
        if type(body["enabled"]) is not bool:
            raise Invalid("enabled must be a boolean.")
        for key in ("evidence_days", "export_days"):
            if body[key] is not None and (type(body[key]) is not int or not 1 <= body[key] <= 36500):
                raise Invalid("Retention days must be null or an integer from 1 to 36500.")
        if body["enabled"] and body["evidence_days"] is None and body["export_days"] is None:
            raise Invalid("An enabled policy requires at least one retention period.")
        current = models.RetentionPolicyRevision.objects.create(workspace=row.workspace,
            revision=body["base_revision"]+1, enabled=body["enabled"], evidence_days=body["evidence_days"],
            export_days=body["export_days"], rationale=string(body["rationale"], "retention rationale", 4000),
            created_by=request.principal["actor"])
        audit(row.workspace_id, request.principal["actor"], "retention_policy_revised", "retention/policy")
    return dict(current=policy_data(current), history=[policy_data(p) for p in
        models.RetentionPolicyRevision.objects.filter(workspace=row.workspace).order_by("revision")])


def validate_target(wid, scope, target):
    if scope == "workspace":
        if target is None:
            return str(wid)
        valid = target == str(wid)
    elif scope == "assessment":
        valid = isinstance(target, str) and models.Assessment.objects.filter(pk=target, workspace=str(wid)).exists()
    elif scope == "evidence":
        valid = isinstance(target, str) and models.Evidence.objects.filter(pk=target, case__workspace=str(wid)).exists()
    elif scope == "report":
        try:
            target = str(reporting.planning.uid(target))
        except ValueError as exc:
            raise Invalid("Report hold target must be a UUID.") from exc
        valid = models.ComplianceReport.objects.filter(pk=target, workspace_id=wid).exists()
    else:
        raise Invalid("Use workspace, assessment, evidence or report scope.")
    if not valid:
        raise service.Missing("Legal hold target unavailable")
    return target


def hold_data(hold):
    release = models.HoldRelease.objects.filter(hold=hold).values("reason", "released_by", "created_at").first()
    return dict(id=str(hold.pk), scope=hold.scope, target_id=hold.target_id, reason=hold.reason,
        preserved_evidence_ids=hold.preserved_evidence_ids,
        reference=hold.reference, created_by=hold.created_by, created_at=hold.created_at,
        active=release is None, release=release)


@api("GET", "POST")
def holds(request):
    row = manager(request)
    if request.method == "POST":
        body = document(request)
        target = validate_target(row.workspace_id, body.get("scope"), body.get("target_id"))
        reference = body.get("reference", "")
        if not isinstance(reference, str) or len(reference) > 200:
            raise Invalid("reference must be at most 200 characters.")
        hold = models.LegalHold.objects.create(workspace=row.workspace, scope=body["scope"], target_id=target,
            reason=string(body.get("reason"), "hold reason", 4000), reference=reference,
            created_by=request.principal["actor"])
        evidence,_,report_evidence=graph(row.workspace_id)
        if hold.scope=="assessment":
            hold.preserved_evidence_ids=sorted(eid for eid,node in evidence.items() if target in node["case_ids"])
        elif hold.scope=="report": hold.preserved_evidence_ids=sorted(report_evidence.get(target,set()))
        elif hold.scope=="evidence": hold.preserved_evidence_ids=[target]
        hold.save(update_fields=["preserved_evidence_ids"])
        from . import recovery_journal
        recovery_journal.record("legal_hold", recovery_journal.hold_payload(hold))
        audit(row.workspace_id, request.principal["actor"], "legal_hold_created", "legal-holds/"+str(hold.pk))
        return hold_data(hold)
    rows = models.LegalHold.objects.filter(workspace=row.workspace).order_by("created_at", "pk")
    return {"holds":[hold_data(h) for h in rows]}


@api("POST")
def release_hold(request, hid):
    row = manager(request)
    hold = models.LegalHold.objects.filter(pk=hid, workspace=row.workspace).first()
    if not hold:
        raise service.Missing("Legal hold unavailable")
    if models.HoldRelease.objects.filter(hold=hold).exists():
        raise service.Conflict("This hold was already released.")
    models.HoldRelease.objects.create(hold=hold, reason=string(document(request).get("reason"), "release reason", 4000),
        released_by=request.principal["actor"])
    audit(row.workspace_id, request.principal["actor"], "legal_hold_released", "legal-holds/"+str(hold.pk))
    return hold_data(hold)


def graph(wid):
    """Build reference metadata only; originals and retained fact values are never put in a preview."""
    wid = str(wid)
    evidence, exports, report_evidence = {}, {}, {}
    for v in models.Evidence.objects.select_related("blob", "case").defer("original").filter(case__workspace=wid).iterator():
        evidence[v.pk] = dict(kind="evidence", target_id=v.pk, filename=v.filename, sha256=v.digest,
            size=v.blob.size if v.blob_id else None, created=v.created, state=v.status,
            blob_id=str(v.blob_id) if v.blob_id else None, storage_state=v.blob.state if v.blob_id else "legacy_unscanned",
            case_ids={v.case_id}, evidence_ids={v.pk}, report_ids=set(), run_ids=set(), fact_references=[], tasks={},
            extracted_rows=models.Exhibit.objects.filter(version_id=v.pk).count(),
            is_current=not models.Evidence.objects.filter(case_id=v.case_id, filename=v.filename, seq__gt=v.seq).exists())
    for case in models.Assessment.objects.select_related("processing_input").filter(workspace=wid,processing_input__isnull=False):
        for ref in case.processing_input.payload.get("citations",[]):
            if ref["version"] in evidence:
                evidence[ref["version"]]["case_ids"].add(case.pk)
                bindings=evidence[ref["version"]].setdefault("response_plan_assessments" if case.control=="C11" else "processing_register_assessments",[])
                binding=dict(assessment_id=case.pk,requirement_key=case.requirement_key,input_version_id=str(case.processing_input_id))
                if binding not in bindings: bindings.append(binding)
    for run in models.Run.objects.filter(case__workspace=wid).defer("snapshot").iterator():
        # Fetch one potentially large JSON snapshot at a time.
        snap = json.loads(run.snapshot)
        ids = {v["id"] for v in snap["evidence"]}
        for eid in ids & evidence.keys():
            evidence[eid]["run_ids"].add(run.pk)
            evidence[eid]["case_ids"].add(run.case_id)
    for link in models.RequirementEvidenceLink.objects.filter(requirement__workspace_id=wid).select_related("requirement"):
        if link.evidence_id in evidence:
            evidence[link.evidence_id]["case_ids"].add(link.requirement.case_id)
            evidence[link.evidence_id].setdefault("requirement_links",[]).append(dict(id=str(link.pk),requirement_id=str(link.requirement_id),
                revision=link.requirement.revision,active=link.revoked_at is None))
    for review in models.RequirementReview.objects.filter(requirement__workspace_id=wid).iterator():
        counts={}
        for citation in review.snapshot.get("citations",[]):
            eid=citation["version"]; counts[eid]=counts.get(eid,0)+1
        for eid,count in counts.items():
            if eid in evidence:
                evidence[eid].setdefault("requirement_reviews",[]).append(dict(requirement_id=str(review.requirement_id),
                    review_id=str(review.pk),revision=review.revision,retained_citation_references=count))
    for version in models.DocumentInputVersion.objects.filter(record__workspace_id=wid).iterator():
        for ref in version.payload.get("citations",[]):
            if ref["version"] in evidence:
                evidence[ref["version"]].setdefault("document_inputs",[]).append(dict(input_id=str(version.record_id),revision=version.revision,field=ref["field"]))
    for version in models.OperationalRecordVersion.objects.filter(record__workspace_id=wid).iterator():
        for ref in version.payload.get('citations',[]):
            if ref['version'] in evidence:
                evidence[ref['version']].setdefault('operational_records',[]).append(dict(record_id=str(version.record_id),revision=version.revision))
    for version in models.WorkspaceDocumentVersion.objects.select_related("inputs").filter(document__workspace_id=wid).iterator():
        for eid in {r["version"] for r in version.inputs.payload.get("citations",[])}:
            if eid in evidence: evidence[eid].setdefault("document_drafts",[]).append(dict(document_id=str(version.document_id),revision=version.revision))
    for conf in models.Confirmation.objects.filter(case__workspace=wid).iterator():
        counts = {}
        for fact in json.loads(conf.facts):
            counts[fact["version"]] = counts.get(fact["version"], 0)+1
        for eid, count in counts.items():
            if eid in evidence:
                evidence[eid]["fact_references"].append(dict(assessment_id=conf.case_id, revision=conf.rev, retained_facts=count))
    for task in models.RemediationTask.objects.select_related("source_run__case").filter(source_run__case__workspace=wid).iterator():
        ids = {v["id"] for v in json.loads(task.source_run.snapshot)["evidence"]}
        cases = {task.source_run.case_id}
        for sub in task.submissions.all():
            ids.update(sub.evidence_versions)
            cases.add(sub.case_id)
        for eid in ids & evidence.keys():
            evidence[eid]["case_ids"].update(cases)
            evidence[eid]["tasks"][str(task.pk)] = task.revision
    report_cases = {}
    for report in models.ComplianceReport.objects.filter(workspace_id=wid).iterator(chunk_size=1):
        rid = str(report.pk)
        ids = {v["id"] for v in report.snapshot["evidence"]}
        report_evidence[rid] = ids
        report_cases[rid] = {e["snapshot"]["case"]["id"] for e in report.snapshot["assessment_runs"]}
        for eid in ids & evidence.keys():
            evidence[eid]["report_ids"].add(rid)
    for pack in models.AuditPack.objects.select_related("blob").defer("archive").filter(report__workspace_id=wid).iterator():
        rid = str(pack.report_id)
        ids = report_evidence[rid]
        cases = set(report_cases[rid])
        for eid in ids & evidence.keys():
            cases.update(evidence[eid]["case_ids"])
        exports[str(pack.pk)] = dict(kind="audit_pack", target_id=str(pack.pk), filename="audit-pack.zip", sha256=pack.sha256,
            size=pack.size, created=pack.created_at.isoformat(), state=pack.content_status,
            blob_id=str(pack.blob_id) if pack.blob_id else None, storage_state=pack.blob.state if pack.blob_id else "legacy",
            case_ids=cases, evidence_ids=set(ids), report_ids={rid}, run_ids=set(), fact_references=[], tasks={}, extracted_rows=0)
    for item in models.AnalystArtifact.objects.select_related("blob","run").filter(run__workspace_id=wid).iterator():
        exports[str(item.pk)] = dict(kind="analyst_artifact",target_id=str(item.pk),filename="analyst-"+item.kind+".json",
            sha256=item.sha256,size=item.size,created=item.created_at.isoformat(),state=item.content_status,
            blob_id=str(item.blob_id),storage_state=item.blob.state,
            case_ids=set(item.run.manifest["dependency_case_ids"]),evidence_ids=set(item.run.manifest["evidence_ids"]),
            report_ids=set(),run_ids={item.run.source_run_id} if item.run.source_run_id else set(),fact_references=[],tasks={},extracted_rows=0)
    for pack in models.WorkspaceExport.objects.select_related("blob").filter(workspace_id=wid).exclude(content_status="not_generated").iterator():
        exports[str(pack.pk)] = dict(kind="workspace_export", target_id=str(pack.pk), filename="workspace-export.zip",
            sha256=pack.sha256, size=pack.size, created=pack.created_at.isoformat(), state=pack.content_status,
            blob_id=str(pack.blob_id) if pack.blob_id else None, storage_state=pack.blob.state if pack.blob_id else "missing",
            case_ids=set(pack.inventory.get("case_ids", [])), evidence_ids=set(pack.inventory.get("evidence_ids", [])),
            report_ids=set(pack.inventory.get("report_ids", [])), run_ids=set(), fact_references=[], tasks={}, extracted_rows=0)
    # A bundle archive retains copies of every member. Holds and deletion must
    # cover the entire family, including references from linked requirements.
    for bundle in models.CollectorBundle.objects.filter(workspace_id=wid).prefetch_related("members"):
        family={bundle.archive_id,*(member.evidence_id for member in bundle.members.all())} & evidence.keys()
        cases=set().union(*(evidence[eid]["case_ids"] for eid in family))
        for eid in family:
            evidence[eid]["evidence_ids"].update(family)
            evidence[eid]["case_ids"].update(cases)
    # Redacted text remains a sensitive derivative of its exact original. Apply
    # holds and purge dependency closure to the complete evidence family.
    adjacent={eid:set(node['evidence_ids']) & evidence.keys() for eid,node in evidence.items()}
    redactions=list(models.RedactedDerivative.objects.filter(evidence__case__workspace=wid).select_related('source'))
    for derivative in redactions:
        left,right=derivative.source.evidence_id,derivative.evidence_id
        if left in adjacent and right in adjacent: adjacent[left].add(right);adjacent[right].add(left)
    visited=set()
    for eid in adjacent:
        if eid in visited: continue
        family=set();todo=[eid]
        while todo:
            current=todo.pop()
            if current in family: continue
            family.add(current);todo.extend(adjacent.get(current,set())-family)
        visited.update(family)
        cases=set().union(*(evidence[e]['case_ids'] for e in family))
        for e in family: evidence[e]['evidence_ids'].update(family);evidence[e]['case_ids'].update(cases)
    for row in models.AuditorDeliverable.objects.select_related("blob","engagement__handoff__report").filter(
            engagement__handoff__report__workspace_id=wid,blob__isnull=False).order_by("pk"):
        report=row.engagement.handoff.report;rid=str(report.pk)
        exports[str(row.pk)]=dict(kind="auditor_deliverable",target_id=str(row.pk),filename=row.filename,sha256=row.sha256,
            size=row.size,created=row.created_at.isoformat(),state=row.content_status,blob_id=str(row.blob_id),storage_state=row.blob.state,
            case_ids={e["snapshot"]["case"]["id"] for e in report.snapshot["assessment_runs"]},evidence_ids=set(report_evidence.get(rid,set())),
            report_ids={rid},run_ids=set(),fact_references=[],tasks={},extracted_rows=0)
    for derivative in redactions:
        target=str(derivative.source.deliverable_id)
        if target in exports and derivative.evidence_id in evidence:
            exports[target].setdefault('derivative_evidence_ids',set()).add(derivative.evidence_id)
            exports[target]['evidence_ids'].update(evidence[derivative.evidence_id]['evidence_ids'])
            evidence[derivative.evidence_id]['report_ids'].update(exports[target]['report_ids'])
    for proposal in models.CyclePreparation.objects.filter(workspace_id=wid,kind='carry_forward').iterator():
        for item in proposal.payload.get('preview',{}).get('items',[]):
            eid=item.get('source',{}).get('id') if item.get('kind')=='evidence' else None
            if eid in evidence:
                evidence[eid].setdefault('cycle_preparations',[]).append(dict(id=str(proposal.pk),revision=proposal.revision,status=proposal.status,sha256=proposal.sha256))
    for sub in models.AuditorResubmission.objects.filter(artifact__engagement__handoff__report__workspace_id=wid).select_related("artifact__engagement"):
        if sub.evidence_id in evidence:
            evidence[sub.evidence_id]["report_ids"].add(str(sub.artifact.engagement.handoff.report_id))
            evidence[sub.evidence_id].setdefault("auditor_resubmissions",[]).append(dict(id=str(sub.pk),sha256=sub.sha256))
    for task in models.AuditorTask.objects.filter(workspace_id=wid).prefetch_related('events'):
        refs=list(task.submission.get('evidence',[]))
        for event in task.events.all(): refs.extend(event.data.get('submission',{}).get('evidence',[]))
        for ref in refs:
            if ref['evidence_id'] in evidence:
                node=evidence[ref['evidence_id']]
                node['tasks']['auditor:'+str(task.pk)]=task.revision
                if task.source.get('report_id'): node['report_ids'].add(task.source['report_id'])
    for item in models.EvidenceIntakeItem.objects.filter(intake__workspace_id=wid, evidence_id__in=evidence).order_by("pk"):
        evidence[item.evidence_id].setdefault("intake_references", []).append(dict(intake_id=str(item.intake_id),
            item_id=str(item.pk), revision=item.revision, observation_hash=item.observation_hash))
    # Returned originals may also be copied into newer audit packs and workspace exports.
    for report in models.ComplianceReport.objects.filter(workspace_id=wid).iterator(chunk_size=1):
        refs={r['id'] for record in report.snapshot.get('record_coverage',{}).get('auditor_records',[]) for r in record['files']}
        if not refs: continue
        for target in refs:
            if target in exports: exports[target]['report_ids'].add(str(report.pk))
        for node in exports.values():
            if node['kind']=='audit_pack' and str(report.pk) in node['report_ids']: node['returned_ids']=refs
    for pack in models.WorkspaceExport.objects.filter(workspace_id=wid):
        if str(pack.pk) in exports: exports[str(pack.pk)]['returned_ids']=set(pack.inventory.get('included_auditor_deliverable_ids',[]))
    # Associations are disclosed and fingerprinted; they are not implicit legal holds.
    for link in models.AuditCycleLink.objects.filter(cycle__workspace_id=wid).select_related("cycle").order_by("pk"):
        ref = dict(cycle_id=str(link.cycle_id), link_id=str(link.pk), revision=link.cycle.revision,
            state=link.cycle.state, active=link.revoked_at is None)
        if link.evidence_id in evidence:
            evidence[link.evidence_id].setdefault("audit_cycles", []).append(ref)
        if link.report_id:
            for node in exports.values():
                if str(link.report_id) in node["report_ids"]:
                    node.setdefault("audit_cycles", []).append(ref)
    return evidence, exports, report_evidence


def age_info(created, days):
    try:
        stamp = datetime.fromisoformat(created.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=dt_timezone.utc)  # SQLite's original NOW timestamp is UTC.
        day = stamp.astimezone(timezone.get_current_timezone()).date()
    except (ValueError, AttributeError):
        return None, None
    return day.isoformat(), (day+timedelta(days=days)).isoformat() if days else None


def blockers(node, policy, active_holds, report_evidence, allow_marked=False):
    result = []
    if not policy["enabled"]:
        result.append("policy_disabled")
    days = policy["evidence_days" if node["kind"] in ("evidence","auditor_deliverable") else "export_days"]
    created, eligible_on = age_info(node["created"], days)
    if days is None:
        result.append("no_retention_period")
    if created is None:
        result.append("unverifiable_age")
    elif eligible_on and timezone.localdate().isoformat() < eligible_on:
        result.append("minimum_retention_not_elapsed")
    if node["state"] == "purged":
        result.append("already_purged")
    if node["state"] == "purging" and not allow_marked:
        result.append("purge_in_progress")
    if node["storage_state"] == "held":
        result.append("security_hold")
    hold_ids = []
    for hold in active_holds:
        applies = (hold.scope == "workspace" or hold.scope == "assessment" and hold.target_id in node["case_ids"]
            or bool(set(hold.preserved_evidence_ids) & node["evidence_ids"])
            or hold.scope == "evidence" and hold.target_id in node["evidence_ids"]
            or hold.scope == "report" and (hold.target_id in node["report_ids"]
                or bool(node["evidence_ids"] & report_evidence.get(hold.target_id, set()))))
        if applies:
            hold_ids.append(str(hold.pk))
    if hold_ids:
        result.append("legal_hold")
    return result, sorted(hold_ids), created, eligible_on


def selection(body):
    output = {}
    for key in ("evidence_ids", "export_ids"):
        raw = body.get(key, [])
        if (not isinstance(raw, list) or len(raw)>100 or any(not isinstance(i,str) or not i or len(i)>100 for i in raw)
                or len(set(raw)) != len(raw)):
            raise Invalid("Use unique evidence_ids/export_ids lists of up to 100 string IDs.")
        output[key] = sorted(raw)
    if not any(output.values()) or sum(map(len, output.values())) > 100:
        raise Invalid("Select between 1 and 100 resources.")
    return output


def manifest(wid, selected):
    evidence, exports, report_evidence = graph(wid)
    if set(selected["evidence_ids"])-evidence.keys() or set(selected["export_ids"])-exports.keys():
        raise service.Missing("A selected resource is outside this workspace or unavailable.")
    expanded=set(selected["evidence_ids"])
    for selected_export in selected['export_ids']:
        expanded.update(exports[selected_export].get('derivative_evidence_ids',set()))
    for eid in list(expanded):
        expanded.update(evidence[eid]["evidence_ids"])
    selected=dict(selected,evidence_ids=sorted(expanded))
    export_ids = set(selected["export_ids"])
    for pid, node in exports.items():
        if node["state"] != "purged" and node["evidence_ids"] & set(selected["evidence_ids"]):
            export_ids.add(pid)
    selected_returns={p for p in export_ids if exports[p]['kind']=='auditor_deliverable'}
    for pid,node in exports.items():
        if node['state']!='purged' and node.get('returned_ids',set()) & selected_returns: export_ids.add(pid)
    # A workspace ZIP can contain cached audit-pack ZIPs, including packs with no evidence.
    for pack in models.WorkspaceExport.objects.filter(workspace_id=wid).exclude(content_status__in=("not_generated", "purged")):
        if (set(pack.inventory.get("included_audit_pack_ids", [])) | set(pack.inventory.get("included_analyst_artifact_ids", []))) & export_ids:
            export_ids.add(str(pack.pk))
    if len(export_ids)+len(selected["evidence_ids"]) > 500:
        raise Invalid("Dependency closure exceeds 500 content items. Select a smaller scope.")
    active_holds = list(models.LegalHold.objects.filter(workspace_id=wid, holdrelease__isnull=True))
    policy = policy_data(latest_policy(wid))
    targets = []
    for node in [exports[p] for p in sorted(export_ids)] + [evidence[e] for e in selected["evidence_ids"]]:
        reasons, hold_ids, created, eligible_on = blockers(node, policy, active_holds, report_evidence)
        refs = dict(assessment_ids=sorted(node["case_ids"]), run_ids=sorted(node["run_ids"]),
            report_ids=sorted(node["report_ids"]), evidence_ids=sorted(node["evidence_ids"]),
            confirmed_fact_revisions=node["fact_references"], task_revisions=dict(sorted(node["tasks"].items())))
        if node.get("requirement_links"): refs["requirement_links"]=node["requirement_links"]
        if node.get("audit_cycles"): refs["audit_cycles"]=node["audit_cycles"]
        if node.get("intake_references"): refs["intake_references"]=node["intake_references"]
        if node.get("auditor_resubmissions"): refs["auditor_resubmissions"]=node["auditor_resubmissions"]
        if node.get('cycle_preparations'): refs['cycle_preparations']=node['cycle_preparations']
        if node.get('returned_ids'): refs['returned_document_ids']=sorted(node['returned_ids'])
        if node.get("requirement_reviews"): refs["requirement_reviews"]=node["requirement_reviews"]
        if node.get("document_inputs"): refs["document_inputs"]=node["document_inputs"]
        if node.get("document_drafts"): refs["document_drafts"]=node["document_drafts"]
        if node.get("processing_register_assessments"): refs["processing_register_assessments"]=node["processing_register_assessments"]
        targets.append(dict(kind=node["kind"], target_id=node["target_id"], blob_id=node["blob_id"],
            sha256=node["sha256"], size=node["size"], filename=node["filename"], state=node["state"],
            storage_state=node["storage_state"], created_on=created, eligible_on=eligible_on,
            blockers=reasons, legal_hold_ids=hold_ids, extracted_rows_to_delete=node["extracted_rows"], references=refs))
    active_jobs = []
    eids = set(selected["evidence_ids"])
    report_ids = set().union(*(exports[p]["report_ids"] for p in export_ids))
    for eid in eids:
        report_ids.update(evidence[eid]["report_ids"])
    for job in models.BackgroundJob.objects.filter(workspace_id=wid, status__in=jobs.ACTIVE).exclude(kind="purge_content"):
        payload = job.payload
        if (job.kind == "workspace_export" or str(job.evidence_id) in eids or payload.get("evidence_id") in eids
                or bool(set(payload.get("evidence_versions", [])) & eids) or payload.get("report_id") in report_ids
                or job.kind=="ai_analyst" and models.AnalystArtifact.objects.filter(run_id=payload.get("analyst_id"),pk__in=export_ids).exists()):
            active_jobs.append(str(job.pk))
    return dict(schema="deletion-preview/1", policy=policy, as_of_date=timezone.localdate().isoformat(), selection=selected,
        eligible=all(not t["blockers"] for t in targets), targets=targets, jobs_to_cancel=sorted(active_jobs),
        effects=dict(original_payloads="delete", legacy_binary_copies="clear", extracted_rows="delete for selected evidence",
            dependent_cached_exports="delete", confirmed_facts="retain", assessment_snapshots="retain",
            report_json="retain", remediation_history="retain", document_inputs_and_drafts="retain approved statements, rendered copies and review history",
            regulatory_library="retain", backups="not purged by this operation"))


def preview_for(request, pid):
    row = manager(request)
    preview = models.DeletionPreview.objects.filter(pk=pid, workspace=row.workspace).first()
    if not preview:
        raise service.Missing("Deletion preview unavailable")
    return row, preview


def preview_data(preview):
    return dict(id=str(preview.pk), snapshot=preview.snapshot, snapshot_sha256=preview.snapshot_sha256,
        created_by=preview.created_by, created_at=preview.created_at, expires_at=preview.expires_at, reason=preview.reason)


@api("POST")
def preview_create(request):
    row = manager(request)
    body = document(request)
    if set(body)-{"evidence_ids", "export_ids", "reason"}:
        raise Invalid("Send evidence_ids, export_ids and reason.")
    selected = selection(body)
    snapshot = manifest(row.workspace_id, selected)
    preview = models.DeletionPreview.objects.create(workspace=row.workspace, selection=selected, snapshot=snapshot,
        snapshot_sha256=service.digest(reporting.encoded(snapshot)), expires_at=timezone.now()+timedelta(hours=24),
        created_by=request.principal["actor"], reason=string(body.get("reason"), "deletion reason", 4000))
    audit(row.workspace_id, request.principal["actor"], "deletion_preview_created", "deletion-previews/"+str(preview.pk))
    return preview_data(preview)


@api("GET")
def preview_detail(request, pid):
    _, preview = preview_for(request, pid)
    return preview_data(preview)


def intact(preview):
    if service.digest(reporting.encoded(preview.snapshot)) != preview.snapshot_sha256:
        raise service.Conflict("Deletion preview integrity check failed")


@api("POST")
def enqueue_purge(request, pid):
    row, preview = preview_for(request, pid)
    body = document(request)
    if set(body) != {"preview_sha256", "acknowledge_scope"} or body["preview_sha256"] != preview.snapshot_sha256:
        raise service.Conflict("Review and submit the exact preview_sha256 and acknowledge_scope.")
    if body["acknowledge_scope"] is not True:
        raise Invalid("acknowledge_scope must be true after reviewing deleted and retained content.")
    intact(preview)
    payload = dict(preview_id=str(preview.pk), preview_sha256=preview.snapshot_sha256)
    signature = service.digest(reporting.encoded(dict(kind="purge_content", **payload)))
    key, previous = jobs.replay(request, row, signature)
    if previous:
        return jobs.response(previous)
    existing = models.PurgeExecution.objects.filter(preview=preview).first()
    if not existing:
        if preview.expires_at <= timezone.now() or not preview.snapshot["eligible"]:
            raise service.Conflict("Preview is expired or blocked; create and review a new preview.")
        if manifest(row.workspace_id, preview.selection) != preview.snapshot:
            raise service.Conflict("Deletion dependencies, policy or holds changed. Create a new preview.")
    response = jobs.enqueue(request, row, "purge_content", payload, signature, key)
    job = models.BackgroundJob.objects.get(workspace=row.workspace, kind="purge_content", fingerprint=service.digest(service.canonical(payload).encode()))
    models.PurgeExecution.objects.get_or_create(preview=preview, defaults=dict(job=job))
    return response


@api("GET")
def receipt(request, pid):
    _, preview = preview_for(request, pid)
    execution = models.PurgeExecution.objects.filter(preview=preview).first()
    if not execution:
        raise service.Missing("No purge has been queued for this preview")
    return receipt_data(execution)


def receipt_data(execution):
    return dict(id=str(execution.pk), preview_id=str(execution.preview_id), job_id=str(execution.job_id),
        started_at=execution.started_at, completed_at=execution.completed_at,
        items=list(execution.items.order_by("kind", "target_id").values("kind", "target_id", "sha256", "status", "file_was_present", "completed_at")),
        receipt_url=f"/v1/retention/previews/{execution.preview_id}/purge")


def live(job):
    current = models.BackgroundJob.objects.select_related("execution_user").get(pk=job.pk)
    if current.status != "running" or current.lease_token != job.lease_token or current.lease_until <= timezone.now():
        raise jobs.LostLease()
    principal = jobs.principal(current)
    if workspaces.member(current.execution_user, current.workspace_id).role not in ("owner", "admin"):
        raise PermissionError("Owner or administrator required for purge execution")
    return current, principal


def record_for(kind, target, wid):
    if kind == "evidence":
        row = models.Evidence.objects.select_related("blob", "case").filter(pk=target, case__workspace=str(wid)).first()
    elif kind == "auditor_deliverable":
        row = models.AuditorDeliverable.objects.select_related("blob").filter(pk=target,engagement__handoff__report__workspace_id=wid).first()
    elif kind == "workspace_export":
        row = models.WorkspaceExport.objects.select_related("blob").filter(pk=target, workspace_id=wid).first()
    elif kind == "analyst_artifact":
        row = models.AnalystArtifact.objects.select_related("blob","run").filter(pk=target,run__workspace_id=wid).first()
    else:
        row = models.AuditPack.objects.select_related("blob", "report").filter(pk=target, report__workspace_id=wid).first()
    if not row:
        raise service.Conflict("Purge target unavailable")
    return row


@transaction.atomic
def begin(job):
    current, principal = live(job)
    execution = models.PurgeExecution.objects.select_related("preview").get(job=current)
    preview = execution.preview
    intact(preview)
    if preview.snapshot_sha256 != current.payload["preview_sha256"]:
        raise jobs.JobFailure("stale_preview")
    if execution.started_at:
        return execution
    if preview.expires_at <= timezone.now():
        raise jobs.JobFailure("preview_expired")
    if not preview.snapshot["eligible"] or manifest(current.workspace_id, preview.selection) != preview.snapshot:
        raise jobs.JobFailure("stale_preview")
    now = timezone.now()
    from . import recovery_journal
    recovery_journal.record("purge_intent", dict(workspace_id=str(current.workspace_id),
        targets=[dict(kind=t["kind"], target_id=t["target_id"], blob_id=t["blob_id"], sha256=t["sha256"],
            workspace_id=str(current.workspace_id)) for t in preview.snapshot["targets"]]))
    for target in preview.snapshot["targets"]:
        row = record_for(target["kind"], target["target_id"], current.workspace_id)
        if (str(row.blob_id) if row.blob_id else None) != target["blob_id"]:
            raise jobs.JobFailure("stale_preview")
        models.PurgeItem.objects.create(execution=execution, kind=target["kind"], target_id=target["target_id"],
            blob=row.blob, sha256=target["sha256"])
        if target["kind"] == "evidence":
            row.status = "purging"
            row.save(update_fields=["status"])
        else:
            row.content_status = "purging"
            row.save(update_fields=["content_status"])
        if row.blob_id:
            row.blob.state, row.blob.scan_token = "purging", None
            row.blob.scan_revision += 1
            row.blob.save(update_fields=["state", "scan_token", "scan_revision"])
    for jid in preview.snapshot["jobs_to_cancel"]:
        other = models.BackgroundJob.objects.get(pk=jid, workspace_id=current.workspace_id)
        if other.status in jobs.ACTIVE:
            other.attempt_history.filter(outcome="running").update(outcome="cancelled", error_code="content_purged", finished_at=now)
            other.status, other.error_code, other.retryable, other.finished_at = "cancelled", "content_purged", False, now
            other.lease_token = other.lease_until = None
            other.save()
    if current.lease_until <= timezone.now():
        raise jobs.LostLease()
    execution.started_at = now
    execution.save(update_fields=["started_at"])
    audit(current.workspace_id, principal["actor"], "purge_marked", "purges/"+str(execution.pk))
    return execution


@transaction.atomic
def delete_item(job, item_id):
    current, principal = live(job)
    item = models.PurgeItem.objects.select_related("execution__preview", "blob").get(pk=item_id, execution__job=current)
    if item.status == "complete":
        return
    evidence, exports, report_evidence = graph(current.workspace_id)
    node = (evidence if item.kind == "evidence" else exports).get(item.target_id)
    if not node:
        raise jobs.JobFailure("purge_target_unavailable")
    reasons, _, _, _ = blockers(node, policy_data(latest_policy(current.workspace_id)),
        list(models.LegalHold.objects.filter(workspace_id=current.workspace_id, holdrelease__isnull=True)), report_evidence, allow_marked=True)
    if reasons:
        raise jobs.JobFailure("purge_blocked", retryable=True, auto_retry=False)
    row = record_for(item.kind, item.target_id, current.workspace_id)
    expected = row.digest if item.kind == "evidence" else row.sha256
    if expected != item.sha256 or row.blob_id != item.blob_id:
        raise jobs.JobFailure("purge_integrity", retryable=True, auto_retry=False)
    if current.lease_until <= timezone.now():
        raise jobs.LostLease()
    present = False
    if item.blob_id:
        if item.blob.workspace != str(current.workspace_id) or item.blob.state != "purging" or item.blob.sha256 != item.sha256:
            raise jobs.JobFailure("purge_integrity", retryable=True, auto_retry=False)
        try:
            def before_delete():
                if current.lease_until <= timezone.now():
                    raise jobs.LostLease()
                from . import recovery_journal
                recovery_journal.record("purge_deleted", recovery_journal.target(item.kind, row, current.workspace_id))
            present = private_storage.remove(item.blob, str(current.workspace_id), before_delete=before_delete)
        except OSError as exc:
            raise jobs.JobFailure("purge_storage_unavailable", retryable=True) from exc
        except service.Conflict as exc:
            raise jobs.JobFailure("purge_integrity", retryable=True, auto_retry=False) from exc
    now = timezone.now()
    if not present:
        from . import recovery_journal
        recovery_journal.record("purge_deleted", recovery_journal.target(item.kind, row, current.workspace_id))
    if item.kind == "evidence":
        row.original, row.status, row.purged_at = b"", "purged", now
        row.save(update_fields=["original", "status", "purged_at"])
        models.Exhibit.objects.filter(version_id=row.pk).delete()
    elif item.kind in ("workspace_export","analyst_artifact","auditor_deliverable"):
        row.content_status, row.purged_at = "purged", now
        row.save(update_fields=["content_status", "purged_at"])
    else:
        row.archive, row.content_status, row.purged_at = b"", "purged", now
        row.save(update_fields=["archive", "content_status", "purged_at"])
    if item.blob_id:
        item.blob.state, item.blob.purged_at = "purged", now
        item.blob.save(update_fields=["state", "purged_at"])
    item.status, item.file_was_present, item.completed_at = "complete", present, now
    item.save(update_fields=["status", "file_was_present", "completed_at"])
    audit(current.workspace_id, principal["actor"], "content_purged", "purges/"+str(item.execution_id)+"/"+item.target_id)
    # Do not roll back this journal if the lease expires after irreversible unlink.


def execute(job):
    execution = begin(job)
    for item_id in execution.items.order_by("kind", "target_id").values_list("pk", flat=True):
        delete_item(job, item_id)
    with transaction.atomic():
        live(job)
        execution.refresh_from_db()
        if not execution.items.exclude(status="complete").exists() and not execution.completed_at:
            execution.completed_at = timezone.now()
            execution.save(update_fields=["completed_at"])
    return dict(execution_id=str(execution.pk), receipt_url=f"/v1/retention/previews/{execution.preview_id}/purge",
        purged_items=execution.items.filter(status="complete").count())
