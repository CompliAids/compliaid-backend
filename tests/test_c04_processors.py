"""Fictional C04 API evidence: design does not establish operating review performance."""
import copy
import io
import json
import unittest
import zipfile
from datetime import timedelta
from types import SimpleNamespace
from pypdf import PdfReader
from django.utils import timezone
from backend import models, privacy_sources, service, processor_rules, jobs, offboarding
from . import test_c02_processing as fixtures


class C04ProcessorTests(fixtures.C02ProcessingTests):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for sha,pages in ((privacy_sources.P01,[19,20]),(privacy_sources.P02,[39,40,79,80])):
            edition=models.Edition.objects.get(pk=sha); reader=PdfReader(io.BytesIO(bytes(edition.original)))
            for page in pages:
                models.Passage.objects.get_or_create(pk=sha+"/page:"+str(page),defaults=dict(edition=edition,page=page,locator="page:"+str(page),text=reader.pages[page-1].extract_text(),quality="extracted"))
        models.Control.objects.create(id="C04",title="Processor governance",mapping="P01 P02",owner_evidence="",procedure="")

    def setUp(self):
        super().setUp()
        publication=self.call("/library/publications",dict(controls=["C04"],effective_from="2025-09-19",effective_until=None,date_basis="Fictional reviewed NDPA/GAID scope",reason="Fictional C04 source package",source_passage_ids=privacy_sources.required(["C04"])),"POST",actor="editor")
        self.publication=self.call(f"/library/publications/{publication['id']}/publish",dict(sha256=publication["sha256"],reason="Independent fictional source review",acknowledge_source_review=True),"POST",actor="publisher")

    def c04_body(self,focus):
        body=self.c02_body(focus); body["control"]="C04"; return body

    def c04(self,focus="processor_contract",link=True):
        cid=self.call("/assessments",self.c04_body(focus),"POST")["id"]
        row=self.new_requirement(cid,self.publication["payload"]["passages"][focus]["id"])
        if link: row=self.link(row,self.register_source)
        return cid,row

    def packet(self,focus="processor_contract",sub=False,issue=False,resolved=False):
        ids=["PROC-1"]+(["SUB-1"] if sub else [])
        rows=[self.fact("processor_population",engagement_count=len(ids),scope_basis="Fictional signed selected supplier and activity population",subprocessor_scope="included" if sub else "none_confirmed")]
        for pid in ids:
            common=dict(activity="ACT-001",processor=pid)
            name="Fictional Processor Ltd" if pid=="PROC-1" else "Fictional Subprocessor Ltd"
            rows.append(self.fact("processor_engagement",**common,legal_name=name,identity_ref="Fictional registry identity "+pid,relationship="direct" if pid=="PROC-1" else "subprocessor",parent_processor="none_confirmed" if pid=="PROC-1" else "PROC-1",processing_role="controller",activity_scope="Selected onboarding records",register_basis="Human mapped this supplier to ACT-001 processors and reviewed original sources",processing_starts_on="2026-04-01"))
            if focus=="processor_contract":
                rows.append(self.fact("processor_agreement",**common,agreement_ref="DPA-"+pid,engaging_party=self.scope["entity"] if pid=="PROC-1" else "Fictional Processor Ltd",engaged_party=name,execution_status="executed",signed_on="2026-03-20",effective_from="2026-03-20",effective_until="2027-03-20",reviewed_by="Fictional contract reviewer",reviewed_on="2026-04-02"))
                for clause in processor_rules.CLAUSES:
                    rows.append(self.fact("processor_clause",**common,agreement_ref="DPA-"+pid,clause=clause,section_ref="Fictional DPA section "+clause,assessment="present",rationale="Fictional human-confirmed clause content; not legal sufficiency approval",reviewed_by="Fictional contract reviewer",reviewed_on="2026-04-02"))
            else:
                rows.append(self.fact("processor_review",**common,agreement_ref="DPA-"+pid,review_ref="REVIEW-"+pid,scope_basis="Fictional sampled controls and observed supplier processing",performed_on="2026-06-10",review_due_on="2026-09-10",reviewed_by="Fictional supplier assurance reviewer",result="gaps" if issue else "clear",issue_count=1 if issue else 0))
                for topic in sorted(processor_rules.REVIEW_TOPICS):
                    rows.append(self.fact("processor_review_check",**common,review_ref="REVIEW-"+pid,topic=topic,outcome="supported",evidence_ref="Fictional actual check record "+topic,rationale="Reviewed source check result and applicability; no inferred NDPC registration duty"))
                if issue:
                    rows.append(self.fact("processor_review_issue",**common,review_ref="REVIEW-"+pid,issue="ISSUE-1",description="Fictional observed supplier assurance gap",owner="Fictional supplier assurance owner",due_on="2026-06-18",disposition="resolved" if resolved else "open",action_ref="Fictional action" if resolved else "not_stated",verification_ref="Fictional independent recheck" if resolved else "not_stated",verified_by="Fictional verifier" if resolved else "not_stated",resolved_on="2026-06-22" if resolved else "not_stated",at="2026-06-23T09:00:00+01:00" if resolved else self.observed))
        return rows

    def run_packet(self,focus="processor_contract",rows=None):
        cid,row=self.c04(focus); self.supplement(cid,self.packet(focus) if rows is None else rows)
        return cid,row,self.assess(cid)

    def review_run(self,cid,result,actor="other",status=200,**changes):
        body=dict(outcome="accepted",reason="Independent scoped processor contract/review evidence review; legal applicability remains pending",acknowledge_processor_review=True);body.update(changes)
        return self.call(f"/assessments/{cid}/runs/{result['run_id']}/review",body,"POST",actor=actor,status=status)

    def check_status(self,result,check): return next(f["status"] for f in result["findings"] if f["check"]==check)

    def test_source_package_covers_complete_section29_and_article34(self):
        passages=self.publication["payload"]["passages"]
        self.assertIn("29.",passages["s29_start"]["text"])
        self.assertIn("written agreement",passages["s29_continuation"]["text"])
        self.assertIn("Article 34",passages["processor_contract"]["text"])
        self.assertEqual(set(self.publication["payload"]["requirement_contracts"]),processor_rules.REQUIREMENTS)
        self.assertEqual(self.publication["legal_review"],"pending")

    def test_creation_requires_current_source_register_key_and_scope(self):
        for key,value in (("publication_id",None),("requirement_key","dpia_risk"),("application","Other"),("register_observed_at",None)):
            body=self.c04_body("processor_contract");body[key]=value
            self.call("/assessments",body,"POST",status=400)
        self.call("/assessments",self.c04_body("processor_contract"),"POST",actor="outsider",wid=self.foreign.pk,status=404)

    def test_register_originals_are_proposed_without_copying_or_confirmation(self):
        cid,row=self.c04(link=False)
        self.assertFalse(self.call(f"/assessments/{cid}/facts/candidates")["facts"])
        before=self.file_counts();self.link(row,self.register_source)
        preview=self.call(f"/assessments/{cid}/facts/candidates")
        self.assertEqual(preview["facts"][0]["version"],self.register_source["id"])
        self.assertEqual(preview["proposals"][0]["status"],"needs_review")
        self.assertEqual(self.file_counts(),before)
        self.assertFalse(models.Confirmation.objects.filter(case_id=cid).exists())

    def test_register_alone_does_not_infer_processor_population(self):
        cid,_=self.c04();result=self.assess(cid)
        self.assertEqual(self.check_status(result,"processor_population"),"unknown")
        self.assertNotEqual(self.check_status(result,"operation"),"evidenced")

    def test_design_and_review_decisions_remain_separate(self):
        a,ra,design=self.run_packet();b,rb,review=self.run_packet("processor_review")
        self.assertEqual(self.check_status(design,"operation"),"evidenced")
        self.assertEqual(self.check_status(review,"operation"),"evidenced")
        self.assertFalse(any(f["check"]=="review_performance" for f in design["findings"]))
        self.assertFalse(any(f["check"]=="contract_clause" for f in review["findings"]))
        for row in (ra,rb): self.assertEqual(self.get(row)["lifecycle"]["status"],"not_assessed")
        listed=self.call("/compliance/requirements?control=C04&requirement_key=processor_review")
        self.assertIn(rb["id"],str(listed));self.assertNotIn(ra["id"],str(listed))

    def test_contract_cannot_be_used_as_completed_review_evidence(self):
        cid,_=self.c04("processor_review");self.supplement(cid,self.packet())
        preview=self.call(f"/assessments/{cid}/facts/candidates")
        self.assertTrue(any("contract design and review evidence separate" in i["issue"] for i in preview["issues"]))
        result=self.assess(cid)
        self.assertEqual(self.check_status(result,"review_performance"),"unknown")

    def test_wrong_parties_draft_and_expired_agreement_do_not_pass(self):
        for field,value in (("engaged_party","Wrong company"),("execution_status","draft"),("signed_on","not_stated"),("effective_until","2026-05-01"),("signed_on","2026-04-05")):
            rows=self.packet();next(f for f in rows if f["kind"]=="processor_agreement")[field]=value
            _,_,result=self.run_packet(rows=rows)
            self.assertNotEqual(self.check_status(result,"written_agreement"),"evidenced")

    def test_open_ended_agreement_uses_explicit_tenure_evidence(self):
        rows=self.packet();next(f for f in rows if f["kind"]=="processor_agreement")["effective_until"]="open_ended"
        _,_,result=self.run_packet(rows=rows)
        self.assertEqual(self.check_status(result,"operation"),"evidenced")

    def test_missing_conflicting_and_wrong_reference_clauses_remain_visible(self):
        for mode in ("missing","conflict","reference"):
            rows=self.packet();clause=next(f for f in rows if f["kind"]=="processor_clause")
            if mode=="missing": clause["assessment"]="missing"
            elif mode=="reference": clause["agreement_ref"]="OTHER-DPA"
            else: rows.append({**clause,"assessment":"missing"})
            _,_,result=self.run_packet(rows=rows)
            self.assertNotEqual(self.check_status(result,"operation"),"evidenced")
            self.assertTrue(any(f["status"] in ("conflict","observed_gap","unknown") for f in result["findings"] if f["check"]=="contract_clause"))

    def test_conditional_dpia_clause_does_not_create_a_c03_decision(self):
        rows=self.packet();next(f for f in rows if f.get("clause")=="dpia_outcome")["assessment"]="not_applicable"
        _,_,result=self.run_packet(rows=rows)
        self.assertEqual(self.check_status(result,"operation"),"evidenced")
        self.assertFalse(models.Assessment.objects.filter(control="C03").exists())

    def test_subprocessor_chain_uses_parent_party_and_cannot_be_cyclic_or_unlinked(self):
        rows=self.packet(sub=True);_,_,result=self.run_packet(rows=rows)
        self.assertEqual(self.check_status(result,"operation"),"evidenced")
        for parent in ("MISSING","SUB-1","none_confirmed"):
            bad=copy.deepcopy(rows);next(f for f in bad if f["kind"]=="processor_engagement" and f["processor"]=="SUB-1")["parent_processor"]=parent
            _,_,result=self.run_packet(rows=bad)
            self.assertNotEqual(self.check_status(result,"operation"),"evidenced")

    def test_zero_or_unknown_population_and_uncertain_role_need_review(self):
        for field,value in (("engagement_count",0),("subprocessor_scope","unknown"),("processing_role","uncertain")):
            rows=self.packet();next(f for f in rows if field in f)[field]=value
            _,_,result=self.run_packet(rows=rows)
            self.assertNotEqual(self.check_status(result,"operation"),"evidenced")

    def test_review_needs_dated_checks_and_actual_evidence(self):
        for mode in ("missing_check","old_review","overdue","missing_evidence"):
            rows=self.packet("processor_review")
            if mode=="missing_check": rows=[f for f in rows if f.get("topic")!="security"]
            elif mode=="missing_evidence": next(f for f in rows if f.get("topic")=="security")["evidence_ref"]="not_stated"
            else: next(f for f in rows if f["kind"]=="processor_review")["performed_on" if mode=="old_review" else "review_due_on"]="2026-03-20" if mode=="old_review" else "2026-06-01"
            _,_,result=self.run_packet("processor_review",rows)
            self.assertNotEqual(self.check_status(result,"operation"),"evidenced")

    def test_review_gaps_and_followup_require_verified_resolution(self):
        for resolved in (False,True):
            rows=self.packet("processor_review",issue=True,resolved=resolved)
            _,_,result=self.run_packet("processor_review",rows)
            self.assertEqual(self.check_status(result,"processor_followup"),"evidenced" if resolved else "observed_gap")
        rows=self.packet("processor_review",issue=True,resolved=True)
        next(f for f in rows if f["kind"]=="processor_review_issue")["verification_ref"]="not_stated"
        _,_,result=self.run_packet("processor_review",rows)
        self.assertEqual(self.check_status(result,"processor_followup"),"unknown")

    def test_unknown_issue_population_and_wrong_review_reference_do_not_pass(self):
        for mode in ("count","reference","gap"):
            rows=self.packet("processor_review")
            if mode=="count": next(f for f in rows if f["kind"]=="processor_review")["issue_count"]=1
            elif mode=="reference": next(f for f in rows if f["kind"]=="processor_review_check")["review_ref"]="OTHER-REVIEW"
            else: next(f for f in rows if f.get("topic")=="security")["outcome"]="gap"
            _,_,result=self.run_packet("processor_review",rows)
            self.assertNotEqual(self.check_status(result,"operation"),"evidenced")

    def test_independent_explicit_human_review_is_required(self):
        cid,row,result=self.run_packet()
        self.assertEqual(result["review_status"],"awaiting_review")
        self.review_run(cid,result,actor="owner",status=403)
        self.review_run(cid,result,acknowledge_processor_review=False,status=400)
        self.review_run(cid,result)
        saved=self.call(f"/assessments/{cid}/runs/{result['run_id']}/report")
        self.assertEqual(saved["review_status"],"accepted")
        self.assertIn("Human processor scope",saved["decision_review"]["reason"])
        self.assertEqual(self.get(row)["lifecycle"]["status"],"not_assessed")
        self.assertEqual(saved["legal_review"],"pending")

    def test_wrong_activity_forged_register_future_events_and_counts_are_rejected(self):
        cid,_=self.c04();self.supplement(cid,self.packet())
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        for kind,field,value in (("processing_activity","name","Invented"),("processor_engagement","activity","ACT-999"),("processor_agreement","reviewed_on","2026-06-22"),("processor_population","engagement_count",True)):
            bad=copy.deepcopy(preview["confirmation_input"]);next(f for f in bad["facts"] if f["kind"]==kind)[field]=value
            self.call(f"/assessments/{cid}/evaluate",bad,"POST",status=400)

    def test_stale_upload_or_withdrawn_source_blocks_acceptance_and_keeps_history(self):
        cid,_,result=self.run_packet()
        self.supplement(cid,self.packet(),name="additional-evidence.json")
        self.review_run(cid,result,status=409)
        self.call(f"/library/publications/{self.publication['id']}/withdraw",dict(sha256=self.publication["sha256"],reason="Fictional reopened source review"),"POST",actor="publisher")
        self.call(f"/assessments/{cid}/facts/candidates",status=409)
        old=self.call(f"/assessments/{cid}/runs/{result['run_id']}/report")
        self.assertEqual(old["current_source_publication_state"],"withdrawn")
        self.assertEqual(old["findings"],result["findings"])

    def test_withdrawn_register_blocks_new_work_and_queued_jobs(self):
        cid,_,result=self.run_packet()
        conf=models.Confirmation.objects.get(case_id=cid)
        self.call(f"/assessments/{cid}/runs/jobs",dict(fact_revision=conf.rev,evidence_versions=json.loads(conf.versions)),"POST",status=202)
        job=jobs.claim("c04-withdrawn-register")
        self.review_input(self.register_input,"withdraw")
        self.assertEqual(jobs.perform_claimed(job),"failed")
        self.review_run(cid,result,status=409)
        old=self.call(f"/assessments/{cid}/runs/{result['run_id']}/report")
        self.assertEqual(old["current_processing_register_state"],"withdrawn")

    def test_scope_permissions_include_original_input_sources(self):
        self.c02=lambda focus,link=True:self.c04("processor_contract",link)
        fixtures.C02ProcessingTests.test_source_scope_and_expiry_are_enforced_for_delegated_register_access(self)
        cid,_,result=self.run_packet()
        self.review_run(cid,result,actor="contributor",status=403)
        self.call(f"/assessments/{cid}/runs/{result['run_id']}/report",actor="outsider",wid=self.foreign.pk,status=404)

    def test_assessment_hold_preserves_original_register_before_linking(self):
        self.c02=lambda focus,link=True:self.c04("processor_contract",link)
        fixtures.C02ProcessingTests.test_assessment_hold_protects_register_original_even_before_linking(self)

    def test_retest_cannot_hide_processor_identity_chain_dates_or_issue_population(self):
        cid,_,result=self.run_packet("processor_review",self.packet("processor_review",issue=True,resolved=True))
        baseline=json.loads(models.Run.objects.get(pk=result["run_id"]).snapshot)
        task=SimpleNamespace(gap_snapshot=dict(kind="processor_followup",target=dict(activity="ACT-001",processor="PROC-1",issue="ISSUE-1")))
        self.assertTrue(processor_rules.resolution(task,baseline,baseline)[0])
        for kind,field,value in (("processor_engagement","legal_name","Renamed supplier"),("processor_engagement","processing_starts_on","2026-05-01"),("processor_review_issue","issue","HIDDEN"),("processor_review_issue","due_on","2027-01-01"),("processor_population","engagement_count",0)):
            bad=copy.deepcopy(baseline);next(f for f in bad["facts"] if f["kind"]==kind)[field]=value
            self.assertFalse(processor_rules.resolution(task,baseline,bad)[0])
        later_open=copy.deepcopy(baseline)
        old=next(f for f in later_open["facts"] if f["kind"]=="processor_review_issue")
        old.update(disposition="open",at="2026-06-24T09:00:00+01:00",resolved_on="not_stated")
        backdated=copy.deepcopy(baseline)
        next(f for f in backdated["facts"] if f["kind"]=="processor_review_issue")["at"]="2026-06-25T09:00:00+01:00"
        self.assertFalse(processor_rules.resolution(task,later_open,backdated)[0])
        same_day_open=copy.deepcopy(later_open)
        next(f for f in same_day_open["facts"] if f["kind"]=="processor_review_issue")["at"]="2026-06-22T09:00:00+01:00"
        same_day_fix=copy.deepcopy(baseline)
        next(f for f in same_day_fix["facts"] if f["kind"]=="processor_review_issue")["at"]="2026-06-22T11:00:00+01:00"
        self.assertTrue(processor_rules.resolution(task,same_day_open,same_day_fix)[0])

    def test_remediation_fix_retest_and_independent_closure(self):
        cid,_,result=self.run_packet("processor_review",self.packet("processor_review",issue=True))
        index=next(i for i,g in enumerate(result["missing_evidence"]) if g["kind"]=="processor_followup")
        task=self.call(f"/assessments/{cid}/runs/{result['run_id']}/tasks",dict(gap_indices=[index],owner_user_id=self.owner.pk,due_date=(timezone.localdate()+timedelta(days=4)).isoformat()),"POST")["tasks"][0]
        self.supplement(cid,self.packet("processor_review",issue=True,resolved=True))
        versions=[v["id"] for v in self.call(f"/assessments/{cid}/evidence")]
        task=self.call(f"/tasks/{task['id']}/submissions",dict(base_revision=task["revision"],evidence_versions=versions,note="Fictional action and verification evidence"),"POST")
        sid=task["submissions"][-1]["id"]
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        task=self.call(f"/tasks/{task['id']}/submissions/{sid}/retest",dict(base_revision=task["revision"],confirmation=preview["confirmation_input"]),"POST")
        self.assertTrue(models.RemediationRetest.objects.get(submission_id=sid).resolved)
        body=dict(base_revision=task["revision"],outcome="accept",reason="Independent source-current C04 fix review")
        self.call(f"/tasks/{task['id']}/submissions/{sid}/review",body,"POST",actor="other",status=400)
        body["acknowledge_processor_review"]=True
        task=self.call(f"/tasks/{task['id']}/submissions/{sid}/review",body,"POST",actor="other")
        self.assertEqual(task["status"],"closed")

    def test_audit_pack_and_workspace_export_keep_separate_requirements(self):
        results=[self.run_packet(focus) for focus in ("processor_contract","processor_review")]
        for cid,row,result in results:self.review_run(cid,result)
        report=self.call("/reports",dict(title="Fictional C04 pack",run_ids=[v[2]["run_id"] for v in results]),"POST")
        self.assertEqual({r["requirement_key"] for r in report["snapshot"]["requirements"]},processor_rules.REQUIREMENTS)
        self.assertEqual(sum(e["id"]==self.register_source["id"] for e in report["snapshot"]["evidence"]),1)
        self.call(f"/reports/{report['id']}/review",dict(snapshot_sha256=report["snapshot_sha256"],outcome="approved",reason="Independent evidence release",acknowledge_limitations=True),"POST",actor="other")
        exported=self.call(f"/reports/{report['id']}/export",{},"POST")
        response=self.call(exported["download_url"].removeprefix("/v1"),binary=True)
        archive=zipfile.ZipFile(io.BytesIO(response.content))
        self.assertEqual(len(json.loads(archive.read("requirements.json"))),2)
        data,_=offboarding.collect(self.workspace.pk,0,timezone.now())
        self.assertEqual(sum(r["control"]=="C04" for r in data["tables"]["assessments"]),2)

    def test_met_requires_human_approval_and_does_not_approve_review_requirement(self):
        cid,row=self.c04();_,other=self.c04("processor_review")
        self.call(f"/compliance/requirements/{row['id']}/lifecycle",dict(base_revision=row["revision"],status="evidence_submitted",reason="Human submission",run_id=None,review_due_on=None,review_basis="",acknowledge_scope=True),"POST",actor="other")
        evidence=self.supplement(cid,self.packet());result=self.assess(cid);self.review_run(cid,result)
        row=self.link(self.get(row),evidence)
        reviewed=self.call(f"/compliance/requirements/{row['id']}/reviews",dict(base_revision=row["revision"],assertion="Selected contract design evidence supported",outcome="supported",reason="Independent design review only",citations=[dict(version=self.register_source["id"],locator="line:1"),dict(version=evidence["id"],locator="record:1")],run_id=result["run_id"]),"POST",actor="other")
        body=dict(base_revision=reviewed["revision"],status="met",reason="Human scoped design approval",run_id=result["run_id"],review_due_on=(timezone.localdate()+timedelta(days=30)).isoformat(),review_basis="Fictional human review cycle",acknowledge_scope=True)
        self.call(f"/compliance/requirements/{row['id']}/lifecycle",body,"POST",actor="owner",status=403)
        approved=self.call(f"/compliance/requirements/{row['id']}/lifecycle",body,"POST",actor="other")
        self.assertEqual(approved["status"],"met")
        self.assertEqual(self.get(other)["lifecycle"]["status"],"not_assessed")
        models.DocumentInput.objects.filter(pk=self.register_input["input_id"]).update(review_epoch=1)
        self.assertEqual(self.get(row)["lifecycle"]["status"],"expired")

    def test_nonconditional_terms_and_review_checks_cannot_be_waived(self):
        for focus,kind,selector,value in (("processor_contract","processor_clause","clause","party_names"),("processor_review","processor_review_check","topic","ndpa_accountability")):
            cid,_,result=self.run_packet(focus)
            preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
            from backend.db import queries
            conf=service.latest_confirmation(queries,cid)
            body=dict(base_revision=conf["rev"],versions=json.loads(conf["versions"]),facts=json.loads(conf["facts"]))
            target=next(f for f in body["facts"] if f["kind"]==kind and f[selector]==value)
            target["assessment" if kind=="processor_clause" else "outcome"]="not_applicable"
            self.call(f"/assessments/{cid}/evaluate",body,"POST",status=400)

    def test_existing_subprocessors_cannot_be_waived_by_review_topic(self):
        rows=self.packet("processor_review",sub=True)
        for f in rows:
            if f.get("topic")=="subprocessor_compliance": f["outcome"]="not_applicable"
        _,_,result=self.run_packet("processor_review",rows)
        self.assertNotEqual(self.check_status(result,"operation"),"evidenced")


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(C04ProcessorTests(name) for name in C04ProcessorTests.__dict__ if name.startswith("test_"))
