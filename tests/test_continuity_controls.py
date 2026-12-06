"""Fictional customer recovery/assurance packets using native reviewed API contracts."""
import copy
import csv
import io
import json
import unittest
import zipfile
from datetime import timedelta
from types import SimpleNamespace
from django.utils import timezone
from pypdf import PdfReader
from backend import models as m, privacy_sources as sources, library, service, continuity_rules as cr, rules, jobs
from .test_shared_compliance import SharedComplianceTests


class ContinuityControlTests(SharedComplianceTests):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        edition=m.Edition.objects.get(pk=sources.P01)
        m.Passage.objects.get_or_create(pk=sources.P01+"/page:25",defaults=dict(edition=edition,page=25,locator="page:25",
            text=PdfReader(io.BytesIO(bytes(edition.original))).pages[24].extract_text(),quality="extracted"))
        manifest=json.loads((library.ROOT/"library/sources.json").read_text(encoding="utf-8-sig"))
        for sha in (sources.T03,sources.T06):
            url,meta=next((u,v) for u,v in manifest.items() if v.get("sha256")==sha)
            data=(library.ROOT/"library"/meta["file"]).read_bytes(); parser=library.Visible(); parser.feed(data.decode("utf-8"))
            edition=m.Edition.objects.create(hash=sha,title=meta["title"],ids=meta["ids"],format=".html",quality="research_copy",original=data)
            m.Passage.objects.create(id=sha+"/web",edition=edition,locator="web",text="\n".join(parser.parts),quality="extracted")
            m.Retrieval.objects.create(url=url,date=meta["retrieved_utc"],resolved=url,filename=meta["file"],hash=sha)
        for cid in ("C12","C27"): m.Control.objects.create(id=cid,title=cid,mapping="P01" if cid=="C12" else "T03 T06",owner_evidence="",procedure="")

    def setUp(self):
        super().setUp()
        self.publication=self.publish(["C12","C27"])

    def publish(self,controls,start="2025-09-19"):
        package=self.call("/library/publications",dict(controls=controls,effective_from=start,effective_until=None,
            date_basis="Fictional reviewed customer period, not statutory effectiveness",reason="Fictional continuity mapping",
            source_passage_ids=sources.required(controls)),"POST",actor="editor")
        return self.call(f"/library/publications/{package['id']}/publish",dict(sha256=package["sha256"],
            reason="Independent fictional source/context review",acknowledge_source_review=True),"POST",actor="publisher")

    def new_case(self,control="C12",focus=None,**changes):
        return self.call("/assessments",{**self.scope,"control":control,"publication_id":self.publication["id"],
            "requirement_key":focus or ("recovery_exercise" if control=="C12" else "backup_coverage"),**changes},"POST")["id"]

    def packet(self,control="C12",focus=None):
        common={k:self.scope[k] for k in ("entity","application","environment")}
        def f(kind,at="2026-06-01T08:00:00+01:00",**fields): return dict(common,kind=kind,at=at,**fields)
        rows=[f("continuity_scope",owner="Fictional continuity owner",scope_basis="Fictional selected settlement service",basis_type="ndpa_supporting" if control=="C12" else "voluntary"),
            f("continuity_population",service_count=1,scope_basis="Fictional full selected service inventory"),
            f("continuity_service",service="S1",criticality="Critical settlement service",owner="Fictional operations lead",component_count=2),
            f("continuity_component",service="S1",component="db",role="primary",location="Fictional data store"),
            f("continuity_component",service="S1",component="queue",role="dependency",location="Fictional queue")]
        if control=="C12":
            rows.append(f("recovery_plan",service="S1",plan_ref="PLAN-1",approved_by="Fictional continuity lead",approved_on="2026-06-01",review_due_on="2026-07-01",valid_from="2026-04-01",valid_until="2026-06-30",rto_minutes=5,rpo_minutes=2))
            rows.extend(f("recovery_plan_component",service="S1",component=cid,plan_ref="PLAN-1",strategy="restore") for cid in ("db","queue"))
            if focus!="recovery_design":
                rows.extend([f("recovery_schedule",service="S1",window_start=self.scope["start"],window_end=self.scope["end"],basis="Fictional approved test window",reviewed_by="Fictional continuity lead",exercise_count=1),
                    f("recovery_exercise","2026-06-20T10:10:00+01:00",service="S1",exercise="EX1",plan_ref="PLAN-1",exercise_kind="restore",status="completed",started_at="2026-06-20T10:00:00+01:00",completed_at="2026-06-20T10:04:00+01:00",measured_loss_minutes=1,executor="Fictional recovery operator",result_ref="RUN-1",issue_count=0)])
                rows.extend(f("recovery_component_result","2026-06-20T10:10:00+01:00",service="S1",exercise="EX1",component=cid,state="recovered",recovered_at="2026-06-20T10:04:00+01:00",checked_at="2026-06-20T10:05:00+01:00",checker="Fictional verifier",evidence_ref="CHECK-"+cid) for cid in ("db","queue"))
        elif focus=="assurance_review":
            rows.extend([f("assurance_engagement",service="S1",engagement="E1",framework="Customer-selected voluntary availability baseline",criteria_ref="Fictional reviewed engagement schedule",required_kind="operating_period",assessor_requirement="independent",period_start="2026-04-01",period_end="2026-06-15",reviewed_by="Fictional assurance lead",reviewed_on="2026-06-01",scope_basis="Fictional selected service coverage"),
                f("continuity_assurance_report","2026-06-20T09:00:00+01:00",service="S1",engagement="E1",report="REP1",report_kind="operating_period",system_ref="Fictional settlement service",assessor="Fictional independent assessor",assessor_role="independent",report_ref="Fictional source report",period_start="2026-04-01",period_end="2026-06-15",as_of_on="not_applicable",issued_on="2026-06-18",reviewed_by="Fictional assurance lead",reviewed_on="2026-06-19",review_result="supported",exclusions="none_confirmed",exception_count=0)])
            rows.extend(f("assurance_component_coverage","2026-06-20T09:00:00+01:00",service="S1",engagement="E1",report="REP1",component=cid,coverage="included",rationale="Fictional confirmed system boundary") for cid in ("db","queue"))
        else:
            for cid in ("db","queue"):
                rows.extend([f("backup_policy",service="S1",component=cid,policy_ref="BP-"+cid,requirement="required",max_age_minutes=120,retention_basis="Fictional approved customer retention basis",reviewed_by="Fictional backup owner",reviewed_on="2026-06-01",valid_from="2026-04-01",valid_until="2026-06-30"),
                    f("backup_observation","2026-06-20T10:05:00+01:00",service="S1",component=cid,policy_ref="BP-"+cid,snapshot="SNAP-"+cid,completed_at="2026-06-20T09:00:00+01:00",observed_at="2026-06-20T10:00:00+01:00",result="successful",monitor_ref="MON-"+cid),
                    f("backup_restore_check","2026-06-20T11:05:00+01:00",service="S1",component=cid,snapshot="SNAP-"+cid,checked_at="2026-06-20T11:00:00+01:00",restore_result="restored",integrity_result="matched",checker="Fictional restore verifier",check_ref="RESTORE-"+cid)])
        return rows

    def run_packet(self,control="C12",focus=None,rows=None):
        cid=self.new_case(control,focus); evidence=self.upload(cid,self.packet(control,focus) if rows is None else rows,name="continuity.json")
        return cid,evidence,self.assess(cid)

    def statuses(self,result,check): return [f["status"] for f in result["findings"] if f["check"]==check]

    def test_all_four_requirements_support_only_scoped_reviewed_evidence(self):
        for control,focus in (("C12","recovery_design"),("C12","recovery_exercise"),("C27","backup_coverage"),("C27","assurance_review")):
            cid,evidence,result=self.run_packet(control,focus)
            self.assertEqual(self.statuses(result,"operation"),["evidenced"])
            self.assertEqual(result["requirement_key"],focus); self.assertEqual(result["legal_review"],"pending")
            self.assertTrue(all(f["citations"] for f in result["findings"]))
            row=self.new_requirement(cid,sources.required([control])[focus])
            self.assertEqual(self.get(row)["lifecycle"]["status"],"not_assessed")

    def test_policy_tabletop_and_one_component_are_not_service_recovery(self):
        for change in ("tabletop","missing_component","no_exercise"):
            rows=self.packet()
            if change=="tabletop": next(f for f in rows if f["kind"]=="recovery_exercise")["exercise_kind"]="tabletop"
            elif change=="missing_component": rows=[f for f in rows if not (f["kind"]=="recovery_component_result" and f["component"]=="queue")]
            else: rows=[f for f in rows if f["kind"] not in cr.EXERCISE]
            _,_,result=self.run_packet(rows=rows)
            self.assertNotEqual(self.statuses(result,"operation"),["evidenced"])
            for finding in result["findings"]:
                if finding["check"]=="recovery_objectives": self.assertIsNone(finding["measured_recovery_seconds"])

    def test_precise_objective_uses_last_component_without_minute_rounding(self):
        rows=self.packet(); component=next(f for f in rows if f["kind"]=="recovery_component_result")
        component.update(recovered_at="2026-06-20T10:05:01+01:00",checked_at="2026-06-20T10:06:00+01:00")
        _,_,result=self.run_packet(rows=rows)
        finding=next(f for f in result["findings"] if f["check"]=="recovery_objectives")
        self.assertEqual(finding["measured_recovery_seconds"],301)
        self.assertEqual(finding["status"],"observed_gap")

    def test_rpo_failure_and_stale_plan_remain_distinct(self):
        rows=self.packet(); next(f for f in rows if f["kind"]=="recovery_exercise")["measured_loss_minutes"]=3
        _,_,result=self.run_packet(rows=rows)
        self.assertEqual(self.statuses(result,"recovery_objectives"),["observed_gap"])
        rows=self.packet(); next(f for f in rows if f["kind"]=="recovery_plan")["review_due_on"]="2026-06-10"
        _,_,result=self.run_packet(rows=rows)
        self.assertEqual(self.statuses(result,"recovery_result"),["unknown"])

        rows=self.packet(); next(f for f in rows if f["kind"]=="recovery_plan").update(review_due_on="2026-06-20",rto_minutes=2000)
        component=next(f for f in rows if f["kind"]=="recovery_component_result")
        component.update(at="2026-06-21T10:10:00+01:00",recovered_at="2026-06-21T10:04:00+01:00",checked_at="2026-06-21T10:05:00+01:00")
        _,_,result=self.run_packet(rows=rows)
        self.assertEqual(self.statuses(result,"recovery_result"),["unknown"])

    def test_issue_population_and_verified_followup_are_required(self):
        rows=self.packet(); exercise=next(f for f in rows if f["kind"]=="recovery_exercise"); exercise["issue_count"]=1
        issue={**exercise,"kind":"recovery_issue","issue":"I1","severity":"medium","detail":"Fictional recovery exception"}; rows.append(issue)
        _,_,result=self.run_packet(rows=rows)
        self.assertEqual(self.statuses(result,"exercise_followup"),["unknown"])
        rows.append({**issue,"kind":"recovery_issue_fix","ticket":"CHANGE-1","verification_ref":"VERIFY-1","verified_by":"Fictional verifier","result":"resolved","checked_at":"2026-06-20T10:15:00+01:00","at":"2026-06-20T10:16:00+01:00"})
        _,_,result=self.run_packet(rows=rows)
        self.assertEqual(self.statuses(result,"exercise_followup"),["evidenced"])

    def test_backup_success_needs_exact_snapshot_restore_and_integrity(self):
        rows=self.packet("C27"); rows=[f for f in rows if f["kind"]!="backup_restore_check"]
        _,_,result=self.run_packet("C27",rows=rows)
        self.assertEqual(set(self.statuses(result,"backup_observation")),{"evidenced"})
        self.assertEqual(set(self.statuses(result,"backup_usability")),{"unknown"})
        rows=self.packet("C27"); next(f for f in rows if f["kind"]=="backup_restore_check")["snapshot"]="OTHER"
        _,_,result=self.run_packet("C27",rows=rows)
        self.assertIn("unknown",self.statuses(result,"backup_usability"))
        rows=self.packet("C27"); next(f for f in rows if f["kind"]=="backup_restore_check")["integrity_result"]="mismatch"
        _,_,result=self.run_packet("C27",rows=rows)
        self.assertIn("observed_gap",self.statuses(result,"backup_usability"))

    def test_backup_age_failure_and_same_snapshot_contradictions(self):
        rows=self.packet("C27"); next(f for f in rows if f["kind"]=="backup_observation")["completed_at"]="2026-06-20T07:00:00+01:00"
        _,_,result=self.run_packet("C27",rows=rows)
        self.assertIn("observed_gap",self.statuses(result,"backup_observation"))
        rows=self.packet("C27"); original=next(f for f in rows if f["kind"]=="backup_observation"); rows.append({**original,"result":"failed"})
        _,_,result=self.run_packet("C27",rows=rows)
        self.assertIn("conflict",self.statuses(result,"backup_observation"))

    def test_design_asof_report_cannot_satisfy_operating_period(self):
        rows=self.packet("C27","assurance_review"); report=next(f for f in rows if f["kind"]=="continuity_assurance_report")
        report.update(report_kind="design_as_of",period_start="2026-06-15",period_end="2026-06-15",as_of_on="2026-06-15")
        _,_,result=self.run_packet("C27","assurance_review",rows)
        self.assertEqual(self.statuses(result,"assurance_report"),["unknown"])
        engagement=next(f for f in rows if f["kind"]=="assurance_engagement")
        engagement.update(required_kind="design_as_of",period_start="2026-06-15",period_end="2026-06-15")
        _,_,result=self.run_packet("C27","assurance_review",rows)
        self.assertEqual(self.statuses(result,"operation"),["evidenced"])

    def test_assurance_short_period_excluded_component_and_wrong_assessor(self):
        for kind,field,value in (("continuity_assurance_report","period_start","2026-05-01"),("assurance_component_coverage","coverage","excluded"),("continuity_assurance_report","assessor_role","internal")):
            rows=self.packet("C27","assurance_review"); next(f for f in rows if f["kind"]==kind)[field]=value
            _,_,result=self.run_packet("C27","assurance_review",rows)
            self.assertNotEqual(self.statuses(result,"operation"),["evidenced"])

    def test_assurance_exceptions_need_reconciled_reviewed_followup(self):
        rows=self.packet("C27","assurance_review"); report=next(f for f in rows if f["kind"]=="continuity_assurance_report"); report["exception_count"]=1
        issue={**report,"kind":"assurance_exception","exception":"A1","owner":"Fictional control owner","detail":"Fictional scoped exception"}; rows.append(issue)
        _,_,result=self.run_packet("C27","assurance_review",rows)
        self.assertEqual(self.statuses(result,"assurance_followup"),["unknown"])
        rows.append({**issue,"kind":"assurance_exception_followup","result":"resolved","checked_on":"2026-06-21","reviewer":"Fictional reviewer","evidence_ref":"FOLLOWUP-1","at":"2026-06-21T10:00:00+01:00"})
        _,_,result=self.run_packet("C27","assurance_review",rows)
        self.assertEqual(self.statuses(result,"assurance_followup"),["evidenced"])

    def test_zero_population_orphan_and_contradictory_exercise_do_not_pass(self):
        rows=self.packet()[:2]; rows[1]["service_count"]=0
        _,_,result=self.run_packet(rows=rows); self.assertEqual(self.statuses(result,"population"),["unknown"])
        rows=self.packet(); next(f for f in rows if f["kind"]=="recovery_component_result")["component"]="OTHER"
        _,_,result=self.run_packet(rows=rows); self.assertIn("conflict",self.statuses(result,"population_reconciliation"))
        rows=self.packet(); next(f for f in rows if f["kind"]=="continuity_component")["at"]="2026-06-02T08:00:00+01:00"
        _,_,result=self.run_packet(rows=rows); self.assertEqual(self.statuses(result,"service_inventory"),["unknown"])
        rows=self.packet(); source=next(f for f in rows if f["kind"]=="recovery_exercise"); rows.append({**source,"status":"failed"})
        _,_,result=self.run_packet(rows=rows); self.assertEqual(self.statuses(result,"recovery_result"),["conflict"])

    def test_candidates_source_gate_and_separate_focus_validation(self):
        cid=self.new_case(); evidence=self.upload(cid,self.packet())
        self.assertTrue(self.call(f"/assessments/{cid}/facts/candidates")["facts"])
        self.assertFalse(m.Confirmation.objects.filter(case_id=cid).exists())
        self.call("/assessments",dict(self.scope,control="C12",requirement_key="recovery_design"),"POST",status=400)
        case=dict(self.scope,control="C12",requirement_key="recovery_design")
        raw=dict(next(f for f in self.packet() if f["kind"]=="recovery_exercise"),version="v",locator="x")
        with self.assertRaises(ValueError): rules.validate_fact(raw,case,{("v","x")})

    def test_validation_rejects_counts_time_reversal_and_unobserved_recovery(self):
        case=dict(self.scope,control="C12",requirement_key="recovery_exercise")
        for value in (True,-1,5001):
            raw=dict(self.packet()[1],service_count=value,version="v",locator="x")
            with self.assertRaises(ValueError): rules.validate_fact(raw,case,{("v","x")})
        raw=dict(next(f for f in self.packet() if f["kind"]=="recovery_exercise"),version="v",locator="x",completed_at="2026-06-20T09:00:00+01:00")
        with self.assertRaises(ValueError): rules.validate_fact(raw,case,{("v","x")})
        raw=dict(next(f for f in self.packet() if f["kind"]=="recovery_component_result"),version="v",locator="x",recovered_at="2026-06-20T10:09:00+01:00")
        with self.assertRaises(ValueError): rules.validate_fact(raw,case,{("v","x")})

    def test_csv_upload_jobs_and_review_acknowledgement(self):
        cid=self.new_case(); rows=self.packet(); fields=sorted(set().union(*(r.keys() for r in rows)))
        content=io.StringIO(); writer=csv.DictWriter(content,fields); writer.writeheader(); writer.writerows(rows)
        self.call(f"/assessments/{cid}/evidence/jobs?filename=continuity.csv",content.getvalue().encode(),"POST",status=202)
        self.assertEqual(jobs.perform_one("continuity-fixture",self.workspace.pk),"succeeded")
        result=self.assess(cid)
        self.assertEqual(self.statuses(result,"operation"),["evidenced"])
        path=f"/assessments/{cid}/runs/{result['run_id']}/review"; body=dict(outcome="accepted",reason="Fictional independent continuity review")
        self.call(path,body,"POST",actor="other",status=400)
        body["acknowledge_continuity_review"]=True
        self.call(path,body,"POST",status=403)
        self.assertEqual(self.call(path,body,"POST",actor="other")["legal_review"],"pending")

    def test_withdrawn_context_blocks_new_run_acceptance(self):
        cid,_,result=self.run_packet("C27")
        self.call(f"/library/publications/{self.publication['id']}/withdraw",dict(sha256=self.publication["sha256"],reason="Fictional source withdrawal"),"POST",actor="publisher")
        self.call(f"/assessments/{cid}/runs/{result['run_id']}/review",dict(outcome="accepted",reason="Old source not eligible",acknowledge_continuity_review=True),"POST",actor="other",status=409)

    def test_voluntary_context_has_no_gaid_effectiveness_or_certification_claim(self):
        profile=self.call("/library/publications/candidates",actor="editor")["control_profiles"]["C27"]
        self.assertFalse(profile["licensed_clause_mapping"])
        package=self.publish(["C27"],start="2024-01-01")
        self.assertIn("voluntary publisher context",package["payload"]["reference"])
        self.assertIn("not full licensed clauses",package["payload"]["baseline_notice"])
        self.assertNotIn(sources.REFERENCE,package["payload"]["reference"])

    def test_retest_cannot_shrink_inventory_relax_objectives_or_change_report_type(self):
        _,_,result=self.run_packet(); baseline=json.loads(m.Run.objects.get(pk=result["run_id"]).snapshot)
        task=SimpleNamespace(gap_snapshot=dict(kind="recovery_objectives",target=dict(service="S1",exercise="EX1")))
        for change in ("objective","component","exercise"):
            changed=copy.deepcopy(baseline)
            if change=="objective": next(f for f in changed["facts"] if f["kind"]=="recovery_plan")["rto_minutes"]=999
            elif change=="component": changed["facts"]=[f for f in changed["facts"] if f.get("component")!="queue"]
            else: next(f for f in changed["facts"] if f["kind"]=="recovery_exercise")["exercise"]="NEW"
            self.assertFalse(cr.resolution(task,baseline,changed)[0])
        _,_,result=self.run_packet("C27","assurance_review"); baseline=json.loads(m.Run.objects.get(pk=result["run_id"]).snapshot); changed=copy.deepcopy(baseline)
        next(f for f in changed["facts"] if f["kind"]=="continuity_assurance_report")["report_kind"]="design_as_of"
        self.assertFalse(cr.resolution(SimpleNamespace(gap_snapshot=dict(kind="assurance_report",target=dict(service="S1",engagement="E1",report="REP1"))),baseline,changed)[0])

    def test_scoped_access_and_hashed_html_context_audit_pack(self):
        cid,evidence,result=self.run_packet("C27","assurance_review")
        grant=self.grant([cid],["assessments.read","evidence.read"])
        self.call(f"/assessments/{cid}/runs/{result['run_id']}/report",actor="partner",grant=grant)
        self.call(f"/assessments/{self.a}/runs",actor="partner",grant=grant,status=404)
        report=self.call("/reports",dict(title="Fictional scoped continuity assurance",run_ids=[result["run_id"]]),"POST")
        self.call(f"/reports/{report['id']}/review",dict(snapshot_sha256=report["snapshot_sha256"],outcome="approved",reason="Independent fictional release review",acknowledge_limitations=True),"POST",actor="other")
        pack=self.call(f"/reports/{report['id']}/export",{},"POST")
        archive=zipfile.ZipFile(io.BytesIO(self.call(pack["download_url"].removeprefix("/v1"),binary=True).content))
        self.assertIn("sources/"+sources.T03+".html",archive.namelist())
        for entry in pack["manifest"]["files"]: self.assertEqual(service.digest(archive.read(entry["path"])),entry["sha256"])

    def test_missing_component_evidence_task_retests_and_closes_independently(self):
        rows=[f for f in self.packet() if not (f["kind"]=="recovery_component_result" and f["component"]=="queue")]
        cid,_,result=self.run_packet(rows=rows)
        index=next(i for i,gap in enumerate(result["missing_evidence"]) if gap["kind"]=="recovery_result")
        task=self.call(f"/assessments/{cid}/runs/{result['run_id']}/tasks",dict(owner_user_id=self.contributor.pk,due_date=(timezone.localdate()+timedelta(days=2)).isoformat(),gap_indices=[index]),"POST")["tasks"][0]
        fixed=self.new_case(); self.upload(fixed,self.packet(),actor="contributor"); self.assess(fixed)
        task=self.call(f"/tasks/{task['id']}/submissions",dict(base_revision=task["revision"],assessment_id=fixed,evidence_versions=[e["id"] for e in self.call(f"/assessments/{fixed}/evidence")],note="Added original missing component corroboration"),"POST",actor="contributor")
        sid=task["submissions"][-1]["id"]
        task=self.call(f"/tasks/{task['id']}/submissions/{sid}/retest",dict(base_revision=task["revision"]),"POST")
        self.assertTrue(task["submissions"][-1]["retest"]["resolved"])
        body=dict(base_revision=task["revision"],outcome="accept",reason="Independent missing-evidence fix review")
        self.call(f"/tasks/{task['id']}/submissions/{sid}/review",body,"POST",actor="other",status=400)
        body["acknowledge_continuity_review"]=True
        self.assertEqual(self.call(f"/tasks/{task['id']}/submissions/{sid}/review",body,"POST",actor="other")["status"],"closed")

    def test_human_met_does_not_resolve_legal_applicability(self):
        cid,evidence,result=self.run_packet()
        row=self.link(self.new_requirement(cid,sources.P01+"/page:25"),evidence); req_id=row["id"]; path=f"/compliance/requirements/{req_id}/lifecycle"
        self.call(path,dict(base_revision=row["revision"],status="evidence_submitted",reason="Fictional submitted evidence",run_id=None,review_due_on=None,review_basis="",acknowledge_scope=True),"POST",actor="other")
        self.call(f"/assessments/{cid}/runs/{result['run_id']}/review",dict(outcome="accepted",reason="Independent fictional recovery review",acknowledge_continuity_review=True),"POST",actor="other")
        row=self.call(f"/compliance/requirements/{req_id}")
        row=self.call(f"/compliance/requirements/{req_id}/reviews",dict(base_revision=row["revision"],assertion="Supplied customer restore evidence supports the scoped objectives",outcome="supported",reason="Independent fictional evidence review",citations=[dict(version=evidence["id"],locator="record:1")],run_id=result["run_id"]),"POST",actor="other")
        result=self.call(path,dict(base_revision=row["revision"],status="met",reason="Named scoped progress approval",run_id=result["run_id"],review_due_on=(timezone.localdate()+timedelta(days=30)).isoformat(),review_basis="Fictional customer review cycle",acknowledge_scope=True),"POST",actor="other")
        self.assertEqual(result["status"],"met")
        self.assertEqual(self.call(f"/compliance/requirements/{req_id}")["legal_review"],"pending")

    def test_appending_relaxed_objectives_cannot_erase_historical_gap(self):
        rows=self.packet(); plan=next(f for f in rows if f["kind"]=="recovery_plan")
        rows.append({**plan,"at":"2026-06-02T08:00:00+01:00","rto_minutes":999})
        _,_,result=self.run_packet(rows=rows)
        self.assertEqual(self.statuses(result,"recovery_plan"),["conflict"])
        _,_,result=self.run_packet("C27"); baseline=json.loads(m.Run.objects.get(pk=result["run_id"]).snapshot)
        changed=copy.deepcopy(baseline); policy=next(f for f in changed["facts"] if f["kind"]=="backup_policy")
        changed["facts"].append({**policy,"at":"2026-06-21T08:00:00+01:00","policy_ref":"NEW-RELAXED","max_age_minutes":999})
        task=SimpleNamespace(gap_snapshot=dict(kind="backup_observation",target=dict(service="S1",component="db")))
        self.assertFalse(cr.resolution(task,baseline,changed)[0])

    def test_later_wrapper_timestamp_cannot_hide_newer_monitoring_failure(self):
        rows=self.packet("C27"); old=next(f for f in rows if f["kind"]=="backup_observation")
        rows.append({**old,"at":"2026-06-20T11:05:00+01:00","observed_at":"2026-06-20T11:00:00+01:00",
            "completed_at":"2026-06-20T10:30:00+01:00","snapshot":"FAILED-ATTEMPT","result":"failed"})
        old["at"]="2026-06-21T08:00:00+01:00"
        _,_,result=self.run_packet("C27",rows=rows)
        self.assertIn("observed_gap",self.statuses(result,"backup_observation"))


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(ContinuityControlTests(name) for name in ContinuityControlTests.__dict__ if name.startswith("test_"))
