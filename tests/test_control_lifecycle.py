"""API-only lifecycle decisions with isolated fictional evidence and named humans."""
import json
import unittest
from datetime import timedelta
from unittest.mock import patch
from django.utils import timezone
from backend import models, service, offboarding, private_storage
from . import test_shared_compliance as fixtures


class ControlLifecycleTests(fixtures.SharedComplianceTests):
    def lifecycle(self,row=None,**kwargs):
        row=row or self.rb
        return self.call(f"/compliance/requirements/{row['id']}/lifecycle",**kwargs)

    def transition(self,status,row=None,actor="other",expected=200,**changes):
        row=row or self.get(self.rb)
        body=dict(base_revision=row["revision"],status=status,reason="Fictional named human lifecycle decision",
            run_id=None,review_due_on=None,review_basis="",acknowledge_scope=True)
        body.update(changes)
        return self.call(f"/compliance/requirements/{row['id']}/lifecycle",body,"POST",status=expected,actor=actor)

    def ready(self):
        self.transition("evidence_submitted")
        run=self.assess(self.b)
        self.call(f"/assessments/{self.b}/runs/{run['run_id']}/review",dict(outcome="accepted",reason="Independent evidence review"),"POST",actor="other")
        self.review(self.get(self.rb),run=run["run_id"])
        return run

    def met(self,run,**kwargs):
        return self.transition("met",run_id=run["run_id"],review_due_on=(timezone.localdate()+timedelta(days=30)).isoformat(),
            review_basis="Fictional customer-approved monthly review schedule",**kwargs)

    def test_no_automatic_met_after_upload_or_run_acceptance(self):
        self.assertEqual(self.lifecycle()["status"],"not_assessed")
        run=self.ready()
        self.assertEqual(self.lifecycle()["status"],"evidence_submitted")
        result=self.met(run)
        self.assertEqual(result["status"],"met")
        self.assertEqual(result["approved_by_user_id"],self.other.pk)
        self.assertEqual(self.get(self.rb)["legal_review"],"pending")
        self.assertEqual(self.lifecycle(self.ra)["status"],"not_assessed")

    def test_met_requires_accepted_run_and_bound_current_evidence_review(self):
        self.transition("evidence_submitted")
        run=self.assess(self.b)
        self.met(run,expected=409)
        self.call(f"/assessments/{self.b}/runs/{run['run_id']}/review",dict(outcome="accepted",reason="Independent"),"POST",actor="other")
        self.met(run,expected=409)
        self.review(self.get(self.rb))  # Policy assertion without a bound run is insufficient.
        self.met(run,expected=409)
        self.review(self.get(self.rb),run=run["run_id"])
        self.met(run)

    def test_met_needs_independent_human_and_review_cycle(self):
        run=self.ready()
        self.met(run,actor="owner",expected=403)
        self.transition("met",run_id=run["run_id"],expected=400)
        self.transition("met",run_id=run["run_id"],review_due_on=timezone.localdate().isoformat(),review_basis="Due today",expected=400)
        self.met(run)

    def test_cycle_expiry_keeps_original_human_history_and_requires_new_run(self):
        run=self.ready(); self.met(run)
        before=models.RequirementLifecycleDecision.objects.count()
        with patch("backend.control_lifecycle.timezone.localdate",return_value=timezone.localdate()+timedelta(days=30)):
            result=self.lifecycle()
            self.assertEqual(result["status"],"expired")
            self.assertEqual(result["recorded_status"],"met")
            self.assertIn("review_due",result["invalidation_reasons"])
            self.met(run,expected=409)
        self.assertEqual(models.RequirementLifecycleDecision.objects.count(),before)

    def test_replacement_and_recovery_epoch_invalidate_met(self):
        run=self.ready(); self.met(run)
        models.WorkspaceRequirement.objects.filter(pk=self.rb["id"]).update(review_epoch=1)
        self.assertEqual(self.lifecycle()["status"],"expired")
        models.WorkspaceRequirement.objects.filter(pk=self.rb["id"]).update(review_epoch=0)
        self.assertEqual(self.lifecycle()["status"],"met")
        self.upload(self.a,[*self.rows,{**self.rows[0],"class":"commercial bank"}])
        self.assertEqual(self.lifecycle()["status"],"expired")

    def test_quarantine_and_byte_tampering_invalidate_met(self):
        run=self.ready(); self.met(run)
        version=models.Evidence.objects.select_related("blob").get(pk=self.file["id"])
        private_storage.path_for(version.blob).write_bytes(b"Fictional tampered bytes")
        self.assertEqual(self.lifecycle()["status"],"expired")
        self.assertIn("evidence_unavailable",self.lifecycle()["invalidation_reasons"])

    def test_gap_is_human_evidence_gap_and_requires_matching_run(self):
        self.transition("evidence_submitted",row=self.get(self.ra))
        run=self.assess(self.a)
        self.assertEqual(self.lifecycle(self.ra)["status"],"evidence_submitted")
        result=self.transition("gap_identified",row=self.get(self.ra),run_id=run["run_id"])
        self.assertEqual(result["status"],"gap_identified")
        self.assertIn("legal applicability remains separate",result["scope"])
        self.transition("remediation_in_progress",row=self.get(self.ra),expected=409)

    def test_positive_checks_do_not_allow_an_invented_gap(self):
        run=self.ready()
        self.transition("gap_identified",run_id=run["run_id"],expected=409)

    def test_open_tasks_block_met_and_reopening_invalidates_approval(self):
        run=self.ready()
        task=models.RemediationTask.objects.create(source_run_id=run["run_id"],gap_key="fixture",gap_snapshot={},owner=self.owner,
            due_date=timezone.localdate(),created_by="user:"+str(self.owner.pk))
        self.met(run,expected=409)
        task.delete()  # Fixture only; there is no task delete API.
        self.met(run)
        models.RemediationTask.objects.create(source_run_id=run["run_id"],gap_key="fixture",gap_snapshot={},owner=self.owner,
            due_date=timezone.localdate(),created_by="user:"+str(self.owner.pk))
        self.assertEqual(self.lifecycle()["status"],"expired")

    def test_invalid_states_stale_revision_and_scope_acknowledgement(self):
        self.transition("met",expected=409)
        self.transition("expired",expected=400)
        self.transition("evidence_submitted",acknowledge_scope=False,expected=400)
        self.transition("evidence_submitted",status_unsupported=True,expected=400)
        first=self.get(self.rb)
        self.transition("evidence_submitted",row=first)
        self.transition("gap_identified",row=first,expected=409)
        self.assertEqual(models.RequirementLifecycleDecision.objects.count(),1)

    def test_roles_csrf_cross_workspace_and_recent_authentication(self):
        for actor in ("viewer","contributor"): self.transition("evidence_submitted",actor=actor,expected=403)
        self.call(f"/compliance/requirements/{self.rb['id']}/lifecycle",actor="outsider",wid=self.foreign.pk,status=404)
        path=f"/v1/compliance/requirements/{self.rb['id']}/lifecycle"
        result=self.other_client.post(path,data="{}",content_type="application/json",HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(result.status_code,403)
        session=self.other_client.session; session.pop("recent_auth",None); session.save()
        self.transition("evidence_submitted",expected=403)

    def test_delegated_approval_needs_new_explicit_capabilities_and_both_cases(self):
        run=self.ready()
        grant=self.grant([self.a,self.b],["compliance.read","evidence.read","assessments.read","compliance.lifecycle"])
        row=self.get(self.rb)
        body=dict(base_revision=row["revision"],status="met",reason="Fictional partner human approval",run_id=run["run_id"],
            review_due_on=(timezone.localdate()+timedelta(days=30)).isoformat(),review_basis="Reviewed monthly cycle",acknowledge_scope=True)
        path=f"/compliance/requirements/{row['id']}/lifecycle"
        self.call(path,body,"POST",actor="partner",grant=grant,status=403)
        grant.permissions.append("compliance.approve"); grant.save()
        result=self.call(path,body,"POST",actor="partner",grant=grant)
        self.assertEqual(result["status"],"met")
        self.call(path+"/history",actor="partner",grant=grant,status=403)
        grant.permissions.append("remediation.read"); grant.save()
        self.assertEqual(len(self.call(path+"/history",actor="partner",grant=grant)),2)
        grant.scope={"assessment_ids":[self.b]}; grant.save()
        self.lifecycle(actor="partner",grant=grant,status=404)
        grant.scope={"assessment_ids":[self.a,self.b]}; grant.expires_at=timezone.now()-timedelta(seconds=1); grant.save()
        self.lifecycle(actor="partner",grant=grant,status=403)

    def test_filtered_totals_history_and_export_keep_separate_decisions(self):
        run=self.ready(); self.met(run)
        summary=self.call("/compliance/summary?lifecycle_status=met")
        listing=self.call("/compliance/requirements?lifecycle_status=met")
        self.assertEqual((summary["requirements"],listing["count"]),(1,1))
        self.assertEqual(summary["lifecycle_status_counts"],{"met":1})
        history=self.call(f"/compliance/requirements/{self.rb['id']}/lifecycle/history")
        self.assertEqual([r["status"] for r in history],["evidence_submitted","met"])
        self.assertEqual(history[-1]["actor_id"],self.other.pk)
        self.assertNotIn("facts",history[-1]["snapshot"]["inputs"])
        export,_=offboarding.collect(self.workspace.pk,0,timezone.now())
        self.assertEqual(len(export["tables"]["requirement_lifecycle_decisions"]),2)
        report=self.call("/reports",dict(title="Fictional lifecycle report",run_ids=[run["run_id"]]),"POST")
        self.assertEqual(report["snapshot"]["requirements"][0]["lifecycle"]["status"],"met")
        self.assertEqual(len(report["snapshot"]["requirements"][0]["lifecycle_history"]),2)

    def test_remediation_failed_then_successful_retest_and_independent_met(self):
        def replace(rows):
            new=self.upload(self.a,rows)
            row=self.unlink(self.get(self.rb)); self.link(row,new)
            self.file=new
        replace(self.rows[:-1])
        self.transition("evidence_submitted")
        baseline=self.assess(self.b)
        self.transition("gap_identified",run_id=baseline["run_id"])
        index=next(i for i,g in enumerate(baseline["missing_evidence"]) if g["kind"]=="authentication_test")
        task=self.call(f"/assessments/{self.b}/runs/{baseline['run_id']}/tasks",dict(gap_indices=[index],
            owner_user_id=self.owner.pk,due_date=(timezone.localdate()+timedelta(days=4)).isoformat()),"POST")["tasks"][0]
        self.transition("remediation_in_progress")
        # A replacement with an extra note is new evidence, but still lacks the test.
        replace([*self.rows[:-1],{**self.rows[0],"kind":"licence"}])
        def submit_and_retest(task):
            task=self.call(f"/tasks/{task['id']}/submissions",dict(base_revision=task["revision"],
                evidence_versions=[self.file["id"]],note="Fictional fix submitted by owner"),"POST")
            self.transition("pending_retest")
            sid=task["submissions"][-1]["id"]
            preview=self.call(f"/assessments/{self.b}/evaluate",{},"POST")
            result=self.call(f"/tasks/{task['id']}/submissions/{sid}/retest",dict(base_revision=task["revision"],confirmation=preview["confirmation_input"]),"POST")
            return result,sid
        task,sid=submit_and_retest(task)
        failed=models.RemediationRetest.objects.get(submission_id=sid)
        self.assertFalse(failed.resolved)
        self.met({"run_id":failed.run_id},expected=409)
        task=self.call(f"/tasks/{task['id']}/submissions/{sid}/review",dict(base_revision=task["revision"],outcome="return",reason="Test still missing"),"POST",actor="other")
        self.transition("remediation_in_progress")
        replace(self.rows)
        task,sid=submit_and_retest(task)
        success=models.RemediationRetest.objects.get(submission_id=sid)
        self.assertTrue(success.resolved)
        task=self.call(f"/tasks/{task['id']}/submissions/{sid}/review",dict(base_revision=task["revision"],outcome="accept",reason="Independent fix approval"),"POST",actor="other")
        self.assertEqual(task["status"],"closed")
        self.call(f"/assessments/{self.b}/runs/{success.run_id}/review",dict(outcome="accepted",reason="Independent final assessment review"),"POST",actor="other")
        self.review(self.get(self.rb),run=success.run_id)
        self.assertEqual(self.met({"run_id":success.run_id})["status"],"met")
        self.call(f"/tasks/{task['id']}/reopen",dict(base_revision=task["revision"],reason="Fictional follow-up needed"),"POST",actor="other")
        self.assertEqual(self.lifecycle()["status"],"expired")

    def test_changed_rule_or_source_expires_met_and_purge_returns_expired(self):
        run=self.ready(); self.met(run)
        with patch("backend.control_lifecycle.rules.version",return_value="C09/future"):
            self.assertEqual(self.lifecycle()["status"],"expired")
        with patch("backend.compliance.source_basis",side_effect=service.Conflict("Fixture withdrawal")):
            self.assertIn("source_not_current",self.lifecycle()["invalidation_reasons"])
        models.Evidence.objects.filter(pk=self.file["id"]).update(status="purged")
        self.assertEqual(self.lifecycle()["status"],"expired")

    def test_atomic_recheck_rolls_back_decision_on_input_change(self):
        from backend import control_lifecycle
        run=self.ready()
        original=control_lifecycle.context
        calls=0
        def change_on_second_read(*args,**kwargs):
            nonlocal calls
            value=original(*args,**kwargs); calls+=1
            if calls>1: value["rule_version"]="Fixture concurrently changed rule"
            return value
        before=models.RequirementLifecycleDecision.objects.count()
        revision=self.get(self.rb)["revision"]
        with patch("backend.control_lifecycle.context",side_effect=change_on_second_read):
            self.met(run,expected=409)
        self.assertEqual(models.RequirementLifecycleDecision.objects.count(),before)
        self.assertEqual(self.get(self.rb)["revision"],revision)


def load_tests(loader,tests,pattern):
    # Reuse the existing fictional fixture helpers without rerunning its inherited suite.
    return unittest.TestSuite(ControlLifecycleTests(name) for name in ControlLifecycleTests.__dict__ if name.startswith("test_"))
