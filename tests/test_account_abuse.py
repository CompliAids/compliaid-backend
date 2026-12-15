"""Public registration privacy and password/MFA-safe abuse controls over real JSON APIs."""
from datetime import timedelta
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from backend import accounts, models, security, service


@override_settings(LOCAL_DEV=False,EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'],
    SECURITY_API_LIMITS={'auth':(500,900),'factor':(5,300)})
class AccountAbuseTests(TestCase):
    password='Fictional-Account-Abuse-Password-783!'
    seed='JBSWY3DPEHPK3PXP'

    def setUp(self):
        self.user=get_user_model().objects.create_user(username='victim@example.com',email='victim@example.com',
            first_name='Original Name',password=self.password)
        models.AccountProfile.objects.create(user=self.user,email_verified=True)

    def client_for(self, ip='198.51.100.8'):
        return Client(enforce_csrf_checks=True,HTTP_HOST='localhost',REMOTE_ADDR=ip)

    def call(self, client, path, body):
        token=client.get('/v1/auth/csrf').json()['csrfToken']
        with self.captureOnCommitCallbacks(execute=True):
            return client.post('/v1/auth/'+path,data=json.dumps(body),content_type='application/json',HTTP_X_CSRFTOKEN=token)

    def signup(self, client, email=None, **changes):
        return self.call(client,'signup',{'name':'Fictional Applicant','email':email or self.user.email,
            'password':self.password,**changes})

    def login(self, client, email=None, password=None):
        return self.call(client,'login',dict(email=email or self.user.email,password=password or self.password))

    def enable_mfa(self):
        return models.MFADevice.objects.create(user=self.user,enabled=True,revision=1,
            encrypted_secret=security.encrypt(self.seed),enabled_at=timezone.now())

    def test_new_existing_unverified_and_inactive_signup_have_identical_public_responses(self):
        client=self.client_for()
        new=self.signup(client,'new@example.com')
        self.assertEqual(new.status_code,200)
        for state in ('verified','unverified','inactive'):
            if state=='unverified': models.AccountProfile.objects.filter(user=self.user).update(email_verified=False)
            if state=='inactive': get_user_model().objects.filter(pk=self.user.pk).update(is_active=False)
            response=self.signup(client)
            self.assertEqual(response.status_code,new.status_code)
            self.assertEqual(response.content,new.content)
            self.assertNotIn('sessionid',response.cookies)
        self.assertEqual(new.json(),{'message':accounts.REGISTRATION_MESSAGE})
        self.assertEqual(client.get('/v1/auth/me').status_code,401)

    def test_existing_account_credentials_name_activity_and_verification_are_unchanged(self):
        before=(self.user.password,self.user.first_name,self.user.is_active)
        response=self.signup(self.client_for())
        self.assertEqual(response.status_code,200)
        self.user.refresh_from_db()
        self.assertEqual((self.user.password,self.user.first_name,self.user.is_active),before)
        self.assertTrue(self.user.accountprofile.email_verified)
        self.assertEqual(get_user_model().objects.filter(username=self.user.email).count(),1)
        self.assertEqual(models.AccountAction.objects.filter(user=self.user).count(),0)
        self.assertIn('registration',mail.outbox[-1].subject.lower())

    def test_duplicate_signup_does_not_invalidate_original_verification_code(self):
        client=self.client_for(); self.signup(client,'pending@example.com')
        code=mail.outbox[-1].body.splitlines()[-1]
        user=get_user_model().objects.get(username='pending@example.com')
        digest=models.AccountAction.objects.get(user=user,purpose='verify').digest
        self.signup(client,' PENDING@EXAMPLE.COM ')
        self.assertEqual(models.AccountAction.objects.get(user=user,purpose='verify').digest,digest)
        self.assertEqual(self.call(client,'verify-email',{'code':code}).status_code,200)
        self.assertEqual(self.call(client,'verify-email',{'code':code}).status_code,400)

    def test_signup_validation_does_not_depend_on_account_existence(self):
        client=self.client_for()
        for changes in ({'password':'123'},{'name':''}):
            existing=self.signup(client,**changes)
            new=self.signup(client,'new@example.com',**changes)
            self.assertEqual(existing.status_code,400)
            self.assertEqual(existing.content,new.content)

    def test_validated_password_is_hashed_for_existing_and_new_registrations(self):
        original=get_user_model().set_password
        with patch.object(get_user_model(),'set_password',autospec=True,side_effect=original) as hashed:
            self.signup(self.client_for())
            self.signup(self.client_for(),'new@example.com')
        self.assertEqual(hashed.call_count,2)

    def test_signup_notice_budget_is_per_address_and_does_not_change_response(self):
        for n in range(8):
            response=self.signup(self.client_for(f'198.51.100.{n+1}'))
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json(),{'message':accounts.REGISTRATION_MESSAGE})
        self.assertEqual(len(mail.outbox),3)
        self.assertEqual(get_user_model().objects.filter(username=self.user.email).count(),1)

    def test_delivery_failure_does_not_reveal_existence_or_leak_mail_contents(self):
        with patch('backend.accounts.send_mail',side_effect=OSError('private SMTP credentials')):
            with self.assertLogs('compliance.operations',level='WARNING') as logs:
                existing=self.signup(self.client_for())
                new=self.signup(self.client_for(),'new@example.com')
        self.assertEqual(existing.status_code,200)
        self.assertEqual(existing.content,new.content)
        text=' '.join(logs.output)
        for private in ('private SMTP credentials',self.user.email,self.password): self.assertNotIn(private,text)
        self.assertEqual(get_user_model().objects.filter(username='new@example.com').count(),1)

    def test_distributed_failures_cannot_lock_out_correct_credentials(self):
        for n in range(12):
            self.assertEqual(self.login(self.client_for(f'198.51.100.{n+1}'),password='wrong').status_code,401)
        victim=self.client_for('203.0.113.20')
        self.assertEqual(self.login(victim).status_code,200)
        self.assertEqual(victim.get('/v1/auth/me').json()['id'],self.user.pk)

    def test_saturated_pair_still_accepts_correct_password_and_resets_only_that_pair(self):
        client=self.client_for()
        for _ in range(5): self.assertEqual(self.login(client,password='wrong').status_code,401)
        self.assertEqual(self.login(client,password='wrong').status_code,429)
        self.assertEqual(self.login(client).status_code,200)
        self.assertEqual(self.login(client,password='wrong').status_code,401)

    def test_failure_budgets_are_separate_by_address_and_client(self):
        client=self.client_for()
        for _ in range(5): self.login(client,password='wrong')
        self.assertEqual(self.login(client,password='wrong').status_code,429)
        self.assertEqual(self.login(self.client_for('203.0.113.21'),password='wrong').status_code,401)
        self.assertEqual(self.login(client,email='other@example.com',password='wrong').status_code,401)

    def test_legacy_global_email_bucket_does_not_deny_login(self):
        models.AuthThrottle.objects.create(key=service.digest(('login:'+self.user.email).encode()),attempts=1000,started_at=timezone.now())
        self.assertEqual(self.login(self.client_for()).status_code,200)

    def test_failed_pair_budget_expires_and_keys_do_not_store_raw_identity(self):
        client=self.client_for()
        for _ in range(6): self.login(client,password='wrong')
        self.assertEqual(self.login(client,password='wrong').status_code,429)
        models.AuthThrottle.objects.update(started_at=timezone.now()-timedelta(minutes=16))
        self.assertEqual(self.login(client,password='wrong').status_code,401)
        for row in models.AuthThrottle.objects.all():
            self.assertEqual(len(row.key),64)
            self.assertNotIn(self.user.email,row.key)

    def test_inactive_and_unknown_accounts_remain_indistinguishable_and_cannot_authenticate(self):
        get_user_model().objects.filter(pk=self.user.pk).update(is_active=False)
        client=self.client_for()
        inactive=self.login(client)
        unknown=self.login(client,email='unknown@example.com')
        self.assertEqual(inactive.status_code,401)
        self.assertEqual(inactive.content,unknown.content)
        self.assertEqual(client.get('/v1/auth/me').status_code,401)

    def test_distributed_failures_do_not_bypass_mfa_for_correct_password(self):
        self.enable_mfa()
        for n in range(8): self.login(self.client_for(f'198.51.100.{n+1}'),password='wrong')
        client=self.client_for('203.0.113.22')
        response=self.login(client)
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.json()['mfa_required'])
        self.assertNotIn('id',response.json())
        self.assertEqual(client.get('/v1/auth/me').status_code,401)
        code=security.totp(self.seed,int(timezone.now().timestamp())//30)
        self.assertEqual(self.call(client,'mfa/challenge',{'code':code}).status_code,200)
        self.assertEqual(client.get('/v1/auth/me').json()['id'],self.user.pk)

    def test_correct_password_cannot_reset_account_bound_mfa_proof_quota(self):
        self.enable_mfa(); client=self.client_for()
        self.assertTrue(self.login(client).json()['mfa_required'])
        for _ in range(5): self.assertEqual(self.call(client,'mfa/challenge',{'code':'invalid'}).status_code,400)
        self.assertEqual(self.call(client,'mfa/challenge',{'code':'invalid'}).status_code,429)
        other=self.client_for('203.0.113.23')
        self.assertTrue(self.login(other).json()['mfa_required'])
        self.assertEqual(self.call(other,'mfa/challenge',{'code':'invalid'}).status_code,429)
        self.assertEqual(other.get('/v1/auth/me').status_code,401)

    @override_settings(SECURITY_API_LIMITS={'auth':(3,900),'factor':(5,300)})
    def test_correct_password_does_not_bypass_network_request_quota(self):
        client=self.client_for()
        for n in range(3): self.assertEqual(self.login(client,email=f'wrong{n}@example.com',password='wrong').status_code,401)
        self.assertEqual(self.login(client).status_code,429)
        self.assertEqual(self.login(self.client_for('203.0.113.24')).status_code,200)

    def test_signup_still_requires_csrf_and_does_not_grant_workspace_access(self):
        client=self.client_for()
        body=dict(name='Fictional',email='new@example.com',password=self.password)
        self.assertEqual(client.post('/v1/auth/signup',data=json.dumps(body),content_type='application/json').status_code,403)
        self.assertEqual(self.signup(client,'new@example.com').status_code,200)
        self.assertEqual(self.login(client,email='new@example.com').status_code,200)
        token=client.get('/v1/auth/csrf').json()['csrfToken']
        response=client.post('/v1/workspaces',data='{"name":"Fictional"}',content_type='application/json',HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code,403)
