from .security_support import login as security_login
"""Durable jobs through session APIs and worker functions, with real source/evidence fixtures."""
import io
import json
import subprocess
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import Client, TestCase, override_settings
from django.db import OperationalError
from django.utils import timezone
from pypdf import PdfReader

from backend import jobs, library, models, planning, service
from .private_support import PrivateStorageTestMixin, evidence_path


@override_settings(LOCAL_DEV=False)
class JobTests(PrivateStorageTestMixin, TestCase):
    def test_existing_control_snapshot_shape_does_not_gain_null_publication(self):
        self.ready()
        first=self.call(self.path+"/runs",{},"POST")
        snapshot=json.loads(models.Run.objects.get(pk=first["id"]).snapshot)
        self.assertNotIn("publication_id",snapshot["case"])
        self.assertEqual(self.call(self.path+"/runs",{},"POST")["id"],first["id"])

    def setUp(self):
        super().setUp()
        self.reviewer, self.rc = self.account("reviewer")
        self.owner, self.oc = self.account("owner")
        self.approver, self.pc = self.account("approver")
        self.viewer, self.vc = self.account("viewer")
        self.other, self.xc = self.account("other")
        self.workspace = models.Workspace.objects.create(name="Job fixture", created_by=self.reviewer)
        self.other_workspace = models.Workspace.objects.create(name="Other workspace", created_by=self.other)
        for user, role in ((self.reviewer,"owner"),(self.owner,"contributor"),(self.approver,"reviewer"),(self.viewer,"viewer")):
            models.Membership.objects.create(workspace=self.workspace,user=user,role=role)
        models.Membership.objects.create(workspace=self.other_workspace,user=self.other,role="owner")
        source = next((library.ROOT/"library/PDFs").glob("B02_*.pdf"))
        models.Edition.objects.create(hash=planning.B02,title="CBN bank framework 2024",ids="B02",format=".pdf",
            quality="research_copy",original=source.read_bytes())
        pdf = PdfReader(source)
        for loc,page in (("III.1.1.b",34),("page:5",5)):
            models.Passage.objects.create(id=planning.B02+"/"+loc,edition_id=planning.B02,page=page,locator=loc,
                text=pdf.pages[page-1].extract_text(),quality="extracted")
        models.ProvisionHistory.objects.create(series="B02.III.1.1.b",start_date="2024-07-01",
            passage_id=planning.B02+"/III.1.1.b",date_basis_id=planning.B02+"/page:5",recorded_by="fixture",rationale="Test")
        models.Control.objects.create(id="C08",title="Access review",mapping="B02",owner_evidence="",procedure="")
        self.scope = dict(entity="Fictional Job Bank",application="Settlement Desk",environment="production",
            start="2026-04-01",end="2026-06-30")
        self.cid = self.call("/assessments",self.scope,"POST",self.oc)["id"]
        self.path = "/assessments/"+self.cid
        self.rows = [dict(kind="schedule",cadence="quarterly",at="2026-06-20T09:00:00+01:00",
            **{k:self.scope[k] for k in ("entity","application","environment")})]
        self.data = json.dumps(self.rows).encode()

    def account(self,name):
        user=get_user_model().objects.create(username=name+"@example.com",email=name+"@example.com")
        models.AccountProfile.objects.create(user=user,email_verified=True)
        client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost")
        security_login(client,user)
        return user,client

    def call(self,path,body=None,method="GET",client=None,status=200,key=None,workspace=None):
        client=client or self.rc
        headers={"HTTP_X_WORKSPACE_ID":str(workspace or self.workspace.pk)}
        if method!="GET":
            headers["HTTP_X_CSRFTOKEN"]=client.get("/v1/auth/csrf").json()["csrfToken"]
        if key:
            headers["HTTP_IDEMPOTENCY_KEY"]=key
        raw=body if isinstance(body,bytes) else json.dumps(body or {})
        response=client.generic(method,path if path.startswith("/v1/") else "/v1"+path,data=raw,
            content_type="application/octet-stream" if isinstance(body,bytes) else "application/json",**headers)
        self.assertEqual(response.status_code,status,response.content[:800])
        return response.json()

    def upload(self,data=None,name="fixture.json",**kwargs):
        return self.call(self.path+"/evidence/jobs?filename="+name,self.data if data is None else data,"POST",
            kwargs.pop("client",self.oc),status=kwargs.pop("status",202),**kwargs)

    def read(self,job):
        return self.call("/jobs/"+job["id"])

    def ready(self):
        version=self.call(self.path+"/evidence?filename=fixture.json",self.data,"POST",self.oc)
        preview=self.call(self.path+"/evaluate",{},"POST")
        self.call(self.path+"/facts",preview["confirmation_input"],"PUT")
        return version

    def assessment(self,version,revision=1,**kwargs):
        return self.call(self.path+"/runs/jobs",dict(fact_revision=revision,evidence_versions=[version["id"]]),
            "POST",status=kwargs.pop("status",202),**kwargs)

    def approved_report(self):
        self.ready()
        run=self.call(self.path+"/runs",{},"POST")
        report=self.call("/reports",dict(title="Fictional job report",run_ids=[run["id"]]),"POST")
        return self.call("/reports/"+report["id"]+"/review",dict(snapshot_sha256=report["snapshot_sha256"],
            outcome="approved",reason="Reviewed bounded fictional evidence",acknowledge_limitations=True),"POST",self.pc)

    def test_upload_is_durable_before_extraction_and_facts_require_review(self):
        job=self.upload()
        self.assertEqual(job["status"],"queued")
        version=models.Evidence.objects.get(pk=job["input"]["evidence_id"])
        self.assertEqual(evidence_path(version.pk).read_bytes(),self.data)
        self.assertEqual(bytes(version.original),b"")
        self.assertEqual(version.status,"queued")
        self.assertEqual(models.Exhibit.objects.count(),0)
        self.call(self.path+"/evaluate",{},"POST",status=409)
        self.call(self.path+"/facts",dict(base_revision=0,versions=[version.pk],facts=[]),"PUT",status=409)
        self.assertEqual(jobs.perform_one("fixture-worker"),"succeeded")
        result=self.read(job)
        self.assertEqual(result["result"]["evidence_id"],version.pk)
        self.assertEqual(result["result"]["rows"],1)
        self.assertTrue(result["result"]["requires_fact_review"])
        self.assertEqual((models.Confirmation.objects.count(),models.Run.objects.count()),(0,0))
        self.assertEqual(result["attempt_history"][0]["outcome"],"succeeded")
        self.assertEqual(self.call(self.path+"/facts/candidates")["facts"][0]["cadence"],"quarterly")

    def test_duplicates_idempotency_aliases_and_original_request_replay(self):
        first=self.upload(key="upload-a")
        second=self.upload(key="upload-b")
        self.assertEqual(first["id"],second["id"])
        self.assertEqual((models.BackgroundJob.objects.count(),models.Evidence.objects.count(),models.JobRequest.objects.count()),(1,1,2))
        self.upload(data=b"different",key="upload-b",status=409)
        self.assertEqual(models.Evidence.objects.count(),1)
        jobs.perform_one("fixture")
        self.assertEqual(self.upload(key="upload-a",status=200)["status"],"succeeded")
        latest=self.upload(data=json.dumps([{**self.rows[0],"cadence":"monthly"}]).encode())
        self.assertNotEqual(latest["id"],first["id"])
        replay=self.upload(key="upload-a",status=200)
        self.assertEqual(replay["id"],first["id"])
        self.assertEqual(models.Evidence.objects.count(),2)

    def test_invalid_document_fails_once_without_publishing_rows(self):
        job=self.upload(data=b"%PDF-broken",name="broken.pdf")
        self.assertEqual(jobs.perform_one("fixture"),"failed")
        result=self.read(job)
        self.assertEqual((result["error_code"],result["retryable"],result["attempts"]),("invalid_document",False,1))
        self.assertEqual(models.Evidence.objects.get().status,"rejected")
        self.assertEqual(models.Exhibit.objects.count(),0)
        self.call("/jobs/"+job["id"]+"/retry",{},"POST",status=409)
        self.assertEqual(self.upload(data=b"%PDF-broken",name="broken.pdf",status=200)["id"],job["id"])

    def test_transient_retry_delay_then_success_and_bounded_manual_retries(self):
        job=self.upload()
        with patch("backend.jobs.extract",side_effect=OSError("sensitive server path and secret")):
            self.assertEqual(jobs.perform_one("fixture"),"retry_wait")
        result=self.read(job)
        self.assertEqual(result["error_code"],"processing_error")
        self.assertNotIn("secret",json.dumps(result))
        self.assertIsNone(jobs.perform_one("fixture"))
        models.BackgroundJob.objects.update(available_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(jobs.perform_one("fixture"),"succeeded")
        self.assertEqual(self.read(job)["attempts"],2)
        self.assertEqual(models.Exhibit.objects.count(),1)
        another=self.upload(data=b"new text",name="other.txt")
        for attempt in range(1,6):
            models.BackgroundJob.objects.filter(pk=another["id"]).update(available_at=timezone.now()-timedelta(seconds=1))
            with patch("backend.jobs.extract",side_effect=OSError("fixture failure")):
                outcome=jobs.perform_one("fixture")
            if attempt>=3:
                self.assertEqual(outcome,"failed")
                self.call("/jobs/"+another["id"]+"/retry",{},"POST",self.oc,status=202 if attempt<5 else 409)
        self.assertEqual(self.read(another)["attempts"],5)

    def test_expired_lease_is_recovered_and_stale_worker_cannot_commit(self):
        job=self.upload()
        old=jobs.claim("worker-a")
        prepared=jobs.prepare(old)
        self.assertIsNone(jobs.claim("worker-b"))
        models.BackgroundJob.objects.filter(pk=old.pk).update(lease_until=timezone.now()-timedelta(seconds=1))
        current=jobs.claim("worker-b")
        self.assertEqual(current.pk,old.pk)
        self.assertNotEqual(current.lease_token,old.lease_token)
        self.assertFalse(jobs.complete(old.pk,old.lease_token,prepared))
        self.assertEqual(models.Exhibit.objects.count(),0)
        self.assertTrue(jobs.complete(current.pk,current.lease_token,jobs.prepare(current)))
        self.assertFalse(jobs.fail(old.pk,old.lease_token,"processing_error",True))
        history=self.read(job)["attempt_history"]
        self.assertEqual([h["outcome"] for h in history],["lease_expired","succeeded"])

    def test_lease_expiry_during_commit_rolls_back_exhibits_and_status(self):
        self.upload()
        job=jobs.claim("fixture")
        prepared=jobs.prepare(job)
        started=timezone.now()
        expired=job.lease_until+timedelta(seconds=1)
        expired_after_writes=False
        def commit_clock():
            nonlocal expired_after_writes
            # Advance at the observable write boundary, not an incidental count of
            # calls shared with Django's auto_now metadata. Keep it expired thereafter.
            expired_after_writes |= models.Exhibit.objects.filter(version_id=job.evidence_id).exists()
            return expired if expired_after_writes else started
        with patch("backend.jobs.timezone.now",side_effect=commit_clock):
            with self.assertRaises(jobs.LostLease):
                jobs.complete(job.pk,job.lease_token,prepared)
        self.assertTrue(expired_after_writes)
        self.assertEqual(models.Exhibit.objects.count(),0)
        self.assertFalse(models.EvidenceExtraction.objects.filter(evidence_id=job.evidence_id).exists())
        self.assertEqual(models.Evidence.objects.get().status,"processing")
        self.assertEqual(models.BackgroundJob.objects.get().status,"running")

    def test_running_cancellation_discards_result_and_explicit_retry_keeps_history(self):
        job=self.upload()
        claimed=jobs.claim("fixture")
        prepared=jobs.prepare(claimed)
        self.call("/jobs/"+job["id"]+"/cancel",{},"POST",self.oc)
        self.assertFalse(jobs.complete(claimed.pk,claimed.lease_token,prepared))
        self.assertEqual(models.Evidence.objects.get().status,"processing_cancelled")
        self.assertIsNone(jobs.claim("other-worker"))
        self.call("/jobs/"+job["id"]+"/retry",{},"POST",self.oc,status=202)
        self.assertEqual(jobs.perform_one("fixture"),"succeeded")
        self.assertEqual([a["outcome"] for a in self.read(job)["attempt_history"]],["cancelled","succeeded"])

    def test_revocation_is_rechecked_and_reviewer_can_explicitly_adopt_retry(self):
        job=self.upload()
        models.Membership.objects.filter(workspace=self.workspace,user=self.owner).update(active=False)
        self.assertEqual(jobs.perform_one("fixture"),"failed")
        self.assertEqual(self.read(job)["error_code"],"authorization_changed")
        self.assertTrue(self.read(job)["retryable"])
        self.call("/jobs/"+job["id"]+"/retry",{},"POST",status=202)
        self.assertEqual(jobs.perform_one("fixture"),"succeeded")
        result=self.read(job)
        self.assertEqual(result["requested_by_user_id"],self.owner.pk)
        self.assertEqual(result["execution_user_id"],self.reviewer.pk)
        self.assertEqual(models.Evidence.objects.get().actor,"user:"+str(self.owner.pk))

    def test_role_change_after_extraction_prevents_publication(self):
        job=self.upload()
        original=jobs.prepare
        def prepare_then_revoke(record):
            result=original(record)
            models.Membership.objects.filter(workspace=self.workspace,user=self.owner).update(role="viewer")
            return result
        with patch("backend.jobs.prepare",side_effect=prepare_then_revoke):
            self.assertEqual(jobs.perform_one("fixture"),"failed")
        self.assertEqual(models.Exhibit.objects.count(),0)
        self.assertEqual(self.read(job)["error_code"],"authorization_changed")

    def test_publication_failure_is_atomic_and_retry_does_not_duplicate_rows(self):
        job=self.upload()
        original=models.BackgroundJob.save
        def save_once_failed(record,*args,**kwargs):
            if record.status=="succeeded":
                raise RuntimeError("Fixture commit failure")
            return original(record,*args,**kwargs)
        with patch.object(models.BackgroundJob,"save",save_once_failed):
            self.assertEqual(jobs.perform_one("fixture"),"retry_wait")
        self.assertEqual(models.Exhibit.objects.count(),0)
        models.BackgroundJob.objects.update(available_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(jobs.perform_one("fixture"),"succeeded")
        self.assertEqual(models.Exhibit.objects.count(),1)

    def test_superseded_upload_is_archived_and_current_candidates_use_new_version(self):
        first=self.upload()
        second=self.upload(data=json.dumps([{**self.rows[0],"cadence":"monthly"}]).encode())
        jobs.perform_one("fixture")
        self.call(self.path+"/evaluate",{},"POST",status=409)
        jobs.perform_one("fixture")
        facts=self.call(self.path+"/facts/candidates")["facts"]
        self.assertEqual([f["cadence"] for f in facts],["monthly"])
        self.assertEqual(facts[0]["version"],second["input"]["evidence_id"])
        self.assertNotEqual(first["input"]["evidence_id"],second["input"]["evidence_id"])

    def test_previously_processed_upload_is_reused_without_changing_confirmed_facts(self):
        version=self.ready()
        before=self.call(self.path+"/facts")
        queued=self.upload()
        with patch("backend.jobs.extract",side_effect=AssertionError("Do not reparse confirmed evidence")):
            self.assertEqual(jobs.perform_one("fixture"),"succeeded")
        self.assertEqual(self.read(queued)["result"]["evidence_id"],version["id"])
        self.assertEqual(self.call(self.path+"/facts"),before)

    def test_assessment_jobs_pin_revision_and_reject_stale_input(self):
        version=self.ready()
        job=self.assessment(version,key="run-one")
        self.assertEqual(self.assessment(version)["id"],job["id"])
        facts=self.call(self.path+"/facts")
        self.call(self.path+"/facts",dict(base_revision=1,versions=facts["versions"],facts=facts["facts"]),"PUT")
        self.assertEqual(jobs.perform_one("fixture"),"failed")
        self.assertEqual(self.read(job)["error_code"],"stale_inputs")
        self.assertEqual(models.Run.objects.count(),0)
        current=self.assessment(version,revision=2)
        self.assertEqual(jobs.perform_one("fixture"),"succeeded")
        self.assertEqual(models.Run.objects.count(),1)
        run=self.read(current)["result"]["run_id"]
        self.assertEqual(self.call(self.path+"/runs/"+run)["fact_revision"],2)
        self.assessment(version,revision=2,key="run-one",status=409)

    def test_rule_changes_block_queued_assessment_and_queue_permission_is_enforced(self):
        version=self.ready()
        self.assessment(version,client=self.oc,status=403)
        job=self.assessment(version)
        with patch("backend.rules.VERSION","C08/2"):
            self.assertEqual(jobs.perform_one("fixture"),"failed")
        self.assertEqual(self.read(job)["error_code"],"stale_rule")
        self.assertEqual(models.Run.objects.count(),0)

    def test_export_job_pins_approved_report_and_reuses_existing_artifact(self):
        report=self.approved_report()
        path="/reports/"+report["id"]+"/export/jobs"
        job=self.call(path,{},"POST",status=202,key="export-one")
        self.assertEqual(self.call(path,{},"POST",status=202)["id"],job["id"])
        self.assertEqual(jobs.perform_one("fixture"),"succeeded")
        result=self.read(job)["result"]
        self.assertEqual(result["sha256"],models.AuditPack.objects.get().sha256)
        self.assertEqual(models.AuditPack.objects.count(),1)
        self.assertEqual(self.call(path,{},"POST",key="export-one")["id"],job["id"])

    def test_withdrawal_during_archive_preparation_prevents_publication(self):
        report=self.approved_report()
        job=self.call("/reports/"+report["id"]+"/export/jobs",{},"POST",status=202)
        original=jobs.prepare
        def prepare_then_withdraw(record):
            prepared=original(record)
            self.call("/reports/"+report["id"]+"/withdraw",{"reason":"Fixture withdrawal"},"POST")
            return prepared
        with patch("backend.jobs.prepare",side_effect=prepare_then_withdraw):
            self.assertEqual(jobs.perform_one("fixture"),"failed")
        self.assertEqual(self.read(job)["error_code"],"stale_inputs")
        self.assertEqual(models.AuditPack.objects.count(),0)

    def test_real_pdf_worker_and_corrupted_original_integrity_check(self):
        data=(library.ROOT/"evaluation/C08/manual-test/Complete-access-review.pdf").read_bytes()
        job=self.upload(data=data,name="complete.pdf")
        self.assertEqual(jobs.perform_one("fixture"),"succeeded")
        self.assertGreater(self.read(job)["result"]["rows"],0)
        second=self.upload(name="fixture.json")
        evidence_path(second["input"]["evidence_id"]).write_bytes(b"tampered")
        self.assertEqual(jobs.perform_one("fixture"),"failed")
        self.assertEqual(self.read(second)["error_code"],"evidence_integrity")

    def test_job_visibility_controls_health_and_worker_command(self):
        job=self.upload()
        self.call("/jobs/"+job["id"],client=self.xc,workspace=self.other_workspace.pk,status=404)
        self.assertEqual(self.call("/jobs",client=self.xc,workspace=self.other_workspace.pk)["count"],0)
        self.upload(client=self.vc,status=403)
        self.call("/jobs/"+job["id"]+"/cancel",{},"POST",self.vc,status=403)
        self.call("/jobs/health",client=self.oc,status=403)
        self.assertEqual(self.call("/jobs/health")["ready"],1)
        response=self.oc.post("/v1/jobs/"+job["id"]+"/cancel",data="{}",content_type="application/json",
            HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(response.status_code,403)
        for query in ("?limit=101","?status=invalid","?kind=unknown"):
            self.call("/jobs"+query,status=400)
        output=io.StringIO()
        call_command("process_jobs","--once",stdout=output)
        self.assertEqual(json.loads(output.getvalue())["outcomes"],{"succeeded":1})
        for kwargs in (dict(limit=0),dict(lease_seconds=5),dict(poll_seconds=31)):
            with self.assertRaises(CommandError):
                call_command("process_jobs",**kwargs)

    def test_pdf_timeout_is_retryable_and_does_not_reject_the_original(self):
        data=(library.ROOT/"evaluation/C08/manual-test/Access-review-policy.pdf").read_bytes()
        job=self.upload(data=data,name="policy.pdf")
        with patch("backend.evidence.subprocess.run",side_effect=subprocess.TimeoutExpired("fixture",20)):
            self.assertEqual(jobs.perform_one("fixture"),"retry_wait")
        self.assertEqual(self.read(job)["error_code"],"extractor_unavailable")
        self.assertEqual(models.Evidence.objects.get().status,"queued")
        models.BackgroundJob.objects.update(available_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(jobs.perform_one("fixture"),"succeeded")

    def test_expired_attempts_stop_at_budget_and_can_be_retried_explicitly(self):
        job=self.upload()
        for _ in range(3):
            claimed=jobs.claim("interrupted-worker")
            self.assertIsNotNone(claimed)
            models.BackgroundJob.objects.filter(pk=claimed.pk).update(lease_until=timezone.now()-timedelta(seconds=1))
        self.assertIsNone(jobs.claim("recovery-worker"))
        result=self.read(job)
        self.assertEqual((result["status"],result["attempts"]),("failed",3))
        self.assertEqual([a["outcome"] for a in result["attempt_history"]],["lease_expired"]*3)
        self.call("/jobs/"+job["id"]+"/retry",{},"POST",status=202)
        self.assertEqual(jobs.perform_one("recovery-worker"),"succeeded")

    def test_workspace_worker_scope_and_health_do_not_include_another_tenant(self):
        own=self.upload()
        other_case=self.call("/assessments",self.scope,"POST",self.xc,workspace=self.other_workspace.pk)["id"]
        foreign=self.call("/assessments/"+other_case+"/evidence/jobs?filename=foreign.json",self.data,"POST",self.xc,
            status=202,workspace=self.other_workspace.pk)
        claimed=jobs.claim("tenant-worker",workspace=self.workspace.pk)
        self.assertEqual(str(claimed.pk),own["id"])
        self.assertIsNone(jobs.claim("tenant-worker",workspace=self.workspace.pk))
        models.BackgroundJob.objects.filter(pk=claimed.pk).update(lease_until=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.call("/jobs/health")["expired_leases"],1)
        jobs.recover_expired(workspace=self.other_workspace.pk)
        self.assertEqual(models.BackgroundJob.objects.get(pk=own["id"]).status,"running")
        self.assertEqual(models.BackgroundJob.objects.get(pk=foreign["id"]).status,"queued")

    def test_export_worker_reuses_an_artifact_created_while_queued(self):
        report=self.approved_report()
        job=self.call("/reports/"+report["id"]+"/export/jobs",{},"POST",status=202)
        pack=self.call("/reports/"+report["id"]+"/export",{},"POST")
        with patch("backend.jobs.reporting.archive_for",side_effect=AssertionError("Do not rebuild existing audit pack")):
            self.assertEqual(jobs.perform_one("fixture"),"succeeded")
        self.assertEqual(self.read(job)["result"]["export_id"],pack["id"])
        self.assertEqual(models.AuditPack.objects.count(),1)

    def test_processing_evidence_cannot_be_submitted_as_a_fix(self):
        self.ready()
        run=self.call(self.path+"/runs",{},"POST")
        task=self.call(self.path+"/runs/"+run["id"]+"/tasks",dict(owner_user_id=self.owner.pk,
            due_date="2026-12-20",gap_indices=[0]),"POST")["tasks"][0]
        self.upload(data=b"new fix evidence",name="fix.txt")
        versions=self.call(self.path+"/evidence")
        self.call("/tasks/"+task["id"]+"/submissions",dict(base_revision=task["revision"],
            evidence_versions=[v["id"] for v in versions],note="Fix still processing"),"POST",self.oc,status=409)

    def test_worker_handles_database_outage_without_leaking_connection_details(self):
        with patch("backend.management.commands.process_jobs.perform_one",side_effect=OperationalError("private database path")):
            with self.assertRaisesMessage(CommandError,"Database unavailable"):
                call_command("process_jobs","--once")
            output,errors=io.StringIO(),io.StringIO()
            with patch("backend.management.commands.process_jobs.time.sleep",side_effect=KeyboardInterrupt):
                call_command("process_jobs","--watch",stdout=output,stderr=errors)
            self.assertIn("retry polling",errors.getvalue())
            self.assertNotIn("private database path",errors.getvalue())
