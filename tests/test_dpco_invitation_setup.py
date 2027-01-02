from datetime import timedelta
from django.test import Client
from django.utils import timezone
from django.contrib.auth import get_user_model
from backend import dpco_setup, models as m
from .test_risk_email_readable import RiskEmailReadableTests
from .security_support import login


class InvitationSetupTests(RiskEmailReadableTests):
    def test_invited_company_account_cannot_be_converted_to_dpco(self):
        row,_=self.setup_invite()
        user=get_user_model().objects.create_user(username=row.email,email=row.email,password="River-Secure-Blue-892!")
        m.AccountProfile.objects.create(user=user,email_verified=True,account_type="organisation")
        client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost");login(client,user)
        csrf=client.get("/v1/auth/csrf").json()["csrfToken"]
        response=client.post("/v1/auth/dpco/enrol",data={"accepted":True},content_type="application/json",HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code,403,response.content)
        user.accountprofile.refresh_from_db()
        self.assertEqual(user.accountprofile.account_type,"organisation")
        self.assertFalse(m.Membership.objects.filter(user=user).exists())
        row.refresh_from_db();self.assertEqual(row.status,"offered")

    def setup_invite(self):
        self.workflow()
        result,_=self.email_invitation(address="new-dpco@example.test")
        row=m.DPCOEmailInvitation.objects.get(pk=result["id"])
        code=dpco_setup.issue(row)
        return row,code

    def setup_call(self,code,email="new-dpco@example.test",status=200):
        client=Client(enforce_csrf_checks=True,HTTP_HOST="localhost")
        password="River-Secure-Blue-892!"
        csrf=client.get("/v1/auth/csrf").json()["csrfToken"]
        response=client.post("/v1/auth/dpco/invitation-setup",data={"email":email,"code":code,"password":password,"confirm_password":password},content_type="application/json",HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code,status,response.content)
        return response,client

    def test_setup_single_use_and_scope_still_offered(self):
        row,code=self.setup_invite()
        response,client=self.setup_call(code)
        user=get_user_model().objects.get(email=row.email)
        self.assertTrue(user.check_password("River-Secure-Blue-892!"))
        self.assertTrue(user.accountprofile.email_verified)
        self.assertEqual(user.accountprofile.account_type,"external_dpco")
        self.assertFalse(m.Membership.objects.filter(user=user).exists())
        self.assertEqual(client.get("/v1/auth/me").json()["id"],user.pk)
        row.refresh_from_db();self.assertEqual(row.status,"offered")
        self.setup_call(code,status=400)

    def test_wrong_email_expired_revoked_and_reissued_codes(self):
        row,code=self.setup_invite()
        self.setup_call(code,email="other@example.test",status=400)
        new_code=dpco_setup.issue(row)
        self.setup_call(code,status=400)
        m.DPCOInvitationSetup.objects.filter(invitation=row).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.setup_call(new_code,status=400)
        new_code=dpco_setup.issue(row)
        row.status="revoked";row.save(update_fields=["status"])
        self.setup_call(new_code,status=409)

    def test_existing_account_password_is_never_replaced(self):
        row,code=self.setup_invite()
        user=get_user_model().objects.create_user(username=row.email,email=row.email,password="Original-secret-882!")
        self.setup_call(code,status=400)
        user.refresh_from_db();self.assertTrue(user.check_password("Original-secret-882!"))
