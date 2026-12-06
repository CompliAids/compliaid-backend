"""C02 fictional register reuse, independent requirement decisions and retention handling."""
import copy
import io
import json
import unittest
import zipfile
from unittest.mock import patch
from datetime import timedelta
from pypdf import PdfReader
from django.utils import timezone
from backend import models, service, privacy_sources, jobs, retention, offboarding, processing_rules
from . import test_document_drafting as fixtures


class C02ProcessingTests(fixtures.DocumentDraftingTests):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        for sha,pages in ((privacy_sources.P01,[16]),(privacy_sources.P02,[60,61])):
            edition=models.Edition.objects.get(pk=sha); reader=PdfReader(io.BytesIO(bytes(edition.original)))
            for page in pages:
                models.Passage.objects.get_or_create(pk=sha+"/page:"+str(page),defaults=dict(edition=edition,page=page,locator="page:"+str(page),text=reader.pages[page-1].extract_text(),quality="extracted"))
        models.Control.objects.create(id="C02",title="Privacy inventory and retention",mapping="P01 P02",owner_evidence="",procedure="")

    def setUp(self):
        super().setUp()
        self.activities=copy.deepcopy(self.data["processing_activities"])
        self.activities[0].update(retention_period="30 days after account closure",retention_basis="Customer-reviewed RP-1",review_due_on="2027-01-05")
        content=json.dumps(dict(processing_activities=self.activities)).encode()
        self.register_source=self.call(f"/assessments/{self.a}/evidence?filename=c02-register.txt",content,"POST")
        self.register_input=self.new_inputs(data=dict(processing_activities=self.activities),refs=[dict(field="processing_activities",assessment_id=self.a,version=self.register_source["id"],locator="line:1")])
        publication=self.call("/library/publications",dict(controls=["C02"],effective_from="2025-09-19",effective_until=None,
            date_basis="Fictional reviewed archived NDPA/GAID scope",reason="Fictional C02 source package",
            source_passage_ids=privacy_sources.required(["C02"])),"POST",actor="editor")
        self.publication=self.call(f"/library/publications/{publication['id']}/publish",dict(sha256=publication["sha256"],reason="Independent fictional source review",acknowledge_source_review=True),"POST",actor="publisher")
        self.observed="2026-06-20T09:00:00+01:00"

    def c02_body(self,focus,**changes):
        return dict(**self.scope,control="C02",publication_id=self.publication["id"],requirement_key=focus,
            processing_input_id=self.register_input["id"],register_observed_at=self.observed,**changes)

    def c02(self,focus,link=True):
        cid=self.call("/assessments",self.c02_body(focus),"POST")["id"]
        row=self.new_requirement(cid,self.publication["payload"]["passages"][focus]["id"])
        if link: row=self.link(row,self.register_source)
        return cid,row

    def fact(self,kind,**fields):
        return dict(kind=kind,entity=self.scope["entity"],application=self.scope["application"],environment=self.scope["environment"],at=fields.pop("at",self.observed),**fields)

    def supplement(self,cid,rows,name="handling.json"):
        return self.upload(cid,rows,name=name)

    def population(self): return self.fact("processing_population",activity_count=1,scope_basis="Fictional signed population for the selected application")

    def schedule(self,**changes):
        row=dict(activity="ACT-001",record_class="closed_accounts",trigger="account closure",duration=self.activities[0]["retention_period"],
            basis=self.activities[0]["retention_basis"],reviewed_by="Fictional DPO",reviewed_on="2026-03-20",valid_from="2026-01-01",valid_until="2026-12-31",review_status="confirmed")
        row.update(changes); return self.fact("retention_schedule",**row)

    def handling(self,backup=False,processor=False,hold=False):
        aid="ACT-001"; cohort="COHORT-1"
        rows=[self.fact("cohort_population",cohort_count=1,scope_basis="Fictional selected due cohort population"),
            self.fact("retention_cohort",activity=aid,cohort=cohort,record_class="closed_accounts",retention_due_on="2026-06-15",due_basis="Reviewed cohort date; no automatic duration calculation",schedule_ref="RP-1",review_status="confirmed")]
        routes=["primary"]+(["backup"] if backup else [])+(["processor"] if processor else [])
        rows.append(self.fact("copy_population",activity=aid,cohort=cohort,copy_count=len(routes),scope_basis="Fictional reviewed copy inventory",
            backup_scope="included" if backup else "none_confirmed",processor_scope="included" if processor else "none_confirmed"))
        for route in routes:
            rows.append(self.fact("retention_copy",activity=aid,cohort=cohort,copy=route,location="Fictional "+route+" store",holder="Fictional service owner",route=route))
            if route=="backup" and hold:
                rows.append(self.fact("retention_exception",activity=aid,cohort=cohort,copy=route,reference="HOLD-1",reason="Fictional preservation instruction",
                    authorised_by="Fictional counsel",valid_from="2026-06-01",valid_until="2026-07-31",review_status="confirmed"))
            else:
                rows.append(self.fact("disposal_action",activity=aid,cohort=cohort,copy=route,method="deleted",outcome="completed",performed_by="Fictional operator",
                    performed_on="2026-06-21",ticket_ref="DEL-"+route,at="2026-06-21T10:00:00+01:00"))
            rows.append(self.fact("disposal_observation",activity=aid,cohort=cohort,copy=route,state="present" if route=="backup" and hold else "absent",
                observed_on="2026-06-22",check_ref="CHECK-"+route,at="2026-06-22T10:00:00+01:00"))
        return rows

    def test_requires_reviewed_package_input_scope_and_explicit_observation(self):
        body=self.c02_body("processing_records"); body.pop("register_observed_at")
        self.call("/assessments",body,"POST",status=400)
        body=self.c02_body("wrong_requirement"); self.call("/assessments",body,"POST",status=400)
        body=self.c02_body("processing_records"); body["application"]="Another application"
        self.call("/assessments",body,"POST",status=400)
        body=self.c02_body("processing_records"); body["register_observed_at"]="2026-12-05T00:00:00+01:00"
        self.call("/assessments",body,"POST",status=400)
        self.call("/assessments",self.c02_body("processing_records"),"POST",actor="outsider",wid=self.foreign.pk,status=404)

    def test_register_reuse_proposes_citations_but_does_not_confirm_or_copy(self):
        before=(models.Evidence.objects.count(),models.Exhibit.objects.count(),models.PrivateBlob.objects.count())
        cid,row=self.c02("processing_records",link=False)
        preview=self.call(f"/assessments/{cid}/facts/candidates")
        self.assertFalse(preview["facts"]); self.assertIn("Link an original",preview["issues"][0]["issue"])
        self.link(row,self.register_source)
        preview=self.call(f"/assessments/{cid}/facts/candidates")
        fact=next(f for f in preview["facts"] if f["kind"]=="processing_activity")
        self.assertEqual((fact["activity"],fact["version"],fact["locator"],fact["at"]),("ACT-001",self.register_source["id"],"line:1",self.observed))
        self.assertFalse(models.Confirmation.objects.filter(case_id=cid).exists())
        self.assertEqual(before,(models.Evidence.objects.count(),models.Exhibit.objects.count(),models.PrivateBlob.objects.count()))

    def test_inventory_does_not_infer_population_from_register_length(self):
        cid,_=self.c02("processing_records")
        result=self.assess(cid)
        self.assertEqual(next(f["status"] for f in result["findings"] if f["check"]=="processing_population"),"unknown")
        self.supplement(cid,[self.population()])
        result=self.assess(cid)
        self.assertEqual(result["findings"][-1]["status"],"evidenced")
        self.assertEqual(result["processing_register"]["input_version_id"],self.register_input["id"])
        self.assertEqual(result["legal_review"],"pending")
        self.assertIn("Data Protection Act",result["rule_checked"]["source"])

    def test_three_requirement_decisions_remain_independent(self):
        inventory,ri=self.c02("processing_records"); schedule,rs=self.c02("retention_schedule"); disposal,rd=self.c02("retention_disposal")
        self.supplement(inventory,[self.population()]); self.supplement(schedule,[self.schedule()])
        for cid in (inventory,schedule): self.assertEqual(self.assess(cid)["findings"][-1]["status"],"evidenced")
        self.assertNotEqual(self.assess(disposal)["findings"][-1]["status"],"evidenced")
        self.assertEqual(models.WorkspaceRequirement.objects.filter(case__control="C02").count(),3)
        self.assertEqual(self.get(ri)["lifecycle"]["status"],"not_assessed")
        self.assertEqual(self.get(rs)["lifecycle"]["status"],"not_assessed")

    def test_schedule_is_design_evidence_not_disposal(self):
        cid,_=self.c02("retention_schedule"); self.supplement(cid,[self.schedule()])
        result=self.assess(cid)
        self.assertEqual(result["findings"][-1]["status"],"evidenced")
        self.assertFalse(any(f["check"]=="copy_handling" for f in result["findings"]))
        other,_=self.c02("retention_disposal"); self.supplement(other,[self.schedule()])
        preview=self.call(f"/assessments/{other}/facts/candidates")
        self.assertTrue(any("different C02 requirement" in e["issue"] for e in preview["issues"]))

    def test_primary_backup_processor_handling_distinguishes_preservation(self):
        cid,_=self.c02("retention_disposal"); self.supplement(cid,self.handling(backup=True,processor=True,hold=True))
        result=self.assess(cid)
        coverage=next(f for f in result["findings"] if f["check"]=="handling_coverage")
        self.assertEqual((coverage["disposed_count"],coverage["preserved_count"],coverage["unresolved_count"]),(2,1,0))
        self.assertEqual(result["findings"][-1]["status"],"evidenced")
        preserved=next(f for f in result["findings"] if f.get("target",{}).get("copy")=="backup")
        self.assertEqual(preserved["resolution"],"preservation")

    def test_ticket_alone_and_primary_only_do_not_prove_full_disposal(self):
        cid,_=self.c02("retention_disposal")
        rows=[f for f in self.handling(backup=True,processor=True) if f["kind"]!="disposal_observation"]
        self.supplement(cid,rows); result=self.assess(cid)
        self.assertTrue(all(f["status"]!="evidenced" for f in result["findings"] if f["check"]=="copy_handling"))
        rows=self.handling(backup=True,processor=True)
        rows=[f for f in rows if not (f["kind"] in ("disposal_action","disposal_observation") and f["copy"]!="primary")]
        self.supplement(cid,rows); result=self.assess(cid)
        self.assertEqual(next(f["unresolved_count"] for f in result["findings"] if f["check"]=="handling_coverage"),2)

    def test_pending_expired_or_uncorroborated_preservation_does_not_pass(self):
        cid,_=self.c02("retention_disposal")
        for mode in ("pending","expired","no_observation"):
            rows=self.handling(backup=True,hold=True)
            if mode=="no_observation": rows=[f for f in rows if not(f["kind"]=="disposal_observation" and f["copy"]=="backup")]
            for f in rows:
                if f["kind"]=="retention_exception": f.update(review_status="pending" if mode=="pending" else "confirmed",valid_until="2026-06-10" if mode=="expired" else "2026-07-31")
            self.supplement(cid,rows)
            result=self.assess(cid)
            backup=next(f for f in result["findings"] if f["check"]=="copy_handling" and f["target"]["copy"]=="backup")
            self.assertNotEqual(backup["status"],"evidenced")

    def test_conflicting_observation_and_future_due_dates_stay_unresolved(self):
        cid,_=self.c02("retention_disposal"); rows=self.handling()
        observation=next(f for f in rows if f["kind"]=="disposal_observation")
        rows.append({**observation,"state":"present"})
        self.supplement(cid,rows); result=self.assess(cid)
        self.assertEqual(next(f["status"] for f in result["findings"] if f["check"]=="copy_handling"),"conflict")
        rows=self.handling()
        next(f for f in rows if f["kind"]=="retention_cohort")["retention_due_on"]="2026-07-01"
        self.supplement(cid,rows); result=self.assess(cid)
        self.assertEqual(next(f["status"] for f in result["findings"] if f["check"]=="cohort_due"),"not_due")

    def test_forged_register_values_and_population_timestamps_are_rejected(self):
        cid,_=self.c02("processing_records")
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        body=preview["confirmation_input"]; body["facts"][0]["owner"]="Invented owner"
        self.call(f"/assessments/{cid}/facts",body,"PUT",status=400)
        population=self.population(); population["at"]="2026-06-21T09:00:00+01:00"
        self.supplement(cid,[population])
        self.assertTrue(self.call(f"/assessments/{cid}/facts/candidates")["issues"])

    def test_input_withdrawal_and_source_withdrawal_block_new_runs_keep_history(self):
        cid,_=self.c02("processing_records"); self.supplement(cid,[self.population()]); result=self.assess(cid)
        self.review_input(self.register_input,"withdraw")
        self.call(f"/assessments/{cid}/runs",{},"POST",status=409)
        history=self.call(f"/assessments/{cid}/runs/{result['run_id']}/report")
        self.assertEqual(history["current_processing_register_state"],"withdrawn")
        self.assertEqual(history["findings"],result["findings"])

    def test_queued_assessment_rechecks_current_register_input(self):
        cid,_=self.c02("processing_records"); self.supplement(cid,[self.population()]); result=self.assess(cid)
        conf=models.Confirmation.objects.filter(case_id=cid).get()
        self.call(f"/assessments/{cid}/runs/jobs",dict(fact_revision=conf.rev,evidence_versions=json.loads(conf.versions)),"POST",status=202)
        job=jobs.claim("c02-stale-register")
        self.review_input(self.register_input,"withdraw")
        self.assertEqual(jobs.perform_claimed(job),"failed")

    def test_source_scope_and_expiry_are_enforced_for_delegated_register_access(self):
        cid,_=self.c02("processing_records")
        grant=self.grant([cid],["assessments.read","evidence.read"])
        self.call(f"/assessments/{cid}/facts/candidates",actor="partner",grant=grant,status=404)
        grant.scope={"assessment_ids":[cid,self.a]}; grant.save()
        self.assertTrue(self.call(f"/assessments/{cid}/facts/candidates",actor="partner",grant=grant)["facts"])
        grant.expires_at=timezone.now()-timedelta(seconds=1); grant.save()
        self.call(f"/assessments/{cid}/facts/candidates",actor="partner",grant=grant,status=403)

    def test_assessment_hold_protects_register_original_even_before_linking(self):
        cid,_=self.c02("processing_records",link=False)
        hold=self.call("/retention/holds",dict(scope="assessment",target_id=cid,reason="Fictional register preservation",reference="TEST"),"POST")
        kept=models.LegalHold.objects.get(pk=hold["id"])
        self.assertIn(self.register_source["id"],kept.preserved_evidence_ids)
        graph,_,_=retention.graph(self.workspace.pk)
        self.assertIn(cid,graph[self.register_source["id"]]["case_ids"])

    def test_retest_cannot_move_due_date_drop_copy_or_change_requirement(self):
        cid,_=self.c02("retention_disposal"); rows=self.handling(); self.supplement(cid,rows); result=self.assess(cid)
        snap=json.loads(models.Run.objects.get(pk=result["run_id"]).snapshot)
        gap=next(f for f in snap["findings"] if f["check"]=="copy_handling")
        class Task: pass
        task=Task(); task.gap_snapshot=dict(kind=gap["check"],target=gap["target"])
        self.assertTrue(processing_rules.resolution(task,snap,snap)[0])
        for key in ("due","copy","focus"):
            changed=copy.deepcopy(snap)
            if key=="due": next(f for f in changed["facts"] if f["kind"]=="retention_cohort")["retention_due_on"]="2026-07-01"
            elif key=="copy": changed["facts"]=[f for f in changed["facts"] if f["kind"]!="retention_copy"]
            else: changed["case"]["requirement_key"]="retention_schedule"
            self.assertFalse(processing_rules.resolution(task,snap,changed)[0])

    def test_latest_actual_observation_wins_over_later_reporting_of_old_absence(self):
        cid,_=self.c02("retention_disposal"); rows=self.handling()
        old=next(f for f in rows if f["kind"]=="disposal_observation"); old["at"]="2026-06-25T10:00:00+01:00"
        rows.append({**old,"state":"present","observed_on":"2026-06-24","at":"2026-06-24T10:00:00+01:00"})
        self.supplement(cid,rows); result=self.assess(cid)
        self.assertEqual(next(f["status"] for f in result["findings"] if f["check"]=="copy_handling"),"observed_gap")

    def test_missing_register_fields_do_not_become_complete_schedule_evidence(self):
        rows=copy.deepcopy(self.activities); rows[0].update(purposes=None,retention_period=None,retention_basis=None)
        source=self.call(f"/assessments/{self.a}/evidence?filename=partial-register.txt",json.dumps(dict(processing_activities=rows)).encode(),"POST")
        self.register_source=source
        self.register_input=self.new_inputs(data=dict(processing_activities=rows),refs=[dict(field="processing_activities",assessment_id=self.a,version=source["id"],locator="line:1")])
        cid,_=self.c02("processing_records"); self.supplement(cid,[self.population()])
        result=self.assess(cid)
        self.assertIn("purposes",next(f["missing_fields"] for f in result["findings"] if f["check"]=="processing_record"))
        cid,_=self.c02("retention_schedule"); self.supplement(cid,[self.schedule(duration="not_stated",basis="not_stated")])
        result=self.assess(cid)
        self.assertEqual(next(f["status"] for f in result["findings"] if f["check"]=="retention_schedule"),"unknown")

    def test_package_withdrawal_blocks_candidates_but_preserves_saved_findings(self):
        cid,_=self.c02("processing_records"); self.supplement(cid,[self.population()]); result=self.assess(cid)
        self.call(f"/library/publications/{self.publication['id']}/withdraw",dict(sha256=self.publication["sha256"],reason="Fictional source review reopened"),"POST",actor="publisher")
        self.call(f"/assessments/{cid}/facts/candidates",status=409)
        historical=self.call(f"/assessments/{cid}/runs/{result['run_id']}/report")
        self.assertEqual(historical["findings"],result["findings"])
        self.assertEqual(historical["current_source_publication_state"],"withdrawn")

    def test_inventory_met_is_human_and_does_not_approve_other_c02_requirements(self):
        cid,row=self.c02("processing_records"); other,other_row=self.c02("retention_schedule")
        self.call(f"/compliance/requirements/{row['id']}/lifecycle",dict(base_revision=row["revision"],status="evidence_submitted",reason="Fictional human submission",run_id=None,review_due_on=None,review_basis="",acknowledge_scope=True),"POST",actor="other")
        pop=self.supplement(cid,[self.population()]); result=self.assess(cid)
        self.call(f"/assessments/{cid}/runs/{result['run_id']}/review",dict(outcome="accepted",reason="Independent scoped C02 evidence acceptance"),"POST",actor="other")
        row=self.link(self.get(row),pop)
        reviewed=self.call(f"/compliance/requirements/{row['id']}/reviews",dict(base_revision=row["revision"],assertion="The selected register and explicit supplied population are supported for this scope",
            outcome="supported",reason="Independent C02 evidence review; not legal certification",citations=[dict(version=self.register_source["id"],locator="line:1"),dict(version=pop["id"],locator="record:1")],run_id=result["run_id"]),"POST",actor="other")
        body=dict(base_revision=reviewed["revision"],status="met",reason="Human approval of implemented record checks",run_id=result["run_id"],review_due_on=(timezone.localdate()+timedelta(days=30)).isoformat(),review_basis="Fictional customer reviewed cycle",acknowledge_scope=True)
        self.call(f"/compliance/requirements/{row['id']}/lifecycle",body,"POST",actor="owner",status=403)
        approved=self.call(f"/compliance/requirements/{row['id']}/lifecycle",body,"POST",actor="other")
        self.assertEqual(approved["status"],"met")
        self.assertEqual(self.get(other_row)["lifecycle"]["status"],"not_assessed")
        summary=self.call("/compliance/summary?control=C02&requirement_key=processing_records")
        self.assertEqual(summary["requirements"],1)
        models.DocumentInput.objects.filter(pk=self.register_input["input_id"]).update(review_epoch=1)
        self.assertEqual(self.get(row)["lifecycle"]["status"],"expired")

    def test_remediation_retest_closes_only_after_corroboration_and_fresh_review(self):
        cid,_=self.c02("retention_disposal")
        rows=[f for f in self.handling() if f["kind"]!="disposal_observation"]
        self.supplement(cid,rows); baseline=self.assess(cid)
        index=next(i for i,g in enumerate(baseline["missing_evidence"]) if g["kind"]=="copy_handling")
        task=self.call(f"/assessments/{cid}/runs/{baseline['run_id']}/tasks",dict(gap_indices=[index],owner_user_id=self.owner.pk,due_date=(timezone.localdate()+timedelta(days=4)).isoformat()),"POST")["tasks"][0]
        self.supplement(cid,self.handling())
        versions=[v["id"] for v in self.call(f"/assessments/{cid}/evidence")]
        task=self.call(f"/tasks/{task['id']}/submissions",dict(base_revision=task["revision"],evidence_versions=versions,note="Fictional independently corroborated fix"),"POST")
        sid=task["submissions"][-1]["id"]
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        task=self.call(f"/tasks/{task['id']}/submissions/{sid}/retest",dict(base_revision=task["revision"],confirmation=preview["confirmation_input"]),"POST")
        self.assertTrue(models.RemediationRetest.objects.get(submission_id=sid).resolved)
        with patch("backend.processing_register.eligible",side_effect=service.Conflict("Fictional withdrawn register source")):
            self.call(f"/tasks/{task['id']}/submissions/{sid}/review",dict(base_revision=task["revision"],outcome="accept",reason="Must recheck C02 source before closure"),"POST",actor="other",status=409)
        self.assertFalse(models.FixReview.objects.filter(submission_id=sid).exists())
        task=self.call(f"/tasks/{task['id']}/submissions/{sid}/review",dict(base_revision=task["revision"],outcome="accept",reason="Independent source-current C02 fix approval"),"POST",actor="other")
        self.assertEqual(task["status"],"closed")

    def test_new_register_revision_stales_old_binding_and_preserves_report_history(self):
        cid,_=self.c02("processing_records"); self.supplement(cid,[self.population()]); baseline=self.assess(cid)
        body=dict(base_revision=1,scope={k:self.scope[k] for k in ("application","environment","start","end")},data=dict(processing_activities=self.activities),
            citations=[dict(field="processing_activities",assessment_id=self.a,version=self.register_source["id"],locator="line:1")],reason="Fictional newly reviewed register revision")
        revised=self.call(f"/document-inputs/{self.register_input['input_id']}/versions",body,"POST")
        self.call(f"/assessments/{cid}/runs",{},"POST",status=409)
        saved=self.call(f"/assessments/{cid}/runs/{baseline['run_id']}/report")
        self.assertEqual(saved["findings"],baseline["findings"])
        self.assertEqual(saved["current_processing_register_state"],"stale")
        self.register_input=self.review_input(revised)
        refreshed,_=self.c02("processing_records")
        self.assertNotEqual(refreshed,cid)

    def test_audit_pack_keeps_requirements_and_single_original_register(self):
        inventory,_=self.c02("processing_records"); schedule,_=self.c02("retention_schedule")
        self.supplement(inventory,[self.population()]); self.supplement(schedule,[self.schedule()])
        a=self.assess(inventory); b=self.assess(schedule)
        for result,cid in ((a,inventory),(b,schedule)):
            self.call(f"/assessments/{cid}/runs/{result['run_id']}/review",dict(outcome="accepted",reason="Independent C02 scope review"),"POST",actor="other")
        report=self.call("/reports",dict(title="Fictional C02 scoped audit pack",run_ids=[a["run_id"],b["run_id"]]),"POST")
        self.assertEqual({r["requirement_key"] for r in report["snapshot"]["requirements"]},{"processing_records","retention_schedule"})
        self.assertEqual(sum(e["id"]==self.register_source["id"] for e in report["snapshot"]["evidence"]),1)
        self.call(f"/reports/{report['id']}/review",dict(snapshot_sha256=report["snapshot_sha256"],outcome="approved",reason="Independent historical evidence release",acknowledge_limitations=True),"POST",actor="other")
        exported=self.call(f"/reports/{report['id']}/export",{},"POST")
        response=self.call(exported["download_url"].removeprefix("/v1"),binary=True)
        archive=zipfile.ZipFile(io.BytesIO(response.content))
        requirements=json.loads(archive.read("requirements.json"))
        self.assertEqual(len(requirements),2)
        self.assertIn("sources/publications.json",archive.namelist())
        data,_=offboarding.collect(self.workspace.pk,0,timezone.now())
        self.assertEqual(sum(row["control"]=="C02" for row in data["tables"]["assessments"]),2)

    def test_retest_cannot_repurpose_activity_or_backdate_absence(self):
        cid,_=self.c02("retention_disposal"); self.supplement(cid,self.handling()); result=self.assess(cid)
        snap=json.loads(models.Run.objects.get(pk=result["run_id"]).snapshot)
        finding=next(f for f in snap["findings"] if f["check"]=="copy_handling")
        class Task: pass
        task=Task(); task.gap_snapshot=dict(kind="copy_handling",target=finding["target"])
        repurposed=copy.deepcopy(snap)
        next(f for f in repurposed["facts"] if f["kind"]=="processing_activity")["name"]="Different activity reused under old ID"
        self.assertFalse(processing_rules.resolution(task,snap,repurposed)[0])
        later_present=copy.deepcopy(snap)
        observation=next(f for f in later_present["facts"] if f["kind"]=="disposal_observation")
        observation.update(state="present",observed_on="2026-06-25",at="2026-06-25T10:00:00+01:00")
        self.assertFalse(processing_rules.resolution(task,later_present,snap)[0])

    def test_old_observation_reported_now_is_not_current_period_disposal_proof(self):
        cid,_=self.c02("retention_disposal"); rows=self.handling()
        next(f for f in rows if f["kind"]=="retention_cohort")["retention_due_on"]="2026-03-15"
        next(f for f in rows if f["kind"]=="disposal_action")["performed_on"]="2026-03-10"
        next(f for f in rows if f["kind"]=="disposal_observation")["observed_on"]="2026-03-20"
        self.supplement(cid,rows); result=self.assess(cid)
        self.assertNotEqual(next(f["status"] for f in result["findings"] if f["check"]=="copy_handling"),"evidenced")


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(C02ProcessingTests(name) for name in C02ProcessingTests.__dict__ if name.startswith("test_"))
