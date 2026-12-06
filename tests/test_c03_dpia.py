"""Fictional C03 API cases; source and customer review are never legal clearance."""
import copy
import io
import json
import unittest
import zipfile
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
from pypdf import PdfReader
from django.utils import timezone
from backend import models, privacy_sources, service, dpia_rules, retention
from . import test_c02_processing as fixtures


class C03DPIATests(fixtures.C02ProcessingTests):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for sha,pages in ((privacy_sources.P01,[19]),(privacy_sources.P02,range(82,101))):
            edition=models.Edition.objects.get(pk=sha); reader=PdfReader(io.BytesIO(bytes(edition.original)))
            for page in pages:
                models.Passage.objects.get_or_create(pk=sha+"/page:"+str(page),defaults=dict(edition=edition,page=page,locator="page:"+str(page),text=reader.pages[page-1].extract_text(),quality="extracted"))
        models.Control.objects.create(id="C03",title="High-risk processing and DPIA",mapping="P01 P02",owner_evidence="",procedure="")

    def setUp(self):
        super().setUp()
        publication=self.call("/library/publications",dict(controls=["C03"],effective_from="2025-09-19",effective_until=None,
            date_basis="Fictional reviewed archived NDPA/GAID scope",reason="Fictional C03 source package",source_passage_ids=privacy_sources.required(["C03"])),"POST",actor="editor")
        self.publication=self.call(f"/library/publications/{publication['id']}/publish",dict(sha256=publication["sha256"],reason="Independent fictional source review",acknowledge_source_review=True),"POST",actor="publisher")

    def c03_body(self,focus):
        body=self.c02_body(focus); body["control"]="C03"; return body

    def c03(self,focus="dpia_screening",link=True):
        cid=self.call("/assessments",self.c03_body(focus),"POST")["id"]
        row=self.new_requirement(cid,self.publication["payload"]["passages"][focus]["id"])
        if link: row=self.link(row,self.register_source)
        return cid,row

    def packet(self,focus="dpia_screening",outcome="required",level="not_high"):
        common=dict(activity="ACT-001",change="CHANGE-1")
        rows=[self.fact("processing_change",**common,nature="New automated onboarding",scope="Selected application customers",context="Fictional new deployment",purposes="Account onboarding",processing_role="controller",processing_starts_on="2026-06-25"),
            self.fact("change_population",change_count=1,scope_basis="Fictional signed change register for the selected period"),
            self.fact("dpia_screening",**common,trigger_basis="Human considered nature, scope, context and purposes under section 28",rationale="Fictional reviewed risk rationale",outcome=outcome,reviewed_by="Fictional DPO",reviewed_on="2026-06-10")]
        if focus=="dpia_screening": return rows
        rows.append(self.fact("dpia_assessment",**common,dpia_ref="DPIA-1",description="Scoped processing description",necessity_proportionality="Reviewed necessity, alternatives and proportionality",rights_risks="Identified harm to data subjects",safeguards="Reviewed safeguards",stakeholder_consultation="Fictional stakeholder consultation and rationale",completed_on="2026-06-12",reviewed_on="2026-06-13",reviewed_by="Fictional DPO"))
        if focus=="dpia_assessment": return rows
        rows.extend([self.fact("dpia_risk_population",**common,dpia_ref="DPIA-1",risk_count=1,scope_basis="Signed scoped DPIA risk inventory"),
            self.fact("dpia_risk",**common,dpia_ref="DPIA-1",risk="RISK-1",harm="Unauthorised account disclosure",mitigation="Restricted access",implementation_ref="Fictional configuration and test record",residual_level=level,residual_basis="Human residual risk rationale",decision="proceed",decision_basis="Fictional accountable decision rationale",decision_owner="Fictional business owner",reviewed_by="Fictional DPO",reviewed_on="2026-06-15")])
        return rows

    def run_packet(self,focus="dpia_screening",rows=None):
        cid,row=self.c03(focus); self.supplement(cid,self.packet(focus) if rows is None else rows)
        return cid,row,self.assess(cid)

    def review_run(self,cid,result,actor="other",status=200,**changes):
        body=dict(outcome="accepted",reason="Independent human review of supplied triggers and risk decisions; not legal clearance",acknowledge_trigger_review=True,acknowledge_risk_review=True)
        body.update(changes)
        return self.call(f"/assessments/{cid}/runs/{result['run_id']}/review",body,"POST",actor=actor,status=status)

    def check_status(self,result,check):
        return next(f["status"] for f in result["findings"] if f["check"]==check)

    def test_source_package_includes_full_schedule_and_separate_contracts(self):
        payload=self.publication["payload"]
        self.assertEqual(len([k for k in payload["passages"] if k.startswith("schedule4_")]),19)
        self.assertEqual(set(payload["requirement_contracts"]),dpia_rules.REQUIREMENTS)
        self.assertIn("28.",payload["passages"]["dpia_screening"]["text"])
        self.assertEqual(payload["legal_review"],"pending")

    def test_creation_requires_approved_register_scope_publication_and_key(self):
        for field,value,status in (("requirement_key","processing_records",400),("application","Other",400),("register_observed_at",None,400),("publication_id",None,400)):
            body=self.c03_body("dpia_screening"); body[field]=value
            self.call("/assessments",body,"POST",status=status)
        self.call("/assessments",self.c03_body("dpia_screening"),"POST",actor="outsider",wid=self.foreign.pk,status=404)

    def test_register_proposals_require_original_link_and_human_confirmation(self):
        cid,row=self.c03(link=False)
        preview=self.call(f"/assessments/{cid}/facts/candidates")
        self.assertFalse(preview["facts"])
        before=self.file_counts(); self.link(row,self.register_source)
        preview=self.call(f"/assessments/{cid}/facts/candidates")
        self.assertEqual(preview["facts"][0]["version"],self.register_source["id"])
        self.assertEqual(preview["proposals"][0]["status"],"needs_review")
        self.assertEqual(self.file_counts(),before)
        self.assertFalse(models.Confirmation.objects.filter(case_id=cid).exists())

    def test_register_alone_does_not_infer_changes_or_trigger(self):
        cid,_=self.c03(); result=self.assess(cid)
        self.assertEqual(self.check_status(result,"change_population"),"unknown")
        self.assertFalse(any(f["check"]=="trigger_review" for f in result["findings"]))
        self.assertNotEqual(self.check_status(result,"operation"),"evidenced")

    def test_screening_requires_independent_explicit_human_review(self):
        cid,row,result=self.run_packet()
        self.assertEqual(self.check_status(result,"operation"),"evidenced")
        self.assertEqual(result["review_status"],"awaiting_review")
        self.review_run(cid,result,actor="owner",status=403)
        self.review_run(cid,result,acknowledge_trigger_review=False,status=400)
        self.review_run(cid,result)
        saved=self.call(f"/assessments/{cid}/runs/{result['run_id']}")
        self.assertEqual(saved["review_status"],"accepted")
        self.assertIn("Human trigger review acknowledged",saved["review_decision"]["reason"])
        self.assertEqual(self.get(row)["lifecycle"]["status"],"not_assessed")

    def test_uncertain_or_processor_role_does_not_auto_resolve_applicability(self):
        for mode in ("uncertain","processor"):
            rows=self.packet()
            if mode=="uncertain": rows[-1]["outcome"]="uncertain"
            else: rows[0]["processing_role"]="processor"
            _,_,result=self.run_packet(rows=rows)
            self.assertEqual(self.check_status(result,"trigger_review"),"unknown")
            self.assertEqual(result["legal_review"],"pending")

    def test_not_required_screening_does_not_pass_a_dpia_requirement(self):
        _,_,result=self.run_packet(rows=self.packet(outcome="not_required"))
        self.assertEqual(self.check_status(result,"trigger_review"),"evidenced")
        _,_,result=self.run_packet("dpia_assessment",self.packet("dpia_assessment",outcome="not_required"))
        self.assertEqual(self.check_status(result,"dpia_scope"),"needs_review")
        self.assertNotEqual(self.check_status(result,"operation"),"evidenced")

    def test_late_and_same_day_screening_are_not_prior_processing_evidence(self):
        for day in ("2026-06-10","2026-06-09"):
            rows=self.packet(); rows[0]["processing_starts_on"]=day
            _,_,result=self.run_packet(rows=rows)
            self.assertEqual(self.check_status(result,"trigger_review"),"observed_gap")

    def test_conflicting_screening_and_orphan_changes_are_visible(self):
        rows=self.packet(); opposite=copy.deepcopy(rows[-1]); opposite["outcome"]="not_required"; rows.append(opposite)
        _,_,result=self.run_packet(rows=rows)
        self.assertEqual(self.check_status(result,"trigger_review"),"conflict")
        rows=self.packet(); rows[-1]["change"]="UNLISTED"
        _,_,result=self.run_packet(rows=rows)
        self.assertEqual(self.check_status(result,"change_reconciliation"),"conflict")

    def test_dpia_content_and_scope_have_a_separate_decision(self):
        cid,row,result=self.run_packet("dpia_assessment")
        self.assertEqual(self.check_status(result,"dpia_content"),"evidenced")
        self.assertFalse(any(f["check"]=="risk_decision" for f in result["findings"]))
        self.assertEqual(result["processing_register"]["input_version_id"],self.register_input["id"])
        self.assertEqual(self.get(row)["requirement_key"],"dpia_assessment")
        summary=self.call("/compliance/requirements?requirement_key=dpia_assessment")
        self.assertIn(row["id"],str(summary))

    def test_missing_content_and_post_start_completion_do_not_pass(self):
        for mode in ("missing","late"):
            rows=self.packet("dpia_assessment")
            if mode=="missing": rows[-1]["necessity_proportionality"]="not_stated"
            else: rows[-1]["reviewed_on"]="2026-06-19"; rows[0]["processing_starts_on"]="2026-06-18"
            _,_,result=self.run_packet("dpia_assessment",rows)
            self.assertEqual(self.check_status(result,"dpia_content"),"unknown")

    def test_low_residual_risk_is_proposed_until_explicit_risk_review(self):
        cid,row,result=self.run_packet("dpia_risk")
        self.assertEqual(self.check_status(result,"operation"),"evidenced")
        self.review_run(cid,result,acknowledge_risk_review=False,status=400)
        self.review_run(cid,result)
        self.assertEqual(self.get(row)["lifecycle"]["status"],"not_assessed")

    def test_remaining_high_risk_cannot_be_cleared_by_internal_acceptance(self):
        cid,row,result=self.run_packet("dpia_risk",self.packet("dpia_risk",level="high"))
        self.assertEqual(self.check_status(result,"risk_decision"),"escalation_required")
        self.assertEqual(self.check_status(result,"prior_consultation"),"escalation_required")
        self.review_run(cid,result)
        self.assertNotEqual(self.check_status(result,"operation"),"evidenced")

    def test_consultation_response_does_not_automatically_authorise_launch(self):
        rows=self.packet("dpia_risk",level="high")
        rows.append(self.fact("dpia_consultation",activity="ACT-001",change="CHANGE-1",dpia_ref="DPIA-1",reference="Fictional Commission receipt",submitted_on="2026-06-17",response_ref="Fictional response document",outcome="responded"))
        _,_,result=self.run_packet("dpia_risk",rows)
        self.assertEqual(self.check_status(result,"prior_consultation"),"recorded_requires_legal_review")
        self.assertEqual(self.check_status(result,"risk_decision"),"escalation_required")

    def test_risk_population_mismatched_dpia_and_missing_implementation(self):
        for mode in ("population","reference","implementation"):
            rows=self.packet("dpia_risk")
            if mode=="population": rows[-2]["risk_count"]=0
            elif mode=="reference": rows[-1]["dpia_ref"]="OTHER-DPIA"
            else: rows[-1]["implementation_ref"]="not_stated"
            _,_,result=self.run_packet("dpia_risk",rows)
            self.assertNotEqual(self.check_status(result,"operation"),"evidenced")

    def test_forged_register_unknown_activity_and_future_events_rejected(self):
        cid,_=self.c03()
        self.supplement(cid,self.packet())
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        body=preview["confirmation_input"]
        for mode in ("register","activity","future"):
            bad=copy.deepcopy(body)
            fact=next(f for f in bad["facts"] if f["kind"]==("processing_activity" if mode=="register" else "dpia_screening"))
            fact[{"register":"name","activity":"activity","future":"reviewed_on"}[mode]]={"register":"Fabricated replacement","activity":"ACT-999","future":"2026-06-22"}[mode]
            self.call(f"/assessments/{cid}/evaluate",bad,"POST",status=400)

    def test_fact_kinds_cannot_leak_between_requirements(self):
        cid,_=self.c03(); self.supplement(cid,self.packet("dpia_risk"))
        preview=self.call(f"/assessments/{cid}/facts/candidates")
        self.assertTrue(any("different C03 requirement" in issue["issue"] for issue in preview["issues"]))
        self.assertFalse(any(f["kind"]=="dpia_risk" for f in preview["facts"]))

    def test_source_withdrawal_fences_new_work_and_preserves_old_report(self):
        cid,_,result=self.run_packet()
        self.call(f"/library/publications/{self.publication['id']}/withdraw",dict(sha256=self.publication["sha256"],reason="Fictional withdrawn source mapping"),"POST",actor="publisher")
        self.call(f"/assessments/{cid}/evaluate",{},"POST",status=409)
        self.review_run(cid,result,status=409)
        old=self.call(f"/assessments/{cid}/runs/{result['run_id']}/report")
        self.assertEqual(old["current_source_publication_state"],"withdrawn")
        self.assertEqual(old["findings"],result["findings"])

    def test_withdrawn_register_blocks_assessment_and_review(self):
        cid,_,result=self.run_packet()
        self.review_input(self.register_input,action="withdraw")
        self.call(f"/assessments/{cid}/evaluate",{},"POST",status=409)
        self.review_run(cid,result,status=409)
        self.assertEqual(self.call(f"/assessments/{cid}/runs/{result['run_id']}/report")["current_processing_register_state"],"withdrawn")

    def test_new_native_upload_prevents_accepting_a_stale_run(self):
        cid,_,result=self.run_packet()
        self.supplement(cid,self.packet(),name="new-context.json")
        self.review_run(cid,result,status=409)

    def test_viewer_contributor_and_other_workspace_cannot_confirm_or_review(self):
        cid,_,result=self.run_packet()
        self.review_run(cid,result,actor="contributor",status=403)
        self.call(f"/assessments/{cid}/runs/{result['run_id']}/report",actor="outsider",wid=self.foreign.pk,status=404)
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        self.call(f"/assessments/{cid}/evaluate",preview.get("confirmation_input",{}),"POST",actor="viewer",status=403)

    def test_retest_cannot_hide_changes_risks_or_move_processing_start(self):
        cid,_,result=self.run_packet("dpia_risk")
        from backend.db import queries
        case=service.get_case(queries,dict(workspace=str(self.workspace.pk)),cid)
        baseline=service.read_run(queries,case,result["run_id"])
        task=SimpleNamespace(gap_snapshot=dict(kind="risk_decision",target=dict(activity="ACT-001",change="CHANGE-1",risk="RISK-1")))
        for kind,field,value in (("processing_change","processing_starts_on","2026-07-01"),("dpia_risk","risk","RENAMED"),("change_population","change_count",0)):
            altered=copy.deepcopy(baseline); next(f for f in altered["facts"] if f["kind"]==kind)[field]=value
            self.assertFalse(dpia_rules.resolution(task,baseline,altered)[0])
        unknown=copy.deepcopy(baseline)
        next(f for f in unknown["facts"] if f["kind"]=="processing_change")["nature"]="not_stated"
        self.assertTrue(dpia_rules.resolution(task,unknown,baseline)[0])
        repurposed=copy.deepcopy(baseline)
        next(f for f in repurposed["facts"] if f["kind"]=="processing_activity")["name"]="Different known activity"
        self.assertFalse(dpia_rules.resolution(task,baseline,repurposed)[0])

    def test_remediation_fix_retest_and_independent_closure(self):
        rows=self.packet("dpia_risk"); rows[-1]["implementation_ref"]="not_stated"
        cid,_,baseline=self.run_packet("dpia_risk",rows)
        index=next(i for i,g in enumerate(baseline["missing_evidence"]) if g["kind"]=="risk_decision")
        task=self.call(f"/assessments/{cid}/runs/{baseline['run_id']}/tasks",dict(gap_indices=[index],owner_user_id=self.owner.pk,due_date=(timezone.localdate()+timedelta(days=4)).isoformat()),"POST")["tasks"][0]
        self.supplement(cid,self.packet("dpia_risk"))
        versions=[v["id"] for v in self.call(f"/assessments/{cid}/evidence")]
        task=self.call(f"/tasks/{task['id']}/submissions",dict(base_revision=task["revision"],evidence_versions=versions,note="Fictional implemented safeguards and review"),"POST")
        sid=task["submissions"][-1]["id"]
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        task=self.call(f"/tasks/{task['id']}/submissions/{sid}/retest",dict(base_revision=task["revision"],confirmation=preview["confirmation_input"]),"POST")
        self.assertTrue(models.RemediationRetest.objects.get(submission_id=sid).resolved)
        task=self.call(f"/tasks/{task['id']}/submissions/{sid}/review",dict(base_revision=task["revision"],outcome="accept",reason="Independent reviewed C03 fix; not launch clearance",acknowledge_trigger_review=True,acknowledge_risk_review=True),"POST",actor="other")
        self.assertEqual(task["status"],"closed")

    def test_delegated_scope_requires_register_source_and_expiry(self):
        self.c02=lambda focus,link=True:self.c03("dpia_screening",link)
        fixtures.C02ProcessingTests.test_source_scope_and_expiry_are_enforced_for_delegated_register_access(self)

    def test_assessment_hold_preserves_register_before_linking(self):
        self.c02=lambda focus,link=True:self.c03("dpia_screening",link)
        fixtures.C02ProcessingTests.test_assessment_hold_protects_register_original_even_before_linking(self)

    def test_queued_assessment_rechecks_register_approval(self):
        from backend import jobs
        cid,_,result=self.run_packet()
        conf=models.Confirmation.objects.get(case_id=cid)
        self.call(f"/assessments/{cid}/runs/jobs",dict(fact_revision=conf.rev,evidence_versions=json.loads(conf.versions)),"POST",status=202)
        job=jobs.claim("c03-stale-input")
        self.review_input(self.register_input,"withdraw")
        self.assertEqual(jobs.perform_claimed(job),"failed")

    def test_audit_pack_preserves_separate_requirements_and_shared_original(self):
        results=[self.run_packet(focus) for focus in ("dpia_screening","dpia_assessment")]
        for cid,row,result in results: self.review_run(cid,result)
        report=self.call("/reports",dict(title="Fictional C03 pack",run_ids=[r[2]["run_id"] for r in results]),"POST")
        self.assertEqual({r["requirement_key"] for r in report["snapshot"]["requirements"]},{"dpia_screening","dpia_assessment"})
        self.assertEqual(sum(e["id"]==self.register_source["id"] for e in report["snapshot"]["evidence"]),1)
        self.call(f"/reports/{report['id']}/review",dict(snapshot_sha256=report["snapshot_sha256"],outcome="approved",reason="Independent evidence release",acknowledge_limitations=True),"POST",actor="other")
        exported=self.call(f"/reports/{report['id']}/export",{},"POST")
        response=self.call(exported["download_url"].removeprefix("/v1"),binary=True)
        archive=zipfile.ZipFile(io.BytesIO(response.content))
        self.assertEqual(len(json.loads(archive.read("requirements.json"))),2)
        self.assertIn("sources/publications.json",archive.namelist())
        from backend import offboarding
        data,_=offboarding.collect(self.workspace.pk,0,timezone.now())
        self.assertEqual(sum(r["control"]=="C03" for r in data["tables"]["assessments"]),2)

    def test_met_requires_human_approval_and_expires_when_register_review_changes(self):
        cid,row=self.c03(); _,other=self.c03("dpia_assessment")
        self.call(f"/compliance/requirements/{row['id']}/lifecycle",dict(base_revision=row["revision"],status="evidence_submitted",reason="Human submission",run_id=None,review_due_on=None,review_basis="",acknowledge_scope=True),"POST",actor="other")
        evidence=self.supplement(cid,self.packet()); result=self.assess(cid)
        self.review_run(cid,result)
        row=self.link(self.get(row),evidence)
        reviewed=self.call(f"/compliance/requirements/{row['id']}/reviews",dict(base_revision=row["revision"],assertion="Selected screening evidence supported",outcome="supported",reason="Independent C03 evidence review",citations=[dict(version=self.register_source["id"],locator="line:1"),dict(version=evidence["id"],locator="record:1")],run_id=result["run_id"]),"POST",actor="other")
        body=dict(base_revision=reviewed["revision"],status="met",reason="Human scoped screening approval",run_id=result["run_id"],review_due_on=(timezone.localdate()+timedelta(days=30)).isoformat(),review_basis="Fictional customer reviewed cycle",acknowledge_scope=True)
        self.call(f"/compliance/requirements/{row['id']}/lifecycle",body,"POST",actor="owner",status=403)
        approved=self.call(f"/compliance/requirements/{row['id']}/lifecycle",body,"POST",actor="other")
        self.assertEqual(approved["status"],"met")
        self.assertEqual(self.get(other)["lifecycle"]["status"],"not_assessed")
        models.DocumentInput.objects.filter(pk=self.register_input["input_id"]).update(review_epoch=1)
        self.assertEqual(self.get(row)["lifecycle"]["status"],"expired")


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(C03DPIATests(name) for name in C03DPIATests.__dict__ if name.startswith("test_"))
