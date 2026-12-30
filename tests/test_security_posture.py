"""Offline posture rules and existing authenticated evidence-intake integration."""
import base64
import copy
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from django.test import SimpleTestCase
from backend import collector_format, models, security_posture as posture, service, jobs
from backend.evidence import Invalid
from . import test_shared_compliance


def fixture(now):
    return dict(schema_version=posture.VERSION, source_mode="simulated", captured_at=now.isoformat(),
        domains=[dict(hostname="demo.example.test", dns=dict(state="observed", public_address_present=True),
            tls=dict(state="observed", hostname_valid=True, chain_valid=True, not_after=(now+timedelta(days=60)).isoformat()),
            https=dict(state="observed", hsts_max_age=31536000))],
        aws=dict(account_ref="fictional-account", s3_bpa=dict(state="observed", **dict.fromkeys(posture.BPA, True)),
            trail=dict(trail_ref="fictional-trail", observation=dict(state="observed", **dict.fromkeys(posture.TRAIL, True)))))


class SecurityPostureRules(SimpleTestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 30, 11, tzinfo=timezone.utc)
        self.snapshot = fixture(self.now)

    def evaluate(self):
        return posture.evaluate(self.snapshot, self.now)

    def outcomes(self):
        return {check["check_id"]: check["outcome"] for check in self.evaluate()["checks"]}

    def test_good_is_only_selected_declared_evidence(self):
        result = self.evaluate()
        self.assertEqual(result["counts"]["Passed"], 5)
        self.assertEqual(result["coverage"], "selected_checks_only")
        self.assertEqual(result["compliance_status"], "not_evaluated")
        self.assertFalse(result["source_claims_verified"])
        self.assertFalse(result["live_collection"])
        self.assertEqual(result["domain_scope"][0]["ownership"], "unverified")
        self.assertFalse(result["aws_scope"]["authorized_account_verified"])
        self.assertIsNone(result["last_complete_collection"])

    def test_bad_settings(self):
        self.snapshot["domains"][0]["dns"]["public_address_present"] = False
        self.snapshot["domains"][0]["tls"]["not_after"] = (self.now+timedelta(days=5)).isoformat()
        self.snapshot["domains"][0]["https"]["hsts_max_age"] = 0
        self.snapshot["aws"]["s3_bpa"]["ignore_public_acls"] = False
        self.snapshot["aws"]["trail"]["observation"]["is_logging"] = False
        self.assertEqual(self.evaluate()["counts"]["Failed"], 5)
        self.assertIn("does not establish public exposure", self.evaluate()["checks"][3]["reason"])

    def test_missing_unavailable_and_error_are_not_passes(self):
        self.snapshot["domains"][0].pop("dns")
        self.snapshot["domains"][0]["tls"] = {"state":"error"}
        self.snapshot["aws"]["s3_bpa"] = {"state":"unavailable"}
        self.snapshot["aws"]["trail"]["observation"].pop("management_read")
        self.assertEqual(self.outcomes(), {"EXT-01":"Unknown", "EXT-02":"Error", "EXT-03":"Unknown", "AWS-01":"Unavailable", "AWS-04":"Unknown"})
        self.assertEqual(self.evaluate()["coverage"], "partial")

    def test_invalid_tls_means_hsts_unknown(self):
        self.snapshot["domains"][0]["tls"]["chain_valid"] = False
        self.assertEqual(self.outcomes()["EXT-02"], "Failed")
        self.assertEqual(self.outcomes()["EXT-03"], "Unknown")

    def test_stale_and_future(self):
        self.snapshot["captured_at"] = (self.now-timedelta(hours=25)).isoformat()
        self.assertEqual(self.evaluate()["counts"]["Unknown"], 5)
        self.snapshot["captured_at"] = (self.now+timedelta(seconds=1)).isoformat()
        with self.assertRaises(Invalid): self.evaluate()

    def test_non_boolean_and_unknown_keys_rejected(self):
        original = copy.deepcopy(self.snapshot)
        for key,val in (("ignore_public_acls", "true"), ("block_public_acls", 1), ("access_key", "fictional"), ("state", "passed")):
            self.snapshot = copy.deepcopy(original)
            self.snapshot["aws"]["s3_bpa"][key] = val
            with self.subTest(key=key), self.assertRaises(Invalid): self.evaluate()

    def test_scope_rejects_urls_ips_wildcards_duplicates(self):
        for value in ("http://example.test", "*.example.test", "127.0.0.1", "::1", "a.example.test:443", "a..test", "user@example.test"):
            self.snapshot["domains"][0]["hostname"] = value
            with self.subTest(value=value), self.assertRaises(Invalid): self.evaluate()
        self.snapshot["domains"][0]["hostname"] = "Demo.example.test."
        self.snapshot["domains"].append({"hostname":"demo.example.test"})
        with self.assertRaises(Invalid): self.evaluate()

    def test_never_connects_to_network(self):
        with patch("socket.getaddrinfo", side_effect=AssertionError("unexpected network")), patch("socket.create_connection", side_effect=AssertionError("unexpected network")):
            self.assertEqual(self.evaluate()["counts"]["Passed"], 5)

    def test_empty_and_live_rejected(self):
        self.snapshot.pop("domains"); self.snapshot.pop("aws")
        with self.assertRaises(Invalid): self.evaluate()
        self.snapshot = fixture(self.now); self.snapshot["source_mode"] = "live"
        with self.assertRaises(Invalid): self.evaluate()


class SecurityPostureAPITests(test_shared_compliance.SharedComplianceTests):
    @property
    def path(self): return f"/assessments/{self.a}/security-posture"

    def sample(self): return fixture(datetime.now(timezone.utc)-timedelta(seconds=1))

    def test_posture_preview_is_scoped_and_not_a_compliance_decision(self):
        before = (models.Evidence.objects.count(), models.Run.objects.count(), models.Confirmation.objects.count())
        self.assertFalse(self.call(self.path+"/schema")["live_collection"])
        result = self.call(self.path+"/preview", self.sample(), "POST")
        self.assertEqual(result["assessment_id"], self.a)
        self.assertEqual(result["workspace_id"], str(self.workspace.pk))
        self.assertEqual(result["counts"]["Passed"], 5)
        self.assertEqual(before, (models.Evidence.objects.count(), models.Run.objects.count(), models.Confirmation.objects.count()))
        self.call(self.path+"/preview", self.sample(), "POST", actor="viewer", status=403)
        self.call(self.path+"/preview", self.sample(), "POST", actor="outsider", wid=self.foreign.pk, status=404)
        self.call(self.path+"/preview", b'{"schema_version":1,"schema_version":2}', "POST", status=400)
        grant = self.grant([self.a], ["assessments.read", "evidence.read", "collectors.read"])
        self.call(self.path+"/preview", self.sample(), "POST", actor="partner", grant=grant, status=403)

    def test_posture_bundle_uses_existing_quarantine_and_review(self):
        self.assertFalse(models.CollectorBundle.objects.exists())
        sample = self.sample()
        sample["aws"]["s3_bpa"] = {"state":"unavailable"}
        result = self.call(self.path+"/bundle", sample, "POST")
        self.assertFalse(result["uploaded"])
        self.assertFalse(models.CollectorBundle.objects.exists())
        data = base64.b64decode(result["archive_base64"])
        manifest, files = collector_format.parse(data, dict(self.scope, workspace=str(self.workspace.pk), id=self.a))
        self.assertIn("simulated_evidence", manifest["warnings"])
        self.assertIn("partial_collection", manifest["warnings"])
        self.assertTrue(all(row["source_mode"]=="simulated" and not row["source_claims_verified"] for row in json.loads(files["posture"])))
        receipt = result["preview"]
        headers = dict(HTTP_X_WORKSPACE_ID=str(self.workspace.pk), HTTP_X_CSRFTOKEN=self.client.get("/v1/auth/csrf").json()["csrfToken"],
            HTTP_X_CUSTOMER_UPLOAD_APPROVED="true", HTTP_X_COLLECTOR_BUNDLE_ID=manifest["bundle_id"],
            HTTP_X_BUNDLE_SHA256=receipt["archive_sha256"], HTTP_X_MANIFEST_SHA256=receipt["manifest_sha256"], HTTP_X_PREVIEW_SHA256=receipt["preview_sha256"])
        response = self.client.generic("POST", result["upload_url"], data=data, content_type="application/zip", **headers)
        self.assertEqual(response.status_code, 202, response.content[:1400])
        item = response.json()
        self.assertEqual(jobs.perform_one("posture-parent", str(self.workspace.pk)), "succeeded")
        self.assertEqual(jobs.perform_one("posture-child", str(self.workspace.pk)), "succeeded")
        current = self.call(f"/assessments/{self.a}/collector-bundles/{item['id']}")
        self.assertEqual(current["status"], "ready_for_review")
        self.assertFalse(current["source_claims_verified"])
        self.assertFalse(models.Confirmation.objects.exists())
        self.assertFalse(models.Run.objects.exists())
