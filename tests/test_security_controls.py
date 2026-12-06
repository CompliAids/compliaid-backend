"""Fictional C10/C26 evidence, source publication and existing API/review boundaries."""
import copy
import csv
import io
import json
import unittest
import zipfile
from datetime import timedelta
from django.utils import timezone
from types import SimpleNamespace
from pypdf import PdfReader
from backend import models as m, service, privacy_sources, security_rules, rules, jobs
from .test_shared_compliance import SharedComplianceTests


class SecurityControlTests(SharedComplianceTests):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        edition=m.Edition.objects.get(pk=privacy_sources.P01)
        m.Passage.objects.get_or_create(pk=privacy_sources.P01+"/page:25",defaults=dict(edition=edition,page=25,
            locator="page:25",text=PdfReader(io.BytesIO(bytes(edition.original))).pages[24].extract_text(),quality="extracted"))
        for cid in ("C10","C26"): m.Control.objects.create(id=cid,title=cid,mapping="P01",owner_evidence="",procedure="")

    def setUp(self):
        super().setUp()
        package=self.call("/library/publications",dict(controls=["C10","C26"],effective_from="2025-09-19",effective_until=None,
            date_basis="Fictional reviewed period, not a legal effective-date determination",reason="Fictional security mapping",
            source_passage_ids=privacy_sources.required(["C10","C26"])),"POST",actor="editor")
        self.publication=self.call(f"/library/publications/{package['id']}/publish",dict(sha256=package["sha256"],
            reason="Independent fictional mapping review",acknowledge_source_review=True),"POST",actor="publisher")

    def new_case(self,control="C10",focus=None,**changes):
        body={**self.scope,"control":control,"publication_id":self.publication["id"],
            "requirement_key":focus or ("protection_operation" if control=="C10" else "risk_treatment"),**changes}
        return self.call("/assessments",body,"POST")["id"]

    def packet(self,control="C10",focus=None):
        common={k:self.scope[k] for k in ("entity","application","environment")}
        def f(kind,at="2026-06-20T08:00:00+01:00",**fields): return dict(common,kind=kind,at=at,**fields)
        rows=[f("security_scope",processing_role="controller",owner="Fictional security owner",scope_basis="Fictional selected payments boundary")]
        if control=="C10":
            rows.append(f("security_population",asset_count=2,scope_basis="Fictional dated selected store/transport inventory"))
            for asset,location in (("db1","store"),("api1","transport")):
                rows.extend([f("security_asset",asset=asset,classification="Restricted personal data",location_kind=location,owner="Fictional platform lead",measure_count=1),
                    f("protection_requirement","2026-06-20T09:00:00+01:00",asset=asset,measure="encryption",requirement="required",
                        rationale="Fictional reviewed sensitivity/harm measure, not a universal legal encryption claim",reviewed_by="Fictional security reviewer",
                        reviewed_on="2026-06-20",valid_from="2026-04-01",valid_until="2026-06-30")])
                if focus!="protection_design":
                    rows.extend([f("protection_configuration","2026-06-21T09:00:00+01:00",asset=asset,measure="encryption",state="enabled",configuration_ref="Fictional CFG-"+asset,observed_on="2026-06-21"),
                        f("protection_test","2026-06-21T10:00:00+01:00",asset=asset,measure="encryption",result="supported",tester="Fictional tester",test_ref="Fictional TEST-"+asset,checked_on="2026-06-21")])
        else:
            rows.extend([f("risk_population",risk_count=1,scope_basis="Fictional full selected risk register"),
                f("security_risk",risk="R1",asset="db1",threat="Unauthorised disclosure",impact="high",likelihood="possible",owner="Fictional risk owner",identified_on="2026-04-01",review_due_on="2026-06-30"),
                f("risk_assessment","2026-06-20T09:00:00+01:00",risk="R1",assessor="Fictional assessor",reviewed_on="2026-06-20",rationale="Fictional scoped harm and likelihood assessment",review_status="confirmed")])
            if focus!="risk_assessment":
                rows.extend([f("risk_decision","2026-06-20T10:00:00+01:00",risk="R1",route="treat",authorised_by="Fictional risk committee",authority_ref="Fictional GOV-1",rationale="Fictional resourced treatment",decided_on="2026-06-20",review_due_on="2026-06-30",review_status="confirmed",action_count=1),
                    f("risk_action","2026-06-21T09:00:00+01:00",risk="R1",action="A1",owner="Fictional platform lead",resource_ref="Fictional BUDGET-1",due_on="2026-06-25",status="completed",completed_on="2026-06-21",evidence_ref="Fictional CHANGE-1"),
                    f("risk_verification","2026-06-21T10:00:00+01:00",risk="R1",action="A1",verifier="Fictional verifier",result="supported",checked_on="2026-06-21",evidence_ref="Fictional CHECK-1"),
                    f("risk_residual","2026-06-21T11:00:00+01:00",risk="R1",rating="medium",decision="accepted",decided_by="Fictional risk committee",authority_ref="Fictional GOV-1",rationale="Fictional human residual decision",decided_on="2026-06-21",review_due_on="2026-06-30")])
        return rows

    def run_packet(self,control="C10",focus=None,rows=None):
        cid=self.new_case(control,focus)
        evidence=self.upload(cid,self.packet(control,focus) if rows is None else rows,name="security.json")
        return cid,evidence,self.assess(cid)

    def check(self,result,kind): return [f["status"] for f in result["findings"] if f["check"]==kind]

    def test_all_four_separate_requirements_have_cited_pending_legal_results(self):
        for control,focus in (("C10","protection_design"),("C10","protection_operation"),("C26","risk_assessment"),("C26","risk_treatment")):
            cid,evidence,result=self.run_packet(control,focus)
            self.assertEqual(self.check(result,"operation"),["evidenced"])
            self.assertIn("legal review pending",result["applicability"])
            self.assertEqual(result["legal_review"],"pending")
            self.assertTrue(all(f["citations"] for f in result["findings"]))
            row=self.new_requirement(cid,privacy_sources.P01+"/page:25")
            self.assertEqual(row["requirement_key"],focus)
            self.assertEqual(self.get(row)["lifecycle"]["status"],"not_assessed")

    def test_policy_or_certificate_alone_does_not_prove_operation(self):
        for control in ("C10","C26"):
            cid=self.new_case(control)
            self.call(f"/assessments/{cid}/evidence?filename=policy.txt",b"Fictional security policy and certificate; no operating records.","POST")
            result=self.assess(cid)
            self.assertEqual(self.check(result,"operation"),["unknown"])
            self.assertTrue(result["missing_evidence"])

    def test_typed_candidates_require_review_and_share_existing_evidence_without_copy(self):
        cid=self.new_case(); evidence=self.upload(cid,self.packet())
        candidates=self.call(f"/assessments/{cid}/facts/candidates")
        self.assertTrue(candidates["facts"])
        self.assertFalse(m.Confirmation.objects.filter(case_id=cid).exists())
        design=self.new_case(focus="protection_design")
        row=self.new_requirement(design,privacy_sources.P01+"/page:25")
        before=m.Evidence.objects.count(); self.link(row,evidence)
        self.assertEqual(m.Evidence.objects.count(),before)
        self.assertEqual(self.check(self.assess(design),"operation"),["evidenced"])
        self.assertFalse(m.Confirmation.objects.filter(case_id=cid).exists())

    def test_missing_and_withdrawn_publication_block_new_execution(self):
        self.call("/assessments",dict(self.scope,control="C10",requirement_key="protection_operation"),"POST",status=400)
        cid=self.new_case(); self.upload(cid,self.packet())
        self.call(f"/library/publications/{self.publication['id']}/withdraw",dict(sha256=self.publication["sha256"],reason="Fictional source withdrawal"),"POST",actor="publisher")
        self.call(f"/assessments/{cid}/evaluate",{},"POST",status=409)

    def test_unknown_scope_and_empty_population_remain_unknown(self):
        for control in ("C10","C26"):
            rows=self.packet(control)[:2]
            rows[0]["processing_role"]="uncertain"
            rows[1]["asset_count" if control=="C10" else "risk_count"]=0
            _,_,result=self.run_packet(control,rows=rows)
            self.assertEqual(self.check(result,"population"),["unknown"])
            self.assertNotEqual(self.check(result,"operation"),["evidenced"])

    def test_disabled_protection_and_orphan_measure_are_not_clean(self):
        rows=self.packet(); next(f for f in rows if f["kind"]=="protection_configuration")["state"]="disabled"
        _,_,result=self.run_packet(rows=rows)
        self.assertIn("observed_gap",self.check(result,"protection_observation"))
        rows=self.packet(); next(f for f in rows if f["kind"]=="protection_test")["measure"]="unreviewed"
        _,_,result=self.run_packet(rows=rows)
        self.assertEqual(self.check(result,"population_reconciliation"),["conflict"])

    def test_equal_time_contradictions_and_test_before_configuration(self):
        rows=self.packet(); extra=copy.deepcopy(next(f for f in rows if f["kind"]=="protection_test")); extra["result"]="gap"; rows.append(extra)
        _,_,result=self.run_packet(rows=rows)
        self.assertIn("conflict",self.check(result,"protection_observation"))
        rows=self.packet()
        for f in rows:
            if f["kind"]=="protection_test": f.update(at="2026-06-20T10:00:00+01:00",checked_on="2026-06-20")
        _,_,result=self.run_packet(rows=rows)
        self.assertEqual(set(self.check(result,"protection_observation")),{"unknown"})

    def test_risk_review_route_verification_and_residual_are_independent(self):
        for kind,field,value,check in (("risk_assessment","review_status","uncertain","risk_assessment"),
            ("risk_decision","route","escalate","risk_decision"),("risk_verification","result","gap","risk_action"),
            ("risk_residual","decision","pending","residual_decision")):
            rows=self.packet("C26"); next(f for f in rows if f["kind"]==kind)[field]=value
            _,_,result=self.run_packet("C26",rows=rows)
            self.assertNotEqual(self.check(result,check),["evidenced"])
            self.assertNotEqual(self.check(result,"operation"),["evidenced"])

    def test_reviewed_acceptance_requires_authority_and_no_hidden_actions(self):
        rows=[f for f in self.packet("C26") if f["kind"] not in {"risk_action","risk_verification"}]
        decision=next(f for f in rows if f["kind"]=="risk_decision"); decision.update(route="accept",action_count=0)
        _,_,result=self.run_packet("C26",rows=rows)
        self.assertEqual(self.check(result,"operation"),["evidenced"])
        decision["authority_ref"]="unknown"
        _,_,result=self.run_packet("C26",rows=rows)
        self.assertEqual(self.check(result,"risk_decision"),["unknown"])

    def test_action_count_orphan_and_overdue_customer_action_are_reported(self):
        rows=self.packet("C26"); next(f for f in rows if f["kind"]=="risk_decision")["action_count"]=2
        _,_,result=self.run_packet("C26",rows=rows)
        self.assertEqual(self.check(result,"risk_decision"),["unknown"])
        rows=self.packet("C26"); next(f for f in rows if f["kind"]=="risk_verification")["action"]="OTHER"
        _,_,result=self.run_packet("C26",rows=rows)
        self.assertEqual(self.check(result,"population_reconciliation"),["conflict"])
        rows=self.packet("C26"); next(f for f in rows if f["kind"]=="risk_action")["due_on"]="2026-06-20"
        _,_,result=self.run_packet("C26",rows=rows)
        self.assertEqual(self.check(result,"action_timing"),["observed_gap"])

    def test_validation_rejects_wrong_focus_counts_enums_and_future_events(self):
        case=dict(self.scope,control="C10",requirement_key="protection_design")
        raw=dict(next(f for f in self.packet() if f["kind"]=="protection_test"),version="v",locator="x")
        with self.assertRaises(ValueError): rules.validate_fact(raw,case,{("v","x")})
        for change in ({"asset_count":True},{"asset_count":-1},{"asset_count":5001}):
            raw=dict(self.packet()[1],version="v",locator="x",**change)
            with self.assertRaises(ValueError): rules.validate_fact(raw,case,{("v","x")})
        raw=dict(next(f for f in self.packet() if f["kind"]=="protection_requirement"),version="v",locator="x",reviewed_on="2026-07-01")
        with self.assertRaises(ValueError): rules.validate_fact(raw,case,{("v","x")})

    def test_csv_counts_and_job_processing_reuse_the_existing_pipeline(self):
        cid=self.new_case(); rows=self.packet(); fields=sorted(set().union(*(r.keys() for r in rows)))
        content=io.StringIO(); writer=csv.DictWriter(content,fields); writer.writeheader(); writer.writerows(rows)
        job=self.call(f"/assessments/{cid}/evidence/jobs?filename=security.csv",content.getvalue().encode(),"POST",status=202)
        self.assertEqual(jobs.perform_one("security-csv",self.workspace.pk),"succeeded")
        self.assertEqual(self.check(self.assess(cid),"operation"),["evidenced"])

    def test_retest_cannot_shrink_scope_change_route_or_backdate_observations(self):
        cid,_,result=self.run_packet()
        baseline=json.loads(m.Run.objects.get(pk=result["run_id"]).snapshot)
        task=SimpleNamespace(gap_snapshot=dict(kind="protection_observation",target=dict(asset="db1",measure="encryption")))
        changed=copy.deepcopy(baseline); changed["facts"]=[f for f in changed["facts"] if f.get("asset")!="db1"]
        self.assertFalse(security_rules.resolution(task,baseline,changed)[0])
        changed=copy.deepcopy(baseline)
        for f in changed["facts"]:
            if f["kind"] in {"protection_configuration","protection_test"} and f["asset"]=="db1": f["at"]="2026-06-20T12:00:00+01:00"
        self.assertFalse(security_rules.resolution(task,baseline,changed)[0])
        cid,_,result=self.run_packet("C26"); baseline=json.loads(m.Run.objects.get(pk=result["run_id"]).snapshot)
        changed=copy.deepcopy(baseline)
        next(f for f in changed["facts"] if f["kind"]=="risk_decision")["route"]="accept"
        self.assertFalse(security_rules.resolution(SimpleNamespace(gap_snapshot=dict(kind="risk_decision",target=dict(risk="R1"))),baseline,changed)[0])

    def test_scoped_grants_citations_and_hashed_audit_pack(self):
        cid,evidence,result=self.run_packet("C26")
        report=self.call("/reports",dict(title="Fictional security risk audit",run_ids=[result["run_id"]]),"POST")
        report=self.call(f"/reports/{report['id']}/review",dict(snapshot_sha256=report["snapshot_sha256"],outcome="approved",reason="Independent fictional release review",acknowledge_limitations=True),"POST",actor="other")
        pack=self.call(f"/reports/{report['id']}/export",{},"POST")
        response=self.call(pack["download_url"].removeprefix("/v1"),binary=True)
        archive=zipfile.ZipFile(io.BytesIO(response.content))
        for item in pack["manifest"]["files"]: self.assertEqual(service.digest(archive.read(item["path"])),item["sha256"])
        grant=self.grant([cid],["assessments.read","evidence.read"])
        self.call(f"/assessments/{cid}/runs/{result['run_id']}/report",actor="partner",grant=grant)
        self.call(f"/assessments/{self.a}/runs",actor="partner",grant=grant,status=404)
        self.assertEqual(result["legal_review"],"pending")

    def test_run_review_requires_independent_named_security_acknowledgement(self):
        cid,_,result=self.run_packet("C26")
        path=f"/assessments/{cid}/runs/{result['run_id']}/review"
        body=dict(outcome="accepted",reason="Fictional reviewed risk decisions")
        self.call(path,body,"POST",actor="other",status=400)
        body["acknowledge_security_review"]=True
        self.call(path,body,"POST",actor="owner",status=403)
        accepted=self.call(path,body,"POST",actor="other")
        self.assertEqual(accepted["legal_review"],"pending")

    def test_actual_remediation_fix_retest_and_independent_close(self):
        rows=self.packet(); next(f for f in rows if f["kind"]=="protection_configuration")["state"]="disabled"
        cid,_,baseline=self.run_packet(rows=rows)
        index=next(i for i,gap in enumerate(baseline["missing_evidence"]) if gap["kind"]=="protection_observation" and gap["target"]["asset"]=="db1")
        task=self.call(f"/assessments/{cid}/runs/{baseline['run_id']}/tasks",dict(owner_user_id=self.contributor.pk,
            due_date=(timezone.localdate()+timedelta(days=2)).isoformat(),gap_indices=[index]),"POST")["tasks"][0]
        fixed=self.new_case(); self.upload(fixed,self.packet(),actor="contributor"); self.assess(fixed)
        task=self.call(f"/tasks/{task['id']}/submissions",dict(base_revision=task["revision"],assessment_id=fixed,
            evidence_versions=[v["id"] for v in self.call(f"/assessments/{fixed}/evidence")],note="Fictional enabled protection and test"),"POST",actor="contributor")
        sid=task["submissions"][-1]["id"]
        task=self.call(f"/tasks/{task['id']}/submissions/{sid}/retest",dict(base_revision=task["revision"]),"POST")
        self.assertTrue(task["submissions"][-1]["retest"]["resolved"])
        review=dict(base_revision=task["revision"],outcome="accept",reason="Independent fictional fix review")
        self.call(f"/tasks/{task['id']}/submissions/{sid}/review",review,"POST",actor="other",status=400)
        review["acknowledge_security_review"]=True
        closed=self.call(f"/tasks/{task['id']}/submissions/{sid}/review",review,"POST",actor="other")
        self.assertEqual(closed["status"],"closed")
        self.assertEqual(self.call(f"/assessments/{cid}/runs/{baseline['run_id']}/report")["findings"],baseline["findings"])

    def test_withdrawal_prevents_accepting_saved_run(self):
        cid,_,result=self.run_packet()
        path=f"/assessments/{cid}/runs/{result['run_id']}/review"
        self.call(f"/library/publications/{self.publication['id']}/withdraw",dict(sha256=self.publication["sha256"],reason="Fictional withdrawal"),"POST",actor="publisher")
        self.call(path,dict(outcome="accepted",reason="Old source not eligible",acknowledge_security_review=True),"POST",actor="other",status=409)

    def test_later_action_deadline_cannot_hide_historical_lateness(self):
        rows=self.packet("C26"); action=next(f for f in rows if f["kind"]=="risk_action"); action["due_on"]="2026-06-20"
        later=copy.deepcopy(action); later.update(at="2026-06-22T09:00:00+01:00",due_on="2026-06-25")
        rows.append(later)
        _,_,result=self.run_packet("C26",rows=rows)
        self.assertEqual(self.check(result,"action_timing"),["observed_gap"])

    def test_human_met_remains_separate_from_pending_legal_applicability(self):
        cid,evidence,result=self.run_packet()
        row=self.new_requirement(cid,privacy_sources.P01+"/page:25")
        row=self.link(row,evidence)
        path=f"/compliance/requirements/{row['id']}/lifecycle"
        req_id=row["id"]
        self.call(path,dict(base_revision=row["revision"],status="evidence_submitted",reason="Fictional evidence progress",
            run_id=None,review_due_on=None,review_basis="",acknowledge_scope=True),"POST",actor="other")
        self.call(f"/assessments/{cid}/runs/{result['run_id']}/review",dict(outcome="accepted",reason="Fictional independent security review",acknowledge_security_review=True),"POST",actor="other")
        row=self.call(f"/compliance/requirements/{req_id}")
        row=self.call(f"/compliance/requirements/{row['id']}/reviews",dict(base_revision=row["revision"],assertion="Supplied scoped configuration and tests support the reviewed measures",outcome="supported",reason="Fictional independent evidence sufficiency review",
            citations=[dict(version=evidence["id"],locator="record:1")],run_id=result["run_id"]),"POST",actor="other")
        row=self.call(path,dict(base_revision=row["revision"],status="met",reason="Named independent scoped progress approval",
            run_id=result["run_id"],review_due_on=(timezone.localdate()+timedelta(days=30)).isoformat(),review_basis="Fictional customer-approved review date",acknowledge_scope=True),"POST",actor="other")
        self.assertEqual(row["status"],"met")
        self.assertEqual(self.call(f"/compliance/requirements/{req_id}")["legal_review"],"pending")

    def test_risk_residual_cannot_predate_same_day_verification(self):
        rows=self.packet("C26")
        next(f for f in rows if f["kind"]=="risk_residual")["at"]="2026-06-21T09:30:00+01:00"
        _,_,result=self.run_packet("C26",rows=rows)
        self.assertEqual(self.check(result,"residual_decision"),["unknown"])


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(SecurityControlTests(name) for name in SecurityControlTests.__dict__ if name.startswith("test_"))
