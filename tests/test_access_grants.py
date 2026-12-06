"""Scoped partner/support authority, tenant isolation, expiry and worker revocation."""
from datetime import timedelta
import base64
import io
import json
import zipfile
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from backend import delegation, jobs, models, private_storage, reporting, security, service
from .private_support import PrivateStorageTestMixin
from .security_support import login as security_login


@override_settings(LOCAL_DEV=False,PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AccessGrantTests(PrivateStorageTestMixin,TestCase):
    def setUp(self):
        super().setUp()
        self.owner,self.oc=self.account("customer")
        self.admin,self.ac=self.account("admin")
        self.partner,self.pc=self.account("partner")
        self.staff,self.sc=self.account("support",staff=True)
        self.other,self.xc=self.account("outsider")
        self.workspace=models.Workspace.objects.create(name="Fictional Customer",created_by=self.owner)
        self.foreign=models.Workspace.objects.create(name="Different Customer",created_by=self.other)
        models.Membership.objects.create(workspace=self.workspace,user=self.owner,role="owner")
        models.Membership.objects.create(workspace=self.workspace,user=self.admin,role="admin")
        models.Membership.objects.create(workspace=self.foreign,user=self.other,role="owner")
        self.case,self.evidence=self.assessment("ALLOWED EVIDENCE",self.workspace)
        self.hidden,self.hidden_evidence=self.assessment("OUT_OF_SCOPE_SECRET",self.workspace)
        self.foreign_case,self.foreign_evidence=self.assessment("OTHER_CUSTOMER_SECRET",self.foreign)
        self.base=f"/v1/workspaces/{self.workspace.pk}/access-grants"

    def account(self,name,staff=False):
        user=get_user_model().objects.create_user(username=name+"@example.com",email=name+"@example.com",password="Fictional Password 829!",is_staff=staff)
        models.AccountProfile.objects.create(user=user,email_verified=True)
        models.MFADevice.objects.create(user=user,revision=1,enabled=True,
            encrypted_secret=security.encrypt(base64.b32encode(b"fictional-test-seed!!").decode()))
        client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost"); security_login(client,user)
        return user,client

    def assessment(self,text,workspace):
        case=models.Assessment.objects.create(id=uuid4().hex,workspace=str(workspace.pk),entity="Fictional Bank",
            application=text,environment="test",start="2026-04-01",end="2026-06-30",control="C08")
        data=text.encode(); blob=private_storage.store(workspace.pk,data,"fixture"); blob.state="clean"; blob.save()
        evidence=models.Evidence.objects.create(id=uuid4().hex,case=case,filename="fixture.txt",seq=1,digest=blob.sha256,
            original=b"",blob=blob,status="unstructured",actor="fixture")
        models.Exhibit.objects.create(version=evidence,locator="line:1",body=text)
        return case,evidence

    def call(self,path,body=None,method="GET",client=None,grant=None,wid=None,status=200,binary=False,key=None):
        client=client or self.oc
        headers={"HTTP_X_WORKSPACE_ID":str(wid or self.workspace.pk)}
        if grant: headers["HTTP_X_ACCESS_GRANT_ID"]=str(grant["id"] if isinstance(grant,dict) else grant)
        if key: headers["HTTP_IDEMPOTENCY_KEY"]=key
        if method!="GET": headers["HTTP_X_CSRFTOKEN"]=client.get("/v1/auth/csrf").json()["csrfToken"]
        response=client.generic(method,path,data=body if isinstance(body,bytes) else json.dumps(body or {}),
            content_type="application/octet-stream" if isinstance(body,bytes) else "application/json",**headers)
        self.assertEqual(response.status_code,status,response.content[:1500])
        return response if binary else response.json()

    def partner_grant(self,permissions=None,scope=None,accept=True,**changes):
        body=dict(grantee_user_id=self.partner.pk,permissions=permissions or ["assessments.read","evidence.read","jobs.read"],
            scope=scope or dict(assessment_ids=[self.case.pk]),expires_at=(timezone.now()+timedelta(hours=1)).isoformat(),
            reason="Fictional DPCO engagement",reference="DPCO-TEST")
        body.update(changes)
        row=self.call(self.base,body,"POST")
        if accept: row=self.call(f"/v1/access-grants/{row['id']}/accept",dict(base_revision=1),"POST",client=self.pc)
        return row

    def support(self,approve=True,permissions=None):
        body=dict(workspace_id=str(self.workspace.pk),permissions=permissions or ["assessments.read","evidence.read"],
            scope=dict(assessment_ids=[self.case.pk]),expires_at=(timezone.now()+timedelta(hours=1)).isoformat(),
            reason="Fictional document-processing investigation",reference="SUPPORT-TEST")
        row=self.call("/v1/support-requests",body,"POST",client=self.sc)
        if approve: row=self.decide(row,"approve")
        return row

    def decide(self,row,action="revoke",client=None,status=200):
        return self.call(self.base+f"/{row['id']}/{action}",dict(base_revision=row["revision"],reason="Customer reviewed scope"),"POST",client=client,status=status)

    def report(self,cases):
        snapshot=dict(title="Fictional report",workspace_id=str(self.workspace.pk),summary=dict(selected_runs=len(cases)),evidence=[],assessment_runs=[],remediation=[],plans=[],sources=[])
        for case,evidence in cases:
            snapshot["evidence"].append(dict(id=evidence.pk,assessment_id=case.pk))
            snapshot["assessment_runs"].append(dict(snapshot=dict(case=dict(id=case.pk))))
        row=models.ComplianceReport.objects.create(workspace=self.workspace,title="Fictional report",request_hash=uuid4().hex,
            snapshot=snapshot,snapshot_sha256=service.digest(reporting.encoded(snapshot)),created_by="fixture")
        models.ReportDecision.objects.create(report=row,outcome="approved",reason="Fictional independent approval",
            snapshot_sha256=row.snapshot_sha256,acknowledged_limitations=True,reviewed_by="independent-fixture")
        output=io.BytesIO()
        with zipfile.ZipFile(output,"w") as archive: archive.writestr("fixture.txt",b"Fictional audit packet")
        data=output.getvalue(); blob=private_storage.store(self.workspace.pk,data,"fixture",purpose="audit_pack")
        models.AuditPack.objects.create(report=row,manifest={},archive=b"",blob=blob,sha256=blob.sha256,size=blob.size,created_by="fixture")
        return row

    def test_grant_offer_needs_customer_authority_and_explicit_acceptance(self):
        row=self.partner_grant(accept=False)
        self.assertEqual(row["status"],"offered")
        self.call("/v1/assessments",client=self.pc,grant=row,status=403)
        self.assertFalse(models.Membership.objects.filter(workspace=self.workspace,user=self.partner).exists())
        self.call(f"/v1/access-grants/{row['id']}/accept",dict(base_revision=1),"POST",client=self.xc,status=404)
        accepted=self.call(f"/v1/access-grants/{row['id']}/accept",dict(base_revision=1),"POST",client=self.pc)
        self.assertEqual((accepted["status"],accepted["revision"]),("active",2))

    def test_partner_requires_mfa_and_recent_authentication_to_accept(self):
        row=self.partner_grant(accept=False)
        models.MFADevice.objects.filter(user=self.partner).update(enabled=False)
        self.call(f"/v1/access-grants/{row['id']}/accept",dict(base_revision=1),"POST",client=self.pc,status=403)
        models.MFADevice.objects.filter(user=self.partner).update(enabled=True)
        session=self.pc.session; session.pop("recent_auth",None); session.save()
        self.call(f"/v1/access-grants/{row['id']}/accept",dict(base_revision=1),"POST",client=self.pc,status=403)

    def test_explicit_grant_and_workspace_headers_are_required(self):
        row=self.partner_grant()
        self.call("/v1/assessments",client=self.pc,status=404)
        self.call("/v1/assessments",client=self.pc,grant=row,wid=self.foreign.pk,status=404)
        self.call("/v1/assessments",client=self.xc,grant=row,status=404)

    def test_assessment_lists_and_direct_reads_are_filtered(self):
        row=self.partner_grant()
        result=self.call("/v1/assessments",client=self.pc,grant=row)
        self.assertEqual([r["id"] for r in result],[self.case.pk])
        self.call(f"/v1/assessments/{self.hidden.pk}",client=self.pc,grant=row,status=404)
        self.call(f"/v1/assessments/{self.foreign_case.pk}",client=self.pc,grant=row,status=404)
        self.assertNotIn("OUT_OF_SCOPE_SECRET",json.dumps(result))

    def test_evidence_read_and_original_download_are_separate_capabilities(self):
        row=self.partner_grant()
        self.call(f"/v1/assessments/{self.case.pk}/evidence/{self.evidence.pk}",client=self.pc,grant=row)
        self.call(f"/v1/assessments/{self.case.pk}/evidence/{self.evidence.pk}/original",client=self.pc,grant=row,status=403)
        allowed=self.partner_grant(["evidence.read","evidence.download"])
        result=self.call(f"/v1/assessments/{self.case.pk}/evidence/{self.evidence.pk}/original",client=self.pc,grant=allowed,binary=True)
        self.assertEqual(result.content,b"ALLOWED EVIDENCE")

    def test_grants_cannot_manage_members_holds_global_rules_or_legacy_pages(self):
        row=self.partner_grant(list(delegation.PERMISSIONS),scope=dict(workspace=True))
        for path,method in ((f"/v1/workspaces/{self.workspace.pk}/members","GET"),("/v1/retention/holds","POST"),
            ("/v1/operations/status","GET"),(self.base,"POST"),("/workspace/"+self.case.pk,"GET")):
            self.call(path,{},method,client=self.pc,grant=row,status=403)

    def test_read_only_grant_cannot_upload_confirm_or_review(self):
        row=self.partner_grant()
        for path,method in ((f"/v1/assessments/{self.case.pk}/evidence","POST"),(f"/v1/assessments/{self.case.pk}/facts","PUT"),
            (f"/v1/assessments/{self.case.pk}/runs/fixture/review","POST")):
            self.call(path,{},method,client=self.pc,grant=row,status=403)

    def test_native_membership_does_not_expand_an_explicit_grant(self):
        models.Membership.objects.create(workspace=self.workspace,user=self.partner,role="owner")
        row=self.partner_grant()
        self.call(f"/v1/workspaces/{self.workspace.pk}/members",client=self.pc)
        self.call(f"/v1/workspaces/{self.workspace.pk}/members",client=self.pc,grant=row,status=403)
        self.decide(row)
        self.call(f"/v1/workspaces/{self.workspace.pk}/members",client=self.pc)

    def test_foreign_scope_invalid_permissions_and_expiry_are_rejected(self):
        base=dict(grantee_user_id=self.partner.pk,permissions=["assessments.read"],scope=dict(assessment_ids=[self.foreign_case.pk]),
            expires_at=(timezone.now()+timedelta(hours=1)).isoformat(),reason="Invalid fixture")
        self.call(self.base,base,"POST",status=404)
        for field,value in (("scope",dict(workspace=1)),("permissions",["*"]),
            ("expires_at",(timezone.now()+timedelta(days=91)).isoformat()),("expires_at","2026-12-03T10:00:00")):
            body=dict(base,scope=dict(assessment_ids=[self.case.pk])); body[field]=value
            self.call(self.base,body,"POST",status=400)

    def test_future_start_and_expiry_apply_without_scheduler(self):
        row=self.partner_grant(starts_at=(timezone.now()+timedelta(minutes=5)).isoformat())
        self.call("/v1/assessments",client=self.pc,grant=row,status=403)
        models.AccessGrant.objects.filter(pk=row["id"]).update(starts_at=timezone.now()-timedelta(seconds=1))
        self.call("/v1/assessments",client=self.pc,grant=row)
        models.AccessGrant.objects.filter(pk=row["id"]).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.call("/v1/assessments",client=self.pc,grant=row,status=403)

    def test_revocation_is_immediate_and_stale_decisions_are_rejected(self):
        row=self.partner_grant()
        revoked=self.decide(row)
        self.assertEqual(revoked["status"],"revoked")
        self.call("/v1/assessments",client=self.pc,grant=row,status=403)
        self.decide(row,status=409)
        self.assertEqual(models.AccessGrantEvent.objects.filter(grant_id=row["id"]).count(),3)

    def test_support_request_has_no_access_until_customer_owner_approves(self):
        row=self.support(approve=False)
        self.call("/v1/assessments",client=self.sc,grant=row,status=403)
        self.decide(row,"approve",client=self.ac,status=403)
        active=self.decide(row,"approve")
        self.assertEqual(active["approved_by_user_id"],self.owner.pk)
        self.call("/v1/assessments",client=self.sc,grant=active)

    def test_staff_have_no_implicit_customer_access_or_self_approval(self):
        self.call("/v1/assessments",client=self.sc,status=404)
        row=self.support(approve=False)
        self.decide(row,"approve",client=self.sc,status=404)
        models.Membership.objects.create(workspace=self.workspace,user=self.staff,role="owner")
        self.decide(row,"approve",client=self.sc,status=403)

    def test_support_is_read_only_has_short_expiry_and_requires_ticket(self):
        self.support()
        body=dict(workspace_id=str(self.workspace.pk),permissions=["evidence.upload"],scope=dict(workspace=True),
            expires_at=(timezone.now()+timedelta(hours=1)).isoformat(),reason="Invalid write support",reference="TICKET")
        self.call("/v1/support-requests",body,"POST",client=self.sc,status=400)
        body.update(permissions=["assessments.read"],expires_at=(timezone.now()+timedelta(hours=25)).isoformat())
        self.call("/v1/support-requests",body,"POST",client=self.sc,status=400)
        body.update(expires_at=(timezone.now()+timedelta(hours=1)).isoformat()); body.pop("reference")
        self.call("/v1/support-requests",body,"POST",client=self.sc,status=400)

    def test_customer_can_reject_requests_and_cannot_approve_expired_request(self):
        row=self.support(approve=False)
        rejected=self.decide(row,"reject"); self.assertEqual(rejected["status"],"rejected")
        self.decide(rejected,"approve",status=409)
        row=self.support(approve=False)
        models.AccessGrant.objects.filter(pk=row["id"]).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.decide(row,"approve",status=409)

    def test_support_requires_fresh_auth_for_reads_and_current_staff_status(self):
        row=self.support()
        session=self.sc.session; session.pop("recent_auth",None); session.save()
        self.call("/v1/assessments",client=self.sc,grant=row,status=403)
        security_login(self.sc,self.staff)
        self.staff.is_staff=False; self.staff.save()
        self.call("/v1/assessments",client=self.sc,grant=row,status=403)

    def test_partner_writes_require_fresh_auth_and_current_mfa(self):
        row=self.partner_grant(["evidence.upload"])
        session=self.pc.session; session.pop("recent_auth",None); session.save()
        self.call(f"/v1/assessments/{self.case.pk}/evidence?filename=new.txt",b"Fictional", "POST",client=self.pc,grant=row,status=403)
        security_login(self.pc,self.partner)
        models.MFADevice.objects.filter(user=self.partner).update(enabled=False)
        self.call("/v1/assessments",client=self.pc,grant=row,status=403)

    def test_report_collections_and_downloads_enforce_complete_report_scope(self):
        allowed=self.report([(self.case,self.evidence)])
        mixed=self.report([(self.case,self.evidence),(self.hidden,self.hidden_evidence)])
        row=self.partner_grant(["reports.read","reports.download"])
        result=self.call("/v1/reports",client=self.pc,grant=row)
        self.assertEqual([r["id"] for r in result["reports"]],[str(allowed.pk)])
        self.call(f"/v1/reports/{mixed.pk}",client=self.pc,grant=row,status=404)
        self.call(f"/v1/reports/{mixed.pk}/export/download",client=self.pc,grant=row,status=404)
        result=self.call(f"/v1/reports/{allowed.pk}/export/download",client=self.pc,grant=row,binary=True)
        self.assertEqual(zipfile.ZipFile(io.BytesIO(result.content)).read("fixture.txt"),b"Fictional audit packet")
        self.decide(row)
        self.call(f"/v1/reports/{allowed.pk}/export/download",client=self.pc,grant=row,status=403)

    def test_mixed_scope_remediation_history_is_not_disclosed(self):
        run=models.Run.objects.create(id=uuid4().hex,case=self.case,fingerprint="fixture",snapshot="{}",actor="fixture")
        task=models.RemediationTask.objects.create(source_run=run,gap_key="fixture",gap_snapshot={},owner=self.owner,
            due_date=timezone.localdate(),created_by="fixture")
        models.FixSubmission.objects.create(task=task,case=self.hidden,note="OUT_OF_SCOPE_FIX_SECRET",evidence_versions=[self.hidden_evidence.pk],submitted_by="fixture")
        row=self.partner_grant(["remediation.read"])
        self.assertEqual(self.call("/v1/tasks",client=self.pc,grant=row)["tasks"],[])
        self.call(f"/v1/tasks/{task.pk}",client=self.pc,grant=row,status=404)

    def test_async_upload_pins_grant_and_revocation_fences_late_worker(self):
        row=self.partner_grant(["evidence.upload","jobs.read"])
        queued=self.call(f"/v1/assessments/{self.case.pk}/evidence/jobs?filename=uploaded.txt",b"Fictional uploaded policy", "POST",client=self.pc,grant=row,status=202)
        job=jobs.claim("fixture",self.workspace.pk)
        self.assertEqual(str(job.access_grant_id),row["id"])
        self.assertEqual(job.access_grant_revision,2)
        prepared=jobs.prepare(job)
        self.decide(row)
        with self.assertRaises(PermissionError): jobs.complete(job.pk,job.lease_token,prepared)
        job.refresh_from_db(); self.assertEqual((job.status,job.retryable),("cancelled",False))
        self.assertFalse(models.Exhibit.objects.filter(version_id=queued["input"]["evidence_id"]).exists())

    def test_valid_delegated_upload_job_runs_under_the_original_scoped_authority(self):
        row=self.partner_grant(["evidence.upload","jobs.read"])
        queued=self.call(f"/v1/assessments/{self.case.pk}/evidence/jobs?filename=uploaded.txt",b"Fictional uploaded policy", "POST",client=self.pc,grant=row,status=202)
        self.assertEqual(jobs.perform_one("fixture",self.workspace.pk),"succeeded")
        self.call(f"/v1/jobs/{queued['id']}",client=self.pc,grant=row)
        self.assertIsNone(delegation.current())
        self.assertTrue(models.DelegatedAccessEvent.objects.filter(grant_id=row["id"],method="JOB",status_code=200).exists())

    def test_expired_grant_cannot_publish_a_prepared_job(self):
        row=self.partner_grant(["evidence.upload"],expires_at=(timezone.now()+timedelta(seconds=20)).isoformat())
        self.call(f"/v1/assessments/{self.case.pk}/evidence/jobs?filename=uploaded.txt",b"Fictional upload", "POST",client=self.pc,grant=row,status=202)
        job=jobs.claim("fixture",self.workspace.pk); prepared=jobs.prepare(job)
        future=timezone.now()+timedelta(seconds=21)
        with patch("backend.delegation.timezone.now",return_value=future):
            with self.assertRaises(PermissionError): jobs.complete(job.pk,job.lease_token,prepared)

    def test_grant_cannot_retry_native_jobs_or_adopt_other_grants_idempotency_keys(self):
        row=self.partner_grant(["assessments.run","jobs.read"])
        native=models.BackgroundJob.objects.create(workspace=self.workspace,requested_by=self.owner,execution_user=self.owner,
            kind="assessment",fingerprint="native",payload=dict(case_id=self.case.pk),status="failed",retryable=True,security_revision=1)
        self.call(f"/v1/jobs/{native.pk}/retry",{},"POST",client=self.pc,grant=row,status=403)
        keyrow=self.partner_grant(["evidence.upload"])
        path=f"/v1/assessments/{self.case.pk}/evidence/jobs?filename=upload.txt"
        self.call(path,b"Fictional upload","POST",client=self.pc,grant=keyrow,status=202,key="authority-key")
        other=self.partner_grant(["evidence.upload"])
        self.call(path,b"Fictional upload","POST",client=self.pc,grant=other,status=409,key="authority-key")

    def test_customer_visible_access_audit_covers_reads_denials_and_scope(self):
        row=self.partner_grant()
        self.call("/v1/assessments",client=self.pc,grant=row)
        self.call(f"/v1/assessments/{self.hidden.pk}",client=self.pc,grant=row,status=404)
        audit=self.call(self.base+"/audit")
        self.assertEqual({e["status_code"] for e in audit["events"]},{200,404})
        self.assertTrue(all(e["request_id"] for e in audit["events"]))
        self.assertTrue(any(e["assessment_id"]==self.hidden.pk for e in audit["events"]))
        self.assertEqual(len(self.call(self.base+"/audit?limit=1&offset=1")["events"]),1)
        self.call(f"/v1/access-grants/{row['id']}",client=self.pc)
        self.call(f"/v1/access-grants/{row['id']}",client=self.xc,status=404)
        self.call(self.base+"/audit",client=self.pc,grant=row,status=403)
        history=self.call(self.base+"/"+row["id"])
        self.assertEqual([e["action"] for e in history["history"]],["offered","accepted"])

    def test_deactivating_membership_also_revokes_that_accounts_grants(self):
        models.Membership.objects.create(workspace=self.workspace,user=self.partner,role="contributor")
        row=self.partner_grant()
        self.call(f"/v1/workspaces/{self.workspace.pk}/members/{self.partner.pk}",dict(active=False),"PATCH")
        self.assertEqual(models.AccessGrant.objects.get(pk=row["id"]).status,"revoked")
        self.call("/v1/assessments",client=self.pc,grant=row,status=403)

    def test_offboarding_revokes_grants_and_cancellation_does_not_restore_them(self):
        row=self.partner_grant()
        base=f"/v1/workspaces/{self.workspace.pk}/offboarding"
        self.call(base+"/start",dict(base_revision=1,reason="Fictional closure"),"POST")
        self.assertEqual(models.AccessGrant.objects.get(pk=row["id"]).status,"revoked")
        self.call(base+"/cancel",dict(base_revision=2,reason="Fictional resume"),"POST")
        self.call("/v1/assessments",client=self.pc,grant=row,status=403)

    def test_revocation_journal_failure_rolls_back_authority_change(self):
        row=self.partner_grant()
        with patch("backend.recovery_journal.append_raw",side_effect=OSError("interrupted")):
            self.decide(row,status=409)
        self.assertEqual(models.AccessGrant.objects.get(pk=row["id"]).status,"active")
        self.call("/v1/assessments",client=self.pc,grant=row)

    def test_switching_between_engagements_never_reuses_another_scope(self):
        first=self.partner_grant()
        second=self.partner_grant(scope=dict(assessment_ids=[self.hidden.pk]))
        for row,expected in ((first,self.case.pk),(second,self.hidden.pk),(first,self.case.pk)):
            result=self.call("/v1/assessments",client=self.pc,grant=row)
            self.assertEqual([r["id"] for r in result],[expected])

    def test_report_creation_cannot_import_unselected_runs_or_task_lineage(self):
        row=self.partner_grant(["reports.read","reports.create"])
        foreign_run=models.Run.objects.create(id=uuid4().hex,case=self.hidden,fingerprint="hidden",snapshot="{}",actor="fixture")
        self.call("/v1/reports",dict(title="Fictional report",run_ids=[foreign_run.pk]),"POST",client=self.pc,grant=row,status=404)
        run=models.Run.objects.create(id=uuid4().hex,case=self.case,fingerprint="visible",snapshot="{}",actor="fixture")
        task=models.RemediationTask.objects.create(source_run=run,gap_key="fixture",gap_snapshot={},owner=self.owner,due_date=timezone.localdate(),created_by="fixture")
        models.FixSubmission.objects.create(task=task,case=self.hidden,note="OUT_OF_SCOPE_FIX_SECRET",evidence_versions=[],submitted_by="fixture")
        self.call("/v1/reports",dict(title="Fictional report",run_ids=[run.pk]),"POST",client=self.pc,grant=row,status=404)
        self.assertFalse(models.ComplianceReport.objects.exists())

    def test_losing_staff_authority_during_a_read_prevents_its_response(self):
        row=self.support()
        def changed(*args,**kwargs):
            get_user_model().objects.filter(pk=self.staff.pk).update(is_staff=False)
            return dict(id=self.case.pk,application="MUST_NOT_BE_RETURNED")
        with patch("backend.views.service.get_case",side_effect=changed):
            result=self.call(f"/v1/assessments/{self.case.pk}",client=self.sc,grant=row,status=403)
        self.assertNotIn("MUST_NOT_BE_RETURNED",json.dumps(result))

    def test_staff_cannot_bypass_support_approval_through_partner_engagements(self):
        body=dict(grantee_user_id=self.staff.pk,permissions=["evidence.upload"],scope=dict(workspace=True),
            expires_at=(timezone.now()+timedelta(hours=1)).isoformat(),reason="Invalid staff partner")
        self.call(self.base,body,"POST",status=400)
        row=self.partner_grant()
        self.partner.is_staff=True; self.partner.save()
        self.call("/v1/assessments",client=self.pc,grant=row,status=403)
