from .security_support import login as security_login
import json

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from pypdf import PdfReader

from backend import models, planning, library


@override_settings(LOCAL_DEV=False)
class PlanningTests(TestCase):
    def setUp(self):
        User=get_user_model()
        self.user=User.objects.create(username="planner@example.com",email="planner@example.com")
        models.AccountProfile.objects.create(user=self.user,email_verified=True)
        self.workspace=models.Workspace.objects.create(name="Plan workspace",created_by=self.user)
        self.membership=models.Membership.objects.create(workspace=self.workspace,user=self.user,role="owner",can_review_applicability=True)
        self.client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost")
        security_login(self.client,self.user)
        self.company=models.Organisation.objects.create(workspace=str(self.workspace.pk),created_by="fixture")
        self.profile=models.CompanyProfile.objects.create(organisation=self.company,revision=1,legal_name="Fictional Test Bank Ltd",
            registration_number="TEST-001",country="Nigeria",registered_address="Test address",business_activities="Banking",
            contact_name="Test owner",contact_email="planner@example.com",representative_authority="Test resolution",
            created_by="fixture")
        models.VerificationDecision.objects.create(profile=self.profile,outcome="verified",reason="Test fixture",
            sources=[],reviewer="fixture")
        record=models.LicenceRecord.objects.create(organisation=self.company,created_by="fixture")
        self.licence=models.LicenceVersion.objects.create(licence=record,revision=1,issuer="CBN",licence_class="payment service bank",
            identifier="TEST-LIC-01",activities="Banking",valid_from="2025-01-01",valid_until="2027-12-31",created_by="fixture")
        models.VerificationDecision.objects.create(licence_version=self.licence,outcome="verified",reason="Test fixture",
            sources=[],reviewer="fixture")
        path=next((library.ROOT/"library/PDFs").glob("B02_*.pdf"))
        edition=models.Edition.objects.create(hash=planning.B02,title="CBN bank framework 2024",ids="B02",
            format=".pdf",quality="research_copy",original=path.read_bytes())
        pdf=PdfReader(path)
        for locator,page in (("III.1.1.b",34),("page:5",5)):
            models.Passage.objects.create(id=planning.B02+"/"+locator,edition=edition,page=page,
                locator=locator,text=pdf.pages[page-1].extract_text(),quality="extracted")
        models.ProvisionHistory.objects.create(series="B02.III.1.1.b",start_date="2024-07-01",
            passage_id=planning.B02+"/III.1.1.b",date_basis_id=planning.B02+"/page:5",recorded_by="fixture",rationale="Test fixture")
        models.Control.objects.create(id="C08",title="Periodic access review",mapping="D B02 Appendix III §1.1(b)",
                                      owner_evidence="Roster and decisions",procedure="Compare review coverage")
        self.plan_body=dict(organisation_id=str(self.company.pk),name="Q2 bank plan",activity="Banking",
            application="Settlement Desk",environment="production",start="2026-04-01",end="2026-06-30",
            licence_version_ids=[self.licence.pk])
        self.item_body=dict(control_id="C08",owner_user_id=self.user.pk,cadence="quarterly",
            cadence_basis="Customer policy AP-4 effective 1 April 2026",due_date="2026-06-30",
            evidence_requests=["Full user roster","Dated decisions","Effective removal evidence"])

    def call(self,path,body=None,method="GET",status=200,client=None):
        client=client or self.client
        headers={"HTTP_X_WORKSPACE_ID":str(self.workspace.pk)}
        if method!="GET":
            headers["HTTP_X_CSRFTOKEN"]=client.get("/v1/auth/csrf").json()["csrfToken"]
        response=client.generic(method,"/v1/plans"+path,data=json.dumps(body or {}),
            content_type="application/json",**headers)
        self.assertEqual(response.status_code,status,response.content)
        return response.json()

    def plan_and_item(self,plan_body=None,item_body=None):
        plan=self.call("",plan_body or self.plan_body,"POST")
        path="/"+plan["id"]
        item=self.call(path+"/items",item_body or self.item_body,"POST")
        return path,item

    def review(self,path,item,outcome="applies",status=200):
        return self.call(path+"/items/"+item["id"]+"/applicability",
            dict(plan_revision=item["plan_revision"],item_revision=item["revision"],outcome=outcome,
                 rationale="Test legal review of the named activity and selected source provisions.",
                 reviewer_qualification="Authorised legal reviewer for this fictional test."),"POST",status)

    def test_plan_applicability_schedule_and_summary(self):
        path,item=self.plan_and_item()
        self.assertEqual(item["applicability"],"unresolved")
        self.assertEqual(item["legal_review"],"pending")
        self.assertFalse(item["ready_for_evidence"])
        self.assertEqual(item["cadence_basis"],self.item_body["cadence_basis"])
        result=self.review(path,item)
        self.assertEqual(result["applicability"],"applies")
        self.assertTrue(result["ready_for_evidence"])
        self.assertEqual(result["source_passages"][0]["id"],planning.B02+"/III.1.1.b")
        summary=self.call(path+"/summary")
        self.assertEqual(summary["counts"],dict(applies=1,excluded=0,unresolved=0))
        self.assertEqual(summary["ready_for_evidence"],1)
        self.review(path,item,status=409)
        history=self.call(path+"/items/"+item["id"]+"/history")
        self.assertEqual(len(history["decisions"]),1)
        self.assertTrue(self.call(path+"/candidates")["controls"])

    def test_company_and_licence_changes_require_refresh_and_preserve_history(self):
        path,item=self.plan_and_item()
        self.review(path,item)
        replacement=models.CompanyProfile.objects.get(pk=self.profile.pk)
        replacement.pk=None
        replacement.revision=2
        replacement.legal_name="Fictional Test Bank Updated Ltd"
        replacement.save()
        models.VerificationDecision.objects.create(profile=replacement,outcome="verified",reason="Updated fixture",reviewer="fixture")
        current=self.call(path+"/items/"+item["id"])
        self.assertEqual(current["applicability"],"unresolved")
        self.assertTrue(current["stale_reasons"])
        self.assertEqual(current["decision"]["outcome"],"applies")
        updated=self.call(path,{**self.plan_body,"base_revision":1},"PUT")
        self.assertEqual(updated["revision"],2)
        item=self.call(path+"/items/"+item["id"])
        self.assertIsNone(item["decision"])
        self.review(path,item)
        old=self.call(path+"/history")[0]
        self.assertEqual(old["company_snapshot"]["legal_name"],"Fictional Test Bank Ltd")
        licence=models.LicenceVersion.objects.get(pk=self.licence.pk)
        licence.pk=None;licence.revision=2;licence.identifier="TEST-UPDATED";licence.save()
        self.assertEqual(self.call(path+"/items/"+item["id"])["applicability"],"unresolved")

    def test_bad_licence_period_and_source_fail_without_decision(self):
        path,item=self.plan_and_item(plan_body={**self.plan_body,"licence_version_ids":[]})
        self.review(path,item,status=400)
        self.review(path,item,outcome="excluded",status=400)
        self.assertFalse(models.ApplicabilityDecision.objects.exists())
        self.review(path,item,outcome="unresolved")
        path,item=self.plan_and_item(plan_body={**self.plan_body,"start":"2024-01-01","end":"2024-06-30"},
                                     item_body={**self.item_body,"due_date":"2024-06-30"})
        self.review(path,item,status=400)
        # A verified non-bank licence cannot inherit the B02 bank mapping.
        self.licence.licence_class="payment solution service provider"
        self.licence.save(update_fields=["licence_class"])
        path,item=self.plan_and_item()
        self.review(path,item,status=400)
        excluded=self.review(path,item,outcome="excluded")
        self.assertFalse(excluded["ready_for_evidence"])
        self.assertEqual(excluded["applicability"],"excluded")

    def test_permissions_and_cross_workspace_boundaries(self):
        path,item=self.plan_and_item()
        self.membership.can_review_applicability=False
        self.membership.save()
        self.review(path,item,status=403)
        headers={"HTTP_X_WORKSPACE_ID":str(self.workspace.pk),
                 "HTTP_X_CSRFTOKEN":self.client.get("/v1/auth/csrf").json()["csrfToken"]}
        result=self.client.patch(f"/v1/workspaces/{self.workspace.pk}/members/{self.user.pk}",
            data=json.dumps({"can_review_applicability":True}),content_type="application/json",**headers)
        self.assertEqual(result.status_code,200,result.content)
        self.review(path,item)
        foreign=get_user_model().objects.create(username="foreign@example.com",email="foreign@example.com")
        models.AccountProfile.objects.create(user=foreign,email_verified=True)
        foreign_workspace=models.Workspace.objects.create(name="Foreign",created_by=foreign)
        models.Membership.objects.create(workspace=foreign_workspace,user=foreign,role="owner")
        outsider=Client(HTTP_HOST="localhost")
        security_login(outsider,foreign)
        denied=outsider.get("/v1/plans"+path,HTTP_X_WORKSPACE_ID=str(foreign_workspace.pk))
        self.assertEqual(denied.status_code,404)
        viewer=get_user_model().objects.create(username="viewer@example.com",email="viewer@example.com")
        models.AccountProfile.objects.create(user=viewer,email_verified=True)
        models.Membership.objects.create(workspace=self.workspace,user=viewer,role="viewer")
        read_only=Client(HTTP_HOST="localhost")
        security_login(read_only,viewer)
        self.call(path,client=read_only)
        self.call(path+"/items",self.item_body,"POST",403,client=read_only)

    def test_validation_duplicate_controls_and_stale_configuration(self):
        path,item=self.plan_and_item()
        self.call(path+"/items",self.item_body,"POST",409)
        self.call(path,{**self.plan_body,"base_revision":0},"PUT",409)
        self.call(path+"/items/"+item["id"],{**self.item_body,"base_revision":1,"cadence_basis":""},"PUT",400)
        self.call(path+"/items/"+item["id"],{**self.item_body,"base_revision":1,"due_date":"2027-01-01"},"PUT",400)
        self.call(path+"/items/"+item["id"],{**self.item_body,"base_revision":1,"owner_user_id":99999},"PUT",400)
        self.call(path+"/items/"+item["id"],{**self.item_body,"base_revision":1,"source_passage_ids":["missing"]},"PUT",400)
        self.assertEqual(self.call(path+"/items/"+item["id"])["revision"],1)
        self.review(path,item)
        updated=self.call(path+"/items/"+item["id"],{**self.item_body,"base_revision":1},"PUT")
        self.assertEqual(updated["applicability"],"unresolved")
        self.assertEqual(len(self.call(path+"/items/"+item["id"]+"/history")["revisions"]),2)
        self.review(path,item,status=409)

    def test_reviewer_authority_revocation_and_readiness(self):
        path,item=self.plan_and_item()
        self.review(path,item)
        self.membership.role="viewer"
        self.membership.save()
        result=self.call(path+"/items/"+item["id"])
        self.assertFalse(result["owner_active"])
        self.assertFalse(result["ready_for_evidence"])
        self.membership.role="admin"
        self.membership.can_review_applicability=False
        self.membership.save()
        response=self.client.patch(f"/v1/workspaces/{self.workspace.pk}/members/{self.user.pk}",
            data=json.dumps({"can_review_applicability":True}),content_type="application/json",
            HTTP_X_WORKSPACE_ID=str(self.workspace.pk),
            HTTP_X_CSRFTOKEN=self.client.get("/v1/auth/csrf").json()["csrfToken"])
        self.assertEqual(response.status_code,403)
        self.assertFalse(models.Membership.objects.get(pk=self.membership.pk).can_review_applicability)

    def test_unverified_company_and_midperiod_source_changes_remain_unresolved(self):
        path,item=self.plan_and_item()
        models.ProvisionHistory.objects.create(series="B02.III.1.1.b",start_date="2026-05-01",
            passage_id=planning.B02+"/III.1.1.b",date_basis_id=planning.B02+"/page:5",
            recorded_by="fixture",rationale="Test a revision boundary inside a plan period")
        self.review(path,item,status=400)
        self.assertFalse(models.ApplicabilityDecision.objects.exists())
        models.ProvisionHistory.objects.filter(start_date="2026-05-01").delete()
        # A genuinely changed company verification makes the pinned snapshot stale.
        models.VerificationDecision.objects.filter(profile=self.profile).update(outcome="returned")
        self.review(path,item,status=409)
        self.call(path,{**self.plan_body,"base_revision":1},"PUT")
        item=self.call(path+"/items/"+item["id"])
        self.review(path,item,status=400)
        self.assertEqual(self.call(path+"/items/"+item["id"])["legal_review"],"pending")
