import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from backend import models


@override_settings(LOCAL_DEV=False,EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AccountTests(TestCase):
    password="Example-Long-Password-938!"

    def client_for_test(self):
        return Client(enforce_csrf_checks=True,HTTP_HOST="localhost")

    def setUp(self):
        self.client=self.client_for_test()

    def call(self,path,body=None,method="POST",client=None,status=200,wid=None):
        client=client or self.client
        headers={}
        if method not in ("GET","HEAD"):
            csrf=client.get("/v1/auth/csrf").json()["csrfToken"]
            headers["HTTP_X_CSRFTOKEN"]=csrf
        if wid:
            headers["HTTP_X_WORKSPACE_ID"]=wid
        with self.captureOnCommitCallbacks(execute=True):
            response=client.generic(method,path,data=json.dumps(body or {}),content_type="application/json",**headers)
        self.assertEqual(response.status_code,status,response.content)
        return response.json()

    def signup(self,address,client=None):
        data=self.call("/v1/auth/signup",dict(name="Test user",email=address,password=self.password),client=client)
        code=mail.outbox[-1].body.splitlines()[-1]
        return data,code

    def login(self,address,client=None,password=None):
        return self.call("/v1/auth/login",dict(email=address,password=password or self.password),client=client)

    def verified_account(self,address,client=None):
        data,code=self.signup(address,client)
        self.call("/v1/auth/verify-email",{"code":code},client=client)
        return self.login(address,client)

    def test_signup_verification_login_csrf_and_logout(self):
        blocked=self.client.post("/v1/auth/signup",data=json.dumps(dict(name="User",email="a@example.com",password=self.password)),
                                 content_type="application/json")
        self.assertEqual(blocked.status_code,403)
        self.call("/v1/auth/signup",dict(name="User",email="a@example.com",password="123"),status=400)
        data,code=self.signup("First@Example.com")
        self.assertEqual(set(data),{"message"})
        user=get_user_model().objects.get(username="first@example.com")
        self.assertEqual(user.email,"first@example.com")
        self.assertTrue(user.check_password(self.password))
        self.assertNotEqual(user.password,self.password)
        self.login("first@example.com")
        self.call("/v1/workspaces",{"name":"Company"},status=403)
        self.call("/v1/auth/verify-email",{"code":code})
        self.call("/v1/auth/verify-email",{"code":code},status=400)
        wid=self.call("/v1/workspaces",{"name":"Company"})["id"]
        self.assertEqual(self.call("/v1/workspaces/"+wid,method="GET")["role"],"owner")
        self.call("/v1/assessments",method="GET",status=400)
        self.assertEqual(self.call("/v1/assessments",method="GET",wid=wid),[])
        denied=self.client.post("/v1/organisations",data="{}",content_type="application/json",HTTP_X_WORKSPACE_ID=wid)
        self.assertEqual(denied.status_code,403)
        self.call("/v1/auth/logout")
        self.call("/v1/auth/me",method="GET",status=401)

    def test_reset_invalidates_all_sessions_and_single_use_codes(self):
        self.verified_account("first@example.com")
        second=self.client_for_test()
        self.login("first@example.com",second)
        first_response=self.call("/v1/auth/password-reset/request",{"email":"first@example.com"})
        code=mail.outbox[-1].body.splitlines()[-1]
        unknown=self.call("/v1/auth/password-reset/request",{"email":"unknown@example.com"})
        self.assertEqual(first_response,unknown)
        self.call("/v1/auth/password-reset/confirm",{"code":code,"password":"Different-Long-Password-471!"})
        self.call("/v1/auth/password-reset/confirm",{"code":code,"password":self.password},status=400)
        self.call("/v1/auth/me",method="GET",status=401)
        self.call("/v1/auth/me",method="GET",client=second,status=401)
        self.call("/v1/assessments",method="GET",status=401)
        self.login("first@example.com",password="Different-Long-Password-471!")

    def test_session_listing_revoke_and_password_change(self):
        self.verified_account("first@example.com")
        second=self.client_for_test()
        self.login("first@example.com",second)
        sessions=self.call("/v1/auth/sessions",method="GET")
        self.assertEqual(len(sessions),2)
        foreign=self.client_for_test()
        self.verified_account("foreign@example.com",foreign)
        sid=next(s["id"] for s in sessions if not s["current"])
        self.call("/v1/auth/sessions/"+sid,method="DELETE",client=foreign,status=404)
        self.call("/v1/auth/deactivate",{"password":self.password},client=foreign)
        self.call("/v1/auth/me",method="GET",client=foreign,status=401)
        self.call("/v1/auth/sessions/"+sid,method="DELETE")
        self.call("/v1/auth/me",method="GET",client=second,status=401)
        self.call("/v1/auth/password/change",{"current_password":self.password,"password":"Changed-Strong-Password-704!"})
        self.call("/v1/auth/me",method="GET",status=401)
        self.login("first@example.com",password="Changed-Strong-Password-704!")
        self.call("/v1/auth/logout-all")
        self.call("/v1/auth/me",method="GET",status=401)

    def test_invitation_is_email_bound_single_use_and_expiring(self):
        self.verified_account("owner@example.com")
        wid=self.call("/v1/workspaces",{"name":"Alpha"})["id"]
        path="/v1/workspaces/"+wid
        inv=self.call(path+"/invitations",dict(email="guest@example.com",role="reviewer"))
        code=mail.outbox[-1].body.splitlines()[-1]
        other=self.client_for_test()
        self.verified_account("other@example.com",other)
        self.call("/v1/workspace-invitations/accept",{"code":code},client=other,status=403)
        guest=self.client_for_test()
        self.verified_account("guest@example.com",guest)
        self.call("/v1/workspace-invitations/accept",{"code":code},client=guest)
        self.call("/v1/workspace-invitations/accept",{"code":code},client=guest,status=400)
        self.call(path+"/invitations/"+inv["id"],method="DELETE",status=409)
        self.call(path+"/invitations",dict(email="other@example.com",role="viewer"))
        expired=mail.outbox[-1].body.splitlines()[-1]
        models.WorkspaceInvitation.objects.filter(email="other@example.com").update(expires_at=timezone.now()-timedelta(seconds=1))
        self.call("/v1/workspace-invitations/accept",{"code":expired},client=other,status=400)
        new=self.call(path+"/invitations",dict(email="other@example.com",role="viewer"))
        revoked=mail.outbox[-1].body.splitlines()[-1]
        self.call(path+"/invitations/"+new["id"],method="DELETE")
        self.call("/v1/workspace-invitations/accept",{"code":revoked},client=other,status=400)

    def test_workspace_roles_isolation_and_immediate_revocation(self):
        owner=self.verified_account("owner@example.com")
        wid=self.call("/v1/workspaces",{"name":"Alpha"})["id"]
        other=self.call("/v1/workspaces",{"name":"Beta"})["id"]
        company=self.call("/v1/organisations",dict(legal_name="Fictional Alpha Ltd",registration_number="TEST-01",
            country="Nigeria",registered_address="Test address",business_activities="Test services",
            contact_name="Test user",contact_email="owner@example.com",representative_authority="Test director"),wid=wid)
        self.call("/v1/organisations/"+company["id"],method="GET",wid=other,status=404)
        path="/v1/workspaces/"+wid
        self.call(path+"/members/"+str(owner["id"]),{"active":False},method="PATCH",status=409)
        self.call("/v1/auth/deactivate",{"password":self.password},status=409)
        guest=self.client_for_test()
        data=self.verified_account("guest@example.com",guest)
        self.call(path+"/invitations",dict(email="guest@example.com",role="viewer"))
        code=mail.outbox[-1].body.splitlines()[-1]
        self.call("/v1/workspace-invitations/accept",{"code":code},client=guest)
        self.call("/v1/assessments",{},client=guest,wid=wid,status=403)
        self.call("/v1/assessments",method="GET",client=guest,wid=other,status=404)
        self.call(path+"/invitations",{"email":"x@example.com"},client=guest,status=403)
        member=path+"/members/"+str(data["id"])
        self.call(member,{"role":"admin"},method="PATCH")
        self.call(path+"/members/"+str(owner["id"]),{"role":"reviewer"},method="PATCH",client=guest,status=403)
        self.call(member,{"role":"owner"},method="PATCH")
        self.call(path+"/members/"+str(owner["id"]),{"role":"reviewer"},method="PATCH")
        self.call(member,{"role":"contributor"},method="PATCH",client=guest,status=409)
        # A current owner can revoke another member immediately.
        self.call(path+"/members/"+str(owner["id"]),{"active":False},method="PATCH",client=guest)
        self.call("/v1/assessments",method="GET",wid=wid,status=404)
        self.assertTrue(self.call(path+"/audit",method="GET",client=guest))

    def test_expired_verification_login_throttle_and_inactive_user(self):
        data,code=self.signup("first@example.com")
        models.AccountAction.objects.update(expires_at=timezone.now()-timedelta(seconds=1))
        self.call("/v1/auth/verify-email",{"code":code},status=400)
        for _ in range(5):
            self.call("/v1/auth/login",dict(email="first@example.com",password="Wrong-password-429!"),status=401)
        self.call("/v1/auth/login",dict(email="first@example.com",password="Wrong-password-429!"),status=429)
        self.call("/v1/auth/login",dict(email="first@example.com",password=self.password))
        get_user_model().objects.filter(username="first@example.com").update(is_active=False)
        self.call("/v1/auth/login",dict(email="first@example.com",password=self.password),status=401)
