"""Cycle association contracts through authenticated and CSRF-enforced APIs."""
import io
import json
import zipfile
from datetime import timedelta
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from pypdf import PdfReader

from backend import models, library, planning, service, offboarding, retention, security
from .private_support import PrivateStorageTestMixin
from .security_support import login


class CycleFixture(PrivateStorageTestMixin):
    def setUp(self):
        super().setUp()
        self.owner, self.client = self.account("owner")
        self.reviewer, self.rc = self.account("reviewer")
        self.contributor, self.cc = self.account("contributor")
        self.viewer, self.vc = self.account("viewer")
        self.outsider, self.xc = self.account("outsider")
        self.workspace = models.Workspace.objects.create(name="Fictional cycle workspace", created_by=self.owner)
        self.foreign = models.Workspace.objects.create(name="Foreign cycle workspace", created_by=self.outsider)
        for user, role in ((self.owner, "owner"), (self.reviewer, "reviewer"),
                           (self.contributor, "contributor"), (self.viewer, "viewer")):
            models.Membership.objects.create(workspace=self.workspace, user=user, role=role)
        models.Membership.objects.create(workspace=self.foreign, user=self.outsider, role="owner")
        self.case = self.assessment(self.workspace)
        self.evidence = models.Evidence.objects.create(id=uuid4().hex, case=self.case, filename="historical.txt",
            seq=1, digest=service.digest(b"fictional evidence"), original=b"fictional evidence", status="processed", actor="fixture")
        self.org = models.Organisation.objects.create(workspace=str(self.workspace.pk), created_by="fixture")
        models.CompanyProfile.objects.create(organisation=self.org, revision=1, legal_name="Fictional bank",
            registration_number="TEST-001", country="Nigeria", registered_address="Test address",
            business_activities="Banking", contact_name="Owner", contact_email=self.owner.email,
            representative_authority="Test authority", created_by="fixture")
        self.plan = models.CompliancePlan.objects.create(organisation=self.org, created_by="fixture")
        self.version = models.PlanRevision.objects.create(plan=self.plan, revision=1, name="Quarter plan",
            activity="Fictional banking", application="Settlement", environment="test", start="2026-04-01", end="2026-06-30",
            company_snapshot={}, licence_snapshots=[], created_by="fixture")
        self.cycle = self.call("", dict(name="FY 2026", start="2026-01-01", end="2026-12-31", reason="Annual review"), "POST")

    def account(self, name):
        user = get_user_model().objects.create_user(username=name+"@example.com", email=name+"@example.com")
        models.AccountProfile.objects.create(user=user, email_verified=True)
        client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost")
        login(client, user)
        return user, client

    def assessment(self, workspace, **changes):
        return models.Assessment.objects.create(**dict(dict(id=uuid4().hex, workspace=str(workspace.pk),
            entity="Fictional bank", application="Settlement", environment="test", start="2026-04-01", end="2026-06-30", control="C08"), **changes))

    def api(self, path, body=None, method="GET", client=None, status=200, workspace=None, key=None, binary=False, grant=None):
        client = client or self.client
        headers = {"HTTP_X_WORKSPACE_ID": str(workspace or self.workspace.pk)}
        if method != "GET":
            headers["HTTP_X_CSRFTOKEN"] = client.get("/v1/auth/csrf").json()["csrfToken"]
        if key:
            headers["HTTP_IDEMPOTENCY_KEY"] = key
        if grant:
            headers["HTTP_X_ACCESS_GRANT_ID"] = str(grant)
        response = client.generic(method, path, data=body if isinstance(body, bytes) else json.dumps(body or {}),
            content_type="application/octet-stream" if isinstance(body, bytes) else "application/json", **headers)
        self.assertEqual(response.status_code, status, response.content[:1500])
        return response if binary else response.json()

    def call(self, path, *args, **kwargs):
        return self.api("/v1/audit-cycles"+path, *args, **kwargs)

    def revision(self):
        return models.AuditCycle.objects.get(pk=self.cycle["id"]).revision

    def link(self, kind, rid, **kwargs):
        return self.call("/"+self.cycle["id"]+"/links", dict(base_revision=self.revision(), kind=kind,
            record_id=str(rid), reason="Reviewed cycle association"), "POST", **kwargs)

    def update(self, **changes):
        return self.call("/"+self.cycle["id"], dict(base_revision=self.revision(), reason="Reviewed change", **changes), "PATCH")


@override_settings(LOCAL_DEV=False)
class AuditCycleTests(CycleFixture, TestCase):
    def test_lifecycle_revision_history_and_dates(self):
        self.call("", dict(name="Invalid", start="2026-12-31", end="2026-01-01", reason="Test"), "POST", status=400)
        self.update(name="FY 2026 reviewed")
        self.call("/"+self.cycle["id"], dict(base_revision=1, state="closed", reason="Stale"), "PATCH", status=409)
        self.update(state="closed")
        self.link("assessment", self.case.pk, status=409)
        self.call("/"+self.cycle["id"], dict(base_revision=self.revision(), name="Invalid rename", reason="Test"), "PATCH", status=409)
        self.update(state="active")
        self.link("assessment", self.case.pk)
        self.call("/"+self.cycle["id"], dict(base_revision=self.revision(), start="2025-01-01", reason="Test"), "PATCH", status=409)
        history = self.call("/"+self.cycle["id"]+"/history")
        self.assertEqual([e["revision"] for e in history["events"]], [1, 2, 3, 4, 5])
        self.assertEqual(history["events"][-1]["action"], "linked")
        self.call("/"+self.cycle["id"], method="DELETE", status=405)

    def test_tenant_isolation_for_cycle_and_every_target_type(self):
        case = self.assessment(self.foreign)
        evidence = models.Evidence.objects.create(id=uuid4().hex, case=case, filename="secret.txt", seq=1,
            digest="a"*64, original=b"secret", status="processed", actor="foreign")
        org = models.Organisation.objects.create(workspace=str(self.foreign.pk), created_by="foreign")
        plan = models.CompliancePlan.objects.create(organisation=org, created_by="foreign")
        report = models.ComplianceReport.objects.create(workspace=self.foreign, title="SECRET", snapshot={}, snapshot_sha256="a"*64, created_by="foreign")
        for kind, record in (("assessment", case), ("evidence", evidence), ("plan", plan), ("report", report)):
            self.link(kind, record.pk, status=404)
        self.call("/"+self.cycle["id"], client=self.xc, workspace=self.foreign.pk, status=404)
        self.assertEqual(self.revision(), 1)
        self.assertEqual(models.AuditCycleLink.objects.count(), 0)

    def test_roles_verification_csrf_and_closed_workspace(self):
        for client in (self.cc, self.vc):
            self.call("/"+self.cycle["id"], client=client)
            self.link("assessment", self.case.pk, client=client, status=403)
            self.call("/"+self.cycle["id"]+"/history", client=client, status=403)
        self.link("assessment", self.case.pk, client=self.rc)
        no_csrf = Client(enforce_csrf_checks=True, HTTP_HOST="localhost")
        login(no_csrf, self.owner)
        response = no_csrf.post("/v1/audit-cycles", {}, HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(response.status_code, 403)
        models.AccountProfile.objects.filter(user=self.viewer).update(email_verified=False)
        self.call("", client=self.vc, status=403)
        models.Workspace.objects.filter(pk=self.workspace.pk).update(state="closed")
        self.link("evidence", self.evidence.pk, status=409)
        self.call("/"+self.cycle["id"]+"/history")

    def test_link_versions_revoke_relink_and_no_implicit_new_versions(self):
        link = self.link("evidence", self.evidence.pk)
        before = self.evidence.original, self.evidence.digest, self.evidence.status
        self.link("evidence", self.evidence.pk, status=409)
        new = models.Evidence.objects.create(id=uuid4().hex, case=self.case, filename=self.evidence.filename,
            seq=2, digest="b"*64, original=b"replacement", status="quarantined", actor="fixture")
        rows = self.api("/v1/evidence-catalogue?audit_cycle_id="+self.cycle["id"])
        self.assertEqual([v["evidence_id"] for v in rows["evidence"]], [self.evidence.pk])
        self.call("/"+self.cycle["id"]+"/links/"+link["id"]+"/revoke",
            dict(base_revision=self.revision(), reason="Wrong selection"), "POST")
        self.link("evidence", new.pk)
        self.evidence.refresh_from_db()
        self.assertEqual(before, (self.evidence.original, self.evidence.digest, self.evidence.status))
        rows = self.call("/"+self.cycle["id"]+"/links?include_revoked=true")
        self.assertEqual(rows["count"], 2)
        self.assertEqual(rows["links"][0]["snapshot"]["sha256"], self.evidence.digest)

    def test_scope_containment_and_preperiod_supporting_evidence(self):
        old = self.assessment(self.workspace, start="2024-01-01", end="2024-12-31")
        historical = models.Evidence.objects.create(id=uuid4().hex, case=old, filename="old-policy.txt", seq=1,
            digest="c"*64, original=b"old", status="processed", actor="fixture")
        self.link("assessment", old.pk, status=400)
        self.link("evidence", historical.pk)
        self.link("plan", self.plan.pk)
        self.version.start = "2025-01-01"
        self.version.save(update_fields=["start"])
        another = self.call("", dict(name="Another FY", start="2026-01-01", end="2026-12-31", reason="Test"), "POST")
        self.call("/"+another["id"]+"/links", dict(base_revision=1, kind="plan", record_id=str(self.plan.pk), reason="Test"), "POST", status=400)

    def test_filters_summary_and_no_decision_carry_forward(self):
        self.link("assessment", self.case.pk)
        self.link("plan", self.plan.pk)
        self.link("evidence", self.evidence.pk)
        self.assessment(self.workspace)
        assessments = self.api("/v1/assessments?audit_cycle_id="+self.cycle["id"])
        self.assertEqual([r["id"] for r in assessments], [self.case.pk])
        plans = self.api("/v1/plans?audit_cycle_id="+self.cycle["id"])
        self.assertEqual([r["id"] for r in plans], [str(self.plan.pk)])
        self.api("/v1/compliance/summary?audit_cycle_id="+self.cycle["id"])
        summary = self.call("/"+self.cycle["id"]+"/summary")
        self.assertEqual(summary["counts"], dict(plan=1, assessment=1, evidence=1, report=0))
        self.assertEqual(models.ApplicabilityDecision.objects.count(), 0)
        self.assertEqual(models.Confirmation.objects.count(), 0)
        self.api("/v1/plans?audit_cycle_id=bad", status=400)

    def test_retention_preview_fingerprints_associations_without_creating_hold(self):
        before = retention.manifest(str(self.workspace.pk), dict(evidence_ids=[self.evidence.pk], export_ids=[]))
        self.link("evidence", self.evidence.pk)
        after = retention.manifest(str(self.workspace.pk), dict(evidence_ids=[self.evidence.pk], export_ids=[]))
        self.assertNotEqual(service.canonical(before), service.canonical(after))
        target = after["targets"][0]
        self.assertEqual(target["references"]["audit_cycles"][0]["cycle_id"], self.cycle["id"])
        self.assertEqual(target["legal_hold_ids"], [])
        self.assertNotIn("legal_hold", target["blockers"])

    def test_offboarding_query_catalogue_includes_tenant_cycle_history(self):
        self.link("evidence", self.evidence.pk)
        cutoff = 1000000
        rows = offboarding.scoped_rows(self.workspace.pk, cutoff, cutoff, cutoff)
        self.assertEqual(rows["audit_cycles"].count(), 1)
        self.assertEqual(rows["audit_cycle_links"].count(), 1)
        self.assertEqual(rows["audit_cycle_events"].count(), 2)
        self.assertEqual(offboarding.scoped_rows(self.foreign.pk, cutoff, cutoff, cutoff)["audit_cycles"].count(), 0)

    def test_database_constraints_and_input_validation(self):
        cycle = models.AuditCycle.objects.get(pk=self.cycle["id"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            models.AuditCycleLink.objects.create(cycle=cycle, plan=self.plan, evidence=self.evidence,
                snapshot={}, reason="invalid", linked_by="fixture")
        self.call("", dict(name="FY 2026", start="2026-01-01", end="2026-12-31", reason="Duplicate"), "POST", status=409)
        for body in ({"name":"x"}, {"name":"x", "start":"20260101", "end":"2026-12-31", "reason":"Test"}):
            self.call("", body, "POST", status=400)
        self.link("anything", self.case.pk, status=400)
        self.call("?limit=0", status=400)
        self.call("/"+self.cycle["id"], dict(base_revision=True, name="Bad", reason="Test"), "PATCH", status=409)

    def test_purged_evidence_cannot_gain_new_associations(self):
        self.evidence.purged_at = timezone.now()
        self.evidence.save(update_fields=["purged_at"])
        self.link("evidence", self.evidence.pk, status=409)

    def test_delegated_scopes_cannot_discover_cycles_or_use_cycle_filters(self):
        import base64
        models.MFADevice.objects.create(user=self.outsider, enabled=True, revision=1,
            encrypted_secret=security.encrypt(base64.b32encode(b"fictional-test-seed!!").decode()))
        login(self.xc, self.outsider)
        now = timezone.now()
        grant = models.AccessGrant.objects.create(workspace=self.workspace, grantee=self.outsider,
            kind="partner", status="active", revision=2, permissions=["planning.read", "assessments.read", "reports.read"],
            scope={"workspace": True}, starts_at=now-timedelta(minutes=1), expires_at=now+timedelta(hours=1),
            accepted_at=now, created_by=self.owner, reason="Test scoped engagement")
        self.call("", client=self.xc, grant=grant.pk, status=403)
        self.call("/"+self.cycle["id"], client=self.xc, grant=grant.pk, status=403)
        self.api("/v1/plans", client=self.xc, grant=grant.pk)
        self.api("/v1/plans?audit_cycle_id="+self.cycle["id"], client=self.xc, grant=grant.pk, status=403)


@override_settings(LOCAL_DEV=False)
class AuditCycleReportTests(CycleFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.evidence.delete()  # Report cases use a real scanned upload, not the metadata-only fixture.
        path = next((library.ROOT/"library/PDFs").glob("B02_*.pdf"))
        models.Edition.objects.create(hash=planning.B02, title="CBN framework", ids="B02", format=".pdf",
            quality="research_copy", original=path.read_bytes())
        pdf = PdfReader(path)
        for loc, page in (("III.1.1.b", 34), ("page:5", 5)):
            models.Passage.objects.create(id=planning.B02+"/"+loc, edition_id=planning.B02,
                page=page, locator=loc, text=pdf.pages[page-1].extract_text(), quality="extracted")
        models.ProvisionHistory.objects.create(series="B02.III.1.1.b", start_date="2024-07-01",
            passage_id=planning.B02+"/III.1.1.b", date_basis_id=planning.B02+"/page:5", recorded_by="fixture", rationale="Test")
        raw = json.dumps([dict(kind="schedule", cadence="quarterly", entity=self.case.entity, application=self.case.application,
            environment=self.case.environment, at="2026-06-20T09:00:00+01:00")]).encode()
        self.upload = self.api("/v1/assessments/"+self.case.pk+"/evidence?filename=schedule.json", raw, "POST", client=self.cc)
        preview = self.api("/v1/assessments/"+self.case.pk+"/evaluate", {}, "POST")
        self.run = self.api("/v1/assessments/"+self.case.pk+"/evaluate", preview["confirmation_input"], "POST")

    def report(self, **kwargs):
        body = dict(title="Cycle audit", run_ids=[self.run["run_id"]], audit_cycle_id=self.cycle["id"])
        body.update(kwargs.pop("body", {}))
        return self.api("/v1/reports", body, "POST", **kwargs)

    def ready(self):
        self.link("assessment", self.case.pk)
        # Select exact versions from the confirmed saved run.
        snapshot = json.loads(models.Run.objects.get(pk=self.run["run_id"]).snapshot)
        for version in snapshot["evidence"]:
            self.link("evidence", version["id"])

    def test_report_requires_explicit_selection_and_rolls_back_on_failure(self):
        self.report(status=400)
        self.assertEqual(models.ComplianceReport.objects.count(), 0)
        self.link("assessment", self.case.pk)
        self.report(status=400)
        self.assertEqual(models.ComplianceReport.objects.count(), 0)

    def test_report_context_hash_revision_idempotency_and_closed_cycle(self):
        self.ready()
        revision = self.revision()
        report = self.report(key="cycle-report")
        context = report["snapshot"]["audit_cycle"]
        self.assertEqual(context["id"], self.cycle["id"])
        self.assertEqual(context["revision"], revision)
        self.assertEqual(self.revision(), revision+1)
        self.assertEqual(report["snapshot_sha256"], service.digest(service.canonical(report["snapshot"]).encode()))
        self.assertEqual(report["snapshot"]["assessment_runs"][0]["report"]["legal_review"], "pending")
        self.update(state="closed")
        self.assertEqual(self.report(key="cycle-report")["snapshot"], report["snapshot"])
        self.report(status=409)
        links = self.call("/"+self.cycle["id"]+"/links")["links"]
        self.assertEqual([l for l in links if l["kind"] == "report"][0]["snapshot"]["captured_cycle_id"], self.cycle["id"])

    def test_plan_current_revision_is_required_without_rewriting_old_links(self):
        self.ready()
        link = self.link("plan", self.plan.pk)
        report = self.report(body=dict(plan_ids=[str(self.plan.pk)]))
        self.assertEqual(report["snapshot"]["plans"][0]["scope"]["revision"], 1)
        self.version.pk = None
        self.version.revision = 2
        self.version.save()
        self.report(body=dict(plan_ids=[str(self.plan.pk)]), status=400)
        self.assertEqual(models.AuditCycleLink.objects.get(pk=link["id"]).snapshot["revision"], 1)

    def test_legacy_report_association_preserves_snapshot_and_visibility(self):
        report = self.api("/v1/reports", dict(title="Legacy independent report", run_ids=[self.run["run_id"]]), "POST")
        link = self.link("report", report["id"])
        self.assertIsNone(link["snapshot"]["captured_cycle_id"])
        current = self.api("/v1/reports/"+report["id"])
        self.assertEqual(current["snapshot"], report["snapshot"])
        for client in (self.cc, self.vc):
            self.assertEqual(self.call("/"+self.cycle["id"]+"/links", client=client)["count"], 0)
            self.assertEqual(self.api("/v1/reports?audit_cycle_id="+self.cycle["id"], client=client)["count"], 0)
        self.assertEqual(self.api("/v1/reports?audit_cycle_id="+self.cycle["id"])["count"], 1)

    def test_foreign_cycle_is_rejected_and_original_apis_still_work(self):
        foreign = models.AuditCycle.objects.create(workspace=self.foreign, name="Foreign", start="2026-01-01", end="2026-12-31", created_by="foreign")
        self.report(body=dict(audit_cycle_id=str(foreign.pk)), status=404)
        report = self.api("/v1/reports", dict(title="Independent report", run_ids=[self.run["run_id"]]), "POST")
        self.assertNotIn("audit_cycle", report["snapshot"])

    def test_approved_export_captures_cycle_and_later_changes_preserve_pack(self):
        self.ready()
        report = self.report()
        self.api("/v1/reports/"+report["id"]+"/review", dict(snapshot_sha256=report["snapshot_sha256"],
            outcome="approved", reason="Independent review of the exact scope and limitations", acknowledge_limitations=True),
            "POST", client=self.rc)
        pack = self.api("/v1/reports/"+report["id"]+"/export", {}, "POST")
        original = self.api(pack["download_url"], binary=True).content
        archive = zipfile.ZipFile(io.BytesIO(original))
        self.assertEqual(json.loads(archive.read("report.json"))["snapshot"]["audit_cycle"], report["snapshot"]["audit_cycle"])
        self.update(state="closed")
        self.assertEqual(self.api(pack["download_url"], binary=True).content, original)
        self.assertEqual(self.call("/"+self.cycle["id"]+"/summary", client=self.vc)["counts"]["report"], 1)
        # Existing source-security fencing still applies even to an approved cycle report.
        self.api("/v1/assessments/"+self.case.pk+"/evidence/"+self.upload["id"]+"/quarantine",
            dict(reason="Fictional security hold"), "POST")
        self.api(pack["download_url"], status=409)

    def test_posthoc_report_scope_cannot_be_mislabelled_as_another_period(self):
        report = self.api("/v1/reports", dict(title="Quarter report", run_ids=[self.run["run_id"]]), "POST")
        self.update(start="2027-01-01", end="2027-12-31")
        self.link("report", report["id"], status=400)
        self.assertEqual(models.ComplianceReport.objects.get(pk=report["id"]).snapshot_sha256, report["snapshot_sha256"])


class AuditYearTests(CycleFixture, TestCase):
    def test_year_filter_uses_period_without_creating_cycle_and_preserves_workspace(self):
        mine = self.assessment(self.workspace, start="2024-01-01", end="2024-12-31")
        self.assessment(self.foreign, start="2024-01-01", end="2024-12-31")
        before = models.AuditCycle.objects.count()
        result = self.api("/v1/assessments?audit_year=2024")
        self.assertEqual([row["id"] for row in result], [mine.pk])
        self.assertEqual(self.api("/v1/assessments?audit_year=2023"), [])
        self.assertEqual(models.AuditCycle.objects.count(), before)

    def test_year_filters_evidence_and_latest_plan_scope(self):
        models.Assessment.objects.filter(pk=self.case.pk).update(start="2024-01-01", end="2024-12-31")
        models.PlanRevision.objects.filter(pk=self.version.pk).update(start="2024-01-01", end="2024-12-31")
        data = self.api("/v1/evidence-catalogue?audit_year=2024")
        self.assertEqual(data["count"], 1)
        self.assertEqual(self.api("/v1/evidence-catalogue?audit_year=2023")["count"], 0)
        self.assertEqual(len(self.api("/v1/plans?audit_year=2024")), 1)
        self.assertEqual(self.api("/v1/plans?audit_year=2023"), [])
        models.PlanRevision.objects.create(plan=self.plan, revision=2, name="Revised", activity="Review", application="App", environment="test", start="2025-01-01", end="2025-12-31", company_snapshot={}, created_by="fixture")
        self.assertEqual(self.api("/v1/plans?audit_year=2024"), [])

    def test_year_validation_and_cycle_intersection(self):
        self.api("/v1/assessments?audit_year=invalid", status=400)
        self.link("assessment", self.case.pk)
        self.assertEqual(self.api("/v1/assessments?audit_year=2024&audit_cycle_id="+self.cycle["id"]), [])
        self.assertEqual(len(self.api("/v1/assessments?audit_year=2026&audit_cycle_id="+self.cycle["id"])), 1)


    def test_year_filters_reports_and_manual_tasks_by_their_recorded_period(self):
        for year in (2023, 2024):
            models.ComplianceReport.objects.create(workspace=self.workspace, title=f"FY {year}", request_hash="fixture", snapshot_sha256="0"*64, created_by="fixture", snapshot={"summary":{},"audit_cycle":{"start":f"{year}-01-01","end":f"{year}-12-31"}})
            models.WorkflowActionTask.objects.create(workspace=self.workspace,title=f"FY {year}",owner=self.owner,created_by=self.owner,due_date=f"{year}-06-01")
        reports = self.api("/v1/reports?audit_year=2024")
        self.assertEqual([row["title"] for row in reports["reports"]], ["FY 2024"])
        tasks = self.api("/v1/workflow/tasks?audit_year=2023")
        self.assertEqual([row["title"] for row in tasks["tasks"]], ["FY 2023"])
