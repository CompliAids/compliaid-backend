import json
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase,Client
from django.utils import timezone
from backend import models as m

class PostureAssetTests(TestCase):
    def setUp(self):
        User=get_user_model()
        self.user=User.objects.create_user(username="owner@example.test",email="owner@example.test",password="A-passphrase-892!")
        m.AccountProfile.objects.create(user=self.user,email_verified=True)
        self.workspace=m.Workspace.objects.create(name="Test company",created_by=self.user)
        m.Membership.objects.create(workspace=self.workspace,user=self.user,role="owner")
        self.client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost");self.client.force_login(self.user)

    def call(self,path,body=None,method="POST",status=200,wid=None):
        headers={"HTTP_X_WORKSPACE_ID":str(wid or self.workspace.pk)}
        if method!="GET": headers["HTTP_X_CSRFTOKEN"]=self.client.get("/v1/auth/csrf").json()["csrfToken"]
        result=self.client.generic(method,path,json.dumps(body or {}),content_type="application/json",**headers)
        self.assertEqual(result.status_code,status,result.content)
        return result.json()

    def create(self,**changes):
        return self.call("/v1/posture/assets",dict(kind="domain",identifier="example.com",**changes))

    def test_claim_is_persistent_unverified_and_does_not_infer_risk(self):
        row=self.create();self.assertEqual(row["authorization_status"],"unverified")
        self.assertEqual(row["technical_risk"],"not_assessed")
        self.assertEqual(row["dns_name"],"_compliaid-verify.example.com")
        self.assertEqual(len(self.call("/v1/posture/assets",method="GET")["assets"]),1)
        self.call("/v1/posture/assets",dict(kind="domain",identifier="EXAMPLE.COM"),status=409)

    def test_dns_proof_is_exact_bound_and_expires(self):
        row=self.create();url="/v1/posture/assets/"+row["id"]+"/verify"
        with patch("backend.posture.dns_proof",return_value=False): self.call(url,status=400)
        with patch("backend.posture.dns_proof",return_value=True) as check:
            result=self.call(url);check.assert_called_once_with(row["dns_name"],row["dns_value"])
            self.assertEqual(result["authorization_status"],"verified")
        m.PostureAsset.objects.filter(pk=row["id"]).update(verified_at=timezone.now()-timedelta(days=31))
        self.assertEqual(self.call("/v1/posture/assets",method="GET")["assets"][0]["authorization_status"],"unverified")

    def test_invalid_domains_and_cloud_account_claims(self):
        for value in ["127.0.0.1","localhost","https://example.com","example.com/path","*.example.com","internal.local","a..com"]:
            self.call("/v1/posture/assets",dict(kind="domain",identifier=value),status=400)
        row=self.call("/v1/posture/assets",dict(kind="aws_account",identifier="123456789012"))
        self.assertIsNone(row["dns_value"]);self.assertEqual(row["authorization_status"],"unverified")

    def test_native_workspace_and_role_boundaries(self):
        row=self.create()
        foreign=m.Workspace.objects.create(name="Other company",created_by=self.user)
        m.Membership.objects.create(workspace=foreign,user=self.user,role="owner")
        self.call("/v1/posture/assets/"+row["id"]+"/verify",wid=foreign.pk,status=404)
        m.Membership.objects.filter(workspace=self.workspace,user=self.user).update(role="viewer")
        self.call("/v1/posture/assets",dict(kind="domain",identifier="other.com"),status=403)
        self.assertEqual(len(self.call("/v1/posture/assets",method="GET")["assets"]),1)

    def test_dns_outage_does_not_verify_and_csrf_is_required(self):
        row=self.create();url="/v1/posture/assets/"+row["id"]+"/verify"
        with patch("backend.posture.dns_proof",side_effect=TimeoutError): self.call(url,status=503)
        self.assertIsNone(m.PostureAsset.objects.get(pk=row["id"]).verified_at)
        response=self.client.post(url,content_type="application/json",data="{}",HTTP_X_WORKSPACE_ID=str(self.workspace.pk))
        self.assertEqual(response.status_code,403)
