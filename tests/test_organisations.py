import json

from django.test import Client, TestCase, override_settings
from django.contrib.auth import get_user_model
from .security_support import login

from backend import models, service


@override_settings(LOCAL_DEV=False)
class OrganisationApiTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True,HTTP_HOST="localhost")
        self.clients={}; self.users={}; self.workspace=None
        for actor,role in (("owner","contributor"),("reviewer","reviewer"),("other","reviewer")):
            user=get_user_model().objects.create(username=actor+'@example.com',email=actor+'@example.com')
            models.AccountProfile.objects.create(user=user,email_verified=True)
            self.users[actor]=user
            if self.workspace is None: self.workspace=models.Workspace.objects.create(name='Tenant A',created_by=user)
            workspace=models.Workspace.objects.create(name='Tenant B',created_by=user) if actor=='other' else self.workspace
            models.Membership.objects.create(user=user,workspace=workspace,role=role)
            client=Client(enforce_csrf_checks=True,HTTP_HOST='localhost',HTTP_X_WORKSPACE_ID=str(workspace.pk))
            login(client,user); self.clients[actor]=client
        self.profile = dict(legal_name="Fictional Ledger Ltd",registration_number="TEST-RC-001",country="Nigeria",
            registered_address="1 Fictional Street, Lagos",business_activities="Payment services",
            contact_name="Test representative",contact_email="contact@example.com",
            representative_authority="Director authorised by the fictional board resolution.")
        self.licence = dict(issuer="CBN",licence_class="Payment solution service provider",identifier="TEST-LIC-01",
                            activities="Payment solution services",valid_from="2026-01-01",valid_until="2026-12-31")
        self.source = dict(url="https://example.com/fictional-register",description="Fictional test source",
                           checked_on="2026-01-01")

    def call(self, method, path, body=None, actor="owner", status=200):
        client=self.clients.get(actor,self.client)
        csrf=client.get('/v1/auth/csrf').json()['csrfToken']
        response = client.generic(method,"/v1/organisations"+path,
            data=json.dumps(body or {}),content_type="application/json",HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code,status,response.content)
        return response.json()

    def create(self):
        return self.call("POST","",self.profile)["id"]

    def test_company_verification_and_revision_history(self):
        oid = self.create()
        path = "/"+oid
        self.assertEqual(self.call("GET",path)["profile"]["status"],"draft")
        self.call("POST",path+"/review",dict(revision=1,outcome="verified",reason="Checked"),"reviewer",409)
        self.call("POST",path+"/submit",dict(revision=1))
        self.assertEqual(self.call("POST",path+"/submit",dict(revision=1))["status"],"under_review")
        review=dict(revision=1,outcome="verified",reason="Compared legal identity and representative authority.",
                    sources=[self.source])
        self.call("POST",path+"/review",review,status=403)
        self.call("POST",path+"/review",{**review,"sources":[]},"reviewer",400)
        self.call("POST",path+"/review",{**review,"sources":[{**self.source,"url":"javascript:alert(1)"}]},"reviewer",400)
        accepted=self.call("POST",path+"/review",review,"reviewer")
        self.assertEqual(accepted["verification"]["reviewer"],"user:"+str(self.users['reviewer'].pk))
        self.call("POST",path+"/review",review,"reviewer",409)
        self.call("PUT",path,{**self.profile,"legal_name":"Fictional Ledger Services Ltd","base_revision":1})
        self.call("PUT",path,{**self.profile,"base_revision":1},status=409)
        current=self.call("GET",path)["profile"]
        self.assertEqual(current["status"],"draft")
        self.assertIsNone(current["verification"])
        history=self.call("GET",path+"/history")
        self.assertEqual([r["revision"] for r in history],[1,2])
        self.assertEqual(history[0]["verification"]["sources"],[self.source])
        self.assertEqual(history[0]["legal_name"],self.profile["legal_name"])
        self.assertTrue(models.AccessEvent.objects.filter(operation="verification_verified",workspace=str(self.workspace.pk)).exists())

    def test_licence_validity_revisions_and_mapping_pending(self):
        path="/"+self.create()+"/licences"
        self.call("POST",path,{**self.licence,"valid_until":"2025-01-01"},status=400)
        self.assertEqual(self.call("GET",path),[])
        created=self.call("POST",path,self.licence)
        licence_path=path+"/"+created["id"]
        self.call("POST",licence_path+"/submit",{"revision":1})
        self.call("POST",licence_path+"/review",dict(revision=1,outcome="returned",reason="Supply a dated record."),"reviewer")
        self.call("POST",licence_path+"/submit",{"revision":1},status=409)
        self.call("PUT",licence_path,{**self.licence,"base_revision":1,"valid_until":"2026-02-01"})
        self.call("POST",licence_path+"/submit",{"revision":2})
        verified=self.call("POST",licence_path+"/review",dict(revision=2,outcome="verified",
            reason="Checked historical licence validity only.",sources=[self.source]),"reviewer")
        self.assertEqual(verified["legal_review"],"pending")
        self.assertEqual(verified["applicability"],"confirm by licence")
        self.assertTrue(verified["expired_as_of_today"])
        history=self.call("GET",licence_path+"/history")
        self.assertEqual([r["status"] for r in history],["returned","verified"])

    def test_isolation_invalid_payloads_and_atomic_rollback(self):
        self.call("POST","",{**self.profile,"contact_email":"broken"},status=400)
        self.assertFalse(models.Organisation.objects.exists())
        oid=self.create()
        path="/"+oid
        lid=self.call("POST",path+"/licences",self.licence)["id"]
        for suffix in ("","/history","/licences","/licences/"+lid,"/licences/"+lid+"/history"):
            self.call("GET",path+suffix,actor="other",status=404)
        self.assertEqual(self.call("GET","",actor="other"),[])
        self.call("POST",path+"/submit",{"revision":1},actor="other",status=404)
        self.call("POST",path+"/submit",{"revision":1})
        self.call("POST",path+"/review",dict(revision=1,outcome="verified",reason="Checked",
            sources=[{**self.source,"checked_on":"2999-01-01"}]),"reviewer",400)
        self.assertEqual(self.call("GET",path)["profile"]["status"],"under_review")
        self.assertFalse(models.VerificationDecision.objects.exists())
        self.call("GET",path,actor="anonymous",status=401)

    @override_settings(LOCAL_DEV=True)
    def test_development_api_requires_credentials(self):
        response=self.client.post("/v1/organisations",data=json.dumps(self.profile),content_type="application/json")
        self.assertEqual(response.status_code,401,response.content)
        self.assertFalse(models.Organisation.objects.exists())
