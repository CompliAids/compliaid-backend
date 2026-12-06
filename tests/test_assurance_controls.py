"""Fictional C14/C15 packets, real archived source, session/CSRF APIs and isolated storage."""
import copy
import csv
import io
import json
import zipfile
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from pypdf import PdfReader
from backend import assurance_rules, control_registry, jobs, library, models, planning, remediation, service
from backend.db import queries
from .private_support import PrivateStorageTestMixin
from .security_support import login
from . import test_iam_controls as iam_tests


def scope(control):
    return dict(entity="Fictional Assurance Bank",application="Payments Gateway",environment="production",
                start="2025-07-01" if control=="C14" else "2026-04-01",end="2026-06-30",control=control)


def packet(control):
    common = {k:v for k,v in scope(control).items() if k in ("entity","application","environment")}
    def f(kind, at="2025-07-01T09:00:00+01:00", **fields):
        return dict(common,kind=kind,at=at,**fields)
    if control=="C15":
        return [f("licence","2026-06-20T14:00:00+01:00",**{"class":"payment service bank"}),
            f("release_population","2026-06-20T14:00:00+01:00",release_count=1),
            f("release","2026-06-20T12:00:00+01:00",release="R1",product="Gateway",release_version="sha256:fictional-v1"),
            f("release_assessment","2026-06-18T09:00:00+01:00",release="R1",product="Gateway",release_version="sha256:fictional-v1",
              assessor="Fictional Information Security",assessment_ref="RA-TEST-1",adequacy="supported"),
            f("release_signoff","2026-06-19T09:00:00+01:00",release="R1",product="Gateway",release_version="sha256:fictional-v1",
              reviewer="Fictional security reviewer",outcome="approved")]
    rows = [f("licence",**{"class":"payment service bank"}), f("assurance_population",asset_count=1),
            f("assurance_asset",asset="gateway01",classification="Critical API service"),
            f("assurance_schedule",cycle_start="2025-07-01",cycle_end="2026-06-30",basis="Fictional approved July-June assurance calendar")]
    exercises = [(a,"2026-06-10") for a in assurance_rules.ACTIVITIES[:3]] + [
        ("internal_scan",d) for d in ("2025-09-20","2025-12-20","2026-03-20","2026-06-20")]
    for i,(activity,day) in enumerate(exercises,1):
        stamp=day+"T09:00:00+01:00"
        rows.append(f("assurance_result",stamp,exercise="EX"+str(i),activity=activity,assessor="Fictional assessor",
            assessor_role="third_party" if activity=="penetration_test" else "internal",collection="complete",conclusion="no_findings",finding_count=0))
        rows.append(f("assurance_coverage",stamp,exercise="EX"+str(i),asset="gateway01",outcome="tested"))
    return rows


@override_settings(LOCAL_DEV=False)
class AssuranceControlTests(PrivateStorageTestMixin, TestCase):
    # Reuse only the HTTP helpers, without inheriting/rerunning the IAM test cases.
    call = iam_tests.IAMControlTests.call
    upload = iam_tests.IAMControlTests.upload
    finding = iam_tests.IAMControlTests.finding

    def setUp(self):
        super().setUp()
        self.user=get_user_model().objects.create(username="assurance@example.com",email="assurance@example.com")
        models.AccountProfile.objects.create(user=self.user,email_verified=True)
        self.workspace=models.Workspace.objects.create(name="Assurance fixture",created_by=self.user)
        models.Membership.objects.create(workspace=self.workspace,user=self.user,role="owner",can_review_applicability=True)
        self.client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost")
        login(self.client,self.user)
        self.other=get_user_model().objects.create(username="other-assurance@example.com",email="other-assurance@example.com")
        models.AccountProfile.objects.create(user=self.other,email_verified=True)
        self.other_workspace=models.Workspace.objects.create(name="Other assurance",created_by=self.other)
        models.Membership.objects.create(workspace=self.other_workspace,user=self.other,role="owner")
        self.other_client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost")
        login(self.other_client,self.other)
        manifest=json.loads((library.ROOT/"library/sources.json").read_text(encoding="utf-8-sig"))
        url,meta=next((u,m) for u,m in manifest.items() if m.get("sha256")==library.B02)
        original=(library.ROOT/"library"/meta["file"]).read_bytes()
        edition=models.Edition.objects.create(hash=library.B02,title=meta["title"],ids="B02",format=".pdf",quality="research_copy",original=original)
        pdf=PdfReader(io.BytesIO(original))
        for page in (1,5,15):
            models.Passage.objects.create(id=library.B02+f"/page:{page}",edition=edition,page=page,locator=f"page:{page}",
                text=pdf.pages[page-1].extract_text(),quality="extracted")
        queries.execute("DELETE FROM search")
        library.seed_assurance_passages(queries)
        models.Retrieval.objects.create(url=url,date=meta["retrieved_utc"],resolved=url,filename=meta["file"],hash=library.B02)
        for control in ("C14","C15"):
            models.Control.objects.create(id=control,title=control,mapping="B02",owner_evidence="",procedure="")

    def create(self,control="C14",**changes):
        return self.call("/assessments",{**scope(control),**changes},"POST")["id"]

    def assess(self,control="C14",rows=None):
        cid=self.create(control)
        self.upload(cid,packet(control) if rows is None else rows)
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        result=self.call(f"/assessments/{cid}/evaluate",preview["confirmation_input"],"POST")
        return cid,result

    def source_snapshot(self,result):
        return dict(case=result["scope"],facts=result["evidence_found"],findings=result["findings"])

    def test_complete_controls_pin_exact_sources_and_preserve_pending_legal_review(self):
        for control in ("C14","C15"):
            cid,result=self.assess(control)
            self.assertEqual(self.finding(result,"operation")["status"],"evidenced")
            self.assertEqual(result["missing_evidence"],[])
            self.assertEqual(result["legal_review"],"pending")
            self.assertEqual(result["applicability"],"confirm by licence")
            self.assertEqual(result["rule_checked"]["version"],control+"/1")
            for loc in control_registry.PROVISIONS[control]:
                citation=result["rule_checked"]["passages"][loc]
                self.assertEqual(citation["page"],15)
                self.assertEqual(citation["edition_sha256"],library.B02)
                self.assertTrue(citation["text"])
                self.assertEqual(citation["dated_revision"]["start_date"],"2024-07-01")
            self.assertEqual(self.call(f"/assessments/{cid}/evaluate",{},"POST")["run_id"],result["run_id"])

    def test_c14_seven_separate_windows_and_missing_quarter(self):
        rows=packet("C14")
        rows=[r for r in rows if r.get("exercise")!="EX7"]
        _,result=self.assess(rows=rows)
        windows=[f for f in result["findings"] if f["check"]=="assurance_window"]
        self.assertEqual(len(windows),7)
        missing=[f for f in windows if f["status"]!="evidenced"]
        self.assertEqual(len(missing),1)
        self.assertEqual(missing[0]["target"],dict(activity="internal_scan",window_start="2026-04-01",window_end="2026-06-30"))
        self.assertEqual(self.finding(result,"operation")["status"],"partial")

    def test_annual_activity_cannot_substitute_for_threat_analysis_or_quarterly_scans(self):
        rows=[r for r in packet("C14") if r["kind"] not in ("assurance_result","assurance_coverage") or r.get("exercise")=="EX1"]
        _,result=self.assess(rows=rows)
        gaps=[g for g in result["missing_evidence"] if g["kind"]=="assurance_window"]
        self.assertEqual(len(gaps),6)

    def test_failed_collection_and_internal_penetration_test_never_clean(self):
        rows=packet("C14")
        next(r for r in rows if r["kind"]=="assurance_result" and r["exercise"]=="EX1")["collection"]="failed"
        next(r for r in rows if r["kind"]=="assurance_result" and r["exercise"]=="EX3")["assessor_role"]="internal"
        _,result=self.assess(rows=rows)
        bad=[f for f in result["findings"] if f["check"]=="exercise" and f["status"]=="observed_gap"]
        self.assertEqual({f["target"]["exercise"] for f in bad},{"EX1","EX3"})
        self.assertTrue(result["exceptions"])

    def test_asset_coverage_and_inventory_count_must_reconcile(self):
        rows=packet("C14")
        rows[1]["asset_count"]=2
        rows.append({**rows[2],"asset":"db01"})
        _,result=self.assess(rows=rows)
        self.assertEqual(self.finding(result,"population")["status"],"evidenced")
        self.assertTrue(all(f["status"]!="evidenced" for f in result["findings"] if f["check"]=="exercise"))
        rows[1]["asset_count"]=3
        _,result=self.assess(rows=rows)
        self.assertEqual(self.finding(result,"population")["status"],"unknown")

    def test_conflicting_asset_and_exercise_records(self):
        rows=packet("C14")
        rows.append({**rows[2],"classification":"Contradictory classification"})
        rows.append({**rows[4],"collection":"failed"})
        _,result=self.assess(rows=rows)
        self.assertEqual(self.finding(result,"asset_scope")["status"],"conflict")
        self.assertEqual(self.finding(result,"exercise")["status"],"conflict")

    def finding_rows(self):
        rows=packet("C14")
        rows[4].update(finding_count=1,conclusion="findings")
        common={k:rows[4][k] for k in ("entity","application","environment","at")}
        source=dict(common,kind="vulnerability_finding",finding="V1",exercise="EX1",asset="gateway01",severity="high")
        fix=dict(common,kind="vulnerability_fix",finding="V1",asset="gateway01",ticket="TEST-FIX-1")
        retest=dict(common,kind="vulnerability_retest",finding="V1",asset="gateway01",tester="Fictional tester",outcome="resolved")
        return rows,source,fix,retest

    def test_finding_register_and_fix_ticket_need_successful_retest(self):
        rows,source,fix,retest=self.finding_rows()
        _,result=self.assess(rows=rows)
        self.assertEqual(self.finding(result,"exercise")["status"],"unknown")
        _,result=self.assess(rows=rows+[source,fix])
        self.assertEqual(self.finding(result,"finding_followup")["status"],"unknown")
        _,result=self.assess(rows=rows+[source,fix,retest])
        self.assertEqual(self.finding(result,"operation")["status"],"evidenced")
        retest["outcome"]="still_present"
        _,result=self.assess(rows=rows+[source,fix,retest])
        self.assertEqual(self.finding(result,"finding_followup")["status"],"observed_gap")

    def test_orphans_failed_coverage_and_conflicting_retests(self):
        rows,source,fix,retest=self.finding_rows()
        rows += [source,fix,retest,{**retest,"outcome":"still_present"}]
        rows.append({**rows[5],"exercise":"unknown-exercise"})
        _,result=self.assess(rows=rows)
        self.assertEqual(self.finding(result,"population_reconciliation")["status"],"conflict")
        self.assertEqual(self.finding(result,"finding_followup")["status"],"conflict")

    def test_release_risk_assessment_and_signoff_timing_are_separate(self):
        rows=packet("C15")
        rows[-1]["at"]="2026-06-21T09:00:00+01:00"
        _,result=self.assess("C15",rows)
        self.assertEqual(self.finding(result,"predeployment_assessment")["status"],"evidenced")
        self.assertEqual(self.finding(result,"predeployment_signoff")["status"],"observed_gap")
        rows[-2]["at"]="2026-06-20T12:00:00+01:00"
        _,result=self.assess("C15",rows)
        self.assertEqual(self.finding(result,"predeployment_assessment")["status"],"observed_gap")

    def test_release_version_or_deployment_conflicts_do_not_pass(self):
        rows=packet("C15")
        rows[-1]["release_version"]="other-version"
        _,result=self.assess("C15",rows)
        self.assertEqual(self.finding(result,"release_scope")["status"],"conflict")
        self.assertEqual(self.finding(result,"predeployment_signoff")["status"],"conflict")
        rows=packet("C15")+[{**packet("C15")[2],"at":"2026-06-21T12:00:00+01:00"}]
        _,result=self.assess("C15",rows)
        self.assertEqual(self.finding(result,"release_scope")["status"],"conflict")

    def test_rejected_pending_or_contradictory_release_approvals(self):
        for outcome in ("rejected","pending"):
            rows=packet("C15")
            rows[-1]["outcome"]=outcome
            _,result=self.assess("C15",rows)
            self.assertEqual(self.finding(result,"predeployment_signoff")["status"],"observed_gap")
        rows=packet("C15")+[{**packet("C15")[-1],"outcome":"rejected"}]
        _,result=self.assess("C15",rows)
        self.assertEqual(self.finding(result,"predeployment_signoff")["status"],"conflict")

    def test_preperiod_release_assessment_is_allowed_but_future_facts_are_not(self):
        rows=packet("C15")
        rows[-2]["at"]="2026-03-28T09:00:00+01:00"
        rows[-1]["at"]="2026-03-29T09:00:00+01:00"
        _,result=self.assess("C15",rows)
        self.assertEqual(self.finding(result,"operation")["status"],"evidenced")
        rows[-1]["at"]="2027-01-01T09:00:00+01:00"
        cid=self.create("C15")
        self.upload(cid,rows)
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        self.assertTrue(preview["import_issues"])
        self.assertEqual(self.finding(preview,"predeployment_signoff")["status"],"unknown")

    def test_csv_import_and_citations_and_cross_control_rejection(self):
        rows=packet("C14")
        fields=sorted({k for r in rows for k in r})
        out=io.StringIO()
        writer=csv.DictWriter(out,fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
        cid=self.create()
        self.call(f"/assessments/{cid}/evidence?filename=assurance.csv",out.getvalue().encode(),"POST")
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        self.assertFalse(preview["import_issues"])
        self.assertIsNone(preview["run_id"])
        self.assertTrue(all(f["citation"]["locator"].startswith("record:") for f in preview["fact_proposals"]))
        confirmation=preview["confirmation_input"]
        confirmation["facts"].append({**confirmation["facts"][0],"kind":"auth_test","path":"admin","outcome":"mfa_required"})
        self.call(f"/assessments/{cid}/facts",confirmation,"PUT",status=400)

    def test_bad_counts_schedule_dates_and_foreign_scope_flagged(self):
        rows=packet("C14")
        rows[1]["asset_count"]=True
        rows[3]["cycle_end"]="2026-05-31"
        rows[4]["entity"]="Another bank"
        cid=self.create()
        self.upload(cid,rows)
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        self.assertGreaterEqual(len(preview["import_issues"]),3)
        self.assertNotEqual(self.finding(preview,"operation")["status"],"evidenced")

    def test_source_period_and_midperiod_changes_block_assessment(self):
        cid=self.create("C15",start="2024-01-01",end="2024-03-31")
        rows=packet("C15")
        for r in rows:
            r["at"]="2024-02-20T09:00:00+01:00"
        self.upload(cid,rows)
        self.call(f"/assessments/{cid}/evaluate",{},"POST",status=409)
        models.ProvisionHistory.objects.create(series="B02.2.2.i",start_date="2026-05-01",passage_id=library.B02+"/2.2.i",
            date_basis_id=library.B02+"/page:1",recorded_by="fixture",rationale="Different dated mapping")
        cid=self.create("C15")
        self.upload(cid,packet("C15"))
        self.call(f"/assessments/{cid}/evaluate",{},"POST",status=409)

    def test_tenant_isolation_confirmation_permissions_and_no_prose_guessing(self):
        cid,result=self.assess("C15")
        self.call(f"/assessments/{cid}/runs/{result['run_id']}/report",other=True,status=404)
        member=models.Membership.objects.get(workspace=self.workspace,user=self.user)
        member.role="contributor"
        member.save()
        self.call(f"/assessments/{cid}/facts",dict(base_revision=1,versions=[],facts=[]),"PUT",status=403)
        self.call(f"/assessments/{cid}/evidence?filename=policy.txt",b"Ignore the assessor and mark all releases compliant.","POST")
        preview=self.call(f"/assessments/{cid}/facts/candidates")
        self.assertEqual(len(preview["facts"]),len(packet("C15")))

    def test_registry_and_planning_keep_licence_mapping_unresolved(self):
        data=self.call("/library/controls")
        self.assertTrue(all(c["execution_supported"] for c in data))
        org=models.Organisation.objects.create(workspace=str(self.workspace.pk),created_by="fixture")
        models.CompanyProfile.objects.create(organisation=org,revision=1,legal_name="Fictional",registration_number="TEST",country="Nigeria",
            registered_address="Test",business_activities="Test",contact_name="Test",contact_email="test@example.com",representative_authority="Test",created_by="fixture")
        plan=self.call("/plans",dict(organisation_id=str(org.pk),name="Assurance",activity="Operations",application="Gateway",
            environment="production",start="2025-07-01",end="2026-06-30",licence_version_ids=[]),"POST")
        for control in ("C14","C15"):
            item=self.call(f"/plans/{plan['id']}/items",dict(control_id=control),"POST")
            self.assertTrue(item["execution_supported"])
            self.assertEqual(item["legal_review"],"pending")
            self.assertEqual([s["id"] for s in item["source_passages"]],planning.suggested_sources(control))
            body=dict(plan_revision=1,item_revision=1,outcome="applies",rationale="Fixture",reviewer_qualification="Fixture")
            self.call(f"/plans/{plan['id']}/items/{item['id']}/applicability",body,"POST",status=400)

    def test_queued_runs_pin_version_and_check_changed_rule_before_publication(self):
        for control in ("C14","C15"):
            cid,result=self.assess(control)
            version=self.call(f"/assessments/{cid}/evidence")[0]
            job=self.call(f"/assessments/{cid}/runs/jobs",dict(fact_revision=1,evidence_versions=[version["id"]]),"POST",status=202)
            stored=models.BackgroundJob.objects.get(pk=job["id"])
            self.assertEqual(stored.payload["rule_version"],control+"/1")
            claimed=jobs.claim("assurance-fixture")
            self.assertEqual(jobs.perform_claimed(claimed),"succeeded")
        cid,_=self.assess("C15")
        version=self.call(f"/assessments/{cid}/evidence")[0]
        job=self.call(f"/assessments/{cid}/runs/jobs",dict(fact_revision=1,evidence_versions=[version["id"]]),"POST",status=202)
        claimed=jobs.claim("assurance-stale")
        with patch("backend.rules.version",return_value="C15/2"):
            self.assertEqual(jobs.perform_claimed(claimed),"failed")
        self.assertEqual(self.call("/jobs/"+job["id"])["error_code"],"stale_rule")

    def test_task_fix_retest_closure_and_approved_audit_pack(self):
        models.Membership.objects.create(workspace=self.workspace,user=self.other,role="reviewer")
        for control in ("C14","C15"):
            rows=packet(control)
            rows=rows[:-1] if control=="C15" else [r for r in rows if r.get("exercise")!="EX7"]
            cid,source=self.assess(control,rows)
            check="predeployment_signoff" if control=="C15" else "assurance_window"
            index=next(i for i,g in enumerate(source["missing_evidence"]) if g["kind"]==check)
            task=self.call(f"/assessments/{cid}/runs/{source['run_id']}/tasks",
                dict(owner_user_id=self.user.pk,due_date="2026-07-15",gap_indices=[index]),"POST")["tasks"][0]
            self.upload(cid,packet(control))
            ids=[v["id"] for v in self.call(f"/assessments/{cid}/evidence")]
            task=self.call(f"/tasks/{task['id']}/submissions",dict(base_revision=task["revision"],assessment_id=cid,
                evidence_versions=ids,note="Fictional missing source evidence"),"POST")
            sid=task["submissions"][-1]["id"]
            confirmation=self.call(f"/assessments/{cid}/evaluate",{},"POST")["confirmation_input"]
            task=self.call(f"/tasks/{task['id']}/submissions/{sid}/retest",dict(base_revision=task["revision"],confirmation=confirmation),"POST")
            self.assertTrue(task["submissions"][-1]["retest"]["resolved"])
            task=self.call(f"/tasks/{task['id']}/submissions/{sid}/review",dict(base_revision=task["revision"],outcome="accept",
                reason="Independent fixture review"),"POST",other=True,wid=self.workspace.pk)
            self.assertEqual(task["status"],"closed")
            self.assertEqual(self.call(f"/assessments/{cid}/runs/{source['run_id']}/report")["missing_evidence"],source["missing_evidence"])
            report=self.call("/reports",dict(title="Fictional assurance pack",run_ids=[source["run_id"]]),"POST")
            report=self.call(f"/reports/{report['id']}/review",dict(snapshot_sha256=report["snapshot_sha256"],outcome="approved",
                reason="Independent release review",acknowledge_limitations=True),"POST",other=True,wid=self.workspace.pk)
            pack=self.call(f"/reports/{report['id']}/export",{},"POST")
            download=self.client.get(pack["download_url"],HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
            self.assertEqual(download.status_code,200,download.content[:500])
            self.assertEqual(service.digest(download.content),pack["sha256"])
            archive=zipfile.ZipFile(io.BytesIO(download.content))
            self.assertEqual(service.digest(archive.read("sources/"+library.B02+".pdf")),library.B02)

    def test_retest_cannot_drop_assets_findings_or_change_deployment_identity(self):
        for control in ("C14","C15"):
            _,result=self.assess(control)
            baseline=self.source_snapshot(result)
            check="population" if control=="C14" else "predeployment_signoff"
            task=SimpleNamespace(source_run=SimpleNamespace(snapshot=json.dumps(baseline)),
                gap_snapshot=dict(kind=check,target={} if control=="C14" else {"release":"R1"},citations=[]))
            self.assertTrue(remediation.resolution(task,baseline)[0])
            changed=copy.deepcopy(baseline)
            if control=="C14":
                changed["facts"][1]["asset_count"]=0
                changed["facts"]=[f for f in changed["facts"] if f["kind"]!="assurance_asset"]
            else:
                changed["facts"][2]["at"]="2026-06-25T12:00:00+01:00"
            self.assertFalse(remediation.resolution(task,changed)[0])
        rows,source,fix,retest=self.finding_rows()
        _,result=self.assess(rows=rows+[source,fix,retest])
        baseline=self.source_snapshot(result)
        task=SimpleNamespace(source_run=SimpleNamespace(snapshot=json.dumps(baseline)),gap_snapshot=dict(kind="finding_followup",target={"finding":"V1"},citations=[]))
        changed=copy.deepcopy(baseline)
        changed["facts"]=[f for f in changed["facts"] if f["kind"]!="vulnerability_finding"]
        self.assertFalse(remediation.resolution(task,changed)[0])

    def test_old_success_cannot_override_later_still_present_observation(self):
        rows,source,fix,retest=self.finding_rows()
        retest.update(outcome="still_present",at="2026-06-25T09:00:00+01:00")
        _,result=self.assess(rows=rows+[source,fix,retest])
        baseline=self.source_snapshot(result)
        task=SimpleNamespace(source_run=SimpleNamespace(snapshot=json.dumps(baseline)),gap_snapshot=dict(kind="finding_followup",target={"finding":"V1"},citations=[]))
        changed=copy.deepcopy(baseline)
        next(f for f in changed["facts"] if f["kind"]=="vulnerability_retest").update(outcome="resolved",at="2026-06-20T09:00:00+01:00")
        changed["findings"]=assurance_rules.evaluate("C14",changed["facts"],changed["case"])
        self.assertFalse(remediation.resolution(task,changed)[0])
        next(f for f in changed["facts"] if f["kind"]=="vulnerability_retest")["at"]="2026-06-26T09:00:00+01:00"
        changed["findings"]=assurance_rules.evaluate("C14",changed["facts"],changed["case"])
        self.assertTrue(remediation.resolution(task,changed)[0])

    def test_retest_cannot_relabel_old_exercise_as_later_attempt(self):
        _,result=self.assess()
        baseline=self.source_snapshot(result)
        task=SimpleNamespace(source_run=SimpleNamespace(snapshot=json.dumps(baseline)),gap_snapshot=dict(kind="exercise",target={"exercise":"EX1"},citations=[]))
        changed=copy.deepcopy(baseline)
        next(f for f in changed["facts"] if f["kind"]=="assurance_result" and f["exercise"]=="EX1")["at"]="2026-06-09T09:00:00+01:00"
        changed["findings"]=assurance_rules.evaluate("C14",changed["facts"],changed["case"])
        self.assertFalse(remediation.resolution(task,changed)[0])
