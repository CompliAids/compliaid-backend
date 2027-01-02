from .security_support import login as security_login
"""Real session/CSRF API tests using a disposable database and indexed CBN source text."""
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from pypdf import PdfReader

from backend import library, models, planning
from .private_support import PrivateStorageTestMixin


@override_settings(LOCAL_DEV=False)
class RemediationTests(PrivateStorageTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.reviewer, self.rc = self.account("reviewer")
        self.workspace = models.Workspace.objects.create(name="Remediation fixture", created_by=self.reviewer)
        models.Membership.objects.create(workspace=self.workspace, user=self.reviewer, role="owner")
        self.owner, self.oc = self.account("owner")
        models.Membership.objects.create(workspace=self.workspace, user=self.owner, role="contributor")
        self.viewer, self.vc = self.account("viewer")
        models.Membership.objects.create(workspace=self.workspace, user=self.viewer, role="viewer")
        self.other, self.xc = self.account("other")
        self.other_workspace = models.Workspace.objects.create(name="Other workspace", created_by=self.other)
        models.Membership.objects.create(workspace=self.other_workspace, user=self.other, role="owner")
        source = next((library.ROOT / "library/PDFs").glob("B02_*.pdf"))
        edition = models.Edition.objects.create(hash=planning.B02, title="CBN bank framework 2024", ids="B02",
            format=".pdf", quality="research_copy", original=source.read_bytes())
        pdf = PdfReader(source)
        for loc, page in (("III.1.1.b", 34), ("III.1.1.c", 34), ("page:5", 5)):
            models.Passage.objects.create(id=planning.B02+"/"+loc, edition=edition, page=page,
                locator=loc, text=pdf.pages[page-1].extract_text(), quality="extracted")
        for loc in ("III.1.1.b", "III.1.1.c"):
            models.ProvisionHistory.objects.create(series="B02."+loc, start_date="2024-07-01",
                passage_id=planning.B02+"/"+loc, date_basis_id=planning.B02+"/page:5", recorded_by="fixture", rationale="Test")
        models.Control.objects.create(id="C08", title="Access review", mapping="B02", owner_evidence="", procedure="")
        self.scope = dict(entity="Fictional Bank Ltd", application="Settlement Desk", environment="production",
                          start="2026-04-01", end="2026-06-30")
        self.cid = self.call("/assessments", self.scope, "POST", self.oc)["id"]
        self.rows = [self.fact("licence", **{"class": "payment service bank"}),
                     self.fact("schedule", cadence="quarterly"), self.fact("full_roster", pair_count=1),
                     self.fact("grant", account="U1", permission="approve")]
        self.upload(self.rows)
        self.source = self.evaluate(confirm=True)
        self.original_snapshot = models.Run.objects.get(pk=self.source["run_id"]).snapshot

    def account(self, name):
        user = get_user_model().objects.create(username=name+"@example.com", email=name+"@example.com")
        models.AccountProfile.objects.create(user=user, email_verified=True)
        client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost")
        security_login(client,user)
        return user, client

    def call(self, path, body=None, method="GET", client=None, status=200, wid=None):
        client = client or self.rc
        headers = {"HTTP_X_WORKSPACE_ID": str(wid or self.workspace.pk)}
        if method != "GET":
            headers["HTTP_X_CSRFTOKEN"] = client.get("/v1/auth/csrf").json()["csrfToken"]
        raw = body if isinstance(body, bytes) else json.dumps(body or {})
        response = client.generic(method, "/v1"+path, data=raw,
            content_type="application/octet-stream" if isinstance(body, bytes) else "application/json", **headers)
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def fact(self, kind, **fields):
        return dict(kind=kind, entity="Fictional Bank Ltd", application="Settlement Desk", environment="production",
                    at="2026-06-20T09:00:00+01:00", **fields)

    def upload(self, rows, cid=None, name="evidence.json", client=None):
        return self.call("/assessments/"+(cid or self.cid)+"/evidence?filename="+name,
            json.dumps(rows).encode(), "POST", client or self.oc)

    def evaluate(self, confirm=False, cid=None):
        path = "/assessments/"+(cid or self.cid)+"/evaluate"
        preview = self.call(path, {}, "POST")
        return self.call(path, preview["confirmation_input"], "POST") if confirm else preview

    def task(self, kind="decision", generic=False, client=None, status=200, **overrides):
        indices = [i for i,g in enumerate(self.source["missing_evidence"]) if g["kind"] == kind and
                   (bool(g["citations"]) != generic or kind != "decision")]
        body = {"owner_user_id": self.owner.pk, "due_date": "2026-07-15", "gap_indices": indices[:1], **overrides}
        result = self.call("/assessments/"+self.cid+"/runs/"+self.source["run_id"]+"/tasks", body,
                           "POST", client=client, status=status)
        return result["tasks"][0] if status == 200 and result["tasks"] else result

    def submit(self, task, cid=None, client=None, status=200):
        cid = cid or self.cid
        ids = [v["id"] for v in self.call("/assessments/"+cid+"/evidence")]
        return self.call("/tasks/"+task["id"]+"/submissions", dict(base_revision=task["revision"],
            assessment_id=cid, evidence_versions=ids, note="Owner supplies reviewed decision records."),
            "POST", client or self.oc, status=status)

    def retest(self, task, confirmation=None, status=200, client=None):
        sid = task["submissions"][-1]["id"]
        body = {"base_revision": task["revision"]}
        if confirmation is not None:
            body["confirmation"] = confirmation
        return self.call("/tasks/"+task["id"]+"/submissions/"+sid+"/retest", body, "POST", client, status)

    def review(self, task, outcome="accept", status=200, client=None):
        sid = task["submissions"][-1]["id"]
        return self.call("/tasks/"+task["id"]+"/submissions/"+sid+"/review",
            dict(base_revision=task["revision"], outcome=outcome, reason="Reviewer checked the fix and linked retest."),
            "POST", client, status)

    def complete(self, action="retain"):
        return self.rows + [self.fact("decision", account="U1", permission="approve", action=action,
            reason="Approved business responsibility" if action == "retain" else "No longer required", reviewer="R1")]

    def test_end_to_end_assignment_fix_review_retest_and_reopen(self):
        task = self.task()
        self.assertTrue(task["overdue"])
        self.assertEqual(self.task()["id"], task["id"])
        self.assertEqual(models.RemediationEvent.objects.count(), 1)
        task = self.call("/tasks/"+task["id"], dict(base_revision=1, status="in_progress"), "PATCH", self.oc)
        self.upload(self.complete())
        task = self.submit(task)
        self.review(task, status=409)
        self.retest(task, status=409)  # Candidates cannot stand in for confirmed facts.
        task = self.retest(task, self.evaluate()["confirmation_input"])
        self.assertTrue(task["submissions"][-1]["retest"]["resolved"])
        self.assertEqual(task["status"], "awaiting_review")
        self.assertEqual(self.retest(task)["revision"], task["revision"])
        task = self.review(task)
        self.assertEqual(task["status"], "closed")
        self.assertFalse(task["overdue"])
        self.assertEqual(models.Run.objects.get(pk=self.source["run_id"]).snapshot, self.original_snapshot)
        run = models.Run.objects.get(pk=task["submissions"][-1]["retest"]["run_id"])
        self.assertEqual(json.loads(run.snapshot)["legal_review"], "pending")
        task = self.call("/tasks/"+task["id"]+"/reopen", dict(base_revision=task["revision"], reason="New audit concern"), "POST")
        self.assertEqual(task["status"], "open")
        self.assertEqual([e["action"] for e in task["history"]],
            ["created", "updated", "fix_submitted", "retested", "fix_accepted", "reopened"])
        self.assertEqual(task["submissions"][0]["review"]["outcome"], "accept")
        self.assertEqual(list(models.Notification.objects.filter(recipient=self.owner).order_by("created_at").values_list("kind", flat=True)),
                         ["task_assigned", "retested", "fix_accepted", "reopened"])
        self.assertEqual(models.Notification.objects.filter(recipient=self.reviewer, kind="fix_submitted").count(), 1)

    def test_unresolved_fix_return_and_second_submission_preserve_history(self):
        task = self.task()
        self.upload(self.rows, name="unchanged-copy.json")
        task = self.retest(self.submit(task), self.evaluate()["confirmation_input"])
        self.assertFalse(task["submissions"][-1]["retest"]["resolved"])
        self.review(task, status=409)
        task = self.review(task, "return")
        self.upload(self.complete())
        task = self.submit(task)
        # Omit duplicate facts from the superseded incomplete copy when confirming.
        confirmation = self.evaluate()["confirmation_input"]
        confirmation["facts"] = [f for f in confirmation["facts"] if f["version"] == task["submissions"][-1]["evidence_versions"][0]]
        task = self.retest(task, confirmation)
        task = self.review(task)
        self.assertEqual(len(task["submissions"]), 2)
        self.assertEqual(task["submissions"][0]["review"]["outcome"], "return")
        self.assertEqual(task["status"], "closed")

    def test_ticket_closure_cannot_resolve_removal_or_dropped_target(self):
        self.upload(self.complete("remove"))
        self.source = self.evaluate(confirm=True)
        task = self.task("removal")
        rows = self.complete("remove") + [self.fact("ticket_closed", account="U1", permission="approve")]
        self.upload(rows)
        task = self.retest(self.submit(task), self.evaluate()["confirmation_input"])
        self.assertFalse(task["submissions"][-1]["retest"]["resolved"])
        self.review(task, status=409)
        task = self.review(task, "return")
        rows += [self.fact("effective_state", account="U1", permission="approve", state="absent")]
        self.upload(rows)
        task = self.retest(self.submit(task), self.evaluate()["confirmation_input"])
        self.assertTrue(task["submissions"][-1]["retest"]["resolved"])
        self.assertEqual(self.review(task)["status"], "closed")

    def test_evidence_and_fact_changes_make_retest_or_approval_stale(self):
        task = self.task()
        self.upload(self.complete())
        task = self.submit(task)
        self.upload(self.complete()+[self.fact("schedule", cadence="monthly")])
        self.retest(task, status=409)
        task = self.review(task, "return")
        self.upload(self.complete())
        task = self.retest(self.submit(task), self.evaluate()["confirmation_input"])
        facts = self.call("/assessments/"+self.cid+"/facts")
        self.call("/assessments/"+self.cid+"/facts", dict(base_revision=facts["revision"],
            versions=facts["versions"], facts=facts["facts"]), "PUT")
        self.review(task, status=409)

    def test_permissions_tenant_isolation_owner_validation_and_csrf(self):
        self.task(client=self.oc, status=403)
        self.task(client=self.vc, status=403)
        task = self.task()
        self.call("/tasks/"+task["id"], client=self.xc, wid=self.other_workspace.pk, status=404)
        self.assertEqual(self.call("/tasks", client=self.xc, wid=self.other_workspace.pk)["tasks"], [])
        self.call("/tasks/"+task["id"], dict(base_revision=1, owner_user_id=self.other.pk), "PATCH", status=400)
        self.call("/tasks/"+task["id"], dict(base_revision=1, due_date="2026-08-01"), "PATCH", self.oc, status=403)
        self.call("/tasks/"+task["id"], dict(base_revision=1, status="closed"), "PATCH", status=400)
        self.upload(self.complete())
        self.submit(task, client=self.rc, status=403)
        self.call("/tasks/"+task["id"]+"/comments", dict(base_revision=1, note="A note"), "POST", self.vc, status=403)
        response = self.oc.post("/v1/tasks/"+task["id"]+"/comments", data="{}", content_type="application/json",
                                HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(response.status_code, 403)
        models.Membership.objects.filter(user=self.owner, workspace=self.workspace).update(active=False)
        self.submit(task, client=self.oc, status=404)

    def test_stale_revisions_invalid_requests_and_idempotent_creation(self):
        task = self.task()
        task = self.call("/tasks/"+task["id"]+"/comments", dict(base_revision=1, note="Evidence requested"), "POST", self.oc)
        self.call("/tasks/"+task["id"], dict(base_revision=1, status="in_progress"), "PATCH", status=409)
        self.assertEqual(self.task()["revision"], 2)
        self.submit(task, status=409)  # No new evidence.
        for indices in ([True], [-1], [999], [0,0], [{}]):
            self.call("/assessments/"+self.cid+"/runs/"+self.source["run_id"]+"/tasks",
                dict(owner_user_id=self.owner.pk, due_date="2026-07-15", gap_indices=indices), "POST", status=400)
        filtered = self.call("/tasks?owner_user_id="+str(self.owner.pk)+"&status=open&overdue=true")
        self.assertEqual([t["id"] for t in filtered["tasks"]], [task["id"]])

    def test_later_period_retest_preserves_original_assessment(self):
        task = self.task()
        cid = self.call("/assessments", {**self.scope, "start":"2026-07-01", "end":"2026-09-30"}, "POST", self.oc)["id"]
        rows = [{**f, "at":"2026-07-20T09:00:00+01:00"} for f in self.complete()]
        self.upload(rows, cid=cid)
        task = self.retest(self.submit(task, cid=cid), self.evaluate(cid=cid)["confirmation_input"])
        self.assertTrue(task["submissions"][-1]["retest"]["resolved"])
        task = self.review(task)
        self.assertEqual(task["submissions"][-1]["assessment_id"], cid)
        self.assertEqual(models.Run.objects.get(pk=self.source["run_id"]).snapshot, self.original_snapshot)

    def test_wrong_scope_submission_and_self_approval_are_rejected(self):
        models.Membership.objects.filter(user=self.reviewer, workspace=self.workspace).update(role="reviewer")
        task = self.task()
        cid = self.call("/assessments", {**self.scope,"application":"Other App"}, "POST", self.oc)["id"]
        self.upload([{**f,"application":"Other App"} for f in self.complete()], cid=cid)
        self.submit(task, cid=cid, status=400)
        self.upload(self.complete(), client=self.rc)
        task = self.retest(self.submit(task), self.evaluate()["confirmation_input"])
        self.review(task, status=403)  # Reviewer uploaded the replacement evidence.
        models.Membership.objects.filter(user=self.owner, workspace=self.workspace).update(role="reviewer")
        self.review(task, client=self.oc, status=403)  # Owner submitted this fix.

    def test_workspace_owner_can_review_own_fix_only_after_successful_retest(self):
        task = self.task(owner_user_id=self.reviewer.pk)
        self.upload(self.complete(), client=self.rc)
        task = self.submit(task, client=self.rc)
        self.review(task, status=409)
        task = self.retest(task, self.evaluate()["confirmation_input"])
        closed = self.review(task)
        self.assertEqual(closed["status"], "closed")
        self.assertEqual(closed["submissions"][-1]["review"]["reviewed_by"], "user:"+str(self.reviewer.pk))

    def test_dropping_baseline_pair_does_not_resolve_decision_gap(self):
        task = self.task()
        self.upload([self.rows[0],self.rows[1],self.fact("full_roster",pair_count=1),
            self.fact("grant",account="OTHER",permission="read"), self.fact("decision",account="OTHER",
            permission="read",action="retain",reason="Other job",reviewer="R1")])
        task = self.retest(self.submit(task), self.evaluate()["confirmation_input"])
        self.assertFalse(task["submissions"][-1]["retest"]["resolved"])
        self.review(task, status=409)

    def test_all_missing_evidence_can_be_generated_and_resolved_individually(self):
        self.upload([self.fact("schedule", cadence="quarterly")])
        self.source = self.evaluate(confirm=True)
        path = "/assessments/"+self.cid+"/runs/"+self.source["run_id"]+"/tasks"
        tasks = self.call(path, dict(owner_user_id=self.owner.pk, due_date="2026-12-20"), "POST")["tasks"]
        self.assertEqual({t["gap"]["kind"] for t in tasks}, {"licence", "full_roster", "grant", "decision"})
        self.upload(self.complete())
        for task in tasks:
            preview = self.evaluate()
            confirmation = preview.get("confirmation_input")
            tested = self.retest(self.submit(task), confirmation)
            self.assertTrue(tested["submissions"][-1]["retest"]["resolved"])
            self.assertEqual(self.review(tested)["status"], "closed")

    def test_schedule_conflict_reconciliation_and_changed_rule_rollback(self):
        self.upload(self.rows + [self.fact("schedule", cadence="monthly")])
        self.source = self.evaluate(confirm=True)
        task = self.task("schedule_reconciliation")
        self.upload(self.complete())
        task = self.submit(task)
        confirmation = self.evaluate()["confirmation_input"]
        count = models.Confirmation.objects.count()
        runs = models.Run.objects.count()
        with patch("backend.rules.VERSION", "C08/2"):
            self.retest(task, confirmation, status=409)
        self.assertEqual(models.Confirmation.objects.count(), count)
        self.assertEqual(models.Run.objects.count(), runs)
        self.assertEqual(models.RemediationRetest.objects.count(), 0)
        task = self.retest(task, confirmation)
        self.upload(self.complete()+[self.fact("schedule", cadence="monthly")])
        self.review(task, status=409)  # Upload after passing retest invalidates acceptance.

    def test_role_change_fix_cannot_erase_a_later_known_presence(self):
        rows = self.rows + [self.fact("role_ended", account="U1", permission="approve"),
                           {**self.fact("effective_state", account="U1", permission="approve", state="present"),
                            "at":"2026-06-22T09:00:00+01:00"}]
        self.upload(rows)
        self.source = self.evaluate(confirm=True)
        task = self.task("role_change")
        # New evidence claims absence before the original known presence.
        self.upload(self.complete()+[{**self.fact("effective_state",account="U1",permission="approve",state="absent"),
                                      "at":"2026-06-21T09:00:00+01:00"}])
        task = self.retest(self.submit(task), self.evaluate()["confirmation_input"])
        self.assertFalse(task["submissions"][-1]["retest"]["resolved"])
        task = self.review(task, "return")
        self.upload(self.complete()+[{**self.fact("effective_state",account="U1",permission="approve",state="absent"),
                                      "at":"2026-06-23T09:00:00+01:00"}])
        task = self.retest(self.submit(task), self.evaluate()["confirmation_input"])
        self.assertTrue(task["submissions"][-1]["retest"]["resolved"])
        self.assertIn("Historical", task["submissions"][-1]["retest"]["explanation"])
        self.assertEqual(self.review(task)["status"], "closed")

