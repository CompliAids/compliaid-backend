"""Durable bulk sessions with real queue, scanner, storage and independent review."""
import json
from unittest.mock import patch

from django.conf import settings
from django.test import TestCase, override_settings
from pathlib import Path

from backend import bulk_intake, jobs, models as m, offboarding, private_storage, retention, service
from .test_audit_cycles import CycleFixture


@override_settings(LOCAL_DEV=False)
class BulkIntakeTests(CycleFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.case = self.assessment(self.workspace)
        self.raw = json.dumps([dict(kind="schedule", cadence="quarterly", entity=self.case.entity,
            application=self.case.application, environment=self.case.environment, at="2026-06-01T09:00:00+01:00")]).encode()
        self.path = "/v1/evidence-intakes"

    def entry(self, ref="file1", raw=None, **changes):
        raw = self.raw if raw is None else raw
        return dict(dict(client_ref=ref, assessment_id=self.case.pk, filename=ref+".json", sha256=service.digest(raw),
            size=len(raw), control_id="C08", period_start="2026-04-01", period_end="2026-06-30"), **changes)

    def create_intake(self, items=None, key="batch-1", client=None, **kwargs):
        return self.api(self.path, dict(title="Quarterly evidence intake", items=items or [self.entry()]), "POST",
            client=client or self.cc, key=key, **kwargs)

    def detail(self, intake, **kwargs):
        return self.api(self.path+"/"+intake["id"], **kwargs)

    def upload_item(self, item, raw=None, status=202, **kwargs):
        return self.api(item["upload_url"], self.raw if raw is None else raw, "PUT", client=kwargs.pop("client", self.cc), status=status, **kwargs)

    def refresh_item(self, intake, item, **kwargs):
        return self.api(f"{self.path}/{intake['id']}/items/{item['id']}/refresh", {}, "POST", client=self.cc, **kwargs)

    def review_item(self, intake, item, client=None, **changes):
        body = dict(base_revision=item["revision"], observation_hash=item["observation_hash"], evidence_id=item["evidence_id"],
            sha256=item["sha256"], outcome="acknowledged", reason="Read the original and reviewed all pre-check limitations",
            approve_display_name=True)
        status = changes.pop("status", 200)
        body.update(changes)
        return self.api(f"{self.path}/{intake['id']}/items/{item['id']}/review", body, "POST", client=client or self.rc, status=status)

    def ready(self):
        intake = self.create_intake()
        item = self.upload_item(intake["items"][0])
        self.assertEqual(jobs.perform_one("bulk-test", self.workspace.pk), "succeeded")
        item = self.refresh_item(intake, item)
        return intake, item

    def test_partial_success_receipts_and_individual_queued_processing(self):
        intake = self.create_intake([self.entry(), self.entry("unsupported", filename="bad.zip"), self.entry("later")])
        self.assertEqual(intake["counts"], {"waiting_upload": 2, "rejected": 1})
        item = next(i for i in intake["items"] if i["client_ref"] == "file1")
        accepted = self.upload_item(item)
        self.assertEqual(accepted["storage_state"], "quarantined")
        self.assertEqual(accepted["state"], "processing")
        rejected = next(i for i in intake["items"] if i["client_ref"] == "unsupported")
        self.upload_item(rejected, status=409)
        self.assertEqual(jobs.perform_one("bulk-test", self.workspace.pk), "succeeded")
        state = self.detail(intake)
        self.assertEqual(state["accepted"], 1)
        self.assertFalse(state["upload_complete"])
        self.assertEqual(state["counts"], dict(ready_for_review=1, rejected=1, waiting_upload=1))
        self.assertEqual(m.Confirmation.objects.count(), 0)
        self.assertEqual(m.Run.objects.count(), 0)

    def test_manifest_idempotency_and_conflicting_keys(self):
        first = self.create_intake()
        self.assertEqual(self.create_intake()["id"], first["id"])
        self.create_intake([self.entry(filename="different.json")], status=409)
        self.create_intake(client=self.client, status=409)
        self.assertEqual(m.EvidenceIntake.objects.count(), 1)
        self.api(self.path, dict(title="No key", items=[self.entry()]), "POST", client=self.cc, status=400)

    def test_upload_replay_and_duplicate_across_sessions_reuse_exact_evidence_job(self):
        first = self.create_intake()
        item = self.upload_item(first["items"][0])
        replay = self.upload_item(first["items"][0], status=200)
        self.assertEqual((item["evidence_id"], item["job_id"]), (replay["evidence_id"], replay["job_id"]))
        second = self.create_intake(key="batch-2")
        duplicate = self.upload_item(second["items"][0])
        self.assertTrue(duplicate["receipt"]["duplicate"])
        self.assertEqual(duplicate["evidence_id"], item["evidence_id"])
        self.assertEqual(m.BackgroundJob.objects.count(), 1)
        self.assertEqual(m.Evidence.objects.filter(case=self.case).count(), 1)

    def test_integrity_failure_is_persisted_and_corrected_file_can_be_uploaded(self):
        intake = self.create_intake()
        item = intake["items"][0]
        response = self.upload_item(item, raw=b"wrong", status=400)
        self.assertEqual(response["item"]["state"], "waiting_upload")
        self.assertEqual(m.Evidence.objects.filter(case=self.case).count(), 0)
        self.assertTrue(any(o["code"] == "upload_integrity_mismatch" for o in self.detail(intake)["items"][0]["observations"]))
        self.upload_item(item)
        self.upload_item(item, raw=b"wrong", status=400)
        self.assertEqual(m.Evidence.objects.filter(case=self.case).count(), 1)
        history = self.api(self.path+"/"+intake["id"]+"/history")
        self.assertEqual(sum(e["action"] == "upload_rejected" for e in history["events"]), 2)

    def test_target_and_session_tenant_isolation(self):
        foreign = self.assessment(self.foreign)
        self.create_intake([self.entry(assessment_id=foreign.pk)], status=404)
        self.assertEqual(m.EvidenceIntake.objects.count(), 0)
        intake = self.create_intake()
        self.detail(intake, client=self.xc, workspace=self.foreign.pk, status=404)
        self.upload_item(intake["items"][0], client=self.xc, workspace=self.foreign.pk, status=404)

    def test_roles_csrf_and_workspace_closure(self):
        intake = self.create_intake()
        self.detail(intake, client=self.vc)
        self.upload_item(intake["items"][0], client=self.vc, status=403)
        # Another contributor does not own the session.
        user, client = self.account("another")
        m.Membership.objects.create(workspace=self.workspace, user=user, role="contributor")
        self.upload_item(intake["items"][0], client=client, status=403)
        response = self.cc.put(intake["items"][0]["upload_url"], self.raw, content_type="application/octet-stream",
            HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(response.status_code, 403)
        m.Workspace.objects.filter(pk=self.workspace.pk).update(state="closed")
        self.upload_item(intake["items"][0], status=404)  # Existing closure policy hides the workspace from non-owners.
        self.upload_item(intake["items"][0], client=self.client, status=409)
        self.detail(intake)

    def test_manifest_limits_paths_duplicate_refs_and_control_mismatch(self):
        for changes in (dict(filename="../secret.json"), dict(filename="bad\n.json"), dict(size=True),
                        dict(size=5*1024*1024+1), dict(sha256="bad"), dict(period_end="2026-01-01")):
            self.create_intake([self.entry(**changes)], status=400)
        self.create_intake([self.entry(), self.entry()], status=400)
        self.create_intake([self.entry(str(i)) for i in range(51)], status=400)
        self.create_intake([self.entry(str(i), size=5*1024*1024) for i in range(21)], status=400)
        intake = self.create_intake([self.entry(control_id="C15")])
        self.assertEqual(intake["items"][0]["state"], "rejected")

    def test_typed_scope_and_period_observations_are_durable_not_confirmations(self):
        wrong = json.dumps([dict(kind="schedule", cadence="monthly", entity="Another entity", application=self.case.application,
            environment=self.case.environment, at="2024-01-01T09:00:00+01:00")]).encode()
        intake = self.create_intake([self.entry(raw=wrong, period_start="2024-01-01", period_end="2024-12-31")])
        self.assertEqual(next(o for o in intake["items"][0]["observations"] if o["code"] == "declared_period")["status"], "needs_review")
        item = self.upload_item(intake["items"][0], raw=wrong)
        jobs.perform_one("bulk-test", self.workspace.pk)
        current = self.refresh_item(intake, item)
        codes = {o["code"]:o for o in current["observations"]}
        self.assertEqual(codes["typed_scope"]["mismatches"], [dict(locator="record:1", field="entity")])
        self.assertEqual(codes["typed_period"]["status"], "needs_review")
        self.assertEqual(self.detail(intake)["items"][0]["observations"], current["observations"])
        self.assertEqual(m.Confirmation.objects.count(), 0)

    def test_independent_review_and_named_download_preserve_original_bytes(self):
        intake, item = self.ready()
        self.review_item(intake, item, client=self.cc, status=403)
        reviewed = self.review_item(intake, item)
        self.assertEqual(reviewed["latest_review"]["outcome"], "acknowledged")
        self.assertTrue(reviewed["requires_fact_confirmation"])
        url = f"{self.path}/{intake['id']}/items/{item['id']}/original"
        response = self.api(url, binary=True, client=self.vc)
        self.assertEqual(response.content, self.raw)
        self.assertIn("2026-04-01_2026-06-30_C08_file1.json", response["Content-Disposition"])
        v = m.Evidence.objects.get(pk=item["evidence_id"])
        self.assertEqual(v.filename, "file1.json")
        self.assertEqual(v.digest, service.digest(self.raw))
        self.assertEqual(m.Confirmation.objects.count(), 0)
        self.review_item(intake, item, status=409)
        self.api(f"/v1/assessments/{self.case.pk}/evidence/{v.pk}/quarantine", dict(reason="Fictional security hold"), "POST")
        self.api(url, status=409)

    def test_stale_prechecks_cannot_be_reviewed_and_scan_unavailable_remains_blocked(self):
        intake = self.create_intake()
        item = self.upload_item(intake["items"][0])
        self.review_item(intake, item, status=409)
        jobs.perform_one("bulk-test", self.workspace.pk)
        self.review_item(intake, item, status=409)
        refreshed = self.refresh_item(intake, item)
        self.review_item(intake, refreshed)
        # A later scanner hold invalidates the current observations and gates content.
        self.api(f"/v1/assessments/{self.case.pk}/evidence/{item['evidence_id']}/quarantine", dict(reason="Changed scan status"), "POST")
        self.review_item(intake, self.detail(intake)["items"][0], status=409)

    def test_worker_rechecks_membership_and_explicit_retry_reuses_receipt(self):
        intake = self.create_intake()
        item = self.upload_item(intake["items"][0])
        m.Membership.objects.filter(workspace=self.workspace, user=self.contributor).update(active=False)
        self.assertEqual(jobs.perform_one("bulk-test", self.workspace.pk), "failed")
        current = self.detail(intake)["items"][0]
        self.assertEqual(current["job_error_code"], "authorization_changed")
        self.assertEqual(current["state"], "attention_required")
        m.Membership.objects.filter(workspace=self.workspace, user=self.contributor).update(active=True)
        self.assertEqual(self.upload_item(intake["items"][0], status=200)["job_id"], item["job_id"])
        self.api("/v1/jobs/"+item["job_id"]+"/retry", {}, "POST", status=202)
        self.assertEqual(jobs.perform_one("bulk-retry", self.workspace.pk), "succeeded")

    def test_blob_writes_are_cleaned_up_when_receipt_transaction_rolls_back(self):
        intake = self.create_intake()
        before = set(Path(settings.PRIVATE_DOCUMENT_ROOT).rglob("*"))
        with patch("backend.bulk_intake.persist", side_effect=service.Conflict("Receipt changed")):
            self.upload_item(intake["items"][0], status=409)
        self.assertEqual(m.Evidence.objects.filter(case=self.case).count(), 0)
        self.assertEqual(m.BackgroundJob.objects.count(), 0)
        self.assertEqual({p for p in Path(settings.PRIVATE_DOCUMENT_ROOT).rglob("*") if p.is_file()}, {p for p in before if p.is_file()})

    def test_retention_reference_preview_changes_and_offboarding_export_is_scoped(self):
        intake, item = self.ready()
        selected = dict(evidence_ids=[item["evidence_id"]], export_ids=[])
        before = retention.manifest(str(self.workspace.pk), selected)
        self.review_item(intake, item)
        after = retention.manifest(str(self.workspace.pk), selected)
        self.assertNotEqual(service.canonical(before), service.canonical(after))
        target = after["targets"][0]
        self.assertEqual(target["references"]["intake_references"][0]["intake_id"], intake["id"])
        self.assertNotIn("legal_hold", target["blockers"])
        rows = offboarding.scoped_rows(self.workspace.pk, 1000000, 1000000, 1000000)
        self.assertEqual(rows["evidence_intakes"].count(), 1)
        self.assertEqual(rows["evidence_intake_reviews"].count(), 1)
        self.assertEqual(offboarding.scoped_rows(self.foreign.pk, 1000000, 1000000, 1000000)["evidence_intakes"].count(), 0)

    def test_purged_receipt_never_resurrects_content(self):
        intake, item = self.ready()
        v = m.Evidence.objects.get(pk=item["evidence_id"])
        v.status = "purged"
        v.save(update_fields=["status"])
        count = m.Evidence.objects.filter(case=self.case).count()
        replay = self.upload_item(intake["items"][0], status=200)
        self.assertEqual(replay["state"], "content_unavailable")
        self.assertEqual(m.Evidence.objects.filter(case=self.case).count(), count)

    def test_rejected_processing_does_not_hide_other_files(self):
        bad = b"not valid json"
        intake = self.create_intake([self.entry(), self.entry("bad", raw=bad)])
        good_item = next(i for i in intake["items"] if i["client_ref"] == "file1")
        bad_item = next(i for i in intake["items"] if i["client_ref"] == "bad")
        self.upload_item(good_item)
        self.upload_item(bad_item, raw=bad)
        jobs.perform_one("bulk-test", self.workspace.pk)
        jobs.perform_one("bulk-test", self.workspace.pk)
        self.assertEqual(self.detail(intake)["counts"], dict(ready_for_review=1, attention_required=1))

    def test_new_bytes_under_same_filename_create_new_version_without_changing_receipt(self):
        first = self.create_intake()
        item = self.upload_item(first["items"][0])
        changed = self.raw+b"\n"
        second = self.create_intake([self.entry(raw=changed)], key="batch-2")
        updated = self.upload_item(second["items"][0], raw=changed)
        self.assertFalse(updated["receipt"]["duplicate"])
        self.assertEqual(updated["receipt"]["version"], 2)
        self.assertNotEqual(updated["evidence_id"], item["evidence_id"])
        self.assertEqual(self.detail(first)["items"][0]["evidence_id"], item["evidence_id"])

    def test_scanner_unavailability_retains_quarantine_and_existing_job_retries(self):
        from backend.scanning import ScanUnavailable
        intake = self.create_intake()
        item = self.upload_item(intake["items"][0])
        with patch("backend.private_storage.ensure_clean", side_effect=ScanUnavailable("Fictional scanner outage")):
            self.assertEqual(jobs.perform_one("bulk-test", self.workspace.pk), "retry_wait")
        state = self.detail(intake)["items"][0]
        self.assertEqual(state["storage_state"], "quarantined")
        self.assertEqual(state["job_error_code"], "scanner_unavailable")
        self.assertEqual(m.Exhibit.objects.filter(version_id=item["evidence_id"]).count(), 0)
        current = self.refresh_item(intake, item)
        self.review_item(intake, current, status=409)

    def test_report_annex_only_captures_selected_file_provenance_and_review_actors(self):
        from backend import record_coverage
        intake, item = self.ready()
        self.review_item(intake, item)
        other = self.create_intake([self.entry("HIDDEN_FILE")], key="hidden-batch")
        coverage, evidence, sources, actors = record_coverage.build(str(self.workspace.pk), [], [], [], {item["evidence_id"]})
        self.assertEqual(len(coverage["intake_records"]), 1)
        record = coverage["intake_records"][0]
        self.assertEqual(record["intake_id"], intake["id"])
        self.assertEqual(record["evidence_id"], item["evidence_id"])
        self.assertNotIn(other["id"], str(coverage))
        self.assertIn("user:"+str(self.reviewer.pk), actors)
        self.assertIn("user:"+str(self.contributor.pk), actors)

    def test_active_delegated_grant_cannot_discover_or_modify_bulk_intakes(self):
        import base64
        from datetime import timedelta
        from django.utils import timezone
        from backend import security
        from .security_support import login
        intake = self.create_intake()
        m.MFADevice.objects.create(user=self.outsider, enabled=True, revision=1,
            encrypted_secret=security.encrypt(base64.b32encode(b"fictional-test-seed!!").decode()))
        login(self.xc, self.outsider)
        now = timezone.now()
        grant = m.AccessGrant.objects.create(workspace=self.workspace, grantee=self.outsider, kind="partner", status="active",
            revision=2, permissions=["evidence.read", "evidence.upload", "assessments.read"], scope={"workspace": True},
            starts_at=now-timedelta(minutes=1), expires_at=now+timedelta(hours=1), accepted_at=now,
            created_by=self.owner, reason="Fictional engagement")
        self.api(self.path, client=self.xc, grant=grant.pk, status=403)
        self.detail(intake, client=self.xc, grant=grant.pk, status=403)
        self.upload_item(intake["items"][0], client=self.xc, grant=grant.pk, status=403)

    def test_storage_or_incident_conflict_keeps_a_durable_per_file_observation(self):
        intake = self.create_intake()
        with patch("backend.jobs.submit_upload", side_effect=service.Conflict("Fictional processing pause")):
            self.upload_item(intake["items"][0], status=409)
        item = self.detail(intake)["items"][0]
        self.assertIsNone(item["evidence_id"])
        self.assertIn("upload_blocked", {o["code"] for o in item["observations"]})
        self.upload_item(item)

    def test_bulk_endpoints_use_existing_upload_and_download_rate_categories(self):
        from django.test import RequestFactory
        from backend import security
        rf = RequestFactory()
        self.assertEqual(security.category(rf.post(self.path)), "uploads")
        self.assertEqual(security.category(rf.put(self.path+"/session/items/file/content")), "uploads")
        self.assertEqual(security.category(rf.post(self.path+"/session/items/file/refresh")), "uploads")
        self.assertEqual(security.category(rf.get(self.path+"/session/items/file/original")), "downloads")
