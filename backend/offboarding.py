from django.db.models import Q
"""Owner-controlled workspace shutdown and private, bounded customer-data exports."""
import io
import json
import zipfile

from django.db import transaction
from django.db.models import F, Max, Q
from django.http import HttpResponse
from django.utils import timezone

from . import jobs, models, private_storage, reporting, retention, service, workspaces
from .accounts import account_api
from .evidence import Invalid, string
from .views import document

MAX_BYTES = 100 * 1024 * 1024
MAX_ROWS = 20000


def owner(request, wid):
    row = workspaces.member(request.user, wid)
    if row.role != "owner":
        raise PermissionError("Workspace owner required for offboarding and workspace exports.")
    request.principal = dict(workspace=str(wid), actor="user:"+str(request.user.pk), role="reviewer")
    return row


def revision(workspace, body, expected):
    if workspace.state != expected:
        raise service.Conflict("Workspace must be "+expected+" for this transition.")
    if type(body.get("base_revision")) is not int or body["base_revision"] != workspace.lifecycle_revision:
        raise service.Conflict("Workspace lifecycle changed; refresh base_revision.")
    return string(body.get("reason"), "transition reason", 4000)


def transition(workspace, state, actor, reason, effects):
    previous = workspace.state
    workspace.state = state
    workspace.lifecycle_revision += 1
    if state == "closing":
        workspace.closing_at = timezone.now()
    if state == "closed":
        workspace.closed_at = timezone.now()
    workspace.save(update_fields=["state", "lifecycle_revision", "closing_at", "closed_at"])
    models.WorkspaceLifecycleEvent.objects.create(workspace=workspace, revision=workspace.lifecycle_revision,
        previous_state=previous, state=state, actor=actor, reason=reason, effects=effects)
    from . import recovery_journal
    recovery_journal.record("workspace_state", dict(**recovery_journal.workspace_payload(workspace),
        previous_state=previous, actor=actor, reason=reason, effects=effects))
    retention.audit(workspace.pk, actor, "workspace_"+state, "offboarding")


def shutdown(workspace):
    """Called in the transition transaction; late workers cannot publish with revoked leases."""
    now = timezone.now()
    pending = models.BackgroundJob.objects.filter(workspace=workspace, status__in=jobs.ACTIVE)
    purge_ids = list(pending.filter(kind="purge_content").values_list("pk", flat=True))
    models.JobAttempt.objects.filter(job__in=pending, outcome="running").update(
        outcome="cancelled", error_code="workspace_shutdown", finished_at=now)
    evidence_ids = list(pending.exclude(evidence=None).values_list("evidence_id", flat=True))
    models.Evidence.objects.filter(pk__in=evidence_ids).exclude(status__in=service.PROCESSED | {"purging", "purged"}).update(
        status="processing_cancelled", issue="Workspace shutdown")
    counts = dict(jobs_cancelled=pending.update(status="cancelled", error_code="workspace_shutdown", retryable=False,
        lease_token=None, lease_until=None, finished_at=now, updated_at=now))
    # A purge may have committed deletion intent before shutdown. Keep manual recovery possible.
    models.BackgroundJob.objects.filter(pk__in=purge_ids).update(retryable=True)
    counts["emails_cancelled"] = models.NotificationEmail.objects.filter(notification__workspace=workspace,
        status__in=("pending", "failed")).update(status="cancelled", last_error="workspace_shutdown", updated_at=now)
    counts["invitations_revoked"] = models.WorkspaceInvitation.objects.filter(workspace=workspace,
        accepted_at=None, revoked_at=None).update(revoked_at=now)
    counts["download_grants_revoked"] = models.ReportDownloadGrant.objects.filter(report__workspace=workspace,
        revoked_at=None).update(revoked_at=now)
    counts["legacy_tokens_revoked"] = 0  # Historical response field; token credentials no longer exist.
    from .access_grants import revoke_workspace
    counts["access_grants_revoked"]=revoke_workspace(workspace)
    return counts


def status_data(workspace):
    return dict(workspace_id=str(workspace.pk), state=workspace.state, base_revision=workspace.lifecycle_revision,
        closing_at=workspace.closing_at, closed_at=workspace.closed_at,
        active_legal_holds=models.LegalHold.objects.filter(workspace=workspace, holdrelease__isnull=True).count(),
        active_jobs=models.BackgroundJob.objects.filter(workspace=workspace, status__in=jobs.ACTIVE).count(),
        retention_policy=retention.policy_data(retention.latest_policy(workspace.pk)),
        cleanup=dict(automatic=False, previews_url="/v1/retention/previews", holds_url="/v1/retention/holds",
            note="Closure preserves records. Cleanup requires a reviewed, eligible retention preview and purge job."),
        history=list(workspace.lifecycle_events.order_by("revision").values(
            "revision", "previous_state", "state", "reason", "actor", "effects", "created_at")))


@account_api("GET")
def status(request, wid):
    return status_data(owner(request, wid).workspace)


@account_api("POST")
def start(request, wid):
    row = owner(request, wid)
    body = document(request)
    if set(body) != {"base_revision", "reason"}:
        raise Invalid("Send base_revision and reason.")
    reason = revision(row.workspace, body, "active")
    effects = shutdown(row.workspace)
    transition(row.workspace, "closing", request.principal["actor"], reason, effects)
    return status_data(row.workspace)


@account_api("POST")
def cancel(request, wid):
    row = owner(request, wid)
    body = document(request)
    if set(body) != {"base_revision", "reason"}:
        raise Invalid("Send base_revision and reason.")
    reason = revision(row.workspace, body, "closing")
    transition(row.workspace, "active", request.principal["actor"], reason,
        dict(restored_jobs=False, restored_invitations=False, restored_grants=False))
    return status_data(row.workspace)


def export_data(row):
    return dict(id=str(row.pk), job_id=str(row.job_id), lifecycle_revision=row.lifecycle_revision,
        source_fingerprint=row.source_fingerprint, allow_omissions=row.allow_omissions,
        inventory=row.inventory, manifest=row.manifest, sha256=row.sha256 or None, size=row.size,
        content_status=row.content_status, created_at=row.created_at, ready_at=row.ready_at, purged_at=row.purged_at,
        download_url=f"/v1/workspaces/{row.workspace_id}/offboarding/exports/{row.pk}/download")


def scoped_rows(wid, cutoff, security_cutoff, delegated_cutoff):
    """Explicit tenant query catalogue. Never serialize passwords, sessions or token hashes."""
    m = models
    w = str(wid)
    org = m.Organisation.objects.filter(workspace=w)
    cases = m.Assessment.objects.filter(workspace=w)
    evidence = m.Evidence.objects.filter(case__in=cases)
    reports = m.ComplianceReport.objects.filter(workspace_id=wid)
    tasks = m.RemediationTask.objects.filter(source_run__case__in=cases)
    ordinary_jobs = m.BackgroundJob.objects.filter(workspace_id=wid).exclude(kind="workspace_export")
    plans = m.CompliancePlan.objects.filter(organisation__in=org)
    blobs = m.PrivateBlob.objects.filter(workspace=w).exclude(purpose="workspace_export")
    released = [v.pk for v in evidence.select_related("blob", "case").defer("original") if private_storage.released(v)]
    return {
        "workspace": m.Workspace.objects.filter(pk=wid),
        "posture_assets": m.PostureAsset.objects.filter(workspace_id=wid),
        "regulatory_impact_reviews":m.RegulatoryImpactReview.objects.filter(watch__workspace_id=wid),
        "company_workflow_setup":m.CompanyWorkflowSetup.objects.filter(workspace_id=wid),
        "business_risk_records":m.BusinessRiskRecord.objects.filter(workspace_id=wid),
        "workflow_action_tasks":m.WorkflowActionTask.objects.filter(workspace_id=wid),
        "provider_connections":m.ProviderConnection.objects.filter(workspace_id=wid),
        "provider_collection_runs":m.ProviderCollectionRun.objects.filter(connection__workspace_id=wid),
        "external_posture_runs":m.ExternalPostureRun.objects.filter(asset__workspace_id=wid),
        "cycle_preparations":m.CyclePreparation.objects.filter(workspace_id=wid),
        "cycle_preparation_events":m.CyclePreparationEvent.objects.filter(preparation__workspace_id=wid),
        "audit_cycles": m.AuditCycle.objects.filter(workspace_id=wid),
        "audit_cycle_links": m.AuditCycleLink.objects.filter(cycle__workspace_id=wid),
        "audit_cycle_events": m.AuditCycleEvent.objects.filter(cycle__workspace_id=wid),
        "content_risk_observations":m.ContentRiskObservation.objects.filter(Q(evidence__case__workspace=wid)|Q(deliverable__engagement__handoff__report__workspace_id=wid)),
        "content_risk_decisions":m.ContentRiskDecision.objects.filter(Q(observation__evidence__case__workspace=wid)|Q(observation__deliverable__engagement__handoff__report__workspace_id=wid)),
        "redacted_derivatives":m.RedactedDerivative.objects.filter(evidence__case__workspace=wid),
        "dpco_email_invitations":m.DPCOEmailInvitation.objects.filter(report__workspace_id=wid),
        "dpco_email_deliveries":m.DPCOEmailDelivery.objects.filter(invitation__report__workspace_id=wid),
        "dpco_email_invitation_events":m.DPCOEmailInvitationEvent.objects.filter(invitation__report__workspace_id=wid),
        "auditor_engagements":m.AuditorEngagement.objects.filter(handoff__report__workspace_id=wid),
        "auditor_artifacts":m.AuditorArtifact.objects.filter(engagement__handoff__report__workspace_id=wid),
        "auditor_resubmissions":m.AuditorResubmission.objects.filter(artifact__engagement__handoff__report__workspace_id=wid),
        "auditor_events":m.AuditorEvent.objects.filter(engagement__handoff__report__workspace_id=wid),
        "auditor_deliverables":m.AuditorDeliverable.objects.filter(engagement__handoff__report__workspace_id=wid),
        "auditor_deliverable_reviews":m.AuditorDeliverableReview.objects.filter(deliverable__engagement__handoff__report__workspace_id=wid),
        "auditor_filing_assertions":m.AuditorFilingAssertion.objects.filter(deliverable__engagement__handoff__report__workspace_id=wid),
        "auditor_return_manifests":m.AuditorReturnManifest.objects.filter(engagement__handoff__report__workspace_id=wid),
        "auditor_recommendations":m.AuditorRecommendation.objects.filter(engagement__handoff__report__workspace_id=wid),
        "auditor_tasks":m.AuditorTask.objects.filter(workspace_id=wid),
        "auditor_task_events":m.AuditorTaskEvent.objects.filter(task__workspace_id=wid),
        "memberships": m.Membership.objects.filter(workspace_id=wid),
        "invitations": m.WorkspaceInvitation.objects.filter(workspace_id=wid),
        "organisations": org, "company_profiles": m.CompanyProfile.objects.filter(organisation__in=org),
        "licence_records": m.LicenceRecord.objects.filter(organisation__in=org),
        "licence_versions": m.LicenceVersion.objects.filter(licence__organisation__in=org),
        "company_verifications": m.VerificationDecision.objects.filter(profile__organisation__in=org),
        "licence_verifications": m.VerificationDecision.objects.filter(licence_version__licence__organisation__in=org),
        "plans": plans, "plan_revisions": m.PlanRevision.objects.filter(plan__in=plans),
        "planned_controls": m.PlannedControl.objects.filter(plan__in=plans),
        "planned_control_revisions": m.PlannedControlRevision.objects.filter(item__plan__in=plans),
        "applicability_decisions": m.ApplicabilityDecision.objects.filter(plan_revision__plan__in=plans),
        "assessments": cases, "evidence": evidence,
        "requirements":m.WorkspaceRequirement.objects.filter(workspace_id=wid),
        "requirement_evidence_links":m.RequirementEvidenceLink.objects.filter(requirement__workspace_id=wid),
        "requirement_reviews":m.RequirementReview.objects.filter(requirement__workspace_id=wid),
        "requirement_history":m.RequirementEvent.objects.filter(requirement__workspace_id=wid),
        "requirement_lifecycle_decisions":m.RequirementLifecycleDecision.objects.filter(requirement__workspace_id=wid),
        "document_inputs":m.DocumentInput.objects.filter(workspace_id=wid),
        "operational_records":m.OperationalRecord.objects.filter(workspace_id=wid),
        "operational_record_versions":m.OperationalRecordVersion.objects.filter(record__workspace_id=wid),
        "operational_record_history":m.OperationalRecordEvent.objects.filter(record__workspace_id=wid),
        "evidence_catalogue":m.EvidenceCatalogueEntry.objects.filter(evidence__case__workspace=w),
        "evidence_classification_history":m.EvidenceCatalogueRevision.objects.filter(entry__evidence__case__workspace=w),
        "regulatory_watches":m.RegulatoryWatch.objects.filter(workspace_id=wid),
        "regulatory_observations":m.RegulatoryObservation.objects.filter(watch__workspace_id=wid),
        "analyst_runs":m.AnalystRun.objects.filter(workspace_id=wid),
        "analyst_artifacts":m.AnalystArtifact.objects.filter(run__workspace_id=wid),
        "analyst_reviews":m.AnalystReview.objects.filter(run__workspace_id=wid),
        "collector_bundles":m.CollectorBundle.objects.filter(workspace_id=wid),
        "collector_members":m.CollectorMember.objects.filter(bundle__workspace_id=wid),
        "evidence_intakes":m.EvidenceIntake.objects.filter(workspace_id=wid),
        "evidence_extractions":m.EvidenceExtraction.objects.filter(evidence__case__workspace=w),
        "evidence_intake_items":m.EvidenceIntakeItem.objects.filter(intake__workspace_id=wid),
        "evidence_intake_events":m.EvidenceIntakeEvent.objects.filter(intake__workspace_id=wid),
        "evidence_intake_reviews":m.EvidenceIntakeReview.objects.filter(item__intake__workspace_id=wid),
        "document_input_versions":m.DocumentInputVersion.objects.filter(record__workspace_id=wid),
        "workspace_documents":m.WorkspaceDocument.objects.filter(workspace_id=wid),
        "workspace_document_versions":m.WorkspaceDocumentVersion.objects.filter(document__workspace_id=wid),
        "document_templates":m.DocumentTemplate.objects.filter(workspacedocumentversion__document__workspace_id=wid).distinct(),
        "document_reviews":m.DocumentReview.objects.filter(Q(inputs__record__workspace_id=wid)|Q(draft__document__workspace_id=wid)|Q(template__workspacedocumentversion__document__workspace_id=wid)).distinct(),
        "library_publications":m.LibraryPublication.objects.filter(assessment__in=cases).distinct(),
        "library_publication_history":m.LibraryPublicationEvent.objects.filter(publication__assessment__in=cases).distinct(),
        "extracted_evidence": m.Exhibit.objects.filter(version_id__in=released),
        "confirmations": m.Confirmation.objects.filter(case__in=cases), "runs": m.Run.objects.filter(case__in=cases),
        "run_decisions": m.Decision.objects.filter(run__case__in=cases), "remediation_tasks": tasks,
        "fix_submissions": m.FixSubmission.objects.filter(task__in=tasks),
        "retests": m.RemediationRetest.objects.filter(submission__task__in=tasks),
        "fix_reviews": m.FixReview.objects.filter(submission__task__in=tasks),
        "remediation_events": m.RemediationEvent.objects.filter(task__in=tasks),
        "reports": reports, "report_decisions": m.ReportDecision.objects.filter(report__in=reports),
        'audit_signatures':m.AuditSignature.objects.filter(report__in=reports),
        'signature_revocations':m.AuditSignatureRevocation.objects.filter(signature__report__in=reports),
        'signing_public_keys':m.SigningKey.objects.filter(auditsignature__report__in=reports).distinct(),
        'dpco_handoffs':m.DPCOHandoff.objects.filter(report__in=reports),
        'signing_invitation_deliveries':m.SigningInvitationEmail.objects.filter(handoff__report__in=reports),
        "report_withdrawals": m.ReportWithdrawal.objects.filter(report__in=reports),
        "audit_packs": m.AuditPack.objects.filter(report__in=reports),
        "download_grants": m.ReportDownloadGrant.objects.filter(report__in=reports),
        "notification_preferences": m.NotificationPreference.objects.filter(workspace_id=wid),
        "notifications": m.Notification.objects.filter(workspace_id=wid),
        "notification_deliveries": m.NotificationEmail.objects.filter(notification__workspace_id=wid),
        "jobs": ordinary_jobs, "job_attempts": m.JobAttempt.objects.filter(job__in=ordinary_jobs),
        "private_blob_metadata": blobs, "historical_document_checks": m.BlobScan.objects.filter(blob__in=blobs),
        "retention_policies": m.RetentionPolicyRevision.objects.filter(workspace_id=wid),
        "legal_holds": m.LegalHold.objects.filter(workspace_id=wid),
        "hold_releases": m.HoldRelease.objects.filter(hold__workspace_id=wid),
        "deletion_previews": m.DeletionPreview.objects.filter(workspace_id=wid),
        "purge_executions": m.PurgeExecution.objects.filter(preview__workspace_id=wid),
        "purge_items": m.PurgeItem.objects.filter(execution__preview__workspace_id=wid),
        "lifecycle_history": m.WorkspaceLifecycleEvent.objects.filter(workspace_id=wid),
        "audit_events": m.AccessEvent.objects.filter(workspace=w, pk__lte=cutoff),
        "workspace_security_history": m.SecurityAuditEvent.objects.filter(workspace_id=wid,pk__lte=security_cutoff),
        "access_grants": m.AccessGrant.objects.filter(workspace_id=wid),
        "access_grant_history": m.AccessGrantEvent.objects.filter(grant__workspace_id=wid),
        "delegated_access_history": m.DelegatedAccessEvent.objects.filter(grant__workspace_id=wid,pk__lte=delegated_cutoff),
    }


def collect(wid, cutoff, captured_at, security_cutoff=0, delegated_cutoff=0):
    tables, total, byte_count = {}, 0, 0
    forbidden = {"object_key", "scan_token", "lease_token", "digest"}
    for name, qs in scoped_rows(wid, cutoff, security_cutoff, delegated_cutoff).items():
        # Evidence.digest is its content hash; invitation.digest is a credential verifier.
        fields = [f.attname for f in qs.model._meta.concrete_fields if f.get_internal_type() != "BinaryField"
            and not (qs.model is models.PostureAsset and f.name == "challenge")
            and f.name not in forbidden - ({"digest"} if qs.model is models.Evidence else set())]
        data = []
        for record in qs.order_by("pk").values(*fields).iterator(chunk_size=1):
            total += 1
            byte_count += len(reporting.encoded(record))
            if total > MAX_ROWS or byte_count > MAX_BYTES // 2:
                raise Invalid("Workspace export exceeds 20,000 rows or 50 MiB of JSON; partitioned export is required.")
            data.append(record)
        tables[name] = data
    tables["member_contacts"] = list(models.Membership.objects.filter(workspace_id=wid).order_by("user_id").values(
        "user_id", "user__email", "user__first_name"))
    value = reporting.freeze(dict(schema="workspace-data/1", captured_at=captured_at, tables=tables,
        limitations=["Customer-data archive, not a database restore backup.",
            "Credentials, sessions, invitation codes, internal object paths and worker leases are excluded.",
            "Shared regulatory editions remain in the regulatory library; citations and source hashes are retained.",
            "Export transport jobs and export archives themselves are excluded to avoid recursive copies.",
            "Historical confirmed facts and report snapshots are retained even when original payloads were purged."]))
    data = reporting.encoded(value)
    if len(data) > MAX_BYTES // 2:
        raise Invalid("Workspace export JSON exceeds 50 MiB.")
    return value, service.digest(data)


def inputs(job):
    workspace = models.Workspace.objects.get(pk=job.workspace_id)
    if workspace.state not in ("closing", "closed") or workspace.lifecycle_revision != job.payload["lifecycle_revision"]:
        raise service.Conflict("Workspace lifecycle changed since export was requested.")
    dataset, fingerprint = collect(workspace.pk, job.payload["audit_cutoff"], job.payload["captured_at"],job.payload.get("security_cutoff",0),job.payload.get("delegated_cutoff",0))
    if fingerprint != job.payload["source_fingerprint"]:
        raise service.Conflict("Workspace data changed. Request a fresh workspace export.")
    return dataset


@account_api("GET", "POST")
def exports(request, wid):
    row = owner(request, wid)
    if request.method == "GET":
        return dict(exports=[export_data(e) for e in models.WorkspaceExport.objects.filter(workspace_id=wid).order_by("-created_at")[:100]])
    if row.workspace.state not in ("closing", "closed"):
        raise service.Conflict("Start offboarding before requesting a workspace export.")
    body = document(request)
    if set(body)-{"allow_omissions", "export_key"} or type(body.get("allow_omissions", False)) is not bool:
        raise Invalid("Send optional allow_omissions boolean and export_key string.")
    export_key = string(body.get("export_key", "default"), "export_key", 100)
    signature = service.digest(reporting.encoded(dict(kind="workspace_export", workspace_id=str(wid),
        lifecycle_revision=row.workspace.lifecycle_revision, export_key=export_key, allow_omissions=body.get("allow_omissions", False))))
    key, previous = jobs.replay(request, row, signature)
    if previous:
        return jobs.response(previous)
    # Reuse identical generation keys, including fixed capture timestamp and audit cutoff.
    existing = models.WorkspaceExport.objects.select_related("job").filter(workspace_id=wid,
        lifecycle_revision=row.workspace.lifecycle_revision, job__payload__export_key=export_key,
        allow_omissions=body.get("allow_omissions", False)).order_by("-created_at").first()
    cutoff = existing.job.payload["audit_cutoff"] if existing else models.AccessEvent.objects.filter(workspace=str(wid)).aggregate(n=Max("pk"))["n"] or 0
    captured = existing.job.payload["captured_at"] if existing else timezone.now().isoformat()
    security_cutoff = existing.job.payload.get("security_cutoff",0) if existing else models.SecurityAuditEvent.objects.filter(workspace_id=wid).aggregate(n=Max("pk"))["n"] or 0
    delegated_cutoff = existing.job.payload.get("delegated_cutoff",0) if existing else models.DelegatedAccessEvent.objects.filter(grant__workspace_id=wid).aggregate(n=Max("pk"))["n"] or 0
    _, fingerprint = collect(wid, cutoff, captured,security_cutoff,delegated_cutoff)
    payload = dict(lifecycle_revision=row.workspace.lifecycle_revision, source_fingerprint=fingerprint,
        allow_omissions=body.get("allow_omissions", False), export_key=export_key, audit_cutoff=cutoff, captured_at=captured,security_cutoff=security_cutoff,delegated_cutoff=delegated_cutoff)
    response = jobs.enqueue(request, row, "workspace_export", payload, signature, key)
    job = models.BackgroundJob.objects.get(workspace_id=wid, kind="workspace_export", fingerprint=service.digest(service.canonical(payload).encode()))
    models.WorkspaceExport.objects.get_or_create(job=job, defaults=dict(workspace=row.workspace,
        lifecycle_revision=row.workspace.lifecycle_revision, source_fingerprint=fingerprint,
        allow_omissions=payload["allow_omissions"], created_by=request.principal["actor"]))
    return response


def archive_for(job):
    dataset = inputs(job)
    wid = str(job.workspace_id)
    files = {"workspace.json": reporting.encoded(dataset)}
    total = len(files["workspace.json"])
    omissions, evidence_refs, pack_refs, analyst_refs = [], [], [], []
    evidence = list(models.Evidence.objects.select_related("blob", "case").defer("original").filter(case__workspace=wid).order_by("pk"))
    for v in evidence:
        if not private_storage.released(v):
            omissions.append(dict(kind="evidence", id=v.pk, reason="original_not_released", status=v.status,
                storage_state=v.blob.state if v.blob_id else "legacy_unscanned"))
            continue
        data = private_storage.evidence_bytes(v, wid)
        total += len(data)
        if total > MAX_BYTES:
            raise Invalid("Workspace export exceeds 100 MiB; partitioned export is required.")
        files["evidence/"+service.digest(v.pk.encode())+".bin"] = data
        evidence_refs.append(v.pk)
    for pack in models.AuditPack.objects.select_related("blob", "report").filter(report__workspace_id=job.workspace_id).defer("archive").order_by("pk"):
        ids = [ref["id"] for ref in pack.report.snapshot["evidence"]]
        if (pack.content_status != "available" or not set(ids) <= set(evidence_refs)
                or not pack.blob_id or pack.blob.state != "generated" or pack.blob.purpose != "audit_pack"):
            omissions.append(dict(kind="audit_pack", id=str(pack.pk), reason="archive_or_source_unavailable"))
            continue
        total += pack.size
        if total > MAX_BYTES:
            raise Invalid("Workspace export exceeds 100 MiB; partitioned export is required.")
        try: files["audit-packs/"+str(pack.pk)+".zip"] = private_storage.pack_bytes(pack)
        except (service.Conflict,service.Gone):
            omissions.append(dict(kind="audit_pack",id=str(pack.pk),reason="archive_or_source_unavailable"))
            continue
        pack_refs.append(str(pack.pk))
    from . import analyst
    for item in models.AnalystArtifact.objects.select_related("blob","run").filter(run__workspace_id=wid).order_by("pk"):
        if item.content_status!="available" or not set(item.run.manifest["evidence_ids"])<=set(evidence_refs):
            omissions.append(dict(kind="analyst_artifact",id=str(item.pk),reason="artifact_or_source_unavailable"))
            continue
        data=analyst.artifact_bytes(item); total+=len(data)
        if total>MAX_BYTES: raise Invalid("Workspace export exceeds 100 MiB; partitioned export is required.")
        files["analyst/"+str(item.pk)+".json"]=data; analyst_refs.append(str(item.pk))
    returned_refs=[]
    for returned in models.AuditorDeliverable.objects.select_related('blob','engagement__handoff__report').filter(engagement__handoff__report__workspace_id=wid,blob__isnull=False).order_by('pk'):
        from .auditor import clean
        try: data=clean(returned)
        except (service.Conflict,service.Gone):
            omissions.append(dict(kind='auditor_deliverable',id=str(returned.pk),reason='returned_content_not_released'));continue
        total+=len(data)
        if total>MAX_BYTES: raise Invalid('Workspace export exceeds 100 MiB')
        files['returned/'+str(returned.pk)+'.bin']=data
        returned_refs.append(str(returned.pk))
    if omissions and not job.payload["allow_omissions"]:
        raise jobs.JobFailure("export_omissions_require_acknowledgement")
    manifest = dict(schema="workspace-export/1", workspace_id=wid,
        lifecycle_revision=job.payload["lifecycle_revision"], source_fingerprint=job.payload["source_fingerprint"],
        captured_at=job.payload["captured_at"], omissions=omissions,
        files=[dict(path=p, sha256=service.digest(b), size=len(b)) for p,b in sorted(files.items())])
    files["manifest.json"] = reporting.encoded(manifest)
    if sum(map(len, files.values())) > MAX_BYTES:
        raise Invalid("Workspace export exceeds 100 MiB; partitioned export is required.")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, data in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(path, date_time=(1980,1,1,0,0,0)), data, compress_type=zipfile.ZIP_DEFLATED)
    inventory = dict(case_ids=[c["id"] for c in dataset["tables"]["assessments"]],
        evidence_ids=[v.pk for v in evidence], report_ids=[r["id"] for r in dataset["tables"]["reports"]],
        included_evidence_ids=evidence_refs, included_audit_pack_ids=pack_refs,
        included_analyst_artifact_ids=analyst_refs,
        row_counts={k:len(v) for k,v in dataset["tables"].items()}, omissions=omissions)
    if returned_refs: inventory['included_auditor_deliverable_ids']=returned_refs
    return manifest, inventory, output.getvalue()


def publish(job, prepared, actor):
    inputs(job)  # Recheck all inputs in the publication transaction after lengthy reads.
    if prepared is None:
        raise jobs.JobFailure("missing_prepared_result", retryable=True)
    row = models.WorkspaceExport.objects.get(job=job)
    if row.content_status != "not_generated":
        raise service.Conflict("Workspace export was already published or purged.")
    row.manifest, row.inventory, data = prepared
    row.blob = private_storage.store(job.workspace_id, data, actor, purpose="workspace_export")
    row.sha256, row.size, row.content_status, row.ready_at = service.digest(data), len(data), "available", timezone.now()
    row.save()
    return dict(export_id=str(row.pk), sha256=row.sha256, size=row.size, download_url=export_data(row)["download_url"])


def export_for(wid, xid):
    row = models.WorkspaceExport.objects.select_related("blob", "job").filter(pk=xid, workspace_id=wid).first()
    if not row:
        raise service.Missing("Workspace export unavailable")
    return row


def export_bytes(row):
    if row.content_status == "purged":
        raise service.Gone("Workspace export payload was purged.")
    if row.content_status != "available" or not row.blob_id:
        raise service.Conflict("Workspace export is not available.")
    if row.blob.purpose != "workspace_export":
        raise service.Conflict("Invalid workspace export storage purpose.")
    for eid in row.inventory.get("included_evidence_ids", []):
        v = models.Evidence.objects.select_related("blob", "case").filter(pk=eid, case__workspace=str(row.workspace_id)).first()
        if not v or not private_storage.released(v):
            raise service.Conflict("An exported original is no longer released; export download is blocked.")
    for pid in row.inventory.get("included_audit_pack_ids", []):
        if not models.AuditPack.objects.filter(pk=pid, report__workspace_id=row.workspace_id, content_status="available").exists():
            raise service.Conflict("An included audit pack is no longer available.")
    for aid in row.inventory.get("included_analyst_artifact_ids", []):
        item=models.AnalystArtifact.objects.select_related("blob","run").filter(pk=aid,run__workspace_id=row.workspace_id).first()
        if not item: raise service.Conflict("An included analyst artifact is no longer available.")
        from .analyst import artifact_bytes
        artifact_bytes(item)
    data = private_storage.read(row.blob, row.workspace_id)
    if service.digest(data) != row.sha256 or len(data) != row.size:
        raise service.Conflict("Workspace export integrity check failed.")
    return data


@account_api("GET")
def export_detail(request, wid, xid):
    owner(request, wid)
    return export_data(export_for(wid, xid))


@account_api("GET")
def download(request, wid, xid):
    owner(request, wid)
    data = export_bytes(export_for(wid, xid))
    retention.audit(wid, request.principal["actor"], "workspace_export_downloaded", "workspace-exports/"+str(xid))
    response = HttpResponse(data, content_type="application/zip")
    response["Content-Disposition"] = 'attachment; filename="workspace-export-'+str(xid)+'.zip"'
    return response


@account_api("POST")
def complete(request, wid):
    row = owner(request, wid)
    body = document(request)
    if set(body)-{"base_revision", "reason", "export_id", "export_sha256", "acknowledge_omissions", "acknowledge_holds"}:
        raise Invalid("Send base_revision, reason, export_id, export_sha256 and required acknowledgements.")
    reason = revision(row.workspace, body, "closing")
    try:
        xid = reporting.planning.uid(body.get("export_id"))
    except (ValueError, TypeError) as exc:
        raise Invalid("Supply the workspace export UUID.") from exc
    export = export_for(wid, xid)
    if export.lifecycle_revision != row.workspace.lifecycle_revision or body.get("export_sha256") != export.sha256:
        raise service.Conflict("Acknowledge the exact export for the current lifecycle revision.")
    inputs(export.job)
    export_bytes(export)
    holds = models.LegalHold.objects.filter(workspace_id=wid, holdrelease__isnull=True).count()
    if holds and body.get("acknowledge_holds") is not True:
        raise service.Conflict("Acknowledge active legal holds; closure will preserve them.")
    if export.manifest.get("omissions") and body.get("acknowledge_omissions") is not True:
        raise service.Conflict("Acknowledge the export's explicit omissions before closure.")
    effects = shutdown(row.workspace)
    effects.update(export_id=str(export.pk), export_sha256=export.sha256, preserved_legal_holds=holds,
        export_omissions=len(export.manifest.get("omissions", [])))
    effects["memberships_deactivated"] = models.Membership.objects.filter(workspace_id=wid, active=True).exclude(role="owner").update(active=False)
    transition(row.workspace, "closed", request.principal["actor"], reason, effects)
    return status_data(row.workspace)
