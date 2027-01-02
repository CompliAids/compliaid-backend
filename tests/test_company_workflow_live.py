"""Fictional provider responses, real tenant checks, queue fences and evidence storage."""
import json
import os
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock,patch
from django.contrib.auth import get_user_model
from django.test import TestCase,Client,override_settings
from django.utils import timezone
from backend import models as m,jobs,aws_provider,integrations,posture_jobs,posture_fetch,service
from .private_support import PrivateStorageTestMixin

@override_settings(SECURITY_ENFORCE_REAUTH=False,SECURITY_REQUIRE_PRIVILEGED_MFA=False)
class CompanyWorkflowLiveTests(PrivateStorageTestMixin,TestCase):
    def setUp(self):
        super().setUp();User=get_user_model()
        self.user=User.objects.create_user(username="workflow-owner@example.test",email="workflow-owner@example.test",password="Fictional-Passphrase-982!")
        m.AccountProfile.objects.create(user=self.user,email_verified=True)
        self.workspace=m.Workspace.objects.create(name="Fictional workflow company",created_by=self.user)
        m.Membership.objects.create(workspace=self.workspace,user=self.user,role="owner")
        self.client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost");self.client.force_login(self.user)
        self.case=m.Assessment.objects.create(id="workflow-case",workspace=str(self.workspace.pk),entity="Fictional company",application="Fictional app",environment="test",start="2026-01-01",end="2026-12-31",control="C08")
        self.base="/v1/integrations"

    def call(self,path,body=None,method="POST",status=200,client=None,wid=None):
        client=client or self.client
        headers={"HTTP_X_WORKSPACE_ID":str(wid or self.workspace.pk)}
        if method!="GET":headers["HTTP_X_CSRFTOKEN"]=client.get("/v1/auth/csrf").json()["csrfToken"]
        result=client.generic(method,path,json.dumps(body or {}),content_type="application/json",**headers)
        self.assertEqual(result.status_code,status,result.content)
        return result.json()

    def connected(self):
        row=self.call(self.base,{"provider":"aws","label":"Fictional AWS"})
        row=self.call(self.base+"/"+row["id"],{"base_revision":row["revision"],"config":{"role_arn":"arn:aws:iam::123456789012:role/TestReadOnly","regions":["af-south-1"],"resources":["RDS"]},"assessment_id":self.case.pk},"PATCH")
        with patch("backend.aws_provider.session",return_value=(Mock(),{"account_id":"123456789012"})):
            value=self.call(self.base+"/"+row["id"]+"/authorize")
        return value["connection"]

    def snapshot(self):return dict(schema="compliaid.aws-snapshot/1",identity={"account_id":"123456789012"},collected_at=timezone.now().isoformat(),records=[{"kind":"rds_instance","resource":"fictional-db","encrypted":False}],findings=[{"id":"1","title":"Encryption needs review","resource":"fictional-db","severity":"high","source":"Fictional AWS fixture","status":"needs_review"}],coverage=[{"service":"RDS","status":"collected","region":"af-south-1"}],inventory=[{"resource":"fictional-db"}],complete=True,controls_approved=False)

    def test_only_aws_is_available_and_credentials_are_not_collected(self):
        data=self.call(self.base,method="GET")
        self.assertNotIn("hris",{p["provider"] for p in data["providers"]})
        self.assertTrue(all(p["availability"]=="coming_soon" for p in data["providers"] if p["provider"]!="aws"))
        self.call(self.base,{"provider":"github"},status=400)
        row=self.call(self.base,{"provider":"aws"})
        self.assertTrue(row["external_id"].startswith("compliaid-"))
        self.call(self.base+"/"+row["id"],{"base_revision":1,"config":{"access_key":"not-accepted"}},"PATCH",400)

    def test_unconfigured_deployment_is_explicit_and_cross_tenant_reads_fail(self):
        row=self.call(self.base,{"provider":"aws"})
        with patch.dict(os.environ,{"COMPLIAID_AWS_PRINCIPAL_ARN":""}):self.call(self.base+"/"+row["id"]+"/deployment",method="GET",status=503)
        other=m.Workspace.objects.create(name="Other",created_by=self.user);m.Membership.objects.create(workspace=other,user=self.user,role="owner")
        self.call(self.base+"/"+row["id"],method="GET",wid=other.pk,status=404)

    def test_provider_snapshot_uses_real_quarantine_and_child_processing_queue(self):
        row=self.connected();run=self.call(self.base+"/"+row["id"]+"/runs",status=202)
        with patch("backend.aws_provider.collect",return_value=self.snapshot()):self.assertEqual(jobs.perform_one("workflow-fixture"),"succeeded")
        result=m.ProviderCollectionRun.objects.get(pk=run["id"])
        self.assertEqual(result.status,"collected");self.assertIsNotNone(result.evidence_id)
        self.assertEqual(result.evidence.blob.state,"available")
        self.assertEqual(result.evidence.processing_job.kind,"extract_evidence")
        self.assertFalse(m.RequirementLifecycleDecision.objects.exists())
        self.assertTrue(result.summary["evidence_job_id"])
        self.assertEqual(jobs.perform_one("workflow-evidence-fixture"),"succeeded")
        result.evidence.refresh_from_db()
        self.assertIn(result.evidence.status,service.PROCESSED)
        self.assertTrue(m.Exhibit.objects.filter(version_id=result.evidence_id).exists())

    def test_disconnect_fences_prepared_network_results(self):
        row=self.connected();self.call(self.base+"/"+row["id"]+"/runs",status=202)
        job=jobs.claim("workflow-fixture")
        self.call(self.base+"/"+row["id"]+"/disconnect",{"base_revision":row["revision"]})
        self.assertFalse(jobs.complete(job.pk,job.lease_token,self.snapshot()))
        job.refresh_from_db();self.assertEqual(job.status,"cancelled");self.assertFalse(job.retryable)
        self.assertFalse(m.Evidence.objects.exists())

    def test_schedule_requires_verified_connection_and_queues_due_work_once(self):
        row=self.connected();row=self.call(self.base+"/"+row["id"],{"base_revision":row["revision"],"cadence":"daily","schedule_enabled":True},"PATCH")
        m.ProviderConnection.objects.filter(pk=row["id"]).update(next_run_at=timezone.now()-timedelta(minutes=1))
        self.assertEqual(integrations.schedule_due(),1);self.assertEqual(integrations.schedule_due(),0)
        self.assertEqual(m.ProviderCollectionRun.objects.count(),1)

    def test_domain_checks_require_current_exact_ownership_and_revalidate_at_publish(self):
        asset=m.PostureAsset.objects.create(workspace=self.workspace,kind="domain",identifier="example.com",owner=self.user,challenge="fictional-proof")
        self.call("/v1/posture/assets/"+str(asset.pk)+"/runs",status=409)
        asset.verified_at=timezone.now();asset.save()
        self.call("/v1/posture/assets/"+str(asset.pk)+"/runs",status=202)
        job=jobs.claim("workflow-domain-fixture")
        prepared={"host":"example.com","findings":[],"coverage":[],"tls":{}}
        m.PostureAsset.objects.filter(pk=asset.pk).update(verified_at=timezone.now()-timedelta(days=31))
        with self.assertRaises(PermissionError):jobs.complete(job.pk,job.lease_token,prepared)

    def test_onboarding_saves_are_versioned_and_do_not_grant_roles(self):
        initial=self.call("/v1/workflow/setup",method="GET");self.assertEqual(initial["revision"],0)
        data={"company":"Fictional company","role":"Founder / Executive","frameworks":["NDPA"],"integrations":["aws"]}
        row=self.call("/v1/workflow/setup",{"base_revision":0,"data":data,"complete":True},"PUT")
        self.assertTrue(row["completed_at"])
        self.call("/v1/workflow/setup",{"base_revision":0,"data":data},"PUT",409)
        self.assertEqual(m.Membership.objects.get(workspace=self.workspace,user=self.user).role,"owner")

    def test_action_task_closure_requires_independent_reviewer(self):
        task=self.call("/v1/workflow/tasks",{"title":"Review fictional finding","owner_user_id":self.user.pk,"due_date":"2027-01-31","priority":"high","control_id":"C08"})
        task=self.call("/v1/workflow/tasks/"+task["id"],{"base_revision":task["revision"],"status":"awaiting_review","reason":"Ready for review"},"PATCH")
        self.call("/v1/workflow/tasks/"+task["id"],{"base_revision":task["revision"],"status":"closed","reason":"Self review denied"},"PATCH",403)
        reviewer=get_user_model().objects.create_user(username="reviewer@example.test",email="reviewer@example.test",password="Fictional-Reviewer-982!")
        m.AccountProfile.objects.create(user=reviewer,email_verified=True);m.Membership.objects.create(workspace=self.workspace,user=reviewer,role="reviewer")
        client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost");client.force_login(reviewer)
        self.call("/v1/workflow/tasks/"+task["id"],{"base_revision":task["revision"],"status":[],"reason":"Malformed status"},"PATCH",400,client=client)
        self.call("/v1/workflow/tasks/"+task["id"],{"base_revision":task["revision"],"status":"closed","owner_user_id":reviewer.pk,"reason":"Self assignment cannot bypass review"},"PATCH",403,client=client)
        value=self.call("/v1/workflow/tasks/"+task["id"],{"base_revision":task["revision"],"status":"closed","reason":"Independent review complete"},"PATCH",client=client)
        self.assertEqual(value["status"],"closed")

    def test_business_risk_is_versioned_separately_from_assessment(self):
        edition=m.Edition.objects.create(hash="fixture-source",title="Fictional source",ids="fixture",format="text",quality="test",original=b"fixture")
        passage=m.Passage.objects.create(id="fixture-passage",edition=edition,locator="section 1",text="Fictional test obligation",quality="test")
        requirement=m.WorkspaceRequirement.objects.create(workspace=self.workspace,case=self.case,source=passage,source_snapshot={},title="Fictional access review",created_by="fixture")
        body={"requirement_id":str(requirement.pk),"likelihood":4,"impact":5,"rationale":"Fictional business impact assessment"}
        first=self.call("/v1/workflow/risks",body)
        body["likelihood"]=2;second=self.call("/v1/workflow/risks",body)
        self.assertNotEqual(first["id"],second["id"]);self.assertEqual(first["score"],20)
        self.assertEqual(m.BusinessRiskRecord.objects.count(),2)
        self.assertTrue(second["compliance_decision_unchanged"])

    def test_regulatory_impact_becomes_stale_when_official_source_changes(self):
        from backend import regulatory_monitor
        watch=m.RegulatoryWatch.objects.create(workspace=self.workspace,url="https://ndpc.gov.ng/",title="Fictional watch",created_by=self.user,owner=self.user,last_sha256="a"*64)
        body={"source_sha256":"a"*64,"what_changed":"Fictional source change","why_it_matters":"Review the scoped obligation","recommended_action":"Review evidence","impact":"high","control_ids":[]}
        self.call("/v1/regulatory-watches/"+str(watch.pk)+"/impact",body)
        self.assertIsNotNone(regulatory_monitor.serialise(watch)["impact_review"])
        watch.last_sha256="b"*64;watch.save()
        self.assertTrue(regulatory_monitor.serialise(watch)["impact_review_stale"])
        self.call("/v1/regulatory-watches/"+str(watch.pk)+"/impact",body,status=409)

class AWSAdapterBoundaryTests(TestCase):
    def test_authorization_rejects_role_that_accepts_another_tenant_external_id(self):
        principal="arn:aws:iam::999999999999:role/Collector"
        sts=Mock();sts.get_caller_identity.return_value={"Arn":principal}
        row=SimpleNamespace(pk="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",external_id="tenant-proof",config={"role_arn":"arn:aws:iam::123456789012:role/TestReadOnly"})
        with patch.dict(os.environ,{"COMPLIAID_AWS_PRINCIPAL_ARN":principal}),patch("backend.aws_provider.boto3.Session") as factory:
            factory.return_value.client.return_value=sts
            with self.assertRaises(aws_provider.CollectionError) as raised:aws_provider.session(row,validate_external_id=True)
        self.assertEqual(raised.exception.code,"aws_role_must_require_connection_external_id")
        self.assertNotEqual(sts.assume_role.call_args.kwargs["ExternalId"],row.external_id)

    def test_sts_uses_unique_external_id_and_restrictive_session_policy(self):
        base,target=Mock(),Mock();sts=Mock();base.client.return_value=sts
        principal="arn:aws:iam::999999999999:role/Collector"
        sts.get_caller_identity.return_value={"Arn":principal}
        sts.assume_role.return_value={"Credentials":{"AccessKeyId":"fixture-key","SecretAccessKey":"fixture-secret","SessionToken":"fixture-token"}}
        target.client.return_value.get_caller_identity.return_value={"Account":"123456789012","Arn":"arn:aws:sts::123456789012:assumed-role/TestReadOnly/test"}
        row=SimpleNamespace(pk="aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",external_id="tenant-proof",config={"role_arn":"arn:aws:iam::123456789012:role/TestReadOnly"})
        with patch.dict(os.environ,{"COMPLIAID_AWS_PRINCIPAL_ARN":principal}),patch("backend.aws_provider.boto3.Session",side_effect=[base,target]):
            _,identity=aws_provider.session(row)
        kwargs=sts.assume_role.call_args.kwargs
        self.assertEqual(kwargs["ExternalId"],"tenant-proof");self.assertEqual(kwargs["DurationSeconds"],900)
        self.assertEqual(json.loads(kwargs["Policy"]),aws_provider.POLICY)
        self.assertEqual(identity["account_id"],"123456789012")

    def test_public_probe_rejects_private_and_mixed_dns_before_connecting(self):
        self.assertFalse(posture_fetch.public("127.0.0.1"));self.assertFalse(posture_fetch.public("169.254.169.254"));self.assertFalse(posture_fetch.public("::1"));self.assertFalse(posture_fetch.public("::ffff:127.0.0.1"))
        with patch("backend.posture_fetch.socket.getaddrinfo",return_value=[(2,1,6,"",("127.0.0.1",443))]),patch("backend.posture_fetch.socket.create_connection") as connect:
            with self.assertRaises(ValueError):posture_fetch.probe("example.com")
            connect.assert_not_called()
