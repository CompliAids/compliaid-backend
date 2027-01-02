"""Readable domain results preserve missing/unknown/error boundaries."""
import json
from unittest.mock import Mock, patch
from django.test import SimpleTestCase
from backend import domain_results, posture_fetch

def observation(code=404):
 return {"host":"example.com","captured_at":"2026-12-31T19:21:09+00:00","addresses":["93.184.216.34"],
 "dns":{"CAA":[],"DMARC":[],"MX":["10 mail.example.com."]},
 "coverage":[{"check":"CAA","status":"collected","rcode":0},{"check":"DMARC","status":"no_record","rcode":3}],
 "tls":{"certificate_verified":True,"certificate_expires_at":"2027-02-22T03:42:47+00:00","days_until_expiry":52},
 "http":{"status_code":code,"hsts":None,"csp":None,"method":"HEAD"},"findings":[],
 "posture_evaluation":{"checks":[{"check_id":"EXT-02","outcome":"Passed"},{"check_id":"EXT-03","outcome":"Unknown"}]}}

class DomainResultTests(SimpleTestCase):
 def test_404_explains_partial_results_even_without_automatic_findings(self):
  summary=domain_results.describe(observation())
  self.assertEqual(summary["counts"],{"passed":2,"missing":2,"needs_attention":1,"not_assessed":2})
  rows={row["id"]:row for row in summary["checks"]}
  self.assertIn("404",rows["http"]["detail"])
  self.assertIn("Cloudflare",rows["http"]["next_step"])
  self.assertEqual(rows["hsts"]["status"],"not_assessed")
  self.assertEqual(rows["csp"]["status"],"not_assessed")
  self.assertIn("optional",rows["caa"]["next_step"])
  self.assertEqual(summary["automatic_findings_count"],0)
  self.assertEqual(summary["status"],"needs_attention")

 def test_successful_page_with_missing_headers_needs_attention(self):
  summary=domain_results.describe(observation(200));rows={row["id"]:row for row in summary["checks"]}
  self.assertEqual(rows["http"]["status"],"passed")
  self.assertEqual(rows["hsts"]["status"],"needs_attention")
  self.assertEqual(rows["csp"]["status"],"needs_attention")

 def test_dns_failure_and_missing_collection_are_not_missing_records(self):
  value=observation();value["coverage"]=[{"check":"CAA","status":"not_collected","rcode":2}];value["dns"].pop("DMARC")
  rows={row["id"]:row for row in domain_results.describe(value)["checks"]}
  self.assertEqual(rows["caa"]["status"],"not_assessed")
  self.assertEqual(rows["dmarc"]["status"],"not_assessed")

 def test_redirect_and_method_rejection_have_distinct_next_steps(self):
  for code,phrase in [(301,"redirect"),(405,"HEAD")]:
   row=next(row for row in domain_results.describe(observation(code))["checks"] if row["id"]=="http")
   self.assertIn(phrase,row["detail"])
   self.assertEqual(row["status"],"needs_attention")

 def test_dns_empty_answer_and_resolver_error_are_distinguished(self):
  response=Mock();response.__enter__=Mock(return_value=response);response.__exit__=Mock(return_value=False)
  response.read.return_value=json.dumps({"Status":0,"Answer":[]}).encode()
  with patch("backend.posture_fetch.socket.getaddrinfo",return_value=[(2,1,6,"",("93.184.216.34",443))]),patch("backend.posture_fetch.urlopen",return_value=response),patch("backend.posture_fetch.socket.create_connection",side_effect=TimeoutError):
   result=posture_fetch.probe("example.com")
   self.assertEqual(result["coverage"][0]["status"],"no_record")
   response.read.return_value=json.dumps({"Status":2}).encode()
   result=posture_fetch.probe("example.com")
   self.assertEqual(result["coverage"][0]["status"],"not_collected")
   self.assertEqual(result["coverage"][0]["reason"],"dns_lookup_failed")
