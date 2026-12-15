from .security_support import login as security_login
"""Report snapshots and ZIP downloads through authenticated, CSRF-enforced APIs."""
import io
import json
from datetime import timedelta
from unittest.mock import patch
from uuid import uuid4
import zipfile

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.utils import timezone
from pypdf import PdfReader

from backend import jobs, library, models, planning, service
from .private_support import PrivateStorageTestMixin, evidence_path, pack_path


@override_settings(LOCAL_DEV=False)
class ReportingTests(PrivateStorageTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.author, self.ac = self.account("author")
        self.approver, self.pc = self.account("approver")
        self.owner, self.oc = self.account("uploader")
        self.viewer, self.vc = self.account("viewer")
        self.other, self.xc = self.account("other")
        self.workspace = models.Workspace.objects.create(name="Report fixture", created_by=self.author)
        self.other_workspace = models.Workspace.objects.create(name="Other workspace", created_by=self.other)
        for user, role in ((self.author,"owner"),(self.approver,"reviewer"),(self.owner,"contributor"),(self.viewer,"viewer")):
            models.Membership.objects.create(workspace=self.workspace, user=user, role=role)
        models.Membership.objects.create(workspace=self.other_workspace, user=self.other, role="owner")
        source = next((library.ROOT / "library/PDFs").glob("B02_*.pdf"))
        models.Edition.objects.create(hash=planning.B02, title="CBN bank framework 2024", ids="B02", format=".pdf",
            quality="research_copy", original=source.read_bytes())
        pdf = PdfReader(source)
        for loc, page in (("III.1.1.b",34),("page:5",5)):
            models.Passage.objects.create(id=planning.B02+"/"+loc, edition_id=planning.B02, page=page,
                locator=loc, text=pdf.pages[page-1].extract_text(), quality="extracted")
        models.ProvisionHistory.objects.create(series="B02.III.1.1.b", start_date="2024-07-01",
            passage_id=planning.B02+"/III.1.1.b", date_basis_id=planning.B02+"/page:5", recorded_by="fixture", rationale="Test")
        models.Control.objects.create(id="C08", title="Access review", mapping="B02", owner_evidence="", procedure="")
        self.scope = dict(entity="Fictional Report Bank Ltd", application="Settlement Desk", environment="production",
            start="2026-04-01", end="2026-06-30")
        self.case = self.call("/assessments", self.scope, "POST", self.oc)["id"]
        self.casepath = "/assessments/"+self.case
        rows = [dict(kind="licence", **{"class":"payment service bank"}), dict(kind="schedule",cadence="quarterly"),
            dict(kind="full_roster",pair_count=1), dict(kind="grant",account="U1",permission="approve"),
            dict(kind="decision",account="U1",permission="approve",action="remove",reason="No longer required",reviewer="R1")]
        self.rows = [{**r, **{k:self.scope[k] for k in ("entity","application","environment")},
                      "at":"2026-06-20T09:00:00+01:00"} for r in rows]
        self.original = json.dumps(self.rows).encode()
        self.evidence = self.call(self.casepath+"/evidence?filename=access-review.json", self.original, "POST", self.oc)
        preview = self.call(self.casepath+"/evaluate", {}, "POST")
        self.source = self.call(self.casepath+"/evaluate", preview["confirmation_input"], "POST")
        self.task = self.call(self.casepath+"/runs/"+self.source["run_id"]+"/tasks", dict(owner_user_id=self.owner.pk,
            due_date=(timezone.localdate()+timedelta(days=3)).isoformat()), "POST")["tasks"][0]

    def account(self, name):
        user = get_user_model().objects.create(username=name+"@example.com", email=name+"@example.com")
        models.AccountProfile.objects.create(user=user, email_verified=True)
        client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost")
        security_login(client,user)
        return user, client

    def call(self, path, body=None, method="GET", client=None, status=200, workspace=None, key=None, binary=False):
        client = client or self.ac
        headers = {"HTTP_X_WORKSPACE_ID":str(workspace or self.workspace.pk)}
        if method != "GET":
            headers["HTTP_X_CSRFTOKEN"] = client.get("/v1/auth/csrf").json()["csrfToken"]
        if key:
            headers["HTTP_IDEMPOTENCY_KEY"] = key
        raw = body if isinstance(body, bytes) else json.dumps(body or {})
        response = client.generic(method, path if path.startswith("/v1/") else "/v1"+path, data=raw,
            content_type="application/octet-stream" if isinstance(body,bytes) else "application/json", **headers)
        self.assertEqual(response.status_code, status, response.content[:800])
        return response if binary else response.json()

    def report(self, **kwargs):
        body = dict(title="Fictional access-review audit report", run_ids=[self.source["run_id"]])
        body.update(kwargs.pop("body", {}))
        return self.call("/reports", body, "POST", **kwargs)

    def approve(self, report, outcome="approved", **kwargs):
        body = dict(snapshot_sha256=report["snapshot_sha256"], outcome=outcome,
            reason="Reviewed the exact historical scope and all outstanding limitations", acknowledge_limitations=True)
        body.update(kwargs.pop("body", {}))
        return self.call("/reports/"+report["id"]+"/review", body, "POST", kwargs.pop("client", self.pc), **kwargs)

    def export(self, report, **kwargs):
        return self.call("/reports/"+report["id"]+"/export", {}, "POST", **kwargs)

    def test_snapshot_summary_independent_approval_and_verified_zip_manifest(self):
        report = self.report()
        self.assertEqual(report["status"], "draft")
        self.assertEqual(report["summary"]["missing_evidence"], 1)
        self.assertEqual(report["summary"]["open_tasks"], 1)
        self.assertEqual(report["snapshot_sha256"], service.digest(service.canonical(report["snapshot"]).encode()))
        self.export(report, status=409)
        report = self.approve(report)
        self.assertEqual(report["status"], "approved")
        pack = self.export(report)
        self.assertEqual(self.export(report)["id"], pack["id"])
        response = self.call(pack["download_url"], binary=True)
        self.assertEqual(response["Content-Type"], "application/zip")
        self.assertEqual(response["X-Content-SHA256"], service.digest(response.content))
        self.assertEqual(pack["sha256"], response["X-Content-SHA256"])
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        manifest = json.loads(archive.read("manifest.json"))
        self.assertEqual(manifest, pack["manifest"])

        self.assertEqual(set(archive.namelist()), {f["path"] for f in manifest["files"]} | {"manifest.json"})
        for entry in manifest["files"]:
            raw = archive.read(entry["path"])
            self.assertEqual((len(raw), service.digest(raw)), (entry["size"], entry["sha256"]))
            self.assertNotIn("..", entry["path"].split("/"))
            self.assertFalse(entry["path"].startswith("/"))
        index = json.loads(archive.read("evidence/index.json"))
        self.assertEqual(archive.read(index[0]["archive_path"]), self.original)
        self.assertEqual(index[0]["id"], self.evidence["id"])
        self.assertEqual(service.digest(archive.read("sources/"+planning.B02+".pdf")), planning.B02)
        saved = json.loads(archive.read("report.json"))
        self.assertEqual(saved["snapshot"]["assessment_runs"][0]["report"]["legal_review"], "pending")
        self.assertIn("Limitations", archive.read("summary.txt").decode())
        self.assertEqual(models.AuditPack.objects.count(), 1)
        self.assertTrue(models.AccessEvent.objects.filter(operation="export_downloaded").exists())
        quarantine_path = self.casepath+"/evidence/"+self.evidence["id"]
        self.call(quarantine_path+"/quarantine", {"reason":"Fixture security hold"}, "POST")
        self.call(pack["download_url"], status=409)
        self.call(quarantine_path+"/scan", {}, "POST", status=202)
        self.assertEqual(jobs.perform_one("fixture-scan"), "succeeded")
        self.assertEqual(self.call(pack["download_url"], binary=True).content, response.content)

    def test_generated_pack_can_receive_a_real_detached_signature_without_changing_zip(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from backend import signature_format as fmt, security
        import base64
        report=self.approve(self.report());pack=self.export(report)
        original=self.call(pack['download_url'],binary=True).content
        models.MFADevice.objects.create(user=self.approver,enabled=True,revision=1,encrypted_secret=security.encrypt(base64.b32encode(b'fictional-signing-seed').decode()))
        security_login(self.pc,self.approver)
        private=Ed25519PrivateKey.generate()
        def proof(challenge): return dict(challenge_id=challenge['challenge_id'],signature=fmt.b64(private.sign(base64.b64decode(challenge['signing_bytes_base64']))),acknowledge_signing=True)
        challenge=self.call('/auth/signing-keys/challenges',dict(public_key=fmt.b64(private.public_key().public_bytes_raw()),label='Fictional review key'),'POST',self.pc)
        key=self.call('/auth/signing-keys',proof(challenge),'POST',self.pc)
        challenge=self.call('/reports/'+report['id']+'/signatures/challenges',dict(key_id=key['id'],reason='Reviewed the exact pack and its outstanding findings',acknowledge_limits=True),'POST',self.pc)
        signed=self.call('/reports/'+report['id']+'/signatures',proof(challenge),'POST',self.pc)
        self.assertTrue(fmt.verify({k:signed[k] for k in ('payload','public_key','signature','sha256')}))
        self.assertEqual(signed['payload']['archive_sha256'],pack['sha256'])
        self.assertEqual(self.call(pack['download_url'],binary=True).content,original)
        self.assertEqual(signed['legal_acceptance'],'pending_professional_review')

    def test_idempotency_frozen_snapshot_and_replacement_report(self):
        report = self.report(key="fixture-request")
        old_hash = report["snapshot_sha256"]
        self.call("/tasks/"+self.task["id"], dict(base_revision=1, due_date="2026-12-31"), "PATCH")
        self.assertEqual(self.report(key="fixture-request")["snapshot_sha256"], old_hash)
        self.assertEqual(self.call("/reports/"+report["id"])["snapshot"], report["snapshot"])
        self.report(key="fixture-request", body={"title":"Different request"}, status=409)
        updated = self.report(body={"supersedes_id":report["id"]})
        self.assertEqual(updated["supersedes_id"], report["id"])
        self.assertNotEqual(updated["snapshot_sha256"], old_hash)
        self.assertEqual(updated["snapshot"]["remediation"][0]["due_date"], "2026-12-31")

    def test_approval_requires_snapshot_hash_independence_and_explicit_limitations(self):
        report = self.report()
        self.approve(report, client=self.ac, status=403)
        self.approve(report, body={"snapshot_sha256":"bad-hash"}, status=409)
        self.approve(report, body={"acknowledge_limitations":False}, status=400)
        # Author is a different reviewer, but the original evidence uploader still cannot approve.
        models.Membership.objects.filter(user=self.owner, workspace=self.workspace).update(role="reviewer")
        self.approve(report, client=self.oc, status=403)
        self.approve(report, outcome="returned")
        self.approve(report, status=409)
        self.export(report, status=409)
        self.assertEqual(models.ReportDecision.objects.count(), 1)

    def test_draft_visibility_workspace_isolation_and_csrf(self):
        report = self.report()
        self.report(client=self.oc, status=403)
        self.call("/reports/"+report["id"], client=self.vc, status=404)
        self.assertEqual(self.call("/reports", client=self.vc)["reports"], [])
        self.call("/reports/"+report["id"], client=self.xc, workspace=self.other_workspace.pk, status=404)
        self.call("/reports", dict(title="Foreign run", run_ids=[self.source["run_id"]]), "POST", self.xc,
            workspace=self.other_workspace.pk, status=404)
        response = self.pc.post("/v1/reports/"+report["id"]+"/review", data="{}", content_type="application/json",
            HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(response.status_code, 403)
        self.approve(report)
        self.assertEqual(self.call("/reports/"+report["id"], client=self.vc)["status"], "approved")
        self.assertEqual(len(self.call("/reports", client=self.vc)["reports"]), 1)

    def test_download_grants_expiry_revocation_and_membership_are_enforced(self):
        report = self.approve(self.report())
        pack = self.export(report)
        self.call(pack["download_url"], client=self.vc, status=403)
        path = "/reports/"+report["id"]+"/download-grants"
        body = dict(user_id=self.viewer.pk, expires_at=(timezone.now()+timedelta(hours=2)).isoformat(), reason="Fictional auditor access")
        self.call(path, body, "POST", self.pc, status=403)  # Reviewer is not a workspace manager.
        self.call(path, {**body,"user_id":self.other.pk}, "POST", status=400)
        self.call(path, {**body,"expires_at":(timezone.now()+timedelta(days=31)).isoformat()}, "POST", status=400)
        grant = self.call(path, body, "POST")
        self.call(pack["download_url"], client=self.vc, binary=True)
        models.ReportDownloadGrant.objects.filter(pk=grant["id"]).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.call(pack["download_url"], client=self.vc, status=403)
        grant = self.call(path, body, "POST")
        self.call(path+"/"+grant["id"], {}, "DELETE")
        self.call(pack["download_url"], client=self.vc, status=403)
        self.call(path, body, "POST")
        models.Membership.objects.filter(user=self.viewer, workspace=self.workspace).update(active=False)
        self.call(pack["download_url"], client=self.vc, status=404)

    def test_withdrawal_blocks_downloads_and_keeps_export_and_review_history(self):
        report = self.approve(self.report())
        pack = self.export(report)
        path = "/reports/"+report["id"]+"/withdraw"
        self.call(path, {"reason":"Correction needed"}, "POST", self.pc, status=403)
        withdrawn = self.call(path, {"reason":"Correction needed"}, "POST")
        self.assertEqual(withdrawn["status"], "withdrawn")
        self.call(pack["download_url"], status=409)
        self.export(report, status=409)
        self.assertEqual(self.call("/reports", client=self.vc)["reports"], [])
        self.assertEqual((models.AuditPack.objects.count(),models.ReportDecision.objects.count(),models.ReportWithdrawal.objects.count()), (1,1,1))

    def test_tampered_evidence_sources_snapshots_and_archive_are_blocked(self):
        report = self.approve(self.report())
        evidence_path(self.evidence["id"]).write_bytes(b"tampered")
        self.export(report, status=409)
        self.assertFalse(models.AuditPack.objects.exists())
        evidence_path(self.evidence["id"]).write_bytes(self.original)
        edition = models.Edition.objects.get(pk=planning.B02)
        models.Edition.objects.filter(pk=edition.pk).update(original=b"tampered source")
        self.export(report, status=409)
        models.Edition.objects.filter(pk=edition.pk).update(original=edition.original)
        pack = self.export(report)
        pack_path().write_bytes(b"tampered ZIP")
        self.call(pack["download_url"], status=409)
        draft = self.report()
        changed = {**draft["snapshot"], "title":"tampered snapshot"}
        models.ComplianceReport.objects.filter(pk=draft["id"]).update(snapshot=changed)
        self.approve(draft, status=409)

    def test_closed_fix_and_linked_retest_are_preserved_with_both_evidence_versions(self):
        old_report = self.report()
        fixed = self.rows + [{**self.rows[-1], "kind":"effective_state", "state":"absent", "at":"2026-06-20T10:00:00+01:00"}]
        uploaded = self.call(self.casepath+"/evidence?filename=access-review.json", json.dumps(fixed).encode(), "POST", self.oc)
        taskpath = "/tasks/"+self.task["id"]
        task = self.call(taskpath+"/submissions", dict(base_revision=1, note="Fix fixture", evidence_versions=[uploaded["id"]]), "POST", self.oc)
        subpath = taskpath+"/submissions/"+task["submissions"][-1]["id"]
        preview = self.call(self.casepath+"/evaluate", {}, "POST")
        task = self.call(subpath+"/retest", dict(base_revision=task["revision"], confirmation=preview["confirmation_input"]), "POST")
        self.call(subpath+"/review", dict(base_revision=task["revision"], outcome="accept", reason="Effective absence checked"), "POST")
        report = self.report()
        self.assertEqual(report["summary"]["linked_retests"], 1)
        self.assertEqual(report["summary"]["open_tasks"], 0)
        self.assertEqual(report["summary"]["missing_evidence"], 1)  # Original selected run retains its finding.
        self.assertEqual(len(report["snapshot"]["evidence"]), 2)
        history = report["snapshot"]["remediation"][0]
        self.assertEqual(history["submissions"][0]["review"]["outcome"], "accept")
        self.assertEqual(history["submissions"][0]["retest"]["resolved"], True)
        self.assertEqual(self.call("/reports/"+old_report["id"])["summary"]["open_tasks"], 1)
        pack = self.export(self.approve(report))
        self.assertEqual(len([f for f in pack["manifest"]["files"] if f["path"].startswith("assessments/")]), 2)
        retest_id = history["submissions"][0]["retest"]["run_id"]
        current_report = self.report(body={"run_ids":[retest_id]})
        self.assertEqual(current_report["summary"]["missing_evidence"], 0)
        self.assertEqual(current_report["summary"]["linked_baselines"], 1)
        self.assertEqual(current_report["summary"]["tasks"], 1)
        self.assertEqual({e["purpose"] for e in current_report["snapshot"]["assessment_runs"]}, {"selected","linked_baseline"})

    def test_report_input_bounds_unknown_ids_and_export_size_rollback(self):
        for body in ({"run_ids":[]}, {"run_ids":[self.source["run_id"]]*2}, {"run_ids":[{}]}, {"supersedes_id":False}):
            self.report(body=body, status=400)
        self.report(body={"run_ids":[uuid4().hex]}, status=404)
        with patch("backend.reporting.MAX_BYTES", 100):
            self.report(status=400)
        self.assertEqual(models.ComplianceReport.objects.count(), 0)
        report = self.approve(self.report())
        with patch("backend.reporting.MAX_BYTES", 100):
            self.export(report, status=400)
        self.assertEqual(models.AuditPack.objects.count(), 0)

    def test_optional_plan_and_company_snapshots_are_included(self):
        company = self.call("/organisations", dict(legal_name=self.scope["entity"], registration_number="TEST-RC-1", country="Nigeria",
            registered_address="Test address", business_activities="Banking", contact_name="Test owner",
            contact_email="author@example.com", representative_authority="Fictional board resolution"), "POST")
        plan = self.call("/plans", dict(organisation_id=company["id"], name="Fictional report plan", activity="Banking",
            application=self.scope["application"], environment="production", start=self.scope["start"], end=self.scope["end"]), "POST")
        self.call("/plans/"+plan["id"]+"/items", dict(control_id="C08"), "POST")
        report = self.report(body={"plan_ids":[plan["id"]]})
        saved = report["snapshot"]["plans"][0]
        self.assertEqual(saved["scope"]["company_snapshot"]["legal_name"], self.scope["entity"])
        self.assertEqual(saved["controls"][0]["applicability"], "unresolved")
        pack = self.export(self.approve(report))
        response = self.call(pack["download_url"], binary=True)
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        self.assertEqual(json.loads(archive.read("plans.json")), report["snapshot"]["plans"])

    def test_export_keeps_original_evidence_after_new_upload_and_later_run_signoff(self):
        report = self.report()
        self.call(self.casepath+"/runs/"+self.source["run_id"]+"/review",
            dict(outcome="accepted", reason="Independent assessment sign-off"), "POST", self.pc)
        replacement = self.call(self.casepath+"/evidence?filename=access-review.json",
            json.dumps(self.rows[:2]).encode(), "POST", self.oc)
        pack = self.export(self.approve(report))
        archive = zipfile.ZipFile(io.BytesIO(self.call(pack["download_url"], binary=True).content))
        refs = json.loads(archive.read("evidence/index.json"))
        self.assertEqual([r["id"] for r in refs], [self.evidence["id"]])
        self.assertNotIn(replacement["id"], [r["id"] for r in refs])
        old = self.call("/reports/"+report["id"])["snapshot"]["assessment_runs"][0]
        self.assertEqual(old["report"]["review_status"], "awaiting_review")
        new = self.report()["snapshot"]["assessment_runs"][0]
        self.assertEqual(new["report"]["review_status"], "accepted")

    def test_role_changes_and_revoked_memberships_apply_to_existing_report_sessions(self):
        report = self.approve(self.report())
        pack = self.export(report)
        models.Membership.objects.filter(user=self.approver, workspace=self.workspace).update(role="contributor")
        self.call(pack["download_url"], client=self.pc, status=403)
        self.call("/reports", dict(title="New report", run_ids=[self.source["run_id"]]), "POST", self.pc, status=403)
        models.Membership.objects.filter(user=self.author, workspace=self.workspace).update(active=False)
        self.call(pack["download_url"], status=404)

    def test_list_status_pagination_and_missing_export(self):
        first, second = self.report(), self.report()
        self.approve(second)
        self.assertEqual(self.call("/reports?status=draft")["count"], 1)
        self.assertEqual(self.call("/reports?limit=1&offset=1")["reports"][0]["id"], first["id"])
        self.assertEqual(self.call("/reports?status=approved", client=self.vc)["count"], 1)
        self.call("/reports/"+second["id"]+"/export", status=404)
        for query in ("?status=bad", "?limit=0", "?limit=no", "?offset=-1"):
            self.call("/reports"+query, status=400)
