"""Bounded expanded monitoring; no live networking in this suite."""
import json
import time
from unittest.mock import MagicMock,patch
from django.test import SimpleTestCase
from django.utils import timezone
from backend import models as m, jobs, posture_jobs, posture_scope, posture_fetch, domain_results
from .test_company_workflow_live import CompanyWorkflowLiveTests

class ScopeApiTests(CompanyWorkflowLiveTests):
 def asset(self):return m.PostureAsset.objects.create(workspace=self.workspace,kind="domain",identifier="example.com",owner=self.user,challenge="fixture",verified_at=timezone.now())
 def test_schema_and_explicit_scope_authorization(self):
  asset=self.asset();url=f"/v1/posture/assets/{asset.pk}/scope"
  schema=self.call("/v1/posture/schema",method="GET")
  self.assertEqual(len(schema["ports"]),29);self.assertEqual(schema["max_addresses"],2)
  for options in [{"tcp_ports":[22]},{"tcp_ports":[0],"ports_authorized":True},{"tcp_ports":[True],"ports_authorized":True},{"tcp_ports":[22,22],"ports_authorized":True},{"dkim_selectors":["wrong.example.com"]}]:
   self.call(url,{"base_revision":asset.revision,"options":options},method="PATCH",status=400)
  value=self.call(url,{"base_revision":asset.revision,"options":{"tcp_ports":[443,22],"ports_authorized":True,"dkim_selectors":["selector1"],"allow_get_fallback":True}},method="PATCH")
  self.assertEqual(value["monitoring_options"]["tcp_ports"],[22,443])
  self.call(url,{"base_revision":1,"options":{}},method="PATCH",status=409)
  m.Membership.objects.filter(workspace=self.workspace,user=self.user).update(role="viewer")
  self.call(url,{"base_revision":value["revision"],"options":{}},method="PATCH",status=403)

 def test_changed_scope_cancels_old_jobs_and_fences_publication(self):
  asset=self.asset();self.call(f"/v1/posture/assets/{asset.pk}/runs",status=202);old=jobs.claim("old-scope")
  scope={"tcp_ports":[22,80,443],"ports_authorized":True}
  value=self.call(f"/v1/posture/assets/{asset.pk}/scope",{"base_revision":1,"options":scope},method="PATCH")
  old.refresh_from_db();self.assertEqual(old.status,"cancelled");self.assertFalse(old.retryable)
  self.call(f"/v1/posture/assets/{asset.pk}/runs",status=202);job=jobs.claim("new-scope")
  self.assertEqual(job.payload["monitoring_options"]["tcp_ports"],[22,80,443])
  m.PostureAsset.objects.filter(pk=asset.pk).update(monitoring_options={})
  with self.assertRaises(PermissionError):posture_jobs.record(job)
  self.assertFalse(jobs.complete(old.pk,old.lease_token,{"host":"example.com"}))

 def test_revocation_clears_optional_port_authorization(self):
  asset=self.asset();asset.monitoring_options={"tcp_ports":[22],"ports_authorized":True};asset.save()
  response=self.call(f"/v1/posture/assets/{asset.pk}/revoke",{"base_revision":1,"reason":"Withdraw authorisation"})
  self.assertEqual(response["monitoring_options"],{})

class ExpandedProbeTests(SimpleTestCase):
 def test_scope_is_bounded_and_manual_selectors_only(self):
  for value in [{"tcp_ports":[65535],"ports_authorized":True},{"dkim_selectors":["x.y"]},{"allow_get_fallback":"yes"},{"tcp_ports":[22],"ports_authorized":False}]:
   with self.assertRaises(ValueError):posture_scope.options(value)
  self.assertEqual(posture_scope.options({})["tcp_ports"],[])

 def test_tcp_connects_only_to_pinned_addresses_and_preserves_unknown(self):
  calls=[]
  def connect(target,**kwargs):
   calls.append(target)
   if target[1]==22:raise ConnectionRefusedError()
   if target[1]==80:raise TimeoutError()
   return MagicMock()
  with patch("backend.posture_fetch.socket.create_connection",side_effect=connect):
   result=posture_fetch.port_observations(["1.1.1.1","8.8.8.8","9.9.9.9"],[22,80,443],time.monotonic()+10)
  self.assertEqual(len(calls),6);self.assertEqual(result["unassessed_addresses"],1)
  self.assertEqual({row["state"] for row in result["observations"]},{"reachable","refused","not_confirmed"})
  self.assertTrue(all(address in ["1.1.1.1","8.8.8.8"] for address,port in calls))

 def test_cookie_values_and_redirect_queries_are_not_retained(self):
  tcp=MagicMock();tcp.__enter__.return_value=tcp;stream=MagicMock()
  stream.getpeercert.return_value={"notAfter":time.strftime("%b %d %H:%M:%S %Y GMT",time.gmtime(time.time()+86400*90))}
  stream.version.return_value="TLSv1.3";stream.cipher.return_value=("TLS_AES_256_GCM_SHA384",None,None)
  stream.recv.return_value=b"HTTP/1.1 200 OK\r\nSet-Cookie: session=never-store-fixture-secret; Secure; HttpOnly; SameSite=Lax\r\nLocation: https://example.com/path?token=never-store-query\r\nX-Content-Type-Options: nosniff\r\n\r\n"
  with patch("backend.posture_fetch.socket.create_connection",return_value=tcp),patch("backend.posture_fetch.ssl.create_default_context") as context:
   context.return_value.wrap_socket.return_value=stream
   result,tls=posture_fetch.http_observation("example.com","1.1.1.1")
  self.assertNotIn("never-store",json.dumps(result));self.assertEqual(result["location"],"https://example.com/path")
  self.assertEqual(result["cookie_flags"],[{"secure":True,"http_only":True,"same_site":"lax"}])

 def test_default_has_no_tcp_scan_and_opted_in_get_fallback_is_bounded(self):
  response=MagicMock();response.__enter__.return_value=response
  response.read.return_value=json.dumps({"Status":0,"Answer":[]}).encode()
  head={"status_code":404,"headers":{},"method":"HEAD"};get={"status_code":200,"headers":{},"method":"GET"}
  with patch("backend.posture_fetch.socket.getaddrinfo",return_value=[(2,1,6,"",("1.1.1.1",443))]),patch("backend.posture_fetch.urlopen",return_value=response),patch("backend.posture_fetch.http_observation",return_value=(head,{})),patch("backend.posture_fetch.port_observations") as ports:
   result=posture_fetch.probe("example.com");ports.assert_not_called();self.assertNotIn("ports",result)
  with patch("backend.posture_fetch.socket.getaddrinfo",return_value=[(2,1,6,"",("1.1.1.1",443))]),patch("backend.posture_fetch.urlopen",return_value=response),patch("backend.posture_fetch.http_observation",side_effect=[(head,{}),(get,{})]) as http:
   result=posture_fetch.probe("example.com",{"allow_get_fallback":True,"dkim_selectors":["selector1"]})
   self.assertEqual(http.call_count,2);self.assertEqual(result["http"]["method"],"GET");self.assertEqual(result["http"]["head_status_code"],404)
   self.assertIn("DKIM:selector1",result["dns"])

 def test_expanded_email_and_header_observations_remain_contextual(self):
  value={"host":"example.com","addresses":["1.1.1.1"],"dns":{"TXT":["v=spf1 +all"],"DMARC":["v=DMARC1; p=none;"],"DKIM:selector1":["v=DKIM1; p=PUBLIC_FIXTURE"]},"coverage":[],"http":{"status_code":200,"headers":{"x-content-type-options":"nosniff"},"cookie_flags":[]}}
  rows={row["id"]:row for row in domain_results.describe(value)["checks"]}
  self.assertEqual(rows["spf"]["status"],"needs_attention");self.assertEqual(rows["dmarc"]["status"],"needs_attention")
  self.assertEqual(rows["dkim_selector1"]["status"],"passed");self.assertEqual(rows["x-content-type-options"]["status"],"passed")
  self.assertEqual(rows["cookie_flags"]["status"],"not_assessed")


def load_tests(loader,tests,pattern):
 import unittest
 return unittest.TestSuite(cls(name) for cls in (ScopeApiTests,ExpandedProbeTests) for name in cls.__dict__ if name.startswith("test_"))
