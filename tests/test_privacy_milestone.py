"""Native-source publication and fictional NDPA/GAID registration/audit workflows."""
import base64
import copy
import csv
import io
import json
import zipfile
from datetime import timedelta
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from pypdf import PdfReader
from backend import models, service, library, privacy_sources as sources, publications, privacy_rules, jobs, remediation, security
from .private_support import PrivateStorageTestMixin
from .security_support import login


def case_scope(control):
    return dict(entity="Fictional Privacy Company Ltd",application="Organisation privacy governance",environment="organisation",
                start="2026-01-01",end="2026-12-31",control=control)


def packet(control,tier="UHL"):
    common={k:v for k,v in case_scope(control).items() if k in ("entity","application","environment")}
    def f(kind,at="2026-01-01T09:00:00+01:00",**fields):
        return dict(common,kind=kind,at=at,**fields)
    rows=[
        f("privacy_entity",registered_name=common["entity"],established_on="2024-01-10",business_started_on="2024-03-20"),
        f("privacy_classification","2026-12-01T09:00:00+01:00",tier=tier,role="controller",rationale="Fictional documented designation, pending legal review",valid_from="2026-01-01",valid_until="2026-12-31"),
        f("registration_receipt","2025-10-01T09:00:00+01:00" if tier!="OHL" else "2026-01-01T09:00:00+01:00",
          registered_name=common["entity"],tier=tier,registration_id="TEST-NDPC-001",receipt_type="initial" if tier!="OHL" else "renewal",
          valid_from="2025-10-01" if tier!="OHL" else "2026-01-01",valid_until="not_stated" if tier!="OHL" else "2026-12-31",status="acknowledged",authority="NDPC")]
    if control=="C06": return rows
    rows += [
        f("privacy_obligation_plan",audit_period_start="2025-10-01",audit_period_end="2026-09-30",audit_due_on="2026-10-15",filing_due_on="2026-10-31",
          deadline_review="confirmed",audit_cycle="annual",filing_cycle="annual",deadline_basis="Fictional reviewed test schedule; not a declaration of statutory filing dates"),
        f("privacy_audit","2026-10-10T09:00:00+01:00",audit_period_start="2025-10-01",audit_period_end="2026-09-30",
          registered_name=common["entity"],report_ref="TEST-AUDIT-1",workpapers_ref="TEST-WORKPAPERS-1",audit_scope="Fictional controller processing boundary",
          auditor="Fictional privacy auditor",status="completed")]
    if tier!="OHL":
        rows += [
            f("privacy_filing","2026-10-20T09:00:00+01:00",audit_period_start="2025-10-01",audit_period_end="2026-09-30",
              registered_name=common["entity"],tier=tier,receipt_ref="TEST-CAR-1",channel="dpco_portal",provider="Fictional DPCO",status="acknowledged",authority="NDPC"),
            f("dpco_credential",provider="Fictional DPCO",licence_ref="TEST-DPCO-LICENCE",valid_from="2025-01-01",valid_until="2027-12-31",
              checked_by="Fictional reviewer",verification_basis="Fictional dated licence exhibit, not a live registry verification")]
    return rows


@override_settings(LOCAL_DEV=False)
class PrivacyMilestoneTests(PrivateStorageTestMixin,TestCase):
    @classmethod
    def setUpTestData(cls):
        manifest=json.loads((library.ROOT/"library/sources.json").read_text(encoding="utf-8-sig"))
        needed=set(sources.required(["C06","C07"]).values())
        for sha in (sources.P01,sources.P02):
            url,meta=next((u,m) for u,m in manifest.items() if m.get("sha256")==sha)
            data=(library.ROOT/"library"/meta["file"]).read_bytes()
            edition=models.Edition.objects.create(hash=sha,title=meta["title"],ids="P01" if sha==sources.P01 else "P02",
                format=".pdf",quality="research_copy",original=data)
            reader=PdfReader(io.BytesIO(data))
            for pid in sorted(needed):
                if not pid.startswith(sha+"/"): continue
                page=int(pid.split("page:")[1])
                models.Passage.objects.create(id=pid,edition=edition,page=page,locator=f"page:{page}",text=reader.pages[page-1].extract_text(),quality="extracted")
            models.Retrieval.objects.create(url=url,date=meta["retrieved_utc"],resolved=url,filename=meta["file"],hash=sha)
        for control in ("C06","C07"):
            models.Control.objects.create(id=control,title=control,mapping="P01 P02",owner_evidence="",procedure="")

    def account(self,name,staff=False):
        user=get_user_model().objects.create(username=name+"@example.com",email=name+"@example.com",is_staff=staff)
        models.AccountProfile.objects.create(user=user,email_verified=True)
        models.MFADevice.objects.create(user=user,enabled=True,revision=1,
            encrypted_secret=security.encrypt(base64.b32encode(b"fictional-test-seed!!").decode()))
        client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost")
        login(client,user)
        return user,client

    def setUp(self):
        super().setUp()
        self.owner,self.client=self.account("privacy-owner")
        self.other,self.other_client=self.account("privacy-reviewer")
        self.editor,self.editor_client=self.account("library-editor",True)
        self.publisher,self.publisher_client=self.account("library-reviewer",True)
        self.editor.user_permissions.add(*Permission.objects.filter(content_type__app_label="backend",
            codename__in=["add_librarypublication","change_librarypublication"]))
        self.publisher.user_permissions.add(Permission.objects.get(content_type__app_label="backend",codename="change_librarypublication"))
        self.workspace=models.Workspace.objects.create(name="Fictional privacy workspace",created_by=self.owner)
        self.foreign=models.Workspace.objects.create(name="Foreign",created_by=self.other)
        models.Membership.objects.create(workspace=self.workspace,user=self.owner,role="owner",can_review_applicability=True)
        models.Membership.objects.create(workspace=self.workspace,user=self.other,role="reviewer")
        models.Membership.objects.create(workspace=self.foreign,user=self.other,role="owner")

    def call(self,path,body=None,method="GET",status=200,actor="owner",wid=None,grant=None,binary=False):
        client={"owner":self.client,"other":self.other_client,"editor":self.editor_client,"publisher":self.publisher_client}[actor]
        headers={"HTTP_X_WORKSPACE_ID":str(wid or self.workspace.pk)}
        if grant: headers["HTTP_X_ACCESS_GRANT_ID"]=str(grant.pk)
        if method!="GET": headers["HTTP_X_CSRFTOKEN"]=client.get("/v1/auth/csrf").json()["csrfToken"]
        response=client.generic(method,"/v1"+path,data=body if isinstance(body,bytes) else json.dumps(body or {}),
            content_type="application/octet-stream" if isinstance(body,bytes) else "application/json",**headers)
        self.assertEqual(response.status_code,status,response.content[:1200])
        return response if binary else response.json()

    def draft(self,controls=None,**changes):
        controls=controls or ["C06","C07"]
        return self.call("/library/publications",dict(controls=controls,effective_from="2025-09-19",effective_until=None,
            date_basis="Fictional editorial review of GAID issuance and supplied effective date, not a legal approval",
            reason="Fictional source transcription/provenance review",source_passage_ids=sources.required(controls),**changes),"POST",actor="editor")

    def publish(self,controls=None):
        draft=self.draft(controls)
        return self.call(f"/library/publications/{draft['id']}/publish",dict(sha256=draft["sha256"],reason="Independent fictional editorial source review",
            acknowledge_source_review=True),"POST",actor="publisher")

    def create(self,control="C06",pub=None,status=200,**changes):
        return self.call("/assessments",dict(case_scope(control),publication_id=(pub or self.publish())["id"],**changes),"POST",status=status)

    def upload(self,cid,rows,name="privacy.json"):
        return self.call(f"/assessments/{cid}/evidence?filename={name}",json.dumps(rows).encode(),"POST")

    def assess(self,control="C06",rows=None,pub=None):
        cid=self.create(control,pub)["id"]
        self.upload(cid,packet(control) if rows is None else rows)
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        result=self.call(f"/assessments/{cid}/evaluate",preview["confirmation_input"],"POST")
        return cid,result

    def finding(self,result,check):
        return next(f for f in result["findings"] if f["check"]==check)

    def withdraw(self,pub):
        return self.call(f"/library/publications/{pub['id']}/withdraw",dict(sha256=pub["sha256"],reason="Fictional source withdrawal"),"POST",actor="editor")

    def test_independent_review_publication_integrity_and_full_schedules(self):
        draft=self.draft()
        self.assertEqual(draft["status"],"draft")
        self.assertEqual(draft["sha256"],service.digest(service.canonical(draft["payload"]).encode()))
        self.assertEqual(len([k for k in draft["payload"]["passages"] if k.startswith("schedule2_")]),17)
        self.assertEqual(len([k for k in draft["payload"]["passages"] if k.startswith("schedule7_")]),5)
        body=dict(sha256=draft["sha256"],reason="Fictional review",acknowledge_source_review=True)
        self.call(f"/library/publications/{draft['id']}/publish",body,"POST",actor="editor",status=403)
        self.call(f"/library/publications/{draft['id']}/publish",{**body,"sha256":"0"*64},"POST",actor="publisher",status=409)
        pub=self.call(f"/library/publications/{draft['id']}/publish",body,"POST",actor="publisher")
        self.assertEqual(pub["status"],"published")
        self.assertEqual(pub["legal_review"],"pending")
        self.assertEqual([e["action"] for e in pub["history"]],["created","published"])
        self.call(f"/library/publications/{draft['id']}/publish",body,"POST",actor="publisher",status=409)

    def test_no_workspace_owner_mfa_or_stale_auth_bypass(self):
        body=dict(controls=["C06"],effective_from="2025-09-19",effective_until=None,date_basis="Test",
            reason="Test",source_passage_ids=sources.required(["C06"]))
        self.call("/library/publications",body,"POST",status=403)
        models.MFADevice.objects.filter(user=self.editor).update(enabled=False)
        self.call("/library/publications",body,"POST",actor="editor",status=403)
        models.MFADevice.objects.filter(user=self.editor).update(enabled=True)
        session=self.editor_client.session; session.pop("recent_auth",None); session.save()
        self.call("/library/publications",body,"POST",actor="editor",status=403)

    def test_staff_flag_alone_does_not_grant_source_editor_authority(self):
        draft=self.draft()
        self.editor.user_permissions.clear()
        self.call("/library/publications/candidates",actor="editor",status=403)
        self.call(f"/library/publications/{draft['id']}",actor="editor",status=404)
        self.call(f"/library/publications/{draft['id']}/publish",dict(sha256=draft["sha256"],reason="Test",acknowledge_source_review=True),
            "POST",actor="editor",status=403)

    def test_workspace_export_includes_only_referenced_source_publications(self):
        from backend import offboarding
        pub=self.publish()
        self.create(pub=pub)
        foreign_pub=self.publish(["C06"])
        self.call("/assessments",dict(case_scope("C06"),publication_id=foreign_pub["id"]),"POST",actor="other",wid=self.foreign.pk)
        value,_=offboarding.collect(self.workspace.pk,0,timezone.now())
        self.assertEqual([p["id"] for p in value["tables"]["library_publications"]],[pub["id"]])
        self.assertEqual(len(value["tables"]["library_publication_history"]),2)

    def test_unpublished_returned_incomplete_or_wrong_control_package_cannot_run(self):
        draft=self.draft(["C06"])
        self.create("C06",draft,status=409)
        self.call(f"/library/publications/{draft['id']}/return",dict(sha256=draft["sha256"],reason="Needs source correction"),"POST",actor="publisher")
        self.create("C06",draft,status=409)
        self.create("C07",self.publish(["C06"]),status=409)
        self.call("/assessments",case_scope("C06"),"POST",status=400)
        self.assertEqual(self.call("/library/publications"),[self.call("/library/publications")[0]])
        self.call(f"/library/publications/{draft['id']}",status=404)

    def test_publication_rejects_missing_sources_ocr_and_changed_bytes(self):
        models.Passage.objects.filter(pk=sources.P02+"/page:64").update(quality="ocr_unreviewed")
        body=dict(controls=["C07"],effective_from="2025-09-19",effective_until=None,date_basis="Test",reason="Test",source_passage_ids=sources.required(["C07"]))
        self.call("/library/publications",body,"POST",actor="editor",status=400)
        models.Passage.objects.filter(pk=sources.P02+"/page:64").update(quality="extracted")
        draft=self.draft()
        models.Edition.objects.filter(pk=sources.P02).update(original=b"tampered")
        self.call(f"/library/publications/{draft['id']}/publish",dict(sha256=draft["sha256"],reason="Test",acknowledge_source_review=True),
            "POST",actor="publisher",status=409)

    def test_date_bounds_acknowledgement_and_provenance_are_required(self):
        body=dict(controls=["C06"],effective_from="2025-01-01",effective_until=None,date_basis="Test",reason="Test",source_passage_ids=sources.required(["C06"]))
        self.call("/library/publications",body,"POST",actor="editor",status=400)
        body["effective_from"]="2025-09-19"; body["source_passage_ids"]={}
        self.call("/library/publications",body,"POST",actor="editor",status=400)
        draft=self.draft(["C06"])
        self.call(f"/library/publications/{draft['id']}/publish",dict(sha256=draft["sha256"],reason="Test",acknowledge_source_review=False),
            "POST",actor="publisher",status=400)
        models.Retrieval.objects.filter(hash=sources.P01).delete()
        body["source_passage_ids"]=sources.required(["C06"])
        self.call("/library/publications",body,"POST",actor="editor",status=400)

    def test_complete_c06_uhl_once_and_ohl_annual_coverage(self):
        pub=self.publish()
        for tier in ("UHL","EHL","OHL"):
            cid,result=self.assess(rows=packet("C06",tier),pub=pub)
            self.assertEqual(self.finding(result,"registration")["status"],"evidenced")
            self.assertEqual(self.finding(result,"operation")["status"],"evidenced")
            self.assertEqual(result["missing_evidence"],[])
            self.assertEqual(result["legal_review"],"pending")
            self.assertEqual(result["applicability"],"confirm by processing role and designation")
            self.assertIn("GAID 2025",result["rule_checked"]["source"])
            self.assertNotIn("CBN",result["rule_checked"]["source"])
            self.assertEqual({c["publication_id"] for c in result["rule_checked"]["passages"].values()},{pub["id"]})
            self.assertEqual(self.call(f"/assessments/{cid}/evaluate",{},"POST")["run_id"],result["run_id"])

    def test_missing_receipt_and_payment_only_are_unverified_not_legal_failure(self):
        for rows in (packet("C06")[:-1],[*packet("C06")[:-1],{**packet("C06")[-1],"status":"payment_only"}]):
            _,result=self.assess(rows=rows)
            self.assertEqual(self.finding(result,"registration")["status"],"unknown")
            self.assertEqual(result["exceptions"],[])
            self.assertNotIn("licence",[g["kind"] for g in result["missing_evidence"]])

    def test_other_entity_tier_and_conflicting_designations_do_not_pass(self):
        rows=packet("C06")
        rows[-1]["registered_name"]="Unrelated Company"
        _,result=self.assess(rows=rows)
        self.assertEqual(self.finding(result,"registration")["status"],"conflict")
        rows=packet("C06")+[{**packet("C06")[1],"tier":"OHL"}]
        _,result=self.assess(rows=rows)
        self.assertEqual(self.finding(result,"designation")["status"],"conflict")

    def test_non_ndpc_receipts_and_unrelated_audit_entity_are_conflicts(self):
        rows=packet("C06")
        rows[2]["authority"]="CAC"
        _,result=self.assess(rows=rows)
        self.assertEqual(self.finding(result,"registration")["status"],"conflict")
        rows=packet("C07")
        next(f for f in rows if f["kind"]=="privacy_audit")["registered_name"]="Different Entity"
        _,result=self.assess("C07",rows)
        self.assertEqual(self.finding(result,"audit_completion")["status"],"conflict")

    def test_significant_change_reopens_designation_and_tracks_notification(self):
        rows=packet("C06")
        common={k:rows[0][k] for k in ("entity","application","environment")}
        change=dict(common,kind="privacy_change",at="2026-06-01T09:00:00+01:00",change="CH1",significant="yes",detail="Fictional processing change")
        notice=dict(common,kind="registration_change_receipt",at="2026-07-31T09:00:00+01:00",registered_name=rows[0]["registered_name"],change="CH1",receipt_ref="TEST-NOTICE",status="acknowledged",authority="NDPC")
        rows[1]["at"]="2026-05-01T09:00:00+01:00"
        _,result=self.assess(rows=rows+[change])
        self.assertEqual(self.finding(result,"designation")["status"],"unknown")
        rows[1]["at"]="2026-12-01T09:00:00+01:00"
        _,result=self.assess(rows=rows+[change,notice])
        self.assertEqual(self.finding(result,"change_notification")["status"],"evidenced")
        notice["at"]="2026-08-01T09:00:00+01:00"
        _,result=self.assess(rows=rows+[change,notice])
        self.assertEqual(self.finding(result,"change_notification")["status"],"observed_gap")

    def test_complete_c07_audit_and_car_or_ohl_renewal_are_separate(self):
        for tier in ("UHL","EHL","OHL"):
            _,result=self.assess("C07",packet("C07",tier))
            self.assertEqual(self.finding(result,"audit_completion")["status"],"evidenced")
            filing=self.finding(result,"filing")
            self.assertEqual(filing["status"],"evidenced")
            self.assertEqual(filing["route"],"ohl_renewal" if tier=="OHL" else "car")
            self.assertEqual(self.finding(result,"operation")["status"],"evidenced")
            self.assertEqual(result["missing_evidence"],[])

    def test_ohl_renewal_does_not_replace_audit_or_initial_registration_renewal(self):
        rows=[f for f in packet("C07","OHL") if f["kind"]!="privacy_audit"]
        _,result=self.assess("C07",rows)
        self.assertEqual(self.finding(result,"filing")["status"],"evidenced")
        self.assertEqual(self.finding(result,"audit_completion")["status"],"unknown")
        rows=packet("C07","OHL"); rows[2]["receipt_type"]="initial"
        _,result=self.assess("C07",rows)
        self.assertEqual(self.finding(result,"filing")["status"],"unknown")

    def test_car_receipt_does_not_prove_audit_and_wrong_year_is_not_reused(self):
        rows=[f for f in packet("C07") if f["kind"]!="privacy_audit"]
        _,result=self.assess("C07",rows)
        self.assertEqual(self.finding(result,"filing")["status"],"evidenced")
        self.assertEqual(self.finding(result,"audit_completion")["status"],"unknown")
        rows=packet("C07")
        next(f for f in rows if f["kind"]=="privacy_filing")["audit_period_end"]="2025-09-30"
        # Use a valid different period, rather than malformed reversed dates.
        next(f for f in rows if f["kind"]=="privacy_filing")["audit_period_start"]="2024-10-01"
        _,result=self.assess("C07",rows)
        self.assertEqual(self.finding(result,"filing")["status"],"unknown")

    def test_dpco_credentials_or_explicit_ndpc_alternative_required(self):
        rows=[f for f in packet("C07") if f["kind"]!="dpco_credential"]
        _,result=self.assess("C07",rows)
        self.assertEqual(self.finding(result,"filing")["status"],"unknown")
        filing=next(f for f in rows if f["kind"]=="privacy_filing")
        filing["channel"]="approved_alternative"
        common={k:rows[0][k] for k in ("entity","application","environment","at")}
        alternative=dict(common,kind="filing_exception",approval_ref="TEST-NDPC-ALT",approved_by="NDPC",valid_from="2026-01-01",valid_until="2026-12-31")
        _,result=self.assess("C07",rows+[alternative])
        self.assertEqual(self.finding(result,"filing")["status"],"evidenced")
        alternative["approved_by"]="Customer"
        _,result=self.assess("C07",rows+[alternative])
        self.assertEqual(self.finding(result,"filing")["status"],"unknown")

    def test_pending_deadline_directions_do_not_create_automatic_lateness(self):
        rows=packet("C07")
        plan=next(f for f in rows if f["kind"]=="privacy_obligation_plan")
        plan.update(deadline_review="pending",audit_due_on="2026-10-01",filing_due_on="2026-10-01")
        _,result=self.assess("C07",rows)
        for key in ("audit_timing","filing_timing"):
            self.assertEqual(self.finding(result,key)["status"],"unknown")
        plan["deadline_review"]="confirmed"
        _,result=self.assess("C07",rows)
        self.assertEqual(self.finding(result,"filing_timing")["status"],"observed_gap")
        self.assertEqual(result["legal_review"],"pending")
        self.assertEqual(self.finding(result,"audit_timing")["nominal_clocks"]["nominal_first_audit_due"],"2025-06-20")
        self.assertEqual(self.finding(result,"audit_timing")["nominal_clocks"]["nominal_first_post_act_car_due"],"2025-04-10")

    def test_non_major_or_exempt_does_not_become_automatic_legal_compliance(self):
        for control in ("C06","C07"):
            rows=[f for f in packet(control) if f["kind"] not in ("registration_receipt","privacy_filing","dpco_credential")]
            rows[1]["tier"]="exempt"
            for f in rows:
                if f["kind"]=="privacy_obligation_plan": f["filing_due_on"]="not_required"
            _,result=self.assess(control,rows)
            self.assertNotEqual(self.finding(result,"operation")["status"],"evidenced")
            self.assertEqual(result["legal_review"],"pending")

    def test_csv_proposals_need_confirmation_and_foreign_facts_are_flagged(self):
        pub=self.publish()
        cid=self.create(pub=pub)["id"]
        rows=packet("C06")
        fields=sorted({k for f in rows for k in f})
        out=io.StringIO(); writer=csv.DictWriter(out,fieldnames=fields)
        writer.writeheader(); writer.writerows(rows)
        self.call(f"/assessments/{cid}/evidence?filename=registration.csv",out.getvalue().encode(),"POST")
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        self.assertIsNone(preview["run_id"])
        self.assertFalse(preview["import_issues"])
        confirmation=preview["confirmation_input"]
        confirmation["facts"].append(dict(confirmation["facts"][0],kind="licence",**{"class":"payment service bank"}))
        self.call(f"/assessments/{cid}/facts",confirmation,"PUT",status=400)
        rows[1]["entity"]="Different entity"
        self.upload(cid,rows)
        self.assertTrue(self.call(f"/assessments/{cid}/facts/candidates")["issues"])

    def test_source_withdrawal_preserves_history_and_fences_new_runs_and_jobs(self):
        pub=self.publish()
        cid,result=self.assess(pub=pub)
        old=models.Run.objects.get(pk=result["run_id"]).snapshot
        version=self.call(f"/assessments/{cid}/evidence")[0]
        job=self.call(f"/assessments/{cid}/runs/jobs",dict(fact_revision=1,evidence_versions=[version["id"]]),"POST",status=202)
        claimed=jobs.claim("privacy-fixture")
        self.withdraw(pub)
        self.assertEqual(jobs.perform_claimed(claimed),"failed")
        self.create(pub=pub,status=409)
        self.call(f"/assessments/{cid}/evaluate",{},"POST",status=409)
        historical=self.call(f"/assessments/{cid}/runs/{result['run_id']}/report")
        self.assertEqual(historical["current_source_publication_state"],"withdrawn")
        self.assertEqual(models.Run.objects.get(pk=result["run_id"]).snapshot,old)
        self.assertEqual(historical["findings"],result["findings"])

    def test_changed_transcription_or_out_of_period_publication_block_new_work(self):
        pub=self.publish()
        models.Passage.objects.filter(pk=sources.P01+"/page:29").update(text="Changed")
        self.create(pub=pub,status=409)
        # Date checks apply before source lookup, including transitional/expired scopes.
        self.create(pub=pub,status=409,start="2025-01-01")

    def test_queued_c06_c07_and_native_workspace_isolation(self):
        pub=self.publish()
        for control in ("C06","C07"):
            cid,result=self.assess(control,pub=pub)
            self.call(f"/assessments/{cid}/runs/{result['run_id']}/report",actor="other",wid=self.foreign.pk,status=404)
            versions=[v["id"] for v in self.call(f"/assessments/{cid}/evidence")]
            self.call(f"/assessments/{cid}/runs/jobs",dict(fact_revision=1,evidence_versions=versions),"POST",status=202)
            self.assertEqual(jobs.perform_claimed(jobs.claim("privacy-worker")),"succeeded")
        member=models.Membership.objects.get(workspace=self.workspace,user=self.owner)
        member.role="contributor"; member.save()
        self.call(f"/assessments/{cid}/facts",dict(base_revision=1,versions=[],facts=[]),"PUT",status=403)

    def test_support_access_cannot_reuse_staff_identity_to_edit_or_read_drafts(self):
        draft=self.draft()
        grant=models.AccessGrant.objects.create(workspace=self.workspace,grantee=self.editor,created_by=self.editor,approved_by=self.owner,
            kind="support",status="active",permissions=["assessments.read"],scope={"workspace":True},starts_at=timezone.now(),
            expires_at=timezone.now()+timedelta(hours=1),reason="Fictional consent",reference="TEST",accepted_at=timezone.now())
        self.call("/library/publications/candidates",actor="editor",grant=grant,status=403)
        self.call(f"/library/publications/{draft['id']}",actor="editor",grant=grant,status=404)
        self.call(f"/library/publications/{draft['id']}/publish",dict(sha256=draft["sha256"],reason="Test",acknowledge_source_review=True),
            "POST",actor="editor",grant=grant,status=403)

    def test_task_fix_retest_review_and_audit_pack_include_publication(self):
        pub=self.publish()
        for control in ("C06","C07"):
            missing="registration_receipt" if control=="C06" else "privacy_audit"
            rows=[f for f in packet(control) if f["kind"]!=missing]
            cid,source=self.assess(control,rows,pub)
            check="registration" if control=="C06" else "audit_completion"
            index=next(i for i,g in enumerate(source["missing_evidence"]) if g["kind"]==check)
            task=self.call(f"/assessments/{cid}/runs/{source['run_id']}/tasks",
                dict(owner_user_id=self.owner.pk,due_date="2026-12-31",gap_indices=[index]),"POST")["tasks"][0]
            self.upload(cid,packet(control))
            versions=[v["id"] for v in self.call(f"/assessments/{cid}/evidence")]
            task=self.call(f"/tasks/{task['id']}/submissions",dict(base_revision=task["revision"],assessment_id=cid,evidence_versions=versions,note="Missing fictional source evidence"),"POST")
            sid=task["submissions"][-1]["id"]
            confirmation=self.call(f"/assessments/{cid}/evaluate",{},"POST")["confirmation_input"]
            task=self.call(f"/tasks/{task['id']}/submissions/{sid}/retest",dict(base_revision=task["revision"],confirmation=confirmation),"POST")
            self.assertTrue(task["submissions"][-1]["retest"]["resolved"])
            task=self.call(f"/tasks/{task['id']}/submissions/{sid}/review",dict(base_revision=task["revision"],outcome="accept",reason="Independent fictional fix review"),"POST",actor="other")
            self.assertEqual(task["status"],"closed")
            report=self.call("/reports",dict(title="Fictional privacy pack",run_ids=[source["run_id"]]),"POST")
            self.assertEqual(report["snapshot"]["library_publications"][0]["sha256"],pub["sha256"])
            report=self.call(f"/reports/{report['id']}/review",dict(snapshot_sha256=report["snapshot_sha256"],outcome="approved",
                reason="Independent report review",acknowledge_limitations=True),"POST",actor="other")
            pack=self.call(f"/reports/{report['id']}/export",{},"POST")
            response=self.call(pack["download_url"].removeprefix("/v1"),binary=True)
            archive=zipfile.ZipFile(io.BytesIO(response.content))
            proof=json.loads(archive.read("sources/publications.json"))[0]
            self.assertEqual(service.digest(service.canonical(proof["payload"]).encode()),proof["sha256"])
            for sha in (sources.P01,sources.P02):
                self.assertEqual(service.digest(archive.read(f"sources/{sha}.pdf")),sha)

    def test_retest_cannot_erase_change_tier_deadline_or_period(self):
        _,result=self.assess("C07")
        baseline=dict(case=result["scope"],facts=result["evidence_found"],findings=result["findings"])
        task=SimpleNamespace(source_run=SimpleNamespace(snapshot=json.dumps(baseline)),gap_snapshot=dict(kind="filing_timing",target={},citations=[]))
        self.assertTrue(remediation.resolution(task,baseline)[0])
        for change in ("tier","deadline","period"):
            altered=copy.deepcopy(baseline)
            if change=="tier": next(f for f in altered["facts"] if f["kind"]=="privacy_classification")["tier"]="exempt"
            elif change=="deadline": next(f for f in altered["facts"] if f["kind"]=="privacy_obligation_plan")["filing_due_on"]="2026-12-31"
            else: altered["case"]["start"]="2026-02-01"
            self.assertFalse(remediation.resolution(task,altered)[0])

    def test_unknown_designation_and_pending_deadline_can_be_reviewed_without_moving_dates(self):
        _,result=self.assess("C07")
        baseline=dict(case=result["scope"],facts=copy.deepcopy(result["evidence_found"]),findings=result["findings"])
        next(f for f in baseline["facts"] if f["kind"]=="privacy_classification")["tier"]="unknown"
        next(f for f in baseline["facts"] if f["kind"]=="privacy_obligation_plan")["deadline_review"]="pending"
        task=SimpleNamespace(source_run=SimpleNamespace(snapshot=json.dumps(baseline)),gap_snapshot=dict(kind="filing_timing",target={},citations=[]))
        current=dict(case=result["scope"],facts=result["evidence_found"],findings=result["findings"])
        self.assertTrue(remediation.resolution(task,current)[0])

    def test_planning_metadata_sources_and_unresolved_applicability(self):
        org=models.Organisation.objects.create(workspace=str(self.workspace.pk),created_by="fixture")
        models.CompanyProfile.objects.create(organisation=org,revision=1,legal_name=case_scope("C06")["entity"],registration_number="TEST",
            country="Nigeria",registered_address="Test",business_activities="Test",contact_name="Test",contact_email="test@example.com",representative_authority="Test",created_by="fixture")
        plan=self.call("/plans",dict(organisation_id=str(org.pk),name="Privacy",activity="Processing",application="Organisation privacy governance",
            environment="organisation",start="2026-01-01",end="2026-12-31",licence_version_ids=[]),"POST")
        for control in ("C06","C07"):
            item=self.call(f"/plans/{plan['id']}/items",dict(control_id=control),"POST")
            self.assertTrue(item["execution_supported"])
            self.assertEqual(item["legal_review"],"pending")
            self.assertEqual(len(item["source_passages"]),len(sources.SOURCES[control]))
            self.call(f"/plans/{plan['id']}/items/{item['id']}/applicability",dict(plan_revision=1,item_revision=1,
                outcome="applies",rationale="Test",reviewer_qualification="Test"),"POST",status=400)
