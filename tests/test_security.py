"""Real account/MFA requests, published TOTP vectors and sensitive-operation boundaries."""
import base64
from datetime import datetime, timedelta, timezone as dt_timezone
import io
import json
from unittest.mock import patch
from uuid import uuid4

from cryptography.fernet import Fernet
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command, CommandError
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from backend import jobs, models, security
from .private_support import PrivateStorageTestMixin

LIMITS={"uploads":(100,3600),"assessments":(200,3600),"exports":(100,3600),"downloads":(200,3600),"auth":(200,900),"factor":(100,300)}


@override_settings(LOCAL_DEV=False,EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],SECURITY_API_LIMITS=LIMITS)
class SecurityTests(PrivateStorageTestMixin,TestCase):
    password="Fixture-Long-Password-732!"

    def setUp(self):
        super().setUp()
        self.now=datetime(2026,12,3,12,0,5,tzinfo=dt_timezone.utc)
        clock=patch("django.utils.timezone.now",side_effect=lambda:self.now)
        clock.start(); self.addCleanup(clock.stop)
        self.user=self.account("owner")
        self.other=self.account("other")
        self.operator=self.account("operator",operator=True)
        self.client=self.new_client(); self.login()
        self.workspace=models.Workspace.objects.create(name="Fictional security workspace",created_by=self.user)
        models.Membership.objects.create(workspace=self.workspace,user=self.user,role="owner")
        models.Membership.objects.create(workspace=self.workspace,user=self.other,role="contributor")
        self.case=models.Assessment.objects.create(id=uuid4().hex,workspace=str(self.workspace.pk),entity="Fictional Bank",
            application="Settlement",environment="test",start="2026-04-01",end="2026-06-30",control="C08")

    def account(self,name,operator=False):
        user=get_user_model().objects.create_user(username=name+"@example.com",email=name+"@example.com",password=self.password,
            is_superuser=operator,is_staff=operator)
        models.AccountProfile.objects.create(user=user,email_verified=True)
        return user

    def new_client(self): return Client(enforce_csrf_checks=True,HTTP_HOST="localhost")

    def call(self,path,body=None,method="POST",status=200,client=None):
        client=client or self.client
        headers={"HTTP_X_WORKSPACE_ID":str(self.workspace.pk)} if hasattr(self,"workspace") else {}
        if method!="GET":
            headers["HTTP_X_CSRFTOKEN"]=client.get("/v1/auth/csrf").json()["csrfToken"]
        with self.captureOnCommitCallbacks(execute=True):
            response=client.generic(method,path,data=json.dumps(body or {}),content_type="application/json",**headers)
        self.assertEqual(response.status_code,status,response.content[:1600])
        return response.json()

    def login(self,client=None,user=None,password=None):
        return self.call("/v1/auth/login",dict(email=(user or self.user).email,password=password or self.password),client=client)

    def otp(self,secret): return security.totp(secret,int(self.now.timestamp())//30)

    def advance(self,seconds=31): self.now+=timedelta(seconds=seconds)

    def enrol(self):
        draft=self.call("/v1/auth/mfa/enrol",dict(password=self.password))
        result=self.call("/v1/auth/mfa/confirm",dict(code=self.otp(draft["secret"])))
        return draft["secret"],result["recovery_codes"]

    def member_change(self,status=200):
        return self.call(f"/v1/workspaces/{self.workspace.pk}/members/{self.other.pk}",dict(role="reviewer"),"PATCH",status=status)

    def test_totp_matches_rfc6238_sha1_vectors(self):
        secret=base64.b32encode(b"12345678901234567890").decode()
        for at,expected in ((59,"94287082"),(1111111109,"07081804"),(1111111111,"14050471"),(1234567890,"89005924"),(2000000000,"69279037"),(20000000000,"65353130")):
            self.assertEqual(security.totp(secret,at//30,digits=8),expected)

    def test_enrol_requires_login_email_and_current_password(self):
        self.call("/v1/auth/mfa/enrol",dict(password=self.password),client=self.new_client(),status=401)
        self.call("/v1/auth/mfa/enrol",dict(password="wrong"),status=400)
        self.assertFalse(models.MFADevice.objects.exists())
        models.AccountProfile.objects.filter(user=self.user).update(email_verified=False)
        self.call("/v1/auth/mfa/enrol",dict(password=self.password),status=403)

    def test_enrolment_is_encrypted_and_pending_until_valid_confirmation(self):
        draft=self.call("/v1/auth/mfa/enrol",dict(password=self.password))
        row=models.MFADevice.objects.get(user=self.user)
        self.assertNotIn(draft["secret"],row.pending_secret)
        self.assertEqual(security.decrypt(row.pending_secret),draft["secret"])
        self.assertFalse(row.enabled)
        status=self.call("/v1/auth/mfa",method="GET")
        self.assertTrue(status["enrolment_pending"])
        self.assertNotIn(draft["secret"],json.dumps(status))
        self.call("/v1/auth/mfa/confirm",dict(code="invalid"),status=400)
        self.advance(601)
        self.call("/v1/auth/mfa/confirm",dict(code=self.otp(draft["secret"])),status=400)

    def test_confirmation_enables_mfa_and_displays_hashed_recovery_codes_once(self):
        secret,codes=self.enrol()
        self.assertEqual(len(codes),10)
        self.assertEqual(len(set(codes)),10)
        row=models.MFADevice.objects.get(user=self.user)
        self.assertTrue(row.enabled); self.assertEqual(row.revision,1)
        self.assertEqual(row.pending_secret,"")
        self.assertNotIn(secret,row.encrypted_secret)
        for code in codes: self.assertFalse(models.MFARecoveryCode.objects.filter(digest=code).exists())
        status=self.call("/v1/auth/mfa",method="GET")
        self.assertEqual(status["recovery_codes_remaining"],10)
        self.assertNotIn("recovery_codes",status)
        self.assertTrue(models.SecurityAuditEvent.objects.filter(event="mfa_enabled",subject=self.user).exists())

    def test_enabled_mfa_prevents_password_only_login_or_workspace_access(self):
        secret,codes=self.enrol()
        self.call("/v1/auth/logout")
        result=self.login()
        self.assertTrue(result["mfa_required"])
        self.call("/v1/auth/me",method="GET",status=401)
        self.call("/v1/workspaces",method="GET",status=401)
        self.call("/v1/auth/mfa/challenge",dict(code="invalid"),status=400)
        self.advance()
        result=self.call("/v1/auth/mfa/challenge",dict(code=self.otp(secret)))
        self.assertEqual(result["id"],self.user.pk)
        self.call("/v1/workspaces",method="GET")

    def test_totp_is_single_use_across_login_and_reauthentication(self):
        secret,codes=self.enrol(); self.advance()
        code=self.otp(secret)
        self.call("/v1/auth/reauthenticate",dict(password=self.password,code=code))
        self.call("/v1/auth/reauthenticate",dict(password=self.password,code=code),status=400)
        self.advance()
        self.call("/v1/auth/reauthenticate",dict(password=self.password,code=self.otp(secret)))

    def test_challenge_is_session_bound_and_expires(self):
        secret,codes=self.enrol(); self.call("/v1/auth/logout"); self.login()
        self.advance()
        self.call("/v1/auth/mfa/challenge",dict(code=self.otp(secret)),client=self.new_client(),status=400)
        self.advance(301)
        self.call("/v1/auth/mfa/challenge",dict(code=self.otp(secret)),status=400)

    def test_password_change_invalidates_pending_challenge(self):
        secret,codes=self.enrol(); self.call("/v1/auth/logout"); self.login()
        self.user.set_password("Changed-Long-Password-827!"); self.user.save(update_fields=["password"])
        self.call("/v1/auth/mfa/challenge",dict(recovery_code=codes[0]),status=400)
        self.assertEqual(models.MFARecoveryCode.objects.filter(user=self.user,used_at=None).count(),10)

    def test_recovery_code_login_consumes_one_code_and_cannot_replay(self):
        secret,codes=self.enrol(); self.call("/v1/auth/logout"); self.login()
        self.call("/v1/auth/mfa/challenge",dict(recovery_code=codes[0]))
        self.assertEqual(self.call("/v1/auth/mfa",method="GET")["recovery_codes_remaining"],9)
        self.call("/v1/auth/logout"); self.login()
        self.call("/v1/auth/mfa/challenge",dict(recovery_code=codes[0]),status=400)

    def test_recovery_codes_cannot_be_used_for_another_account(self):
        secret,codes=self.enrol()
        other_client=self.new_client(); self.login(other_client,self.other)
        draft=self.call("/v1/auth/mfa/enrol",dict(password=self.password),client=other_client)
        self.call("/v1/auth/mfa/confirm",dict(code=self.otp(draft["secret"])),client=other_client)
        self.call("/v1/auth/reauthenticate",dict(password=self.password,recovery_code=codes[0]),client=other_client,status=400)

    def test_regeneration_requires_proof_and_invalidates_old_codes(self):
        secret,codes=self.enrol()
        self.call("/v1/auth/mfa/recovery-codes",dict(password="wrong",recovery_code=codes[0]),status=400)
        new=self.call("/v1/auth/mfa/recovery-codes",dict(password=self.password,recovery_code=codes[0]))["recovery_codes"]
        self.assertNotEqual(codes,new)
        self.call("/v1/auth/reauthenticate",dict(password=self.password,recovery_code=codes[1]),status=400)
        self.call("/v1/auth/reauthenticate",dict(password=self.password,recovery_code=new[0]))

    def test_disable_requires_password_and_factor_and_retires_other_sessions(self):
        secret,codes=self.enrol()
        other_client=self.new_client(); self.login(other_client)
        self.call("/v1/auth/mfa/challenge",dict(recovery_code=codes[0]),client=other_client)
        self.call("/v1/auth/mfa/disable",dict(password=self.password),status=400)
        self.call("/v1/auth/mfa/disable",dict(password=self.password,recovery_code=codes[1]))
        self.call("/v1/auth/me",method="GET",client=other_client,status=401)
        self.assertFalse(models.MFADevice.objects.get(user=self.user).enabled)
        self.assertFalse(models.MFARecoveryCode.objects.filter(user=self.user,used_at=None).exists())

    def test_mfa_enrolment_invalidates_existing_and_untracked_sessions(self):
        second=self.new_client(); self.login(second)
        secret,codes=self.enrol()
        self.call("/v1/auth/me",method="GET",client=second,status=401)
        untracked=self.new_client(); untracked.force_login(self.user)
        self.call("/v1/auth/me",method="GET",client=untracked,status=401)
        self.call("/v1/auth/me",method="GET")

    def test_email_password_reset_does_not_remove_mfa(self):
        secret,codes=self.enrol()
        self.call("/v1/auth/password-reset/request",dict(email=self.user.email))
        code=mail.outbox[-1].body.splitlines()[-1]
        changed="Changed-Password-For-Recovery-829!"
        self.call("/v1/auth/password-reset/confirm",dict(code=code,password=changed))
        self.assertTrue(models.MFADevice.objects.get(user=self.user).enabled)
        self.assertTrue(self.login(password=changed)["mfa_required"])
        self.call("/v1/auth/mfa/challenge",dict(recovery_code=codes[0]))

    def test_sensitive_actions_require_recent_session_bound_authentication(self):
        self.advance(601)
        self.member_change(status=403)
        self.assertTrue(models.SecurityAuditEvent.objects.filter(event="reauthentication_required",outcome="denied").exists())
        self.call("/v1/auth/reauthenticate",dict(password="wrong"),status=400)
        self.member_change(status=403)
        self.call("/v1/auth/reauthenticate",dict(password=self.password))
        self.member_change()

    def test_one_sessions_reauthentication_does_not_refresh_another(self):
        other=self.new_client(); self.login(other)
        self.advance(601)
        self.call("/v1/auth/reauthenticate",dict(password=self.password))
        self.call(f"/v1/workspaces/{self.workspace.pk}/members/{self.other.pk}",dict(role="reviewer"),"PATCH",client=other,status=403)
        self.member_change()

    def test_sensitive_coverage_includes_purge_closure_grants_and_incident_controls(self):
        from django.test import RequestFactory
        for path in (f"/v1/retention/previews/{uuid4()}/purge/jobs",f"/v1/workspaces/{self.workspace.pk}/offboarding/complete",
            "/v1/operations/controls/jobs",f"/v1/reports/{uuid4()}/download-grants",f"/v1/retention/holds/{uuid4()}/release",f"/v1/jobs/{uuid4()}/retry"):
            self.assertIsNotNone(security.sensitive_action(RequestFactory().post(path)))
        self.assertIsNotNone(security.sensitive_action(RequestFactory().get(f"/v1/workspaces/{self.workspace.pk}/offboarding/exports/{uuid4()}/download")))

    @override_settings(SECURITY_REQUIRE_PRIVILEGED_MFA=True)
    def test_privileged_policy_requires_enrolment_before_business_access(self):
        self.call("/v1/workspaces",method="GET",status=403)
        secret,codes=self.enrol()
        self.call("/v1/workspaces",method="GET")

    def test_factor_rate_limit_persists_failed_proofs_and_has_retry_after(self):
        limits=dict(LIMITS,factor=(2,300))
        with override_settings(SECURITY_API_LIMITS=limits):
            self.call("/v1/auth/reauthenticate",dict(password="wrong"),status=400)
            self.call("/v1/auth/reauthenticate",dict(password="wrong"),status=400)
            result=self.call("/v1/auth/reauthenticate",dict(password=self.password),status=429)
            self.assertGreater(result["retry_after_seconds"],0)
            self.advance(301)
            self.call("/v1/auth/reauthenticate",dict(password=self.password))

    def test_api_upload_quota_counts_rejected_requests_and_isolates_accounts(self):
        path=f"/v1/assessments/{self.case.pk}/evidence"
        with override_settings(SECURITY_API_LIMITS=dict(LIMITS,uploads=(2,3600))):
            self.call(path,{},status=400); self.call(path,{},status=400)
            self.call(path,{},status=429)
            second=self.new_client(); self.login(second,self.other)
            self.call(path,{},client=second,status=400)
        self.assertTrue(models.SecurityAuditEvent.objects.filter(event="rate_limit_exceeded").exists())

    def test_login_failures_and_existing_login_throttle_are_audited(self):
        for _ in range(5):
            self.call("/v1/auth/login",dict(email=self.user.email,password="wrong"),status=401)
        self.call("/v1/auth/login",dict(email=self.user.email,password="wrong"),status=429)
        self.assertEqual(models.SecurityAuditEvent.objects.filter(event="login_failed",subject=self.user).count(),5)
        self.assertTrue(models.SecurityAuditEvent.objects.filter(event="rate_limit_exceeded").exists())

    def test_security_history_is_scoped_and_contains_no_proofs(self):
        secret,codes=self.enrol()
        history=self.call("/v1/auth/security-history",method="GET")
        text=json.dumps(history)
        for proof in (secret,self.password,codes[0]): self.assertNotIn(proof,text)
        other=self.new_client(); self.login(other,self.other)
        own=self.call("/v1/auth/security-history",method="GET",client=other)
        self.assertFalse(any(row["subject_id"]==self.user.pk for row in own["events"]))
        self.call("/v1/security/audit",method="GET",status=403)
        operator=self.new_client(); self.login(operator,self.operator)
        self.call("/v1/security/audit",method="GET",client=operator)

    def test_security_logs_never_include_enrolment_seed_password_or_recovery_codes(self):
        with self.assertLogs("compliance.operations",level="INFO") as logs:
            secret,codes=self.enrol()
            self.call("/v1/auth/reauthenticate",dict(password=self.password,recovery_code=codes[0]))
        text=" ".join(logs.output)
        for proof in (secret,self.password,codes[0]): self.assertNotIn(proof,text)

    def test_worker_authority_is_invalidated_by_mfa_changes_and_can_be_reauthorised(self):
        job=models.BackgroundJob.objects.create(workspace=self.workspace,requested_by=self.user,execution_user=self.user,
            kind="assessment",fingerprint="security-fixture",payload={},security_revision=0,status="failed",retryable=True)
        secret,codes=self.enrol()
        with self.assertRaises(PermissionError): jobs.principal(job)
        self.call(f"/v1/jobs/{job.pk}/retry",{},status=202)
        job.refresh_from_db()
        self.assertEqual(job.security_revision,1)
        jobs.principal(job)

    def test_wrong_encryption_key_fails_closed(self):
        secret,codes=self.enrol(); self.advance()
        with override_settings(MFA_ENCRYPTION_KEY=Fernet.generate_key().decode()):
            self.call("/v1/auth/reauthenticate",dict(password=self.password,code=self.otp(secret)),status=409)

    def test_production_configuration_check_reports_codes_without_secrets(self):
        output=io.StringIO()
        call_command("check_security_config",stdout=output)
        self.assertTrue(json.loads(output.getvalue())["valid"])
        output=io.StringIO()
        with self.assertRaises(CommandError): call_command("check_security_config",production=True,stdout=output)
        result=json.loads(output.getvalue())
        self.assertFalse(result["valid"])
        self.assertNotIn(settings.MFA_ENCRYPTION_KEY,output.getvalue())

    @override_settings(SECURITY_PRODUCTION=True)
    def test_production_does_not_accept_legacy_bearer_credentials(self):
        client=self.new_client()
        response=client.get("/v1/assessments",HTTP_AUTHORIZATION="Bearer old-token")
        self.assertEqual(response.status_code,401)
