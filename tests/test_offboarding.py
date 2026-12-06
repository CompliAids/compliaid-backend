from .security_support import login as security_login
"""API-only lifecycle, export isolation, worker fences and hold-aware cleanup."""
from datetime import timedelta
import io
import json
import zipfile
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from backend import jobs, models, notifications, offboarding, private_storage, retention, service
from .private_support import PrivateStorageTestMixin


@override_settings(LOCAL_DEV=False, PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class OffboardingTests(PrivateStorageTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.owner, self.client = self.account("owner")
        self.admin, self.admin_client = self.account("admin")
        self.other, self.other_client = self.account("other")
        self.workspace = models.Workspace.objects.create(name="Closure fixture", created_by=self.owner)
        self.foreign = models.Workspace.objects.create(name="FOREIGN COMPANY SECRET", created_by=self.other)
        models.Membership.objects.create(workspace=self.workspace, user=self.owner, role="owner")
        models.Membership.objects.create(workspace=self.workspace, user=self.admin, role="admin")
        models.Membership.objects.create(workspace=self.foreign, user=self.admin, role="contributor")
        models.Membership.objects.create(workspace=self.foreign, user=self.other, role="owner")
        self.base = f"/v1/workspaces/{self.workspace.pk}/offboarding"
        self.case = models.Assessment.objects.create(id=uuid4().hex, workspace=str(self.workspace.pk), entity="Fixture Ltd",
            application="Settlement", environment="test", start="2026-04-01", end="2026-06-30", control="C08")
        blob = private_storage.store(self.workspace.pk, b"Fictional original document", "fixture")
        blob.state = "clean"
        blob.save()
        self.evidence = models.Evidence.objects.create(id=uuid4().hex, case=self.case, filename="fixture.txt", seq=1,
            digest=blob.sha256, original=b"", blob=blob, status="extracted", actor="fixture")
        models.Exhibit.objects.create(version=self.evidence, locator="line:1", body="Fictional original document")

    def account(self, name):
        user = get_user_model().objects.create_user(username=name+"@example.com", email=name+"@example.com", password="Fixture-password-only!37")
        models.AccountProfile.objects.create(user=user, email_verified=True)
        client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost")
        security_login(client,user)
        return user, client

    def call(self, path=None, body=None, method="GET", status=200, client=None, raw=False, key=None, workspace=None):
        client = client or self.client
        headers = {"HTTP_X_WORKSPACE_ID":str(workspace or self.workspace.pk)}
        if method != "GET":
            headers["HTTP_X_CSRFTOKEN"] = client.get("/v1/auth/csrf").json()["csrfToken"]
        if key:
            headers["HTTP_IDEMPOTENCY_KEY"] = key
        result = client.generic(method, path or self.base, data=json.dumps(body or {}), content_type="application/json", **headers)
        self.assertEqual(result.status_code, status, result.content[:1200])
        return result if raw else result.json()

    def start(self):
        return self.call(self.base+"/start", dict(base_revision=1, reason="Fictional contract ended"), "POST")

    def queue(self, **body):
        return self.call(self.base+"/exports", body, "POST", status=202)

    def ready(self, **body):
        job = self.queue(**body)
        self.assertEqual(jobs.perform_one("fixture-worker", self.workspace.pk), "succeeded")
        row = models.WorkspaceExport.objects.get(job_id=job["id"])
        return row

    def finish(self, export, status=200, **body):
        data = dict(base_revision=2, reason="Export reviewed and retained", export_id=str(export.pk), export_sha256=export.sha256)
        data.update(body)
        return self.call(self.base+"/complete", data, "POST", status=status)

    def ordinary_job(self):
        return models.BackgroundJob.objects.create(workspace=self.workspace, requested_by=self.owner, execution_user=self.owner,
            kind="assessment", fingerprint=uuid4().hex, payload={"case_id":self.case.pk})

    def policy(self):
        return self.call("/v1/retention/policy", dict(base_revision=0, enabled=True, evidence_days=1, export_days=1,
            rationale="Fictional retention decision"), "PUT")

    def age(self, export):
        models.WorkspaceExport.objects.filter(pk=export.pk).update(created_at=timezone.now()-timedelta(days=5))
        models.Evidence.objects.filter(pk=self.evidence.pk).update(created=(timezone.now()-timedelta(days=5)).isoformat())

    def preview(self, evidence=True, export=None):
        return self.call("/v1/retention/previews", dict(evidence_ids=[self.evidence.pk] if evidence else [],
            export_ids=[str(export.pk)] if export else [], reason="Fictional reviewed cleanup"), "POST")

    def test_owner_only_csrf_and_tenant_isolation(self):
        self.call(client=self.admin_client, status=403)
        self.call(client=self.other_client, status=404)
        self.call(self.base+"/start", dict(base_revision=1,reason="Denied"), "POST", client=self.admin_client, status=403)
        self.assertEqual(self.client.post(self.base+"/start", "{}", content_type="application/json").status_code, 403)
        self.assertEqual(Client(HTTP_HOST="localhost").get(self.base).status_code, 401)

    def test_transition_revision_cancel_and_unchanged_business_records(self):
        self.call(self.base+"/start", dict(base_revision=0,reason="Stale"), "POST", status=409)
        result = self.start()
        self.assertEqual((result["state"],result["base_revision"]), ("closing",2))
        self.assertTrue(private_storage.path_for(self.evidence.blob).exists())
        self.call(self.base+"/start", dict(base_revision=2,reason="Repeat"), "POST", status=409)
        self.call(self.base+"/cancel", dict(base_revision=1,reason="Stale"), "POST", status=409)
        result = self.call(self.base+"/cancel", dict(base_revision=2,reason="Resume work"), "POST")
        self.assertEqual((result["state"],result["base_revision"]), ("active",3))
        self.assertEqual(len(result["history"]),2)

    def test_shutdown_cancels_jobs_invites_tokens_and_scans(self):
        job = self.ordinary_job()
        claimed = jobs.claim("old-worker", self.workspace.pk)
        blob = self.evidence.blob
        blob.state, blob.scan_token = "scanning", uuid4()
        blob.save()
        invitation = models.WorkspaceInvitation.objects.create(workspace=self.workspace, email="invite@example.com", role="contributor",
            digest="INVITATION_SECRET", invited_by=self.owner, expires_at=timezone.now()+timedelta(days=1))
        models.WorkspaceToken.objects.create(digest="LEGACY_SECRET",workspace=str(self.workspace.pk),actor="legacy",role="reviewer")
        foreign = models.BackgroundJob.objects.create(workspace=self.foreign, requested_by=self.other,execution_user=self.other,
            kind="assessment",fingerprint="foreign-job",payload={})
        self.start()
        job.refresh_from_db(); blob.refresh_from_db(); invitation.refresh_from_db(); foreign.refresh_from_db()
        self.assertEqual(job.status,"cancelled")
        self.assertFalse(job.retryable)
        self.assertIsNone(job.lease_token)
        self.assertFalse(jobs.complete(job.pk,claimed.lease_token,None))
        self.assertEqual(blob.state,"quarantined")
        self.assertIsNone(blob.scan_token)
        self.assertIsNotNone(invitation.revoked_at)
        self.assertFalse(models.WorkspaceToken.objects.exists())
        self.assertEqual(foreign.status,"queued")
        self.call(self.base+"/cancel",dict(base_revision=2,reason="Resume"),"POST")
        job.refresh_from_db(); invitation.refresh_from_db()
        self.assertEqual(job.status,"cancelled")
        self.assertIsNotNone(invitation.revoked_at)

    def test_business_writes_and_account_management_frozen(self):
        self.start()
        self.call("/v1/assessments", {}, "POST",status=409)
        self.call("/v1/notifications/reminders/run", {}, "POST",status=409)
        self.call(f"/v1/workspaces/{self.workspace.pk}/invitations",dict(email="new@example.com"),"POST",status=409)
        self.call(f"/v1/workspaces/{self.workspace.pk}/members/{self.admin.pk}",dict(role="owner"),"PATCH",status=409)
        self.call(f"/v1/workspaces/{self.workspace.pk}/members/{self.admin.pk}",dict(active=False),"PATCH")
        self.call("/v1/retention/holds",dict(scope="workspace",reason="Preserve records"),"POST")

    def test_export_requires_shutdown_and_recognises_duplicate_requests(self):
        self.call(self.base+"/exports",{},"POST",status=409)
        self.start()
        first = self.queue()
        again = self.queue()
        self.assertEqual(first["id"],again["id"])
        keyed = self.call(self.base+"/exports",{},"POST",status=202,key="export-key")
        self.assertEqual(first["id"],keyed["id"])
        self.call(self.base+"/exports",dict(allow_omissions=True),"POST",status=409,key="export-key")
        self.assertEqual(models.WorkspaceExport.objects.count(),1)

    def test_archive_hashes_complete_scope_and_excluded_secrets(self):
        models.Organisation.objects.create(workspace=str(self.workspace.pk),created_by="fixture")
        models.Organisation.objects.create(workspace=str(self.foreign.pk),created_by="FOREIGN ORG SECRET")
        self.start()
        export = self.ready()
        response = self.call(self.base+f"/exports/{export.pk}/download",raw=True)
        self.assertEqual(service.digest(response.content),export.sha256)
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        manifest = json.loads(archive.read("manifest.json"))
        for ref in manifest["files"]:
            data = archive.read(ref["path"])
            self.assertEqual((service.digest(data),len(data)),(ref["sha256"],ref["size"]))
        dataset = archive.read("workspace.json")
        for secret in (b"FOREIGN COMPANY SECRET",b"FOREIGN ORG SECRET",b"pbkdf2_",b"object_key",b"lease_token",b"session_key",b"scan_token"):
            self.assertNotIn(secret,dataset)
        tables = json.loads(dataset)["tables"]
        self.assertEqual(len(tables["organisations"]),1)
        self.assertEqual(len(tables["extracted_evidence"]),1)
        self.assertEqual(export.inventory["included_evidence_ids"],[self.evidence.pk])
        self.call(self.base+f"/exports/{export.pk}/download",client=self.admin_client,status=403)
        self.call(self.base+f"/exports/{export.pk}/download",client=self.other_client,status=404)
        self.call(self.base+f"/exports/{uuid4()}",status=404)

    def test_closure_requires_exact_ready_export(self):
        self.start()
        job = self.queue()
        pending = models.WorkspaceExport.objects.get(job_id=job["id"])
        self.finish(pending,status=409)
        self.assertEqual(jobs.perform_one("fixture",self.workspace.pk),"succeeded")
        pending.refresh_from_db()
        self.finish(pending,status=409,export_sha256="wrong")
        self.finish(pending,status=409,base_revision=1)
        result = self.finish(pending)
        self.assertEqual((result["state"],result["base_revision"]),("closed",3))
        self.assertEqual(result["history"][-1]["effects"]["export_sha256"],pending.sha256)
        self.assertTrue(models.Membership.objects.get(workspace=self.workspace,user=self.owner).active)
        self.assertFalse(models.Membership.objects.get(workspace=self.workspace,user=self.admin).active)
        self.assertTrue(models.Membership.objects.get(workspace=self.foreign,user=self.admin).active)
        self.assertTrue(get_user_model().objects.get(pk=self.admin.pk).is_active)
        self.call("/v1/assessments",{},"POST",status=409)
        self.call("/v1/assessments",client=self.admin_client,status=404)
        self.call("/v1/assessments",client=self.admin_client,workspace=self.foreign.pk)
        self.call(self.base+"/cancel",dict(base_revision=3,reason="No reopen"),"POST",status=409)

    def test_omitted_quarantined_originals_require_explicit_acknowledgement(self):
        self.evidence.blob.state="held"
        self.evidence.blob.save()
        self.start()
        strict = self.queue()
        self.assertEqual(jobs.perform_one("fixture",self.workspace.pk),"failed")
        self.assertEqual(models.BackgroundJob.objects.get(pk=strict["id"]).error_code,"export_omissions_require_acknowledgement")
        export = self.ready(allow_omissions=True)
        archive = zipfile.ZipFile(io.BytesIO(offboarding.export_bytes(export)))
        self.assertFalse(any(p.startswith("evidence/") for p in archive.namelist()))
        self.assertEqual(json.loads(archive.read("workspace.json"))["tables"]["extracted_evidence"],[])
        self.assertEqual(export.manifest["omissions"][0]["id"],self.evidence.pk)
        self.finish(export,status=409)
        self.finish(export,acknowledge_omissions=True)

    def test_live_holds_must_be_acknowledged_and_survive_closure(self):
        self.start()
        hold=self.call("/v1/retention/holds",dict(scope="workspace",reason="Preserve all records"),"POST")
        export=self.ready()
        self.finish(export,status=409)
        result=self.finish(export,acknowledge_holds=True)
        self.assertEqual(result["active_legal_holds"],1)
        self.policy(); self.age(export)
        preview=self.preview()
        self.assertFalse(preview["snapshot"]["eligible"])
        for item in preview["snapshot"]["targets"]:
            self.assertIn(hold["id"],item["legal_hold_ids"])
        self.assertTrue(private_storage.path_for(export.blob).exists())

    def test_mutations_after_export_prevent_closure_and_new_export_succeeds(self):
        self.start()
        export=self.ready()
        self.call("/v1/retention/holds",dict(scope="evidence",target_id=self.evidence.pk,reason="New preservation case"),"POST")
        self.finish(export,status=409,acknowledge_holds=True)
        fresh=self.ready()
        self.assertNotEqual(export.pk,fresh.pk)
        self.finish(fresh,acknowledge_holds=True)

    def test_source_change_during_export_blocks_publication(self):
        self.start(); self.queue()
        job=jobs.claim("fixture",self.workspace.pk)
        prepared=jobs.prepare(job)
        self.call("/v1/retention/holds",dict(scope="workspace",reason="New hold"),"POST")
        with self.assertRaises(service.Conflict):
            jobs.complete(job.pk,job.lease_token,prepared)
        self.assertFalse(models.WorkspaceExport.objects.exclude(blob=None).exists())

    def test_cancel_fences_inflight_export_and_old_revision(self):
        self.start(); self.queue()
        job=jobs.claim("fixture",self.workspace.pk)
        prepared=jobs.prepare(job)
        self.call(self.base+"/cancel",dict(base_revision=2,reason="Resume"),"POST")
        with self.assertRaises(service.Conflict):
            jobs.complete(job.pk,job.lease_token,prepared)
        self.assertFalse(models.WorkspaceExport.objects.exclude(blob=None).exists())

    def test_download_blocked_if_source_quarantined_or_export_tampered(self):
        self.start(); export=self.ready()
        path=private_storage.path_for(export.blob)
        data=path.read_bytes()
        path.write_bytes(b"tampered")
        self.call(self.base+f"/exports/{export.pk}/download",status=409)
        path.write_bytes(data)
        self.call(f"/v1/assessments/{self.case.pk}/evidence/{self.evidence.pk}/quarantine",dict(reason="Security hold"),"POST")
        self.call(self.base+f"/exports/{export.pk}/download",status=409)

    def test_eligible_cleanup_after_closure_purges_evidence_and_workspace_zip(self):
        self.start(); export=self.ready(); self.finish(export)
        self.policy(); self.age(export)
        preview=self.preview()
        self.assertTrue(preview["snapshot"]["eligible"])
        self.assertEqual({n["kind"] for n in preview["snapshot"]["targets"]},{"evidence","workspace_export"})
        evidence_path=private_storage.path_for(self.evidence.blob)
        export_path=private_storage.path_for(export.blob)
        self.call(f"/v1/retention/previews/{preview['id']}/purge/jobs",dict(preview_sha256=preview["snapshot_sha256"],acknowledge_scope=True),"POST",status=202)
        self.assertEqual(jobs.perform_one("fixture",self.workspace.pk),"succeeded")
        self.assertFalse(evidence_path.exists()); self.assertFalse(export_path.exists())
        self.evidence.refresh_from_db(); export.refresh_from_db()
        self.assertEqual((self.evidence.status,export.content_status),("purged","purged"))
        self.assertFalse(models.Exhibit.objects.filter(version=self.evidence).exists())
        self.call(self.base+f"/exports/{export.pk}/download",status=410)
        self.assertEqual(self.call()["state"],"closed")

    def test_export_retention_minimum_prevents_evidence_purge_bypass(self):
        self.start(); export=self.ready()
        self.policy()
        models.Evidence.objects.filter(pk=self.evidence.pk).update(created=(timezone.now()-timedelta(days=5)).isoformat())
        preview=self.preview()
        self.assertFalse(preview["snapshot"]["eligible"])
        node=next(n for n in preview["snapshot"]["targets"] if n["kind"]=="workspace_export")
        self.assertIn("minimum_retention_not_elapsed",node["blockers"])

    def test_retention_preview_fences_inflight_workspace_export(self):
        self.start(); self.policy()
        models.Evidence.objects.filter(pk=self.evidence.pk).update(created=(timezone.now()-timedelta(days=5)).isoformat())
        job=self.queue()
        preview=self.preview()
        self.assertIn(job["id"],preview["snapshot"]["jobs_to_cancel"])
        self.call(f"/v1/retention/previews/{preview['id']}/purge/jobs",dict(preview_sha256=preview["snapshot_sha256"],acknowledge_scope=True),"POST",status=202)
        purge=models.BackgroundJob.objects.get(kind="purge_content")
        # Claim purge first to exercise cancellation of a still queued export.
        models.BackgroundJob.objects.filter(pk=job["id"]).update(available_at=timezone.now()+timedelta(hours=1))
        self.assertEqual(jobs.perform_one("fixture",self.workspace.pk),"succeeded")
        self.assertEqual(models.BackgroundJob.objects.get(pk=job["id"]).status,"cancelled")
        self.assertFalse(models.WorkspaceExport.objects.exclude(blob=None).exists())

    def test_closed_workspace_allows_owner_archival_export_only(self):
        self.start(); export=self.ready(); self.finish(export)
        archived=self.ready(export_key="closed-history")
        self.call(self.base+f"/exports/{archived.pk}/download",raw=True)
        self.call(self.base+"/exports",{},"POST",status=404,client=self.admin_client)
        blocked=self.ordinary_job()
        with self.assertRaises(PermissionError):
            jobs.principal(blocked)
        self.assertFalse(notifications.members(self.workspace.pk).exists())

    def test_export_bounds_fail_before_any_object_is_published(self):
        from unittest.mock import patch
        self.start(); job=self.queue()
        with patch("backend.offboarding.MAX_ROWS",1):
            self.assertEqual(jobs.perform_one("fixture",self.workspace.pk),"failed")
        self.assertEqual(models.BackgroundJob.objects.get(pk=job["id"]).error_code,"invalid_inputs")
        self.assertFalse(models.WorkspaceExport.objects.exclude(blob=None).exists())

    def report_pack(self):
        snapshot=dict(evidence=[dict(id=self.evidence.pk)], assessment_runs=[dict(snapshot=dict(case=dict(id=self.case.pk)))])
        report=models.ComplianceReport.objects.create(workspace=self.workspace,title="Fixture report",request_hash="fixture",
            snapshot=snapshot,snapshot_sha256=service.digest(json.dumps(snapshot).encode()),created_by="fixture")
        data=b"Fictional cached report archive"
        blob=private_storage.store(self.workspace.pk,data,"fixture",purpose="audit_pack")
        pack=models.AuditPack.objects.create(report=report,manifest={},archive=b"",blob=blob,
            sha256=service.digest(data),size=len(data),created_by="fixture")
        return report,pack

    def test_shutdown_revokes_download_grants_and_pending_emails(self):
        report,pack=self.report_pack()
        grant=models.ReportDownloadGrant.objects.create(report=report,user=self.admin,expires_at=timezone.now()+timedelta(days=1),
            reason="Fixture access",granted_by="fixture")
        run=models.Run.objects.create(id=uuid4().hex,case=self.case,fingerprint="fixture",snapshot="{}",actor="fixture")
        task=models.RemediationTask.objects.create(source_run=run,gap_key="fixture",gap_snapshot={},owner=self.admin,
            due_date=timezone.localdate(),created_by="fixture")
        notification=models.Notification.objects.create(workspace=self.workspace,recipient=self.admin,task=task,kind="task_assigned",
            dedupe_key="fixture",title="Fixture notice",data={})
        delivery=models.NotificationEmail.objects.create(notification=notification,status="pending")
        self.start()
        delivery.refresh_from_db(); grant.refresh_from_db()
        self.assertEqual(delivery.status,"cancelled")
        self.assertIsNotNone(grant.revoked_at)
        self.assertEqual(notifications.dispatch_emails(workspace=self.workspace.pk)["sent"],0)
        self.assertFalse(notifications.members(self.workspace.pk).exists())

    def test_workspace_archive_contains_audit_pack_and_purge_dependency(self):
        report,pack=self.report_pack()
        self.start(); export=self.ready()
        archive=zipfile.ZipFile(io.BytesIO(offboarding.export_bytes(export)))
        self.assertEqual(archive.read(f"audit-packs/{pack.pk}.zip"),b"Fictional cached report archive")
        self.assertEqual(export.inventory["included_audit_pack_ids"],[str(pack.pk)])
        self.policy(); self.age(export)
        models.AuditPack.objects.filter(pk=pack.pk).update(created_at=timezone.now()-timedelta(days=5))
        preview=self.preview(evidence=False,export=pack)
        self.assertTrue(preview["snapshot"]["eligible"])
        self.assertEqual({n["kind"] for n in preview["snapshot"]["targets"]},{"audit_pack","workspace_export"})
        hold=self.call("/v1/retention/holds",dict(scope="report",target_id=str(report.pk),reason="Preserve report case"),"POST")
        preview=self.preview(evidence=False,export=export)
        self.assertIn(hold["id"],preview["snapshot"]["targets"][0]["legal_hold_ids"])

    def test_purge_cancelled_by_shutdown_can_be_manually_resumed(self):
        self.policy()
        models.Evidence.objects.filter(pk=self.evidence.pk).update(created=(timezone.now()-timedelta(days=5)).isoformat())
        preview=self.preview()
        queued=self.call(f"/v1/retention/previews/{preview['id']}/purge/jobs",dict(preview_sha256=preview["snapshot_sha256"],
            acknowledge_scope=True),"POST",status=202)
        job=jobs.claim("interrupted-purge",self.workspace.pk)
        retention.begin(job)
        self.start()
        self.call(f"/v1/jobs/{queued['id']}/retry",{},"POST",status=202)
        self.assertEqual(jobs.perform_one("recovery",self.workspace.pk),"succeeded")
        self.evidence.refresh_from_db()
        self.assertEqual(self.evidence.status,"purged")

    def test_legacy_page_cannot_bypass_workspace_shutdown(self):
        self.start()
        self.call("/",{},"POST",status=409)
