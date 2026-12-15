"""Newer-record annexes, source scopes, immutable snapshots and audit visibility."""
import io
import json
import unittest
import zipfile
from uuid import uuid4
from django.utils import timezone
from backend import models as m, private_storage, service, jobs, reporting, retention, collector_format
from .test_document_drafting import DocumentDraftingTests
from .test_c02_processing import C02ProcessingTests
from .test_c11_incidents import C11IncidentTests


class RecordCoverageTests(DocumentDraftingTests):
    def setUp(self):
        super().setUp()
        self.values=self.new_inputs()
        self.draft=self.review_draft(self.new_draft(self.values))
        self.run=self.assess(self.a)["run_id"]

    def report(self,**changes):
        actor=changes.pop("actor","owner"); status=changes.pop("status",200); grant=changes.pop("grant",None)
        return self.call("/reports",{"title":"Fictional scoped record pack","run_ids":[self.run],
            "document_version_ids":[self.draft["id"]],**changes},"POST",actor=actor,status=status,grant=grant)

    def approve_report(self,report):
        return self.call(f"/reports/{report['id']}/review",dict(snapshot_sha256=report["snapshot_sha256"],outcome="approved",
            reason="Independent review of exact record scope",acknowledge_limitations=True),"POST",actor="other")

    def export_report(self,report,**kwargs):
        return self.call(f"/reports/{report['id']}/export",{},"POST",**kwargs)

    def permissions(self):
        return ["reports.read","reports.create","reports.export","reports.download","reports.review","jobs.read",
            "audit.read","documents.read","documents.download","assessments.read","evidence.read"]

    def audit_path(self,kind="document",identifier=None):
        return f"/records/{kind}/{identifier or self.draft['document_id']}/audit"

    def analyst_record(self):
        job=m.BackgroundJob.objects.create(workspace=self.workspace,execution_user=self.owner,requested_by=self.owner,
            kind="ai_analyst",fingerprint=uuid4().hex,payload=dict(case_id=self.a),status="succeeded")
        return m.AnalystRun.objects.create(workspace=self.workspace,case_id=self.a,job=job,created_by=self.owner,
            fingerprint=uuid4().hex,support_sha256="a"*64,question_sha256="b"*64,mode="facts",model="fictional-not-invoked",
            model_digest="c"*64,prompt_version="fixture",retriever_version="fixture",
            manifest=dict(dependency_case_ids=[self.a],evidence_ids=[self.file["id"]]))

    def collector_record(self):
        data=json.dumps(self.rows).encode(); external=uuid4()
        manifest=dict(schema_version=collector_format.VERSION,bundle_id=str(external),workspace_id=str(self.workspace.pk),
            collector=dict(name="fictional",version="0.1",provider="unselected",mode="read_only",permissions=["read:accounts"]),
            scope=self.scope.copy(),capture=dict(started_at="2026-06-20T08:00:00Z",completed_at="2026-06-20T09:00:00Z"),
            files=[dict(file_id="accounts",path="files/accounts.json",sha256=service.digest(data),size=len(data),
                media_type="application/json",evidence_kind="account_roster",captured_at="2026-06-20T08:30:00Z")],warnings=[])
        blob=private_storage.store(self.workspace.pk,collector_format.build(manifest,{"accounts":data}),"fixture")
        blob.state="clean"; blob.save()
        archive=m.Evidence.objects.create(id=uuid4().hex,case_id=self.a,filename="fictional.zip",seq=1,digest=blob.sha256,
            original=b"",blob=blob,status="ready_for_review",actor="fixture")
        job=m.BackgroundJob.objects.create(workspace=self.workspace,execution_user=self.owner,requested_by=self.owner,
            kind="collector_intake",fingerprint=uuid4().hex,payload=dict(case_id=self.a),evidence=archive,status="succeeded")
        bundle=m.CollectorBundle.objects.create(workspace=self.workspace,case_id=self.a,archive=archive,job=job,
            external_id=external,approved_by=self.owner,validated_at=timezone.now(),
            manifest_sha256=service.digest(service.canonical(manifest).encode()),preview_sha256="b"*64,scope_sha256="c"*64)
        m.Exhibit.objects.create(version=archive,locator="manifest",body=service.canonical(manifest))
        m.CollectorMember.objects.create(bundle=bundle,evidence_id=self.file["id"],file_id="accounts",path="files/accounts.json",
            evidence_kind="account_roster",captured_at=timezone.now())
        return bundle

    def test_annexes_include_reviewed_document_inputs_and_hash_verified_sources(self):
        report=self.report(); frozen=report["snapshot"]["record_coverage"]
        self.assertEqual(frozen["document_versions"][0]["id"],self.draft["id"])
        self.assertEqual(frozen["input_versions"][0]["id"],self.values["id"])
        self.assertIn(self.source["id"],{e["id"] for e in report["snapshot"]["evidence"]})
        report=self.approve_report(report); pack=self.export_report(report)
        response=self.call(pack["download_url"].removeprefix("/v1"),binary=True)
        archive=zipfile.ZipFile(io.BytesIO(response.content))
        self.assertEqual(json.loads(archive.read("records/document_versions.json"))[0]["sha256"],self.draft["sha256"])
        for item in pack["manifest"]["files"]:
            self.assertEqual(service.digest(archive.read(item["path"])),item["sha256"])
        self.assertEqual(report["snapshot_sha256"],service.digest(reporting.encoded(report["snapshot"])))

    def test_operational_annex_is_explicit_human_closed_and_fenced_after_reopening(self):
        today=timezone.localdate().isoformat()
        value=self.call('/operational-records',dict(kind='consent',reference='fictional-consent-01',version=dict(base_revision=0,
            owner_user_id=self.owner.pk,due_date=today,deadline_basis='Internal target, no legal conclusion',reason='Fictional consent receipt',
            data=dict(subject_reference='opaque-subject',notice_version='notice/1',purpose='Fictional research',declared_state='granted',granted_on=today,withdrawn_on=None,expires_on=None),
            citations=[dict(version=self.source['id'],locator='line:1')])),'POST')
        def action(row,name,actor):
            return self.call('/operational-records/'+row['id']+'/transitions',dict(base_revision=row['revision'],action=name,reason='Fictional named human review'),'POST',actor=actor)
        submitted=action(value,'submit','owner')
        closed=action(submitted,'close','other')
        report=self.report(operational_record_ids=[closed['id']])
        self.assertEqual(report['snapshot']['record_coverage']['operational_records'][0]['sha256'],closed['sha256'])
        report=self.approve_report(report);pack=self.export_report(report)
        self.call('/reports/'+report['id'],actor='viewer',status=404)
        self.assertNotIn(report['id'],{r['id'] for r in self.call('/reports',actor='viewer')['reports']})
        self.call(pack['download_url'].removeprefix('/v1'),actor='viewer',binary=True,status=404)
        response=self.call(pack['download_url'].removeprefix('/v1'),binary=True)
        archive=zipfile.ZipFile(io.BytesIO(response.content))
        self.assertEqual(json.loads(archive.read('records/operational_records.json'))[0]['id'],closed['id'])
        action(closed,'reopen','other')
        self.call(pack['download_url'].removeprefix('/v1'),binary=True,status=409)

    def test_draft_and_withdrawn_documents_cannot_be_exported_through_reports(self):
        pending=self.new_draft(self.values,kind="breach_response_plan")
        self.report(document_version_ids=[pending["id"]],status=409)
        report=self.approve_report(self.report()); pack=self.export_report(report)
        self.review_draft(self.draft,"withdraw")
        self.export_report(report,status=409)
        self.call(pack["download_url"].removeprefix("/v1"),status=409)
        self.call(f"/reports/{report['id']}/export/jobs",{},"POST",status=409)
        historical=self.call(f"/reports/{report['id']}")
        self.assertEqual(historical["snapshot"]["record_coverage"]["document_versions"][0]["status"],"approved")

    def test_approval_independence_includes_new_document_authors(self):
        report=self.report()
        self.call(f"/reports/{report['id']}/review",dict(snapshot_sha256=report["snapshot_sha256"],outcome="approved",
            reason="Self review forbidden",acknowledge_limitations=True),"POST",status=403)

    def test_foreign_and_unknown_attachments_never_fall_back_to_workspace_data(self):
        self.report(document_version_ids=[str(uuid4())],status=404)
        self.report(analyst_run_ids=[str(uuid4())],status=404)
        self.report(document_version_ids=[self.draft["id"]]*2,status=400)
        self.call(self.audit_path(),actor="outsider",wid=self.foreign.pk,status=404)
        self.call(self.audit_path("unknown"),status=404)

    def test_scoped_permissions_cover_detail_lists_jobs_and_downloads(self):
        report=self.approve_report(self.report()); pack=self.export_report(report)
        grant=self.grant([self.a],self.permissions())
        self.call(f"/reports/{report['id']}",actor="partner",grant=grant)
        self.assertTrue(m.AccessEvent.objects.filter(resource="reports/"+report["id"],operation="report_viewed").exists())
        self.call(pack["download_url"].removeprefix("/v1"),actor="partner",grant=grant,binary=True)
        grant.permissions.remove("documents.read"); grant.save()
        self.call(f"/reports/{report['id']}",actor="partner",grant=grant,status=403)
        self.assertEqual(self.call("/reports",actor="partner",grant=grant)["count"],0)
        grant.scope={"workspace":True}; grant.save()
        self.assertEqual(self.call("/reports",actor="partner",grant=grant)["count"],0)
        self.call(pack["download_url"].removeprefix("/v1"),actor="partner",grant=grant,status=403)

    def test_scoped_grant_must_cover_all_input_dependencies(self):
        report=self.report(); grant=self.grant([self.b],self.permissions())
        self.call(f"/reports/{report['id']}",actor="partner",grant=grant,status=404)
        self.call(self.audit_path(),actor="partner",grant=grant,status=404)

    def test_document_download_permission_is_separate_from_record_read(self):
        report=self.approve_report(self.report()); pack=self.export_report(report)
        grant=self.grant([self.a],self.permissions()); grant.permissions.remove("documents.download"); grant.save()
        self.call(f"/reports/{report['id']}",actor="partner",grant=grant)
        self.call(pack["download_url"].removeprefix("/v1"),actor="partner",grant=grant,status=403)

    def test_metadata_only_ai_annex_does_not_invoke_model_or_promote_claims(self):
        analyst=self.analyst_record()
        report=self.report(analyst_run_ids=[str(analyst.pk)])
        record=report["snapshot"]["record_coverage"]["analyst_records"][0]
        self.assertFalse(record["output_included"])
        self.assertNotIn("output",record)
        self.assertEqual(record["review_status"],"awaiting_review")
        self.assertFalse(m.AnalystReview.objects.exists())
        grant=self.grant([self.a],self.permissions())
        self.call(f"/reports/{report['id']}",actor="partner",grant=grant,status=403)
        grant.permissions.append("analyst.read"); grant.save()
        self.call(f"/reports/{report['id']}",actor="partner",grant=grant)

    def test_collector_provenance_omits_outer_archive_and_unselected_members(self):
        bundle=self.collector_record()
        report=self.report(); refs=report["snapshot"]["record_coverage"]["collector_records"]
        self.assertEqual(refs[0]["bundle_record_id"],str(bundle.pk))
        self.assertFalse(refs[0]["archive_included"])
        self.assertFalse(refs[0]["source_claims_verified"])
        self.assertEqual(refs[0]["collector"]["name"],"fictional")
        self.assertEqual(refs[0]["manifest_metadata_state"],"available")
        self.assertNotIn(bundle.archive_id,{e["id"] for e in report["snapshot"]["evidence"]})
        self.assertIn("collectors.read",report["snapshot"]["record_coverage"]["required_permissions"])

    def test_reference_only_audit_feed_is_scoped_paginated_and_access_logged(self):
        result=self.call(self.audit_path()+"?limit=1")
        self.assertEqual(len(result["events"]),1)
        self.assertGreater(result["count"],1)
        self.assertEqual(set(result["events"][0]),{"id","actor","operation","created"})
        self.call(self.audit_path()+"?limit=0",status=400)
        self.call(self.audit_path(),actor="viewer",status=403)
        grant=self.grant([self.a],self.permissions())
        self.call(self.audit_path(),actor="partner",grant=grant)
        event=m.DelegatedAccessEvent.objects.filter(grant=grant).latest("pk")
        self.assertEqual((event.resource_type,event.resource_id),("record_audit",self.draft["document_id"]))
        grant.permissions.remove("audit.read"); grant.save()
        self.call(self.audit_path(),actor="partner",grant=grant,status=403)
        self.assertTrue(m.AccessEvent.objects.filter(operation="record_audit_viewed").exists())

    def test_new_citation_originals_participate_in_retention_pack_dependencies(self):
        report=self.approve_report(self.report()); pack=self.export_report(report)
        graph,exports,reports=retention.graph(self.workspace.pk)
        self.assertIn(self.source["id"],reports[report["id"]])
        snapshot=retention.manifest(self.workspace.pk,dict(evidence_ids=[self.source["id"]],export_ids=[]))
        self.assertIn(pack["id"],{t["target_id"] for t in snapshot["targets"]})

    def test_queued_export_rechecks_grant_permissions_before_publication(self):
        report=self.approve_report(self.report()); grant=self.grant([self.a],self.permissions())
        queued=self.call(f"/reports/{report['id']}/export/jobs",{},"POST",actor="partner",grant=grant,status=202)
        grant.permissions.remove("documents.read"); grant.save()
        self.assertEqual(jobs.perform_one("record-pack",self.workspace.pk),"failed")
        self.assertFalse(m.AuditPack.objects.exists())
        self.assertEqual(m.BackgroundJob.objects.get(pk=queued["id"]).error_code,"authorization_changed")

    def test_read_only_auditor_has_record_history_without_write_authority(self):
        grant=self.grant([self.a],["audit.read","documents.read","assessments.read","evidence.read"])
        self.call(self.audit_path(),actor="partner",grant=grant)
        self.call(f"/assessments/{self.a}/audit",actor="partner",grant=grant)
        grant.status="revoked"; grant.save()
        self.call(self.audit_path(),actor="partner",grant=grant,status=403)

    def test_job_read_requires_permission_for_underlying_new_record(self):
        analyst=self.analyst_record(); collector=self.collector_record()
        grant=self.grant([self.a],["jobs.read","assessments.read","evidence.read"])
        for job in (analyst.job,collector.job):
            self.call(f"/jobs/{job.pk}",actor="partner",grant=grant,status=403)
        self.assertEqual(self.call("/jobs",actor="partner",grant=grant)["count"],0)
        grant.permissions.extend(["analyst.read","collectors.read"]); grant.save()
        for job in (analyst.job,collector.job): self.call(f"/jobs/{job.pk}",actor="partner",grant=grant)
        self.assertEqual(self.call("/jobs",actor="partner",grant=grant)["count"],2)


class BoundRegisterCoverageTests(C02ProcessingTests):
    def test_register_bound_to_saved_run_is_automatically_included(self):
        cid,row=self.c02("processing_records")
        run=self.assess(cid)
        report=self.call("/reports",dict(title="Fictional register annex",run_ids=[run["run_id"]]),"POST")
        coverage=report["snapshot"]["record_coverage"]
        self.assertEqual(coverage["input_versions"][0]["id"],self.register_input["id"])
        self.assertIn(self.a,coverage["dependency_case_ids"])
        self.assertIn(self.register_source["id"],{e["id"] for e in report["snapshot"]["evidence"]})
        grant=self.grant([cid],["reports.read","reports.create","documents.read","assessments.read","evidence.read","audit.read"])
        self.call(f"/reports/{report['id']}",actor="partner",grant=grant,status=404)


class BoundResponseCoverageTests(C11IncidentTests):
    def test_response_plan_bound_to_saved_run_is_automatically_included(self):
        cid,row=self.c11()
        run=self.assess(cid)
        report=self.call("/reports",dict(title="Fictional response-plan annex",run_ids=[run["run_id"]]),"POST")
        coverage=report["snapshot"]["record_coverage"]
        self.assertEqual(coverage["input_versions"][0]["id"],self.plan["id"])
        self.assertIn(self.a,coverage["dependency_case_ids"])
        self.assertFalse(coverage["document_versions"])


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(cls(name) for cls in (RecordCoverageTests,BoundRegisterCoverageTests,BoundResponseCoverageTests)
        for name in cls.__dict__ if name.startswith("test_"))
