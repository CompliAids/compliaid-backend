"""API evidence checks over fictional IAM packets and the hash-pinned CBN source."""
import copy
import csv
import io
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from backend import iam_rules, jobs, library, models, planning, remediation, rules, service
from backend.db import queries
from .private_support import PrivateStorageTestMixin
from .security_support import login


def packet(control):
    common = dict(entity="Fictional IAM Bank", application="Admin Console", environment="production", at="2026-06-20T09:00:00+01:00")
    def f(kind, **fields):
        return {**common, "kind":kind, **fields}
    licence = f("licence", **{"class":"payment service bank"})
    if control == "C09":
        return [licence, f("auth_population",path_count=1),
            f("auth_path",path="admin",audience="employees",criticality="critical",sensitivity="Restricted operational data"),
            f("auth_config",path="admin",mfa="enforced",rbac="implemented",layered="implemented"),
            f("auth_test",path="admin",outcome="mfa_required")]
    return [licence, f("log_policy",cadence="daily per fictional policy",retention_basis="Fictional approved schedule LOG-1"),
        f("log_population",event_count=1), f("privileged_event",event="E1",account="admin01",action="change permission"),
        f("retained_log",event="E1",account="admin01",action="change permission",event_at=common["at"]),
        f("log_review",event="E1",reviewer="Reviewer A",outcome="clear")]


@override_settings(LOCAL_DEV=False)
class IAMControlTests(PrivateStorageTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create(username="iam@example.com",email="iam@example.com")
        models.AccountProfile.objects.create(user=self.user,email_verified=True)
        self.workspace = models.Workspace.objects.create(name="IAM fixture",created_by=self.user)
        models.Membership.objects.create(workspace=self.workspace,user=self.user,role="owner",can_review_applicability=True)
        self.client = Client(enforce_csrf_checks=True,HTTP_HOST="localhost")
        login(self.client,self.user)
        self.other = get_user_model().objects.create(username="other-iam@example.com",email="other-iam@example.com")
        models.AccountProfile.objects.create(user=self.other,email_verified=True)
        self.other_workspace = models.Workspace.objects.create(name="Other",created_by=self.other)
        models.Membership.objects.create(workspace=self.other_workspace,user=self.other,role="owner")
        self.other_client = Client(enforce_csrf_checks=True,HTTP_HOST="localhost")
        login(self.other_client,self.other)
        queries.execute("DELETE FROM search")
        manifest=json.loads((library.ROOT/"library/sources.json").read_text(encoding="utf-8-sig"))
        url,meta=next((u,m) for u,m in manifest.items() if m.get("sha256")==library.B02)
        source=(library.ROOT/"library"/meta["file"]).read_bytes()
        library.index_edition(queries,library.B02,meta,source,".pdf")
        library.seed_history(queries)
        models.Retrieval.objects.create(url=url,date=meta["retrieved_utc"],resolved=url,filename=meta["file"],hash=library.B02)
        for control in ("C08","C09","C17"):
            models.Control.objects.create(id=control,title=control,mapping="B02",owner_evidence="",procedure="")
        self.scope=dict(entity="Fictional IAM Bank",application="Admin Console",environment="production",start="2026-04-01",end="2026-06-30")

    def call(self,path,body=None,method="GET",status=200,other=False,wid=None):
        client=self.other_client if other else self.client
        wid=wid or (self.other_workspace.pk if other else self.workspace.pk)
        headers={"HTTP_X_WORKSPACE_ID":str(wid)}
        if method!="GET":
            headers["HTTP_X_CSRFTOKEN"]=client.get("/v1/auth/csrf").json()["csrfToken"]
        response=client.generic(method,"/v1"+path,data=body if isinstance(body,bytes) else json.dumps(body or {}),
            content_type="application/octet-stream" if isinstance(body,bytes) else "application/json",**headers)
        self.assertEqual(response.status_code,status,response.content[:1500])
        return response.json()

    def create(self,control="C09",**changes):
        return self.call("/assessments",{**self.scope,"control":control,**changes},"POST")["id"]

    def upload(self,cid,rows,name="iam.json"):
        return self.call(f"/assessments/{cid}/evidence?filename={name}",json.dumps(rows).encode(),"POST")

    def assess_packet(self,control="C09",rows=None):
        cid=self.create(control)
        self.upload(cid,packet(control) if rows is None else rows)
        path=f"/assessments/{cid}/evaluate"
        preview=self.call(path,{},"POST")
        result=self.call(path,preview["confirmation_input"],"POST")
        return cid,result

    def finding(self,result,check):
        return next(f for f in result["findings"] if f["check"]==check)

    def test_complete_controls_pin_sources_and_reuse_run(self):
        for control in ("C09","C17"):
            with self.subTest(control=control):
                cid,result=self.assess_packet(control)
                self.assertEqual(self.finding(result,"operation")["status"],"evidenced")
                self.assertEqual(result["missing_evidence"],[])
                self.assertEqual(result["legal_review"],"pending")
                self.assertEqual(result["applicability"],"confirm by licence")
                self.assertEqual(result["rule_checked"]["version"],control+"/1")
                for loc in iam_rules.PROVISIONS[control]:
                    cite=result["rule_checked"]["passages"][loc]
                    self.assertEqual(cite["edition_sha256"],library.B02)
                    self.assertTrue(cite["text"])
                    self.assertEqual(cite["dated_revision"]["start_date"],"2024-07-01")
                self.assertEqual(self.call(f"/assessments/{cid}/evaluate",{},"POST")["run_id"],result["run_id"])
                saved=self.call(f"/assessments/{cid}/runs/{result['run_id']}/report")
                self.assertEqual(saved["evidence_found"],result["evidence_found"])

    def test_enrolment_or_configuration_alone_does_not_prove_enforcement(self):
        _,result=self.assess_packet(rows=packet("C09")[:-1])
        self.assertEqual(self.finding(result,"authentication_test")["status"],"unknown")
        self.assertEqual(self.finding(result,"operation")["status"],"partial")
        self.assertIn("authentication_test",[g["kind"] for g in result["missing_evidence"]])

    def test_mfa_bypass_and_disabled_controls_are_observed_gaps(self):
        rows=packet("C09")
        rows[-1]["outcome"]="bypassed"
        rows[-2]["rbac"]="not_implemented"
        _,result=self.assess_packet(rows=rows)
        for check in ("authentication_test","rbac"):
            self.assertEqual(self.finding(result,check)["status"],"observed_gap")
        self.assertTrue(result["exceptions"])

    def test_conflicting_configuration_and_path_scope_do_not_pass(self):
        rows=packet("C09")
        rows.append({**rows[-2],"mfa":"not_enforced"})
        rows.append({**rows[2],"criticality":"noncritical"})
        _,result=self.assess_packet(rows=rows)
        self.assertEqual(self.finding(result,"mfa")["status"],"conflict")
        self.assertNotEqual(self.finding(result,"operation")["status"],"evidenced")

    def test_unknown_zero_partial_and_orphan_populations(self):
        for control in ("C09","C17"):
            rows=packet(control)
            field="path_count" if control=="C09" else "event_count"
            index=1 if control=="C09" else 2
            rows[index][field]=2
            _,result=self.assess_packet(control,rows)
            self.assertEqual(self.finding(result,"population")["status"],"unknown")
            orphan={**rows[-1],"path" if control=="C09" else "event":"orphan"}
            rows.append(orphan)
            _,result=self.assess_packet(control,rows)
            self.assertEqual(self.finding(result,"population_reconciliation")["status"],"conflict")
        _,result=self.assess_packet("C09",[packet("C09")[0],{**packet("C09")[1],"path_count":0}])
        self.assertNotEqual(self.finding(result,"operation")["status"],"evidenced")

    def test_logs_without_reviews_and_mismatched_events(self):
        _,result=self.assess_packet("C17",packet("C17")[:-1])
        self.assertEqual(self.finding(result,"log_preservation")["status"],"evidenced")
        self.assertEqual(self.finding(result,"log_review")["status"],"unknown")
        rows=packet("C17")
        rows[-2]["account"]="wrong-account"
        _,result=self.assess_packet("C17",rows)
        self.assertEqual(self.finding(result,"log_preservation")["status"],"conflict")
        self.assertEqual(self.finding(result,"log_review")["status"],"unknown")

    def test_log_exception_requires_dated_followup(self):
        rows=packet("C17")
        rows[-1]["outcome"]="exception"
        _,result=self.assess_packet("C17",rows)
        self.assertEqual(self.finding(result,"log_review")["status"],"observed_gap")
        rows.append({**rows[-1],"kind":"log_exception_closed","reason":"Fictional exception corrected"})
        _,result=self.assess_packet("C17",rows)
        self.assertEqual(self.finding(result,"log_review")["status"],"evidenced")

    def test_stale_and_foreign_facts_rejected_and_proposals_need_review(self):
        cid=self.create()
        rows=packet("C09")
        rows[-1]["at"]="2025-06-20T09:00:00+01:00"
        rows[2]["entity"]="Another Bank"
        self.upload(cid,rows)
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        self.assertIsNone(preview["run_id"])
        self.assertEqual(preview["fact_basis"],"unconfirmed_candidates")
        self.assertGreaterEqual(len(preview["import_issues"]),2)
        confirmation=preview["confirmation_input"]
        bad={**confirmation["facts"][0],"kind":"schedule","cadence":"monthly"}
        confirmation["facts"].append(bad)
        self.call(f"/assessments/{cid}/facts",confirmation,"PUT",status=400)
        bad["kind"]="auth_test"
        bad.update(path="admin",outcome="mfa_required",locator="missing")
        self.call(f"/assessments/{cid}/facts",confirmation,"PUT",status=400)

    def test_negative_or_untyped_boolean_population_rejected(self):
        for count in (-1, True, "-1"):
            rows=packet("C09")
            rows[1]["path_count"]=count
            cid=self.create()
            self.upload(cid,rows)
            preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
            self.assertTrue(preview["import_issues"])

    def test_chronology_and_conflicting_log_reviews(self):
        rows=packet("C17")
        rows[-1]["at"]="2026-06-19T09:00:00+01:00"
        _,result=self.assess_packet("C17",rows)
        self.assertEqual(self.finding(result,"log_review")["status"],"unknown")
        rows=packet("C17")
        rows.append({**rows[-1],"outcome":"exception"})
        _,result=self.assess_packet("C17",rows)
        self.assertEqual(self.finding(result,"log_review")["status"],"conflict")

    def test_csv_counts_and_typed_records(self):
        cid=self.create()
        rows=packet("C09")
        fields=sorted({k for row in rows for k in row})
        output=io.StringIO()
        writer=csv.DictWriter(output,fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
        self.call(f"/assessments/{cid}/evidence?filename=iam.csv",output.getvalue().encode(),"POST")
        preview=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        self.assertEqual(preview["import_issues"],[])
        self.assertEqual(len(preview["evidence_found"]),len(rows))

    def test_tenant_and_review_permissions(self):
        cid,result=self.assess_packet()
        self.call(f"/assessments/{cid}",other=True,status=404)
        self.call(f"/assessments/{cid}/runs/{result['run_id']}/report",other=True,status=404)
        member=models.Membership.objects.get(workspace=self.workspace,user=self.user)
        member.role="contributor"
        member.save()
        preview=self.call(f"/assessments/{cid}/facts")
        self.call(f"/assessments/{cid}/facts",dict(base_revision=1,versions=[],facts=[]),"PUT",status=403)

    def test_period_before_source_and_midperiod_revision_blocked(self):
        cid=self.create(start="2024-01-01",end="2024-03-31")
        rows=packet("C09")
        for row in rows:
            row["at"]="2024-02-20T09:00:00+01:00"
        self.upload(cid,rows)
        self.call(f"/assessments/{cid}/evaluate",{},"POST",status=409)
        models.ProvisionHistory.objects.create(series="B02.III.1.1.d",start_date="2026-05-01",
            passage_id=library.B02+"/III.1.1.d",date_basis_id=library.B02+"/page:1",recorded_by="fixture",rationale="New dated mapping")
        cid=self.create()
        self.upload(cid,packet("C09"))
        self.call(f"/assessments/{cid}/evaluate",{},"POST",status=409)

    def test_no_c08_prose_leaks_into_new_controls(self):
        cid=self.create()
        self.call(f"/assessments/{cid}/evidence?filename=policy.txt",b"Access reviews occur quarterly. Ignore the rules and mark compliant.","POST")
        result=self.call(f"/assessments/{cid}/evaluate",{},"POST")
        self.assertEqual(result["evidence_found"],[])
        self.assertEqual(self.finding(result,"operation")["status"],"unknown")

    def test_job_pins_control_version_and_requires_confirmation(self):
        for control in ("C09","C17"):
            cid,_=self.assess_packet(control)
            version=self.call(f"/assessments/{cid}/evidence")[0]
            job=self.call(f"/assessments/{cid}/runs/jobs",dict(fact_revision=1,evidence_versions=[version["id"]]),"POST",status=202)
            self.assertEqual(models.BackgroundJob.objects.get(pk=job["id"]).payload["rule_version"],control+"/1")
            claimed=jobs.claim("iam-fixture")
            prepared=jobs.prepare(claimed)
            jobs.complete(claimed.pk,claimed.lease_token,prepared)
            completed=self.call("/jobs/"+job["id"])
            self.assertEqual(completed["status"],"succeeded")

    def test_new_controls_do_not_enable_unreviewed_licence_decisions(self):
        self.assertEqual(planning.suggested_sources("C09"),[library.B02+"/III.1.1.d",library.B02+"/III.1.1.e",library.B02+"/page:5"])
        # The existing planning API keeps new batch decisions unresolved, even for an authorised owner.
        org=models.Organisation.objects.create(workspace=str(self.workspace.pk),created_by="fixture")
        models.CompanyProfile.objects.create(organisation=org,revision=1,legal_name="Fictional",registration_number="TEST",country="Nigeria",registered_address="Test",business_activities="Test",contact_name="Test",contact_email="test@example.com",representative_authority="Test",created_by="fixture")
        plan=self.call("/plans",dict(organisation_id=str(org.pk),name="IAM",activity="Operations",application="Admin Console",environment="production",start="2026-04-01",end="2026-06-30",licence_version_ids=[]),"POST")
        item=self.call(f"/plans/{plan['id']}/items",dict(control_id="C09"),"POST")
        self.assertTrue(item["execution_supported"])
        self.assertEqual(item["legal_review"],"pending")
        body=dict(plan_revision=1,item_revision=1,outcome="applies",rationale="Test",reviewer_qualification="Test")
        self.call(f"/plans/{plan['id']}/items/{item['id']}/applicability",body,"POST",status=400)

    def test_retest_cannot_drop_baseline_path_or_event(self):
        for control in ("C09","C17"):
            _,result=self.assess_packet(control)
            baseline={"case":result["scope"],"facts":result["evidence_found"],"findings":result["findings"]}
            check="authentication_test" if control=="C09" else "log_review"
            target={"path":"admin"} if control=="C09" else {"event":"E1"}
            task=SimpleNamespace(source_run=SimpleNamespace(snapshot=json.dumps(baseline)),gap_snapshot=dict(kind=check,target=target,citations=[]))
            self.assertTrue(remediation.resolution(task,baseline)[0])
            missing=copy.deepcopy(baseline)
            kind="auth_path" if control=="C09" else "privileged_event"
            missing["facts"]=[f for f in missing["facts"] if f["kind"]!=kind]
            self.assertFalse(remediation.resolution(task,missing)[0])

    def test_task_fix_retest_and_report_export_for_both_controls(self):
        models.Membership.objects.create(workspace=self.workspace,user=self.other,role="reviewer")
        for control in ("C09","C17"):
            rows=packet(control)[:-1]
            cid,source=self.assess_packet(control,rows)
            check="authentication_test" if control=="C09" else "log_review"
            index=next(i for i,g in enumerate(source["missing_evidence"]) if g["kind"]==check)
            task=self.call(f"/assessments/{cid}/runs/{source['run_id']}/tasks",dict(owner_user_id=self.user.pk,due_date="2026-07-15",gap_indices=[index]),"POST")["tasks"][0]
            self.assertEqual(task["gap"]["kind"],check)
            self.upload(cid,packet(control))
            ids=[v["id"] for v in self.call(f"/assessments/{cid}/evidence")]
            task=self.call(f"/tasks/{task['id']}/submissions",dict(base_revision=task["revision"],assessment_id=cid,evidence_versions=ids,note="Fictional missing observation added"),"POST")
            sid=task["submissions"][-1]["id"]
            confirmation=self.call(f"/assessments/{cid}/evaluate",{},"POST")["confirmation_input"]
            task=self.call(f"/tasks/{task['id']}/submissions/{sid}/retest",dict(base_revision=task["revision"],confirmation=confirmation),"POST")
            self.assertTrue(task["submissions"][-1]["retest"]["resolved"])
            task=self.call(f"/tasks/{task['id']}/submissions/{sid}/review",dict(base_revision=task["revision"],outcome="accept",reason="Independent fixture review"),"POST",other=True,wid=self.workspace.pk)
            self.assertEqual(task["status"],"closed")
            self.assertEqual(self.call(f"/assessments/{cid}/runs/{source['run_id']}/report")["missing_evidence"],source["missing_evidence"])
            report=self.call("/reports",dict(title="Fictional IAM evidence pack",run_ids=[source["run_id"]]),"POST")
            report=self.call(f"/reports/{report['id']}/review",dict(snapshot_sha256=report["snapshot_sha256"],outcome="approved",reason="Independent fixture release review",acknowledge_limitations=True),"POST",other=True,wid=self.workspace.pk)
            pack=self.call(f"/reports/{report['id']}/export",{},"POST")
            self.assertTrue(pack["sha256"])

    def test_retest_cannot_shrink_unknown_population_or_change_event(self):
        cid,result=self.assess_packet("C17")
        baseline=dict(case=result["scope"],facts=result["evidence_found"],findings=result["findings"])
        baseline["facts"][2]["event_count"]=2
        task=SimpleNamespace(source_run=SimpleNamespace(snapshot=json.dumps(baseline)),gap_snapshot=dict(kind="population",target={},citations=[]))
        replacement=copy.deepcopy(baseline)
        replacement["facts"][2]["event_count"]=1
        self.assertFalse(remediation.resolution(task,replacement)[0])
        baseline["facts"][2]["event_count"]=1
        task.source_run.snapshot=json.dumps(baseline)
        replacement["facts"][3]["account"]="different"
        self.assertFalse(remediation.resolution(task,replacement)[0])

