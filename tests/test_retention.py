from .security_support import login as security_login
"""Permission, hold propagation and irreversible-file recovery in isolated private roots."""
from datetime import date, datetime, timedelta, timezone as dt_timezone
import io
import json
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from pypdf import PdfReader

from backend import jobs, library, models, planning, private_storage, retention, service
from .private_support import PrivateStorageTestMixin, evidence_path


@override_settings(LOCAL_DEV=False)
class RetentionTests(PrivateStorageTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        clock=patch("backend.retention.timezone.localdate",return_value=date(2026,12,2))
        clock.start()
        self.addCleanup(clock.stop)
        self.manager,self.mc=self.account("manager")
        self.admin,self.ac=self.account("admin")
        self.reviewer,self.rc=self.account("reviewer")
        self.contributor,self.cc=self.account("contributor")
        self.viewer,self.vc=self.account("viewer")
        self.other,self.oc=self.account("other")
        self.workspace=models.Workspace.objects.create(name="Retention fixture",created_by=self.manager)
        self.foreign=models.Workspace.objects.create(name="Other workspace",created_by=self.other)
        for user,role in ((self.manager,"owner"),(self.admin,"admin"),(self.reviewer,"reviewer"),
                          (self.contributor,"contributor"),(self.viewer,"viewer")):
            models.Membership.objects.create(workspace=self.workspace,user=user,role=role)
        models.Membership.objects.create(workspace=self.foreign,user=self.other,role="owner")
        source=next((library.ROOT/"library/PDFs").glob("B02_*.pdf"))
        models.Edition.objects.create(hash=planning.B02,title="CBN fixture source",ids="B02",format=".pdf",quality="research_copy",original=source.read_bytes())
        pdf=PdfReader(source)
        for loc,page in (("III.1.1.b",34),("page:5",5)):
            models.Passage.objects.create(id=planning.B02+"/"+loc,edition_id=planning.B02,page=page,locator=loc,
                text=pdf.pages[page-1].extract_text(),quality="extracted")
        models.ProvisionHistory.objects.create(series="B02.III.1.1.b",start_date="2024-07-01",
            passage_id=planning.B02+"/III.1.1.b",date_basis_id=planning.B02+"/page:5",recorded_by="fixture",rationale="Test")
        models.Control.objects.create(id="C08",title="Access review",mapping="B02",owner_evidence="",procedure="")
        self.scope=dict(entity="Fictional Retention Bank",application="Settlement Desk",environment="production",start="2026-04-01",end="2026-06-30")
        self.cid=self.call("/assessments",self.scope,"POST",self.cc)["id"]
        self.path="/assessments/"+self.cid
        self.data=json.dumps([dict(kind="schedule",cadence="quarterly",at="2026-06-20T09:00:00+01:00",
            **{k:self.scope[k] for k in ("entity","application","environment")})]).encode()
        self.evidence=self.upload()
        preview=self.call(self.path+"/evaluate",{},"POST")
        self.run=self.call(self.path+"/evaluate",preview["confirmation_input"],"POST")
        self.source_snapshot=models.Run.objects.get(pk=self.run["run_id"]).snapshot
        self.fact_snapshot=models.Confirmation.objects.get(case_id=self.cid).facts

    def account(self,name):
        user=get_user_model().objects.create(username=name+"@example.com",email=name+"@example.com")
        models.AccountProfile.objects.create(user=user,email_verified=True)
        client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost")
        security_login(client,user)
        return user,client

    def call(self,path,body=None,method="GET",client=None,status=200,workspace=None,key=None,binary=False):
        client=client or self.mc
        headers={"HTTP_X_WORKSPACE_ID":str(workspace or self.workspace.pk)}
        if method!="GET":
            headers["HTTP_X_CSRFTOKEN"]=client.get("/v1/auth/csrf").json()["csrfToken"]
        if key:
            headers["HTTP_IDEMPOTENCY_KEY"]=key
        response=client.generic(method,path if path.startswith("/v1/") else "/v1"+path,
            data=body if isinstance(body,bytes) else json.dumps(body or {}),
            content_type="application/octet-stream" if isinstance(body,bytes) else "application/json",**headers)
        self.assertEqual(response.status_code,status,response.content[:1000])
        return response if binary else response.json()

    def upload(self,name="fixture.json"):
        version=self.call(self.path+"/evidence?filename="+name,self.data,"POST",self.cc)
        models.Evidence.objects.filter(pk=version["id"]).update(created="2026-10-01T00:00:00+00:00")
        return version

    def policy(self,**kwargs):
        current=self.call("/retention/policy")["current"]
        body=dict(base_revision=current["revision"],enabled=True,evidence_days=30,export_days=30,rationale="Fictional customer retention decision")
        body.update(kwargs)
        return self.call("/retention/policy",body,"PUT")

    def preview(self,ids=None,exports=None,**kwargs):
        return self.call("/retention/previews",dict(evidence_ids=ids if ids is not None else [self.evidence["id"]],
            export_ids=exports or [],reason="Reviewed fictional content-retention request"),"POST",**kwargs)

    def queue(self,preview,**kwargs):
        body=dict(preview_sha256=preview["snapshot_sha256"],acknowledge_scope=True)
        body.update(kwargs.pop("body",{}))
        return self.call("/retention/previews/"+preview["id"]+"/purge/jobs",body,"POST",status=kwargs.pop("status",202),**kwargs)

    def receipt(self,preview):
        return self.call("/retention/previews/"+preview["id"]+"/purge")

    def hold(self,scope="workspace",target=None):
        return self.call("/retention/holds",dict(scope=scope,target_id=target,reason="Fictional preservation requirement",reference="TEST-HOLD"),"POST")

    def release(self,hold):
        return self.call("/retention/holds/"+hold["id"]+"/release",dict(reason="Authorised fixture release"),"POST")

    def report(self,export=True):
        report=self.call("/reports",dict(title="Fictional retained report",run_ids=[self.run["run_id"]]),"POST")
        self.call("/reports/"+report["id"]+"/review",dict(snapshot_sha256=report["snapshot_sha256"],outcome="approved",
            reason="Reviewed fixture limitations",acknowledge_limitations=True),"POST",self.rc)
        if not export:
            return report,None
        pack=self.call("/reports/"+report["id"]+"/export",{},"POST")
        models.AuditPack.objects.filter(pk=pack["id"]).update(created_at=datetime(2026,10,1,tzinfo=dt_timezone.utc))
        return report,pack

    def test_default_disabled_and_versioned_policy_validation(self):
        self.assertEqual(self.call("/retention/policy")["current"]["revision"],0)
        preview=self.preview()
        self.assertFalse(preview["snapshot"]["eligible"])
        self.queue(preview,status=409)
        self.assertTrue(evidence_path(self.evidence["id"]).exists())
        self.policy()
        self.policy(enabled=False)
        self.assertEqual(len(self.call("/retention/policy")["history"]),2)
        self.call("/retention/policy",dict(base_revision=1,enabled=True,evidence_days=30,export_days=30,rationale="Stale"),"PUT",status=409)
        for field,value in (("evidence_days",0),("export_days",True),("evidence_days",36501)):
            body=dict(base_revision=2,enabled=True,evidence_days=30,export_days=30,rationale="Invalid fixture")
            body[field]=value
            self.call("/retention/policy",body,"PUT",status=400)

    def test_preview_then_purge_removes_payloads_but_preserves_historical_records(self):
        self.policy()
        models.Evidence.objects.filter(pk=self.evidence["id"]).update(original=self.data)  # Historical dual copy.
        path=evidence_path(self.evidence["id"])
        preview=self.preview()
        self.assertTrue(preview["snapshot"]["eligible"])
        self.assertEqual(preview["snapshot"]["targets"][0]["references"]["run_ids"],[self.run["run_id"]])
        self.assertEqual(preview["snapshot"]["effects"]["confirmed_facts"],"retain")
        self.queue(preview,body={"acknowledge_scope":False},status=400)
        self.queue(preview,body={"preview_sha256":"wrong"},status=409)
        job=self.queue(preview,key="purge-one")
        self.assertEqual(self.queue(preview,key="purge-one")["id"],job["id"])
        self.assertIsNone(self.receipt(preview)["started_at"])
        self.assertEqual(jobs.perform_one("purge-worker"),"succeeded")
        self.assertFalse(path.exists())
        version=models.Evidence.objects.get(pk=self.evidence["id"])
        self.assertEqual((version.status,bytes(version.original)),("purged",b""))
        self.assertIsNotNone(version.purged_at)
        self.assertEqual(models.Exhibit.objects.count(),0)
        self.assertEqual(models.Run.objects.get(pk=self.run["run_id"]).snapshot,self.source_snapshot)
        self.assertEqual(models.Confirmation.objects.get(case_id=self.cid).facts,self.fact_snapshot)
        self.call(self.path+"/evidence/"+version.pk+"/original",status=410)
        self.assertFalse(self.call(self.path+"/evidence/"+version.pk)["content_available"])
        self.assertEqual(self.call(self.path+"/runs/"+self.run["run_id"]+"/report")["current_evidence_states"][0]["storage_state"],"purged")
        # Antivirus routes were removed; the retired endpoint remains unavailable.
        self.call(self.path+"/evidence/"+version.pk+"/scan",{},"POST",status=404)
        self.assertEqual(self.receipt(preview)["items"][0]["status"],"complete")
        self.assertTrue(models.AccessEvent.objects.filter(operation="content_purged").exists())

    def test_legal_holds_all_scopes_protect_original_and_cached_copies(self):
        self.policy()
        report,pack=self.report()
        for scope,target in (("workspace",None),("assessment",self.cid),("evidence",self.evidence["id"]),("report",report["id"])):
            hold=self.hold(scope,target)
            preview=self.preview()
            self.assertFalse(preview["snapshot"]["eligible"])
            self.assertTrue(all(hold["id"] in t["legal_hold_ids"] for t in preview["snapshot"]["targets"]))
            self.queue(preview,status=409)
            self.assertFalse(self.preview(ids=[],exports=[pack["id"]])["snapshot"]["eligible"])
            self.release(hold)
            self.assertTrue(self.preview()["snapshot"]["eligible"])
        self.assertEqual(models.HoldRelease.objects.count(),4)
        self.call("/retention/holds/"+hold["id"]+"/release",dict(reason="Again"),"POST",status=409)

    def test_dependent_export_retention_blocks_whole_purge_until_eligible(self):
        self.policy(export_days=None)
        report,pack=self.report()
        preview=self.preview()
        self.assertEqual(len(preview["snapshot"]["targets"]),2)
        self.assertFalse(preview["snapshot"]["eligible"])
        self.policy()
        preview=self.preview()
        self.queue(preview)
        self.assertEqual(jobs.perform_one("purge-worker"),"succeeded")
        artifact=models.AuditPack.objects.get(pk=pack["id"])
        self.assertEqual((artifact.content_status,bytes(artifact.archive)),("purged",b""))
        self.assertEqual(len(self.receipt(preview)["items"]),2)
        self.call(pack["download_url"],status=410)
        self.call("/reports/"+report["id"]+"/export",{},"POST",status=410)
        saved=self.call("/reports/"+report["id"])
        self.assertEqual(saved["snapshot_sha256"],report["snapshot_sha256"])
        self.assertEqual(saved["current_evidence_states"][0]["processing_status"],"purged")

    def test_export_only_purge_keeps_evidence_and_assessment(self):
        self.policy(evidence_days=None)
        _,pack=self.report()
        path=evidence_path(self.evidence["id"])
        preview=self.preview(ids=[],exports=[pack["id"]])
        self.queue(preview)
        self.assertEqual(jobs.perform_one("purge-worker"),"succeeded")
        self.assertTrue(path.exists())
        self.assertEqual(models.Evidence.objects.get().status,"ready_for_review")
        self.assertEqual(models.Exhibit.objects.count(),1)

    def test_policy_change_hold_and_expiry_are_rechecked_at_execution(self):
        self.policy()
        first=self.preview()
        job=self.queue(first)
        self.policy(enabled=False)
        self.assertEqual(jobs.perform_one("purge-worker"),"failed")
        self.assertEqual(self.call("/jobs/"+job["id"])["error_code"],"stale_preview")
        self.policy()
        second=self.preview()
        queued=self.queue(second)
        self.hold()
        self.assertEqual(jobs.perform_one("purge-worker"),"failed")
        self.assertEqual(self.call("/jobs/"+queued["id"])["error_code"],"stale_preview")
        self.release(self.call("/retention/holds")["holds"][0])
        third=self.preview()
        queued=self.queue(third)
        models.DeletionPreview.objects.filter(pk=third["id"]).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(jobs.perform_one("purge-worker"),"failed")
        self.assertEqual(self.call("/jobs/"+queued["id"])["error_code"],"preview_expired")
        self.assertTrue(evidence_path(self.evidence["id"]).exists())

    def test_hold_added_mid_batch_stops_remaining_deletion_and_explicit_retry_resumes(self):
        self.policy()
        second=self.upload("second.json")
        preview=self.preview(ids=[self.evidence["id"],second["id"]])
        job=self.queue(preview)
        original=retention.delete_item
        held=[]
        def delete_then_hold(record,item):
            original(record,item)
            if not held:
                held.append(self.hold())
        with patch("backend.retention.delete_item",side_effect=delete_then_hold):
            self.assertEqual(jobs.perform_one("purge-worker"),"failed")
        self.assertEqual(self.call("/jobs/"+job["id"])["error_code"],"purge_blocked")
        self.assertEqual(models.PurgeItem.objects.filter(status="complete").count(),1)
        self.assertEqual(models.PurgeItem.objects.filter(status="marked").count(),1)
        self.release(held[0])
        self.call("/jobs/"+job["id"]+"/retry",{},"POST",status=202)
        self.assertEqual(jobs.perform_one("purge-worker"),"succeeded")
        self.assertEqual(models.PurgeItem.objects.filter(status="complete").count(),2)

    def test_unlink_then_database_failure_recovers_from_committed_intent(self):
        self.policy()
        models.Evidence.objects.filter(pk=self.evidence["id"]).update(original=self.data)
        path=evidence_path(self.evidence["id"])
        preview=self.preview()
        job=self.queue(preview)
        original=models.Evidence.save
        def fail_after_unlink(record,*args,**kwargs):
            if record.status=="purged":
                raise RuntimeError("Fixture interrupted metadata commit")
            return original(record,*args,**kwargs)
        with patch.object(models.Evidence,"save",fail_after_unlink):
            self.assertEqual(jobs.perform_one("purge-worker"),"retry_wait")
        self.assertFalse(path.exists())
        version=models.Evidence.objects.get()
        self.assertEqual((version.status,bytes(version.original)),("purging",self.data))
        models.BackgroundJob.objects.filter(pk=job["id"]).update(available_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(jobs.perform_one("purge-worker"),"succeeded")
        self.assertFalse(self.receipt(preview)["items"][0]["file_was_present"])
        self.assertEqual(bytes(models.Evidence.objects.get().original),b"")

    def test_filesystem_failure_and_expired_lease_do_not_delete_without_authority(self):
        self.policy()
        path=evidence_path(self.evidence["id"])
        preview=self.preview()
        job=self.queue(preview)
        claimed=jobs.claim("purge-worker")
        execution=retention.begin(claimed)
        models.BackgroundJob.objects.filter(pk=claimed.pk).update(lease_until=timezone.now()-timedelta(seconds=1))
        with self.assertRaises(jobs.LostLease):
            retention.delete_item(claimed,execution.items.get().pk)
        self.assertTrue(path.exists())
        with patch("pathlib.Path.unlink",side_effect=PermissionError("private-path-secret")):
            self.assertEqual(jobs.perform_one("recovery-worker"),"retry_wait")
        self.assertTrue(path.exists())
        self.assertNotIn("private-path-secret",json.dumps(self.call("/jobs/"+job["id"])))
        models.BackgroundJob.objects.filter(pk=job["id"]).update(available_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(jobs.perform_one("recovery-worker"),"succeeded")

    def test_permission_workspace_csrf_and_executor_rechecks(self):
        self.policy()
        preview=self.preview()
        self.queue(preview,client=self.rc,status=403)
        self.queue(preview,client=self.cc,status=403)
        self.call("/retention/policy",client=self.cc,status=403)
        self.call("/retention/previews/"+preview["id"],client=self.oc,workspace=self.foreign.pk,status=404)
        self.preview(client=self.oc,workspace=self.foreign.pk,status=404)
        response=self.mc.post("/v1/retention/previews/"+preview["id"]+"/purge/jobs",data="{}",content_type="application/json",
            HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(response.status_code,403)
        job=self.queue(preview)
        self.call("/jobs/"+job["id"]+"/cancel",{},"POST",self.rc,status=403)
        models.Membership.objects.filter(workspace=self.workspace,user=self.manager).update(active=False)
        self.assertEqual(jobs.perform_one("purge-worker"),"failed")
        self.assertTrue(evidence_path(self.evidence["id"]).exists())
        self.call("/jobs/"+job["id"]+"/retry",{},"POST",self.ac,status=202)
        self.assertEqual(jobs.perform_one("purge-worker"),"succeeded")

    def test_purge_cancels_inflight_export_and_prevents_stale_publication(self):
        self.policy()
        report,_=self.report(export=False)
        export=self.call("/reports/"+report["id"]+"/export/jobs",{},"POST",status=202)
        export_job=jobs.claim("export-worker")
        prepared=jobs.prepare(export_job)
        preview=self.preview()
        self.assertIn(export["id"],preview["snapshot"]["jobs_to_cancel"])
        self.queue(preview)
        self.assertEqual(jobs.perform_one("purge-worker"),"succeeded")
        self.assertFalse(jobs.complete(export_job.pk,export_job.lease_token,prepared))
        self.assertEqual(models.AuditPack.objects.count(),0)

    def test_purged_version_cannot_be_rescanned_or_backfilled_and_reupload_is_new_version(self):
        self.policy()
        preview=self.preview()
        self.queue(preview)
        jobs.perform_one("purge-worker")
        old=models.Evidence.objects.get()
        self.call(self.path+"/evidence/"+old.pk+"/scan",{},"POST",status=404)
        with self.assertRaises(service.Gone):
            private_storage.read(old.blob,str(self.workspace.pk),allow_quarantine=True)
        output=io.StringIO()
        call_command("migrate_private_documents",stdout=output)
        self.assertEqual(json.loads(output.getvalue()),dict(evidence=0,audit_packs=0))
        new=self.call(self.path+"/evidence?filename=fixture.json",self.data,"POST",self.cc)
        self.assertNotEqual(new["id"],old.pk)
        self.assertEqual(new["seq"],2)
        self.call(self.path+"/evidence/"+old.pk+"/original",status=410)

    def test_minimum_retention_is_not_overridden_by_acknowledgement(self):
        self.policy()
        models.Evidence.objects.filter(pk=self.evidence["id"]).update(created="2026-12-01T00:00:00+00:00")
        preview=self.preview()
        target=preview["snapshot"]["targets"][0]
        self.assertEqual(target["eligible_on"],"2026-12-31")
        self.assertIn("minimum_retention_not_elapsed",target["blockers"])
        self.queue(preview,status=409)
        self.assertTrue(evidence_path(self.evidence["id"]).exists())

    def test_cancelled_partial_intent_stops_unlink_until_explicit_retry(self):
        self.policy()
        path=evidence_path(self.evidence["id"])
        preview=self.preview()
        queued=self.queue(preview)
        claimed=jobs.claim("purge-worker")
        execution=retention.begin(claimed)
        self.call("/jobs/"+queued["id"]+"/cancel",{},"POST")
        with self.assertRaises(jobs.LostLease):
            retention.delete_item(claimed,execution.items.get().pk)
        self.assertTrue(path.exists())
        self.assertEqual(models.Evidence.objects.get().status,"purging")
        self.call("/jobs/"+queued["id"]+"/retry",{},"POST",status=202)
        self.assertEqual(jobs.perform_one("resume-worker"),"succeeded")
        self.assertFalse(path.exists())

    def test_policy_disabled_after_marking_preserves_bytes_until_authorised_resume(self):
        self.policy()
        preview=self.preview()
        queued=self.queue(preview)
        claimed=jobs.claim("purge-worker")
        execution=retention.begin(claimed)
        self.policy(enabled=False)
        with self.assertRaises(jobs.JobFailure) as blocked:
            retention.delete_item(claimed,execution.items.get().pk)
        self.assertEqual(blocked.exception.code,"purge_blocked")
        self.assertTrue(evidence_path(self.evidence["id"]).exists())
        jobs.fail(claimed.pk,claimed.lease_token,"purge_blocked",True,auto_retry=False)
        self.policy()
        self.call("/jobs/"+queued["id"]+"/retry",{},"POST",status=202)
        self.assertEqual(jobs.perform_one("resume-worker"),"succeeded")

    def test_invalid_storage_reference_cannot_delete_an_unselected_file(self):
        self.policy()
        selected_path=evidence_path(self.evidence["id"])
        control=selected_path.parent/"unselected-control"
        control.write_bytes(b"preserve this file")
        version=models.Evidence.objects.select_related("blob").get()
        key=version.blob.object_key
        preview=self.preview()
        queued=self.queue(preview)
        models.PrivateBlob.objects.filter(pk=version.blob_id).update(object_key="../../unselected-control")
        self.assertEqual(jobs.perform_one("purge-worker"),"failed")
        self.assertEqual(self.call("/jobs/"+queued["id"])["error_code"],"purge_integrity")
        self.assertEqual(control.read_bytes(),b"preserve this file")
        self.assertTrue(selected_path.exists())
        models.PrivateBlob.objects.filter(pk=version.blob_id).update(object_key=key)
        self.call("/jobs/"+queued["id"]+"/retry",{},"POST",status=202)
        self.assertEqual(jobs.perform_one("resume-worker"),"succeeded")
        self.assertEqual(control.read_bytes(),b"preserve this file")

    def test_legacy_database_only_payload_can_be_purged_without_creating_a_file(self):
        self.policy()
        eid=uuid4().hex
        version=models.Evidence.objects.create(id=eid,case_id=self.cid,filename="legacy.json",seq=1,digest=service.digest(self.data),
            original=self.data,status="ready_for_review",created="2026-10-01T00:00:00+00:00",actor="fixture")
        models.Exhibit.objects.create(version=version,locator="record:1",body=self.data.decode())
        preview=self.preview(ids=[eid])
        self.assertIsNone(preview["snapshot"]["targets"][0]["blob_id"])
        self.queue(preview)
        self.assertEqual(jobs.perform_one("purge-worker"),"succeeded")
        version.refresh_from_db()
        self.assertEqual((version.status,bytes(version.original)),("purged",b""))
        self.assertEqual(self.call(self.path+"/evidence/"+eid+"/storage")["storage"]["state"],"purged")
        self.call(self.path+"/evidence/"+eid+"/original",status=410)
        self.assertIsNone(version.blob_id)

    def test_report_hold_protects_another_reports_copy_of_the_same_evidence(self):
        self.policy()
        report,_=self.report()
        _,other_pack=self.report()
        hold=self.hold("report",report["id"])
        preview=self.preview(ids=[],exports=[other_pack["id"]])
        self.assertIn(hold["id"],preview["snapshot"]["targets"][0]["legal_hold_ids"])
        self.queue(preview,status=409)

    def test_assessment_hold_follows_remediation_evidence_across_periods(self):
        self.policy()
        case=self.call("/assessments",{**self.scope,"start":"2026-07-01","end":"2026-09-30"},"POST",self.cc)["id"]
        data=json.dumps([{**json.loads(self.data)[0],"at":"2026-07-20T09:00:00+01:00"}]).encode()
        fix=self.call("/assessments/"+case+"/evidence?filename=fix.json",data,"POST",self.cc)
        models.Evidence.objects.filter(pk=fix["id"]).update(created="2026-10-01T00:00:00+00:00")
        task=self.call(self.path+"/runs/"+self.run["run_id"]+"/tasks",dict(owner_user_id=self.contributor.pk,
            due_date="2026-12-20",gap_indices=[0]),"POST")["tasks"][0]
        self.call("/tasks/"+task["id"]+"/submissions",dict(base_revision=task["revision"],assessment_id=case,
            evidence_versions=[fix["id"]],note="Fictional later-period evidence"),"POST",self.cc)
        hold=self.hold("assessment",self.cid)
        self.assertIn(hold["id"],self.preview(ids=[fix["id"]])["snapshot"]["targets"][0]["legal_hold_ids"])
        self.release(hold)
        hold=self.hold("assessment",case)
        self.assertIn(hold["id"],self.preview()["snapshot"]["targets"][0]["legal_hold_ids"])

    def test_tampered_preview_or_invalid_selection_cannot_authorise_deletion(self):
        self.policy()
        for ids in ([],[self.evidence["id"],self.evidence["id"]],[{}]):
            self.preview(ids=ids,status=400)
        self.preview(ids=[uuid4().hex],status=404)
        preview=self.preview()
        self.queue(preview)
        changed={**preview["snapshot"],"targets":[]}
        models.DeletionPreview.objects.filter(pk=preview["id"]).update(snapshot=changed)
        self.assertEqual(jobs.perform_one("purge-worker"),"failed")
        self.assertTrue(evidence_path(self.evidence["id"]).exists())
