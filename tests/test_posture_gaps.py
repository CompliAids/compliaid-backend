"""Integrated posture regressions; provider traffic is explicitly mocked."""
from datetime import timedelta, datetime, timezone as dt_timezone
from types import SimpleNamespace
from unittest.mock import patch, Mock
from django.test import SimpleTestCase
from django.utils import timezone
from backend import models as m, jobs, posture_jobs, live_posture, service
from .test_company_workflow_live import CompanyWorkflowLiveTests

class PostureGapTests(CompanyWorkflowLiveTests):
    def asset(self,**values):
        return m.PostureAsset.objects.create(workspace=self.workspace,kind="domain",identifier="example.com",owner=self.user,challenge="fixture",verified_at=timezone.now(),**values)

    def test_year_history_and_latest_summaries_are_filtered_before_limit(self):
        asset=self.asset();connection=self.connected()
        for year in (2024,2025):
            domain=m.ExternalPostureRun.objects.create(asset=asset,requested_by=self.user)
            provider=m.ProviderCollectionRun.objects.create(connection_id=connection["id"],connection_revision=connection["revision"])
            at=datetime(year,6,1,tzinfo=dt_timezone.utc)
            m.ExternalPostureRun.objects.filter(pk=domain.pk).update(created_at=at)
            m.ProviderCollectionRun.objects.filter(pk=provider.pk).update(created_at=at)
        for year in (2024,2025):
            suffix=f"?audit_year={year}"
            domains=self.call(f"/v1/posture/assets/{asset.pk}/runs"+suffix,method="GET")["runs"]
            providers=self.call(self.base+f"/{connection['id']}/runs"+suffix,method="GET")["runs"]
            self.assertEqual(len(domains),1);self.assertTrue(domains[0]["created_at"].startswith(str(year)))
            self.assertEqual(len(providers),1);self.assertTrue(providers[0]["created_at"].startswith(str(year)))
        self.call(f"/v1/posture/assets/{asset.pk}/runs?audit_year=invalid",method="GET",status=400)
        latest=self.call(self.base+"?audit_year=2024",method="GET")["connections"][0]["latest_run"]
        self.assertTrue(latest["created_at"].startswith("2024"))
        self.assertEqual(self.call(f"/v1/posture/assets/{asset.pk}/runs?audit_year=2023",method="GET")["runs"],[])

    def test_aws_declaration_link_checks_account_and_disconnect_removes_authority(self):
        asset=self.call("/v1/posture/assets",{"kind":"aws_account","identifier":"123456789012"})
        connection=self.call(self.base,{"provider":"aws","asset_id":asset["id"]})
        self.assertEqual(connection["asset_id"],asset["id"])
        with patch("backend.aws_provider.session",return_value=(Mock(),{"account_id":"999999999999"})):
            self.call(self.base+f"/{connection['id']}/authorize",status=409)
        self.assertEqual(self.call("/v1/posture/assets",method="GET")["assets"][0]["authorization_status"],"unverified")
        with patch("backend.aws_provider.session",return_value=(Mock(),{"account_id":"123456789012"})):
            connection=self.call(self.base+f"/{connection['id']}/authorize")["connection"]
        self.assertEqual(self.call("/v1/posture/assets",method="GET")["assets"][0]["authorization_status"],"verified")
        self.call(self.base+f"/{connection['id']}/disconnect",{"base_revision":connection["revision"]})
        self.assertEqual(self.call("/v1/posture/assets",method="GET")["assets"][0]["authorization_status"],"unverified")

    def test_declaration_link_cannot_cross_workspace(self):
        other=m.Workspace.objects.create(name="Other",created_by=self.user)
        asset=m.PostureAsset.objects.create(workspace=other,kind="aws_account",identifier="123456789012",owner=self.user,challenge="")
        self.call(self.base,{"provider":"aws","asset_id":str(asset.pk)},status=404)

    def test_revoke_cancels_inflight_and_fences_publication_but_retains_history(self):
        asset=self.asset(monitoring_enabled=True,monitoring_cadence="weekly",next_run_at=timezone.now()+timedelta(days=1))
        history=m.ExternalPostureRun.objects.create(asset=asset,requested_by=self.user,result={"historic":True})
        self.call(f"/v1/posture/assets/{asset.pk}/runs",status=202)
        job=jobs.claim("revoke-fixture");token=job.lease_token
        response=self.call(f"/v1/posture/assets/{asset.pk}/revoke",{"base_revision":asset.revision,"reason":"Customer withdrew authority"})
        self.assertEqual(response["authorization_status"],"revoked")
        asset.refresh_from_db();job.refresh_from_db();history.refresh_from_db()
        self.assertFalse(asset.monitoring_enabled);self.assertIsNone(asset.next_run_at);self.assertNotEqual(asset.challenge,"fixture")
        self.assertEqual(job.status,"cancelled");self.assertFalse(job.retryable);self.assertEqual(history.result,{"historic":True})
        self.assertFalse(jobs.complete(job.pk,token,{"host":"example.com"}))
        self.call(f"/v1/posture/assets/{asset.pk}/runs",status=409)
        self.call(f"/v1/posture/assets/{asset.pk}/revoke",{"base_revision":1,"reason":"Stale"},status=409)
        with patch("backend.posture.dns_proof",return_value=True):
            restored=self.call(f"/v1/posture/assets/{asset.pk}/verify")
        self.assertEqual(restored["authorization_status"],"verified")
        self.assertFalse(restored["monitoring_enabled"])

    def test_live_provider_evaluation_is_preserved_in_evidence_pipeline(self):
        connection=self.connected();run=self.call(self.base+f"/{connection['id']}/runs",status=202)
        prepared=self.snapshot();prepared["records"].extend([
            {"kind":"s3_account_guardrails","observation":{"state":"observed",**{key:True for key in live_posture.BPA.values()}}},
            {"kind":"cloudtrail","is_logging":True,"multi_region":True,"management_read":True,"management_write":True}])
        with patch("backend.aws_provider.collect",return_value=prepared):self.assertEqual(jobs.perform_one("live-rules-fixture"),"succeeded")
        row=m.ProviderCollectionRun.objects.get(pk=run["id"])
        result=row.summary["posture_evaluation"]
        self.assertTrue(result["live_collection"]);self.assertEqual(result["counts"]["Passed"],2)
        self.assertTrue(result["requires_human_review"]);self.assertEqual(result["compliance_status"],"not_evaluated")
        self.assertFalse(m.RequirementLifecycleDecision.objects.exists())
        self.assertEqual(jobs.perform_one("live-rules-evidence"),"succeeded")

    def test_domain_live_rules_are_persisted_and_can_enter_evidence_review(self):
        asset=self.asset()
        run=self.call(f"/v1/posture/assets/{asset.pk}/runs",status=202)
        prepared={"host":"example.com","captured_at":timezone.now().isoformat(),"addresses":["93.184.216.34"],"findings":[],"coverage":[],"tls":{"certificate_verified":True,"certificate_expires_at":(timezone.now()+timedelta(days=90)).isoformat()},"http":{"status_code":200,"hsts":"max-age=31536000"}}
        with patch("backend.posture_jobs.prepare",return_value=prepared):self.assertEqual(jobs.perform_one("domain-live-rules"),"succeeded")
        result=m.ExternalPostureRun.objects.get(pk=run["id"])
        self.assertEqual(result.result["posture_evaluation"]["counts"]["Passed"],3)
        self.assertTrue(result.result["posture_evaluation"]["live_collection"])
        self.call(f"/v1/posture/assets/{asset.pk}/runs/{result.pk}/evidence",{"assessment_id":self.case.pk},status=202)
        self.assertEqual(jobs.perform_one("domain-evidence"),"succeeded")
        self.assertFalse(m.RequirementLifecycleDecision.objects.exists())

    def test_revocation_rejects_foreign_workspace_and_viewer(self):
        asset=self.asset()
        other=m.Workspace.objects.create(name="Foreign",created_by=self.user)
        m.Membership.objects.create(workspace=other,user=self.user,role="owner")
        url=f"/v1/posture/assets/{asset.pk}/revoke"
        self.call(url,{"base_revision":1,"reason":"Cross tenant"},wid=other.pk,status=404)
        m.Membership.objects.filter(workspace=self.workspace,user=self.user).update(role="viewer")
        self.call(url,{"base_revision":1,"reason":"Viewer"},status=403)
        asset.refresh_from_db();self.assertIsNone(asset.revoked_at)

    def test_upgrade_links_only_existing_connected_accounts(self):
        from django.apps import apps
        from importlib import import_module
        connection=self.connected()
        m.ProviderConnection.objects.filter(pk=connection["id"]).update(asset=None)
        import_module("backend.migrations.0045_posture_authority_links").link_existing_connections(apps,None)
        row=m.ProviderConnection.objects.get(pk=connection["id"])
        self.assertEqual(row.asset.identifier,"123456789012")
        self.assertEqual(row.asset.workspace_id,row.workspace_id)
        self.assertEqual(m.PostureAsset.objects.filter(workspace=self.workspace,kind="aws_account").count(),1)

class LiveNormalisationTests(SimpleTestCase):
    def test_domain_three_checks_and_missing_values(self):
        result=live_posture.domain_evaluation({"host":"example.com","addresses":["93.184.216.34"],"tls":{"certificate_verified":True,"certificate_expires_at":(timezone.now()+timedelta(days=90)).isoformat()},"http":{"status_code":200,"hsts":"max-age=31536000"}})
        self.assertEqual(result["counts"]["Passed"],3)
        self.assertEqual(live_posture.domain_evaluation({"host":"example.com"})["counts"]["Unknown"],3)

    def test_ambiguous_selectors_and_denied_guardrails_are_not_passes(self):
        self.assertEqual(live_posture.management_coverage({"AdvancedEventSelectors":[{}]}),(None,None))
        read,write=live_posture.management_coverage({"EventSelectors":[{"IncludeManagementEvents":True,"ReadWriteType":"All","ExcludeManagementEventSources":[]}]})
        self.assertEqual((read,write),(True,True))
        result=live_posture.aws_evaluation({"identity":{"account_id":"123456789012"},"records":[{"kind":"s3_account_guardrails","observation":{"state":"unavailable"}},{"kind":"cloudtrail","is_logging":True,"multi_region":True,"management_read":None,"management_write":None}]})
        self.assertEqual([row["outcome"] for row in result["checks"]],["Unavailable","Unknown"])


    def test_live_sdk_reads_guardrails_and_selectors_into_same_rules(self):
        from backend import aws_provider
        from botocore.exceptions import ClientError
        flags={key:True for key in live_posture.BPA}
        s3control=SimpleNamespace(get_public_access_block=lambda **kw:{"PublicAccessBlockConfiguration":flags})
        s3=SimpleNamespace(list_buckets=lambda **kw:{"Buckets":[]})
        trail="arn:aws:cloudtrail:af-south-1:123456789012:trail/Approved"
        selectors={"EventSelectors":[{"IncludeManagementEvents":True,"ReadWriteType":"All","ExcludeManagementEventSources":[]}]}
        cloudtrail=SimpleNamespace(describe_trails=lambda **kw:{"trailList":[{"TrailARN":trail,"IsMultiRegionTrail":True}]},get_trail_status=lambda **kw:{"IsLogging":True},get_event_selectors=lambda **kw:selectors)
        clients={"s3control":s3control,"s3":s3,"cloudtrail":cloudtrail}
        aws=SimpleNamespace(client=lambda name,**kw:clients[name])
        connection=SimpleNamespace(config={"regions":["af-south-1"],"resources":["S3","CloudTrail"]})
        with patch("backend.aws_provider.session",return_value=(aws,{"account_id":"123456789012"})):
            collected=aws_provider.collect(connection)
            self.assertEqual(live_posture.aws_evaluation(collected)["counts"]["Passed"],2)
            selectors.clear();selectors["AdvancedEventSelectors"]=[{}]
            collected=aws_provider.collect(connection)
            self.assertEqual(live_posture.aws_evaluation(collected)["counts"]["Unknown"],1)
            self.assertFalse(collected["complete"])
            def denied(**kw):raise ClientError({"Error":{"Code":"AccessDenied"}},"GetPublicAccessBlock")
            s3control.get_public_access_block=denied
            collected=aws_provider.collect(connection)
            self.assertEqual(live_posture.aws_evaluation(collected)["counts"]["Unavailable"],1)
            self.assertFalse(collected["complete"])


def load_tests(loader, tests, pattern):
    # Reuse the existing fixture without rerunning its inherited test methods.
    import unittest
    return unittest.TestSuite(cls(name) for cls in (PostureGapTests,LiveNormalisationTests)
                              for name in cls.__dict__ if name.startswith("test_"))
